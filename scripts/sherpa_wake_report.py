#!/usr/bin/env python3
from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODELS = ROOT / "apps/web/public/models"
METADATA = MODELS / "wake-word.json"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    metadata = json.loads(METADATA.read_text(encoding="utf-8"))
    data = MODELS / "sherpa-kws-preload.data"
    metadata_asset = MODELS / "sherpa-kws-preload.js.metadata"
    license_asset = MODELS / "sherpa-kws-LICENSE"

    print("ENGINE=sherpa_onnx")
    print("STATUS=experimental-disabled")
    print("MODEL=zipformer-zh-en-3M-2025-12-20")
    print("RUNTIME=@sherpaw/kws@0.3.0")
    print(f"DATA_SHA256={sha256(data)}")
    print(f"METADATA_SHA256={sha256(metadata_asset)}")
    print(f"LICENSE_SHA256={sha256(license_asset)}")
    print("PHRASE=Hey Bhairav")
    print("PHRASE_TOKENS=HH EY1 B AA1 R AH0 V")
    print("PHRASE_TOKENS_VALIDATED=inventory-only")
    print("PHRASE_POSITIVE_SYNTHETIC_DETECTIONS=0/1")
    print("PHRASE_NEGATIVE_SYNTHETIC_DETECTIONS=0/1")
    print("HARDWARE_TESTS=not-run")
    print("PRODUCTION_READY=false")
    print("LICENSE_CARD=Apache-2.0-tagged upstream/modelscope-huggingface evidence")
    print("LICENSE_UNCERTAINTY=Training-data provenance and lexicon rights require legal review")
    print("MODEL_METADATA_ENABLED=" + str(metadata.get("enabled") is True).lower())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
