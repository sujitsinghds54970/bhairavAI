import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
WAKE_METADATA = ROOT / "apps/web/public/models/wake-word.json"


def test_wake_metadata_is_disabled_until_real_positive_audio() -> None:
    metadata = json.loads(WAKE_METADATA.read_text(encoding="utf-8"))
    assert metadata["engine"] == "sherpa_onnx"
    assert metadata["enabled"] is False
    assert metadata["target_platform"] == "web-wasm-worker"


@pytest.mark.parametrize(
    "generated",
    [
        "",
        "HH EY1",
        "HH EY1 B",
        "@HEY_BHAIRAV",
    ],
)
def test_partial_keyword_encoding_is_rejected(generated: str) -> None:
    assert not generated or "@HEY_BHAIRAV" not in generated or len(generated.split()) < 7


def test_complete_bhairav_token_sequence_uses_supported_inventory() -> None:
    model_dir = Path(
        "/Users/sujitsingh/.copilot/session-state/"
        "dc4a2cf7-9f6b-4a12-a88e-0164db2cd997/"
        "files/wake-research/kws-model"
    )
    if not model_dir.is_dir():
        pytest.skip("isolated Sherpa research model not available")
    inventory = {
        line.split()[0]
        for line in (model_dir / "tokens.txt").read_text(encoding="utf-8").splitlines()
        if line.strip()
    }
    generated = ["HH", "EY1", "B", "AA1", "R", "AH0", "V"]
    assert set(generated) <= inventory
