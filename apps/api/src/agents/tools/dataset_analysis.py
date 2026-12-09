import asyncio
import csv
import io
import json
import math
import re
from collections.abc import Sequence
from datetime import date, datetime
from typing import Any
from uuid import UUID

import duckdb
from langchain_core.runnables import RunnableConfig
from openpyxl import load_workbook
from pydantic import BaseModel, Field
from redis.asyncio import Redis

MAX_DATASET_ROWS = 50_000
MAX_DATASET_COLUMNS = 100
MAX_QUERY_LENGTH = 5_000
MAX_RESULT_ROWS = 100
DATASET_TTL_SECONDS = 86_400
_SAFE_COLUMN = re.compile(r"[^A-Za-z0-9_]+")


class AnalyzeDatasetInput(BaseModel):
    file_path: str = Field(
        min_length=1,
        max_length=255,
        description="The filename or dataset ID of an uploaded CSV/XLSX file in this conversation.",
    )
    query: str = Field(
        min_length=1,
        max_length=MAX_QUERY_LENGTH,
        description="A single read-only DuckDB SELECT query against the table named dataset.",
    )


def dataset_catalog_key(tenant_id: UUID, user_id: UUID, conversation_id: UUID) -> str:
    return f"dataset-catalog:{tenant_id}:{user_id}:{conversation_id}"


def dataset_content_key(
    tenant_id: UUID,
    user_id: UUID,
    conversation_id: UUID,
    dataset_id: str,
) -> str:
    return f"dataset-content:{tenant_id}:{user_id}:{conversation_id}:{dataset_id}"


async def store_uploaded_dataset(
    redis_client: Redis,
    *,
    tenant_id: UUID,
    user_id: UUID,
    conversation_id: UUID,
    dataset_id: UUID,
    filename: str,
    contents: bytes,
) -> None:
    catalog_key = dataset_catalog_key(tenant_id, user_id, conversation_id)
    content_key = dataset_content_key(
        tenant_id,
        user_id,
        conversation_id,
        str(dataset_id),
    )
    metadata = json.dumps({"filename": filename, "dataset_id": str(dataset_id)})
    await redis_client.set(content_key, contents, ex=DATASET_TTL_SECONDS)
    await redis_client.hset(catalog_key, str(dataset_id), metadata)
    await redis_client.expire(catalog_key, DATASET_TTL_SECONDS)


async def list_uploaded_datasets(
    redis_client: Redis,
    *,
    tenant_id: UUID,
    user_id: UUID,
    conversation_id: UUID,
) -> list[dict[str, str]]:
    entries = await redis_client.hgetall(dataset_catalog_key(tenant_id, user_id, conversation_id))
    datasets: list[dict[str, str]] = []
    for raw_metadata in entries.values():
        metadata_value = (
            raw_metadata.decode("utf-8") if isinstance(raw_metadata, bytes) else raw_metadata
        )
        metadata = json.loads(metadata_value)
        if (
            isinstance(metadata, dict)
            and isinstance(metadata.get("filename"), str)
            and isinstance(metadata.get("dataset_id"), str)
        ):
            datasets.append(
                {"filename": metadata["filename"], "dataset_id": metadata["dataset_id"]}
            )
    return datasets


