#!/usr/bin/env python3
import argparse
import hashlib
import json
from pathlib import Path


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--metadata",
        type=Path,
        default=Path("apps/web/public/models/wake-word.json"),
    )
    parser.add_argument(
        "--models-dir",
        type=Path,
        default=Path("apps/web/public/models"),
    )
    args = parser.parse_args()

    try:
        metadata = json.loads(args.metadata.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"INVALID_METADATA: {exc}")
        return 1

    if metadata.get("enabled") is not True:
        print("DISABLED: wake-word model metadata is not enabled")
        return 2
    if metadata.get("engine") != "porcupine":
        print("INVALID_ENGINE: only Porcupine is the selected browser engine")
        return 1
    if metadata.get("model_format") != "ppn":
        print("INVALID_FORMAT: Porcupine requires a Web (WASM) .ppn keyword")
        return 1
    if metadata.get("target_platform") != "web-wasm":
        print("INVALID_TARGET: Porcupine keyword target_platform must be web-wasm")
        return 1
    if not metadata.get("phrase") or not metadata.get("model_file"):
        print("INVALID_MODEL: phrase and model_file are required")
        return 1

    keyword = args.models_dir / str(metadata["model_file"])
    engine = args.models_dir / str(metadata["engine_model_file"])
    if not keyword.is_file():
        print(f"MISSING_KEYWORD: {keyword}")
        return 1
    if not engine.is_file():
        print(f"MISSING_ENGINE_MODEL: {engine}")
        return 1

    keyword_hash = sha256(keyword)
    engine_hash = sha256(engine)
    print(f"KEYWORD_SHA256={keyword_hash}")
    print(f"ENGINE_SHA256={engine_hash}")

    if metadata.get("model_checksum") and metadata["model_checksum"].lower() != keyword_hash:
        print("CHECKSUM_MISMATCH: keyword model checksum")
        return 1
    if metadata.get("engine_model_checksum") and (
        metadata["engine_model_checksum"].lower() != engine_hash
    ):
        print("CHECKSUM_MISMATCH: engine model checksum")
        return 1

    print("VALID: Hey Bhairav Porcupine assets are present")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
