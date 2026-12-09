#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from urllib.parse import urlparse

import psycopg

SECRET_PATTERN = re.compile(
    r"\b(?:sk-[A-Za-z0-9_-]{8,}|gsk_[A-Za-z0-9_-]{8,}|Bearer\s+\S+)\b",
    re.IGNORECASE,
)
EMAIL_PATTERN = re.compile(
    r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b",
    re.IGNORECASE,
)
PHONE_PATTERN = re.compile(r"(?<!\d)(?:\+91[-\s]?|91[-\s]?)?[6-9]\d{9}(?!\d)")


def _clean_text(value: object) -> str:
    if not isinstance(value, str):
        return ""
    text = " ".join(value.split()).strip()
    text = SECRET_PATTERN.sub("[REDACTED]", text)
    text = EMAIL_PATTERN.sub("[REDACTED_EMAIL]", text)
    text = PHONE_PATTERN.sub("[REDACTED_PHONE]", text)
    return text


def _message_text(value: object) -> str:
    if isinstance(value, str):
        return _clean_text(value)
    if isinstance(value, dict):
        content = value.get("content")
        if isinstance(content, (str, list, dict)):
            return _message_text(content)
        return _clean_text(value.get("text"))
    if isinstance(value, list):
        parts: list[str] = []
        for item in value:
            text = _message_text(item)
            if text:
                parts.append(text)
        return _clean_text("\n".join(parts))
    return ""


def _get_database_url() -> str:
    env_path = Path(__file__).resolve().parents[1] / "apps/api/.env"
    for line in env_path.read_text(encoding="utf-8").splitlines():
        if line.startswith("DATABASE_URL="):
            return line.split("=", 1)[1].strip().strip("\"'")
    raise RuntimeError("DATABASE_URL was not found in apps/api/.env")


def _connect(database_url: str) -> psycopg.Connection:
    parsed = urlparse(database_url)
    host = parsed.hostname or "localhost"
    if host in {"db", "postgres"}:
        host = "localhost"
        port = 5434
    else:
        port = parsed.port or 5432
    return psycopg.connect(
        host=host,
        port=port,
        dbname=(parsed.path or "/bhairav").lstrip("/"),
        user=parsed.username or "postgres",
        password=parsed.password or "postgres",
        connect_timeout=10,
    )


def _checkpoint_pairs(checkpoint: dict) -> list[tuple[str, str, list[dict]]]:
    pairs: list[tuple[str, str, list[dict]]] = []
    channels = checkpoint.get("v") if isinstance(checkpoint, dict) else None
    del channels
    return pairs


def export_training_data(output: Path, minimum: int) -> int:
    database_url = _get_database_url()
    rows: list[dict] = []

    with _connect(database_url) as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    conversation_id,
                    status,
                    llm_calls,
                    tool_calls,
                    final_outcome,
                    error_message
                FROM execution_traces
                WHERE status = 'completed'
                  AND final_outcome IS NOT NULL
                ORDER BY created_at ASC
                """
            )
            traces = cur.fetchall()

            cur.execute(
                """
                SELECT id::text, title, status
                FROM conversations
                WHERE status = 'active'
                ORDER BY created_at ASC
                """
            )
            conversations = {row[0]: {"title": row[1], "status": row[2]} for row in cur.fetchall()}

            cur.execute(
                """
                SELECT thread_id, checkpoint
                FROM checkpoints
                WHERE checkpoint IS NOT NULL
                """
            )
            checkpoint_rows = cur.fetchall()

    for conversation_id, _, llm_calls, tool_calls, final_outcome, _ in traces:
        conversation_key = str(conversation_id)
        if conversation_key not in conversations:
            continue

        if isinstance(llm_calls, list):
            for llm_call in llm_calls:
                if not isinstance(llm_call, dict):
                    continue
                user_prompt = _message_text(
                    llm_call.get("prompt")
                    or llm_call.get("input")
                    or conversations[conversation_key].get("title")
                )
                response = _message_text(
                    llm_call.get("response") or final_outcome
                )
                if len(user_prompt) < 3 or len(response) < 3:
                    continue

                formatted_tool_calls: list[dict] = []
                if isinstance(tool_calls, list):
                    for tool_call in tool_calls:
                        if not isinstance(tool_call, dict):
                            continue
                        name = tool_call.get("name")
                        arguments = tool_call.get("arguments", {})
                        if not isinstance(name, str) or not name:
                            continue
                        if not isinstance(arguments, dict):
                            arguments = {"value": arguments}
                        formatted_tool_calls.append(
                            {
                                "id": f"call_{len(formatted_tool_calls) + 1}",
                                "type": "function",
                                "function": {
                                    "name": name,
                                    "arguments": json.dumps(arguments),
                                },
                            }
                        )

                assistant_message: dict = {"role": "assistant", "content": response}
                if formatted_tool_calls:
                    assistant_message["tool_calls"] = formatted_tool_calls
                rows.append(
                    {
                        "messages": [
                            {
                                "role": "system",
                                "content": "You are Bhairav, a capable and helpful AI assistant.",
                            },
                            {"role": "user", "content": user_prompt},
                            assistant_message,
                        ]
                    }
                )

    seen = {
        json.dumps(row["messages"][1:], sort_keys=True)
        for row in rows
    }
    for _, checkpoint in checkpoint_rows:
        channel_values = checkpoint.get("channel_values") if isinstance(checkpoint, dict) else None
        if not isinstance(channel_values, dict):
            continue
        messages = channel_values.get("messages")
        if not isinstance(messages, list):
            continue
        for index, message in enumerate(messages):
            if not isinstance(message, dict):
                continue
            role = message.get("type") or message.get("role")
            if role not in {"human", "ai", "user", "assistant"}:
                continue
            if role not in {"human", "user"}:
                continue
            prompt = _message_text(message.get("content"))
            if len(prompt) < 3:
                continue
            response = ""
            for following in messages[index + 1 :]:
                if not isinstance(following, dict):
                    continue
                following_role = following.get("type") or following.get("role")
                if following_role in {"ai", "assistant"}:
                    response = _message_text(following.get("content"))
                    break
            if len(response) < 3:
                continue
            pair = [
                {"role": "user", "content": prompt},
                {"role": "assistant", "content": response},
            ]
            signature = json.dumps(pair, sort_keys=True)
            if signature in seen:
                continue
            seen.add(signature)
            rows.append(
                {
                    "messages": [
                        {
                            "role": "system",
                            "content": "You are Bhairav, a capable and helpful AI assistant.",
                        },
                        *pair,
                    ]
                }
            )

    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")

    if len(rows) < minimum:
        raise RuntimeError(
            f"Only {len(rows)} clean training examples were found; at least {minimum} are required."
        )
    return len(rows)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("data/bhairav_training_data.jsonl"),
    )
    parser.add_argument("--minimum", type=int, default=100)
    args = parser.parse_args()
    count = export_training_data(args.output, args.minimum)
    print(f"Exported {count} clean training examples to {args.output}")


if __name__ == "__main__":
    main()
