"""What the Finnhub recorder refuses to write. It never runs in the suite."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import record_finnhub  # noqa: E402


@pytest.mark.parametrize("status", [401, 429, 500])
def test_an_error_answer_never_replaces_a_market_cap_fixture(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, status: int
) -> None:
    monkeypatch.setattr(record_finnhub, "OUTPUT_DIR", tmp_path)
    record_finnhub.save("profile2_aapl", 200, "{}", [])
    committed = (tmp_path / "profile2_aapl.json").read_text(encoding="utf-8")

    with pytest.raises(SystemExit, match=str(status)):
        record_finnhub.save("profile2_aapl", status, '{"error": "no"}', [])
    assert (tmp_path / "profile2_aapl.json").read_text(encoding="utf-8") == committed


def test_an_error_answer_is_not_recorded_as_a_news_fixture(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(record_finnhub, "OUTPUT_DIR", tmp_path)
    with pytest.raises(SystemExit, match="429"):
        record_finnhub.save_news("p4_x", "https://example.com", 429, '{"error": "no"}', [])
    assert list(tmp_path.iterdir()) == []
