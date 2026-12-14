"""The vendored charting library is the unmodified official file, with its licence."""
import hashlib
from pathlib import Path

VENDOR = Path(__file__).parent.parent / "rulemark" / "static" / "vendor"
# sha256 of lightweight-charts@5.4.0 dist/lightweight-charts.standalone.production.js,
# taken from the npm tarball whose sha512 matched the registry's published integrity value.
EXPECTED_SHA256 = "c46c8cf0ece6dbb2c827220ac3c4f530b839766b3f87ec604c6e4a4587f48cbd"


def test_vendored_chart_library_is_unmodified():
    data = (VENDOR / "lightweight-charts.standalone.production.js").read_bytes()
    assert hashlib.sha256(data).hexdigest() == EXPECTED_SHA256


def test_licence_and_notice_sit_next_to_it():
    assert "Apache License" in (VENDOR / "LICENSE-lightweight-charts.txt").read_text(encoding="utf-8")
    assert "TradingView" in (VENDOR / "NOTICE-lightweight-charts.txt").read_text(encoding="utf-8")
