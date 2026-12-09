#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import shutil
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
MODEL_DEFAULT = (
    ROOT
    / ".copilot"
    / "wake-research"
    / "kws-model"
)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model-dir", type=Path, required=True)
    parser.add_argument(
        "--supplement",
        type=Path,
        default=ROOT / "apps/api/scripts/sherpa_lexicon_extension.txt",
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    original_lexicon = args.model_dir / "en.phone"
    tokens = args.model_dir / "tokens.txt"
    for path in (original_lexicon, tokens, args.supplement):
        if not path.is_file():
            raise SystemExit(f"Missing required lexicon/model file: {path}")

    merged = args.output.parent / "sherpa_merged_en.phone"
    args.output.parent.mkdir(parents=True, exist_ok=True)
    merged_entries = []
    for source in (original_lexicon, args.supplement):
        for line in source.read_text(encoding="utf-8").splitlines():
            normalized = line.strip()
            if normalized and not normalized.startswith("#"):
                if len(normalized.split()) >= 2:
                    merged_entries.append(normalized)
    merged.write_text("\n".join(merged_entries) + "\n", encoding="utf-8")

    input_text = args.output.parent / "hey_bhairav.input.txt"
    input_text.write_text(
        "HEY BHAIRAV :1.5 #0.25 @HEY_BHAIRAV\n",
        encoding="utf-8",
    )

    clean_input = args.output.parent / "hey_bhairav.clean.txt"
    clean_input.write_text("HEY BHAIRAV\n", encoding="utf-8")

    cli = shutil.which("sherpa-onnx-cli")
    if cli is None:
        raise SystemExit(
            "sherpa-onnx-cli is unavailable. "
            "Install it in an isolated environment before generating keyword tokens."
        )

    subprocess.run(
        [
            cli,
            "text2token",
            "--tokens",
            str(tokens),
            "--tokens-type",
            "phone+ppinyin",
            "--lexicon",
            str(merged),
            str(clean_input),
            str(args.output),
        ],
        check=True,
    )

    output = args.output.read_text(encoding="utf-8").strip()
    if not output or "@HEY_BHAIRAV" not in output:
        if args.output.read_text(encoding="utf-8").strip():
            args.output.write_text(
                args.output.read_text(encoding="utf-8").strip()
                + " :1.5 #0.25 @HEY_BHAIRAV\n",
                encoding="utf-8",
            )
            output = args.output.read_text(encoding="utf-8").strip()
    if not output or "@HEY_BHAIRAV" not in output:
        raise SystemExit("Keyword token generation produced an empty or incomplete encoding")

    token_inventory = {
        line.split()[0]
        for line in tokens.read_text(encoding="utf-8").splitlines()
        if line.strip()
    }
    encoded_tokens = output.split(" :", 1)[0].split()
    missing_tokens = sorted(set(encoded_tokens) - token_inventory)
    if missing_tokens:
        raise SystemExit(
            "Generated keyword contains unsupported model tokens: "
            + ", ".join(missing_tokens)
        )

    print(f"MODEL_SHA256={sha256(args.model_dir / 'encoder-epoch-13-avg-2-chunk-16-left-64.onnx')}")
    print(f"TOKENS_SHA256={sha256(tokens)}")
    print(f"LEXICON_SHA256={sha256(merged)}")
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