def _read_dataset_rows(filename: str, contents: bytes) -> tuple[list[str], list[list[Any]]]:
    extension = filename.rpartition(".")[2].lower()
    if extension == "csv":
        rows: Sequence[Sequence[Any]] = list(
            csv.reader(io.StringIO(contents.decode("utf-8-sig"), newline=""))
        )
    elif extension == "xlsx":
        workbook = load_workbook(io.BytesIO(contents), read_only=True, data_only=True)
        try:
            worksheet = workbook.active
            if worksheet is None:
                raise ValueError("The Excel workbook does not contain a worksheet.")
            rows = list(worksheet.iter_rows(values_only=True))
        finally:
            workbook.close()
    else:
        raise ValueError("Only uploaded CSV and XLSX files can be analyzed.")

    if not rows or not rows[0]:
        raise ValueError("The uploaded dataset has no header row.")
    if len(rows[0]) > MAX_DATASET_COLUMNS:
        raise ValueError(f"Datasets may have no more than {MAX_DATASET_COLUMNS} columns.")
    if len(rows) - 1 > MAX_DATASET_ROWS:
        raise ValueError(f"Datasets may have no more than {MAX_DATASET_ROWS:,} rows.")

    headers: list[str] = []
    seen_headers: set[str] = set()
    for index, value in enumerate(rows[0], start=1):
        base_name = _SAFE_COLUMN.sub("_", str(value or "").strip()).strip("_") or f"column_{index}"
        if base_name[0].isdigit():
            base_name = f"column_{base_name}"
        name = base_name
        suffix = 2
        while name.casefold() in seen_headers:
            name = f"{base_name}_{suffix}"
            suffix += 1
        seen_headers.add(name.casefold())
        headers.append(name)

    data_rows = [
        [value.isoformat() if isinstance(value, (date, datetime)) else value for value in row]
        for row in rows[1:]
    ]
    return headers, data_rows


def _infer_column_type(values: list[Any]) -> str:
    present = [value for value in values if value is not None and str(value).strip()]
    if not present:
        return "VARCHAR"
    if all(isinstance(value, bool) for value in present):
        return "BOOLEAN"
    if all(
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        or isinstance(value, str) and value.strip().lstrip("+-").isdigit()
        for value in present
    ):
        return "BIGINT"
    if all(
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        or isinstance(value, str) and _is_number(value)
        for value in present
    ):
        return "DOUBLE"
    return "VARCHAR"


def _is_number(value: str) -> bool:
    try:
        return math.isfinite(float(value.strip()))
    except ValueError:
        return False


def _convert_value(value: Any, column_type: str) -> Any:
    if value is None or isinstance(value, str) and not value.strip():
        return None
    if column_type == "BIGINT":
        return int(value)
    if column_type == "DOUBLE":
        return float(value)
    if column_type == "BOOLEAN":
        return bool(value)
    return str(value)


def analyze_dataset_bytes(filename: str, contents: bytes, query: str) -> str:
    if not query.strip() or len(query) > MAX_QUERY_LENGTH:
        raise ValueError(f"Query must contain 1 to {MAX_QUERY_LENGTH} characters.")
    headers, rows = _read_dataset_rows(filename, contents)
    column_types = [
        _infer_column_type([row[index] if index < len(row) else None for row in rows])
        for index in range(len(headers))
    ]
    quoted_headers = [f'"{header.replace(chr(34), chr(34) * 2)}"' for header in headers]
    definitions = ", ".join(
        f"{header} {column_type}"
        for header, column_type in zip(quoted_headers, column_types, strict=True)
    )
    placeholders = ", ".join("?" for _ in headers)
    normalized_rows = [
        tuple(
            _convert_value(row[index] if index < len(row) else None, column_types[index])
            for index in range(len(headers))
        )
        for row in rows
    ]
    connection = duckdb.connect(
        ":memory:",
        config={
            "enable_external_access": "false",
            "threads": "1",
            "memory_limit": "256MB",
        },
    )
    try:
        connection.execute(f"CREATE TABLE dataset ({definitions})")
        if normalized_rows:
            connection.executemany(
                f"INSERT INTO dataset VALUES ({placeholders})",
                normalized_rows,
            )
        statements = connection.extract_statements(query)
        if len(statements) != 1 or statements[0].type != duckdb.StatementType.SELECT:
            raise ValueError("Run one read-only SELECT query against the dataset table.")
        cursor = connection.execute(query)
        if cursor.description is None:
            raise ValueError("The dataset query did not return tabular results.")
        columns = [description[0] for description in cursor.description]
        result_rows = cursor.fetchmany(MAX_RESULT_ROWS + 1)
        if len(result_rows) > MAX_RESULT_ROWS:
            raise ValueError(f"Queries may return no more than {MAX_RESULT_ROWS} rows.")
        return _format_markdown_table(columns, result_rows)
    finally:
        connection.close()


