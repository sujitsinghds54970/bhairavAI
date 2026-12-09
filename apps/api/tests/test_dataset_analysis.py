import io
from uuid import uuid4

import duckdb
import pytest
from openpyxl import Workbook

from src.agents.tools.dataset_analysis import (
    analyze_dataset,
    analyze_dataset_bytes,
    dataset_analysis_tool_factory,
    dataset_catalog_key,
    dataset_content_key,
    list_uploaded_datasets,
    store_uploaded_dataset,
)


def test_analyze_dataset_csv_returns_markdown_query_results() -> None:
    contents = b"region,revenue\nNorth,120\nSouth,80\nNorth,30\n"

    result = analyze_dataset_bytes(
        "sales.csv",
        contents,
        "SELECT region, SUM(revenue) AS total FROM dataset GROUP BY region ORDER BY region",
    )

    assert "| North | 150 |" in result
    assert "| South | 80 |" in result


def test_analyze_dataset_xlsx_supports_excel_values() -> None:
    workbook = Workbook()
    worksheet = workbook.active
    assert worksheet is not None
    worksheet.append(["product", "units"])
    worksheet.append(["Widget", 3])
    worksheet.append(["Gadget", 5])
    contents = io.BytesIO()
    workbook.save(contents)

    result = analyze_dataset_bytes(
        "inventory.xlsx",
        contents.getvalue(),
        "SELECT product, units FROM dataset ORDER BY units DESC",
    )

    assert "| Gadget | 5 |" in result
    assert "| Widget | 3 |" in result


@pytest.mark.parametrize(
    "query",
    [
        "DELETE FROM dataset",
        "SELECT * FROM dataset; DROP TABLE dataset",
        "SELECT * FROM read_csv_auto('/etc/passwd')",
    ],
)
def test_analyze_dataset_restricts_queries_to_single_select(
    query: str,
) -> None:
    with pytest.raises((ValueError, duckdb.Error)):
        analyze_dataset_bytes("sales.csv", b"region\nNorth\n", query)


@pytest.mark.asyncio
async def test_dataset_uploads_are_scoped_and_listed_for_conversation() -> None:
    class FakeRedis:
        def __init__(self) -> None:
            self.values: dict[str, bytes] = {}
            self.hashes: dict[str, dict[str, str]] = {}
            self.expiries: dict[str, int] = {}

        async def set(self, key: str, value: bytes, *, ex: int) -> None:
            self.values[key] = value
            self.expiries[key] = ex

        async def hset(self, key: str, field: str, value: str) -> None:
            self.hashes.setdefault(key, {})[field] = value

        async def expire(self, key: str, seconds: int) -> None:
            self.expiries[key] = seconds

        async def hgetall(self, key: str) -> dict[str, str]:
            return self.hashes.get(key, {})

        async def get(self, key: str) -> bytes | None:
            return self.values.get(key)

    redis = FakeRedis()
    tenant_id, user_id, conversation_id, dataset_id = (uuid4() for _ in range(4))
    await store_uploaded_dataset(
        redis,
        tenant_id=tenant_id,
        user_id=user_id,
        conversation_id=conversation_id,
        dataset_id=dataset_id,
        filename="sales.csv",
        contents=b"region\nNorth\n",
    )

    listed = await list_uploaded_datasets(
        redis,
        tenant_id=tenant_id,
        user_id=user_id,
        conversation_id=conversation_id,
    )
    assert listed == [{"filename": "sales.csv", "dataset_id": str(dataset_id)}]
    assert redis.values[
        dataset_content_key(tenant_id, user_id, conversation_id, str(dataset_id))
    ] == b"region\nNorth\n"
    assert redis.hashes[dataset_catalog_key(tenant_id, user_id, conversation_id)]


@pytest.mark.asyncio
async def test_analyze_dataset_only_reads_uploaded_files_from_current_conversation() -> None:
    class FakeRedis:
        async def get(self, _key: str) -> bytes:
            return b"region,revenue\nNorth,120\n"

    dataset_id = str(uuid4())
    result = await analyze_dataset(
        "sales.csv",
        "SELECT SUM(revenue) AS total FROM dataset",
        dataset_files=[{"filename": "sales.csv", "dataset_id": dataset_id}],
        redis_client=FakeRedis(),
        tenant_id=str(uuid4()),
        user_id=str(uuid4()),
        conversation_id=str(uuid4()),
    )

    assert "| 120 |" in result


@pytest.mark.asyncio
async def test_analysis_tool_factory_binds_conversation_redis_context() -> None:
    class FakeRedis:
        async def get(self, _key: str) -> bytes:
            return b"region,revenue\nNorth,120\n"

    dataset_id = str(uuid4())
    state = {
        "user_role": "OWNER",
        "allowed_tools": ["analyze_dataset"],
        "dataset_files": [{"filename": "sales.csv", "dataset_id": dataset_id}],
        "tenant_id": str(uuid4()),
        "user_id": str(uuid4()),
        "conversation_id": str(uuid4()),
    }
    tools = dataset_analysis_tool_factory(
        state,
        {"configurable": {"redis_client": FakeRedis()}},
    )

    assert [tool.name for tool in tools] == ["analyze_dataset"]
    result = await tools[0].ainvoke(
        {"file_path": "sales.csv", "query": "SELECT SUM(revenue) AS total FROM dataset"}
    )
    assert "| 120 |" in result


def test_dataset_analysis_tool_is_available_in_registry() -> None:
    from src.agents.tools.registry import TOOL_REGISTRY

    assert "analyze_dataset" in TOOL_REGISTRY
    assert TOOL_REGISTRY["analyze_dataset"].required_scope == "data:analyze"
