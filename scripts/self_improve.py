#!/usr/bin/env python3
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from openai import AsyncOpenAI
from sqlalchemy import func, select

PROJECT_ROOT = Path(__file__).resolve().parents[1]
API_ROOT = PROJECT_ROOT / "apps/api"
sys.path.insert(0, str(API_ROOT))

from src.core.config import get_settings  # noqa: E402
from src.core.privacy import PrivacySanitizer  # noqa: E402
from src.core.tenant_context import current_tenant_id  # noqa: E402
from src.db.models.feedback import Feedback  # noqa: E402
from src.db.models.interaction_log import InteractionLog  # noqa: E402
from src.db.models.tenant import Tenant  # noqa: E402
from src.db.session import create_database_engine, create_session_factory  # noqa: E402

SYSTEM_PROMPT = (
    "Create one safe, generalizable variation of the supplied assistant interaction. "
    "Do not invent completed external actions, expose secrets, or add personal details. "
    'Return only a JSON object with one "prompt" string and one "response" string.'
)
MAX_SOURCE_EXAMPLES = 50


def _signature(prompt: str, response: str) -> str:
    return hashlib.sha256(f"{prompt}\0{response}".encode("utf-8")).hexdigest()


def _record(prompt: str, response: str) -> dict[str, Any]:
    return {
        "messages": [
            {
                "role": "system",
                "content": "You are Bhairav, a careful and helpful AI assistant.",
            },
            {"role": "user", "content": prompt},
            {"role": "assistant", "content": response},
        ]
    }


async def _positive_examples(session_factory: Any) -> list[tuple[str, str]]:
    examples: list[tuple[str, str]] = []
    async with session_factory() as session:
        tenant_ids = list(await session.scalars(select(Tenant.id).order_by(Tenant.id)))
    for tenant_id in tenant_ids:
        token = current_tenant_id.set(tenant_id)
        try:
            async with session_factory() as session:
                rows = await session.execute(
                    select(InteractionLog.prompt, InteractionLog.response)
                    .join(Feedback, Feedback.interaction_id == InteractionLog.id)
                    .where(
                        InteractionLog.tenant_id == tenant_id,
                        Feedback.tenant_id == tenant_id,
                        Feedback.rating == "positive",
                    )
                    .group_by(InteractionLog.prompt, InteractionLog.response)
                    .order_by(func.max(InteractionLog.created_at).desc())
                    .limit(MAX_SOURCE_EXAMPLES)
                )
                examples.extend((prompt, response) for prompt, response in rows)
        finally:
            current_tenant_id.reset(token)
    return examples[:MAX_SOURCE_EXAMPLES]


async def _generate_variation(
    client: AsyncOpenAI,
    model: str,
    prompt: str,
    response: str,
) -> tuple[str, str]:
    result = await client.chat.completions.create(
        model=model,
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": json.dumps({"prompt": prompt, "response": response}),
            },
        ],
        temperature=0.4,
        max_tokens=700,
    )
    content = result.choices[0].message.content
    if not content:
        raise RuntimeError("The variation model returned an empty response.")
    try:
        value = json.loads(content)
    except json.JSONDecodeError as exc:
        raise RuntimeError("The variation model returned invalid JSON.") from exc
    if (
        not isinstance(value, dict)
        or not isinstance(value.get("prompt"), str)
        or not isinstance(value.get("response"), str)
    ):
        raise RuntimeError("The variation model response did not match the required schema.")
    sanitizer = PrivacySanitizer(enabled=True)
    generated_prompt = sanitizer.sanitize_prompt(value["prompt"]).strip()
    generated_response = sanitizer.sanitize_prompt(value["response"]).strip()
    if not generated_prompt or not generated_response:
        raise RuntimeError("The variation model returned an empty prompt or response.")
    return generated_prompt, generated_response


async def _build_dataset(output: Path, *, generate: bool) -> int:
    settings = get_settings()
    engine = create_database_engine(settings.database_url)
    session_factory = create_session_factory(engine)
    try:
        source_examples = await _positive_examples(session_factory)
    finally:
        await engine.dispose()

    sanitizer = PrivacySanitizer(enabled=True)
    examples: dict[str, tuple[str, str]] = {}
    for prompt, response in source_examples:
        safe_prompt = sanitizer.sanitize_prompt(prompt).strip()
        safe_response = sanitizer.sanitize_prompt(response).strip()
        if safe_prompt and safe_response:
            examples[_signature(safe_prompt, safe_response)] = (safe_prompt, safe_response)

    if generate:
        if not settings.openai_api_key:
            raise RuntimeError("OPENAI_API_KEY is required to generate response variations.")
        client = AsyncOpenAI(api_key=settings.openai_api_key)
        try:
            for prompt, response in list(examples.values()):
                variation = await _generate_variation(
                    client,
                    settings.supervisor_model,
                    prompt,
                    response,
                )
                examples[_signature(*variation)] = variation
        finally:
            await client.close()

    output.parent.mkdir(parents=True, exist_ok=True)
    existing_examples: dict[str, tuple[str, str]] = {}
    if output.exists():
        for line in output.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            data = json.loads(line)
            messages = data.get("messages", [])
            user = next((item.get("content", "") for item in messages if item.get("role") == "user"), "")
            assistant = next(
                (item.get("content", "") for item in messages if item.get("role") == "assistant"),
                "",
            )
            if not isinstance(user, str) or not isinstance(assistant, str):
                raise RuntimeError("The existing improvement dataset contains invalid messages.")
            record_sanitizer = PrivacySanitizer(enabled=True)
            safe_user = record_sanitizer.sanitize_prompt(user).strip()
            safe_assistant = record_sanitizer.sanitize_prompt(assistant).strip()
            if not safe_user or not safe_assistant:
                raise RuntimeError("The existing improvement dataset contains an empty example.")
            existing_examples[_signature(safe_user, safe_assistant)] = (
                safe_user,
                safe_assistant,
            )

    all_examples = {**existing_examples, **examples}
    with output.open("w", encoding="utf-8") as handle:
        for prompt, response in all_examples.values():
            row = _record(prompt, response)
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    return len(all_examples) - len(existing_examples)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Export anonymized positive feedback and optionally generate variations."
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=PROJECT_ROOT / "data/self_improvement_training.jsonl",
    )
    parser.add_argument(
        "--generate",
        action="store_true",
        help="Use the configured OpenAI model to generate anonymized variations.",
    )
    parser.add_argument(
        "--train",
        action="store_true",
        help="Explicitly run the local MLX training script on the generated dataset.",
    )
    args = parser.parse_args()
    added = asyncio.run(_build_dataset(args.output, generate=args.generate))
    print(f"Added {added} anonymized examples to {args.output}")
    if args.train:
        subprocess.run(
            [
                sys.executable,
                str(PROJECT_ROOT / "scripts/train_bhairav_local.py"),
                "--data",
                str(args.output),
            ],
            check=True,
        )


if __name__ == "__main__":
    main()