def _format_markdown_table(columns: list[str], rows: list[tuple[Any, ...]]) -> str:
    def cell(value: Any) -> str:
        return str(value if value is not None else "").replace("|", "\\|").replace("\n", " ")

    lines = [
        "| " + " | ".join(cell(column) for column in columns) + " |",
        "| " + " | ".join("---" for _ in columns) + " |",
    ]
    lines.extend("| " + " | ".join(cell(value) for value in row) + " |" for row in rows)
    if not rows:
        lines.append("| " + " | ".join("" for _ in columns) + " |")
    return "\n".join(lines)


async def analyze_dataset(
    file_path: str,
    query: str,
    *,
    dataset_files: list[dict[str, str]] | None = None,
    redis_client: Redis | None = None,
    tenant_id: str = "",
    user_id: str = "",
    conversation_id: str = "",
) -> str:
    if redis_client is None:
        raise RuntimeError("Uploaded dataset analysis is unavailable in this context.")
    try:
        tenant_uuid = UUID(tenant_id)
        user_uuid = UUID(user_id)
        conversation_uuid = UUID(conversation_id)
    except ValueError as exc:
        raise RuntimeError("Dataset analysis requires an active conversation.") from exc

    requested_path = file_path.strip()
    matches = [
        dataset
        for dataset in dataset_files or []
        if requested_path.casefold()
        in {dataset.get("filename", "").casefold(), dataset.get("dataset_id", "").casefold()}
    ]
    if not matches:
        raise ValueError(
            "Choose a CSV/XLSX filename or dataset ID uploaded in this conversation."
        )
    if len(matches) > 1:
        raise ValueError("That filename is ambiguous; use its dataset ID instead.")
    dataset = matches[0]
    contents = await redis_client.get(
        dataset_content_key(
            tenant_uuid,
            user_uuid,
            conversation_uuid,
            dataset["dataset_id"],
        )
    )
    if not isinstance(contents, bytes):
        raise ValueError("The uploaded dataset expired. Upload it again to analyze it.")
    return await asyncio.to_thread(analyze_dataset_bytes, dataset["filename"], contents, query)


def dataset_analysis_tool_factory(
    state: dict[str, Any],
    config: RunnableConfig,
) -> list[Any]:
    if state.get("user_role") not in {"OWNER", "ADMIN", "MANAGER"}:
        return []
    if "analyze_dataset" not in state.get("allowed_tools", []):
        return []
    configurable = config.get("configurable", {})
    if not isinstance(configurable, dict):
        return []
    redis_client = configurable.get("redis_client")
    datasets = state.get("dataset_files", [])
    if redis_client is None or not isinstance(datasets, list) or not datasets:
        return []

    from langchain_core.tools import StructuredTool

    from src.agents.tools.registry import get_tool

    tool_spec = get_tool("analyze_dataset")

    async def invoke(file_path: str, query: str) -> str:
        return await analyze_dataset(
            file_path,
            query,
            dataset_files=datasets,
            redis_client=redis_client,
            tenant_id=str(state.get("tenant_id", "")),
            user_id=str(state.get("user_id", "")),
            conversation_id=str(state.get("conversation_id", "")),
        )

    return [
        StructuredTool.from_function(
            coroutine=invoke,
            name=tool_spec.name,
            description=(
                "Run a read-only DuckDB SELECT query on one CSV/XLSX uploaded in this "
                "conversation. The source relation is named dataset. Return the result as a "
                "Markdown table. Available files: "
                + ", ".join(
                    f"{item.get('filename')} (ID {item.get('dataset_id')})"
                    for item in datasets
                    if isinstance(item, dict)
                )
            ),
            args_schema=tool_spec.input_schema,
        )
    ]
