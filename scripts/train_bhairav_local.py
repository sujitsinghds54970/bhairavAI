#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import argparse
import subprocess
from pathlib import Path

os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")


def main() -> None:
    parser = argparse.ArgumentParser(description="Fine-tune the local Bhairav assistant.")
    parser.add_argument(
        "--data",
        type=Path,
        default=Path("data/bhairav_training_data.jsonl"),
        help="JSONL training dataset path, relative to the project root or absolute.",
    )
    args = parser.parse_args()
    project_root = Path(__file__).resolve().parents[1]
    data_path = args.data if args.data.is_absolute() else project_root / args.data
    rows = [
        json.loads(line)
        for line in data_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if len(rows) < 100:
        raise RuntimeError(
            f"Refusing to train with {len(rows)} examples; at least 100 genuine examples are required."
        )

    data_dir = project_root / "data/mlx"
    data_dir.mkdir(parents=True, exist_ok=True)
    train_path = data_dir / "train.jsonl"
    valid_path = data_dir / "valid.jsonl"

    with data_path.open("r", encoding="utf-8") as handle:
        source_rows = []
        for line in handle:
            if not line.strip():
                continue
            record = json.loads(line)
            messages = record.get("messages", [])
            user = next(
                (message.get("content") for message in messages if message.get("role") == "user"),
                "",
            )
            assistant = next(
                (message.get("content") for message in messages if message.get("role") == "assistant"),
                "",
            )
            if user and assistant:
                source_rows.append({"prompt": user, "completion": assistant})

    split = max(1, int(len(source_rows) * 0.9))
    train_path.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in source_rows[:split]),
        encoding="utf-8",
    )
    valid_path.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in source_rows[split:]),
        encoding="utf-8",
    )

    command = [
        str(project_root / "bhairav-ft/bin/python"),
        "-m",
        "mlx_lm",
        "lora",
        "--model",
        "mlx-community/Qwen2.5-1.5B-Instruct-4bit",
        "--train",
        "--data",
        str(data_dir),
        "--fine-tune-type",
        "lora",
        "--batch-size",
        "1",
        "--grad-accumulation-steps",
        "8",
        "--iters",
        "60",
        "--adapter-path",
        str(project_root / "models/adapters"),
    ]
    raise SystemExit(subprocess.call(command))


if __name__ == "__main__":
    main()
