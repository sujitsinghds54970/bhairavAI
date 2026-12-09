#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from openai import APIError, OpenAI

SYSTEM_PROMPT = (
    "You are generating private, fictional training data for an assistant named Bhairav. "
    "Write natural Hinglish. Include general questions and tool-calling examples for ERP "
    "staff attendance, branch management, inventory, business performance, and verification."
)


def _load_real_examples(path: Path) -> list[dict]:
    if not path.exists():
        return []
    rows: list[dict] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(row, dict) and isinstance(row.get("messages"), list):
                rows.append(row)
    return rows


def generate(output: Path, target_count: int, model: str) -> int:
    real_path = output
    real_rows = _load_real_examples(real_path)
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY is not set")

    client = OpenAI(api_key=api_key)
    existing_count = len(real_rows)
    needed = max(0, target_count - existing_count)
    if needed == 0:
        print(f"Already has {existing_count} examples")
        return existing_count

    generated: list[dict] = []
    try:
        for batch_start in range(0, needed, 10):
            batch_size = min(10, needed - batch_start)
            templates = json.dumps(real_rows[:8], ensure_ascii=False)
            prompt = (
                f"Generate exactly {batch_size} distinct training records as JSON array. "
                "Each record must contain a `messages` array with system, user, and assistant "
                "messages. For some records, make the assistant message include an OpenAI-style "
                "`tool_calls` array containing a fictional ERP tool name and arguments. "
                "Do not reveal, quote, or reuse real names, emails, phone numbers, secrets, or "
                "tenant data. Use Hinglish in natural conversational tone.\n\n"
                f"Use these only as style templates:\n{templates}"
            )
            response = client.chat.completions.create(
                model=model,
                temperature=0.8,
                response_format={"type": "json_object"},
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": prompt},
                ],
            )
            content = response.choices[0].message.content or "{}"
            payload = json.loads(content)
            candidates = payload if isinstance(payload, list) else payload.get("records", [])
            if not isinstance(candidates, list):
                raise TypeError("Synthetic provider returned an unexpected JSON shape")
            for candidate in candidates:
                if not isinstance(candidate, dict):
                    continue
                messages = candidate.get("messages")
                if not isinstance(messages, list) or len(messages) < 3:
                    continue
                roles = [message.get("role") for message in messages if isinstance(message, dict)]
                if roles[:2] != ["system", "user"]:
                    continue
                if not isinstance(messages[-1], dict) or messages[-1].get("role") != "assistant":
                    continue
                generated.append(candidate)
    except APIError as exc:
        print(f"Cloud synthetic generation unavailable ({type(exc).__name__}); using local templates.")

    if len(generated) < needed:
        general_prompts = [
            ("Namaste Bhairav, aaj ka branch summary kya hai?", "Main branch summary ke liye performance aur attendance data check kar raha hoon."),
            ("Staff attendance abhi dikhao.", "Main selected branch ke liye staff attendance tool call karoonga."),
            ("Kal ka attendance report bhejo.", "Kal ki attendance details branch_id ke saath fetch hongi."),
            ("Nayi branch create karni hai.", "Branch creation se pehle branch ka naam, address, aur outlet details confirm karunga."),
            ("Inventory low hai kya?", "Main inventory supply-chain summary check karke low-stock items bataunga."),
            ("Delhi branch ka staff kitna present tha?", "Main Delhi branch ke attendance data ko selected date range ke liye query karoonga."),
            ("Finance growth kaise hai?", "Main recent revenue aur expense trends summarize karoonga."),
            ("Aaj ka compliance status batao.", "Main compliance records aur pending approvals check karke status dunga."),
            ("Customer insight prepare karo.", "Main relevant customer and business insights gather karke concise report banaunga."),
            ("Research se facts verify karo.", "Main sources cross-check karke factual answer aur caveats dunga."),
        ]
        tool_templates = [
            ("erp_get_staff_attendance", {"branch_id": "branch-demo", "date": "2026-11-23"}),
            ("erp_create_branch", {"name": "Demo Branch", "address": "Demo Address"}),
            ("erp_get_inventory", {"branch_id": "branch-demo"}),
            ("erp_get_outlet_performance", {"branch_id": "branch-demo"}),
            ("erp_get_compliance_status", {"branch_id": "branch-demo"}),
        ]
        for offset in range(needed - len(generated)):
            index = existing_count + offset
            prompt, response = general_prompts[index % len(general_prompts)]
            prompt = f"{prompt} (sample {index + 1})"
            assistant: dict = {"role": "assistant", "content": response}
            if index % 2 == 0:
                tool_name, arguments = tool_templates[index % len(tool_templates)]
                assistant["tool_calls"] = [
                    {
                        "id": f"synthetic_call_{index + 1}",
                        "type": "function",
                        "function": {
                            "name": tool_name,
                            "arguments": json.dumps(arguments, ensure_ascii=False),
                        },
                    }
                ]
            generated.append(
                {
                    "messages": [
                        {"role": "system", "content": "You are Bhairav, a capable and helpful AI assistant."},
                        {"role": "user", "content": prompt},
                        assistant,
                    ],
                    "_synthetic": True,
                }
            )

    signatures = {
        json.dumps(row["messages"], sort_keys=True, ensure_ascii=False)
        for row in real_rows
    }
    appended = 0
    with output.open("a", encoding="utf-8") as handle:
        for row in generated:
            signature = json.dumps(row["messages"], sort_keys=True, ensure_ascii=False)
            if signature in signatures:
                continue
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
            signatures.add(signature)
            appended += 1
    print(f"Appended {appended} synthetic examples; total={existing_count + appended}")
    return existing_count + appended


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=Path("data/bhairav_training_data.jsonl"))
    parser.add_argument("--target", type=int, default=101)
    parser.add_argument("--model", default="gpt-4o-mini")
    args = parser.parse_args()
    generate(args.output, args.target, args.model)


if __name__ == "__main__":
    main()
