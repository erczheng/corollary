"""OpenFIGI's real answers for the 29 ISIN-only SPDR holdings -- RECORDED, not synthetic.

``tests/fixtures/openfigi/`` was written by ``tests/fixtures/record_openfigi.py``
on 2026-10-01, keyless. What the bodies said is pinned where they are used, in
the N-PORT seed tests; this file holds the one rule about the files themselves.
"""

from pathlib import Path

import pytest

from corollary.data.providers.openfigi import (
    OPENFIGI_KEY_HEADER,
)

FIXTURE_DIR = Path(__file__).resolve().parents[2] / "fixtures" / "openfigi"


@pytest.mark.risk
def test_no_recorded_file_carries_the_key_header() -> None:
    """Rule 6, at rest: the recorder's scrub held, and stays held if a file is edited."""
    for path in FIXTURE_DIR.glob("*.json"):
        text = path.read_text(encoding="utf-8").lower()
        assert OPENFIGI_KEY_HEADER.lower() not in text
        assert "apikey" not in text and "api_key" not in text
