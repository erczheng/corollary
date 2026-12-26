"""The Phase 3 probe script's redaction, and the two pure helpers its numbers rest on.

The script itself talks to live vendors and is run by hand; these tests make
no network call. What they pin is the part that must never be wrong: a key
held in the environment cannot reach stdout, a fixture or an exception text.
"""

from __future__ import annotations

import importlib.util
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "probe_phase3.py"
FAKE_KEY = "Fk3yAbCdEfGh1234567890"


def _load(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """Import the script by path, undoing its side effects at teardown.

    The script puts the repo root on ``sys.path`` when it is imported, and
    its dataclasses need the module registered in ``sys.modules`` while they
    are built. Both go through ``monkeypatch`` so neither outlives the test.
    """
    monkeypatch.setattr(sys, "path", list(sys.path))
    spec = importlib.util.spec_from_file_location("probe_phase3", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "probe_phase3", module)
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def probe(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.setenv("FRED_API_KEY", FAKE_KEY)
    return _load(monkeypatch)


def test_a_key_in_a_query_string_is_redacted(probe: ModuleType) -> None:
    url = f"https://api.stlouisfed.org/fred/series?series_id=VIXCLS&api_key={FAKE_KEY}"
    out = probe.redact(url)
    assert FAKE_KEY not in out
    assert "api_key=<redacted>" in out


def test_a_recorded_url_carries_no_credential_parameter_at_all(probe: ModuleType) -> None:
    url = f"https://x.test/fred/series?api_key={FAKE_KEY}&series_id=VIXCLS"
    assert probe.safe_url(url) == "https://x.test/fred/series?series_id=VIXCLS"
    assert probe.safe_url(f"https://x.test/n?cursor=abc&apiKey={FAKE_KEY}") == "https://x.test/n?cursor=abc"


def test_a_key_quoted_in_prose_is_redacted_case_insensitively(probe: ModuleType) -> None:
    text = f"Client error '400' for url 'x?token={FAKE_KEY.lower()}' -- see {FAKE_KEY}"
    out = probe.redact(text)
    assert FAKE_KEY.lower() not in out.lower()


def test_a_credential_shaped_value_the_process_does_not_hold_is_redacted(
    probe: ModuleType,
) -> None:
    out = probe.redact("next_url=https://api.massive.com/v2?cursor=abc&apiKey=ZZZZzzzz9999")
    assert "ZZZZzzzz9999" not in out
    assert "cursor=abc" in out
    assert "sk-" + "a" * 24 not in probe.redact("key sk-" + "a" * 24)


def test_save_fixture_refuses_a_name_that_could_overwrite_an_existing_fixture(
    probe: ModuleType,
) -> None:
    with pytest.raises(SystemExit):
        probe.save_fixture("finnhub", "profile2_aapl", {"body": {}})


def test_save_fixture_writes_nothing_the_scan_can_find(
    probe: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(probe, "FIXTURES", tmp_path)
    path = probe.save_fixture("fred", "p3_test", {"request": f"x?api_key={FAKE_KEY}", "note": FAKE_KEY})
    assert FAKE_KEY not in path.read_text(encoding="utf-8")


def test_save_fixture_refuses_an_existing_p3_fixture_without_overwrite(
    probe: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A re-run must not clobber reviewed, committed evidence by default."""
    monkeypatch.setattr(probe, "FIXTURES", tmp_path)
    existing = tmp_path / "fred" / "p3_test.json"
    existing.parent.mkdir(parents=True)
    existing.write_text("reviewed", encoding="utf-8")
    with pytest.raises(SystemExit, match="--overwrite") as refused:
        probe.save_fixture("fred", "p3_test", {"body": "new"})
    assert "p3_test.json" in str(refused.value)
    assert existing.read_text(encoding="utf-8") == "reviewed"


def test_the_existence_check_does_not_skip_the_secret_scan(
    probe: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Scrub, then scan, then the existence check, then write -- in that order.

    ``redact`` is stubbed to a no-op to simulate a scrub that missed a key.
    With overwrite on, the scan must still abort the write; with it off, the
    scan still runs first, so the refusal names the leak rather than the file.
    Either way the reviewed file survives untouched.
    """
    monkeypatch.setattr(probe, "FIXTURES", tmp_path)
    monkeypatch.setattr(probe, "redact", lambda text: text)
    existing = tmp_path / "fred" / "p3_test.json"
    existing.parent.mkdir(parents=True)
    existing.write_text("reviewed", encoding="utf-8")
    with pytest.raises(SystemExit, match="ABORTED"):
        probe.save_fixture("fred", "p3_test", {"note": FAKE_KEY}, overwrite=True)
    with pytest.raises(SystemExit, match="ABORTED"):
        probe.save_fixture("fred", "p3_test", {"note": FAKE_KEY})
    assert existing.read_text(encoding="utf-8") == "reviewed"


def test_save_fixture_overwrites_an_existing_p3_fixture_when_asked(
    probe: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(probe, "FIXTURES", tmp_path)
    existing = tmp_path / "fred" / "p3_test.json"
    existing.parent.mkdir(parents=True)
    existing.write_text("reviewed", encoding="utf-8")
    out = probe.save_fixture("fred", "p3_test", {"body": "new"}, overwrite=True)
    assert out == existing
    assert '"body": "new"' in existing.read_text(encoding="utf-8")


def test_overwrite_does_not_lift_the_p3_name_rule(
    probe: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(probe, "FIXTURES", tmp_path)
    with pytest.raises(SystemExit, match="must start with p3_"):
        probe.save_fixture("finnhub", "profile2_aapl", {"body": {}}, overwrite=True)
    assert not (tmp_path / "finnhub").exists()


@pytest.mark.parametrize(
    ("argv", "target", "expected"),
    [
        (["probes"], "run_probes", False),
        (["probes", "--overwrite"], "run_probes", True),
        (["probes", "--only", "fred", "--overwrite"], "run_probes", True),
        (["stocktwits-poll"], "run_stocktwits", False),
        (["stocktwits-poll", "--overwrite", "--duration", "1"], "run_stocktwits", True),
    ],
)
def test_the_cli_passes_overwrite_to_every_fixture_writer(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
    argv: list[str], target: str, expected: bool,
) -> None:
    """``main`` parses ``--overwrite`` and hands it on; nothing is fetched."""
    monkeypatch.setattr(probe, "FIXTURES", tmp_path)
    seen: dict[str, object] = {}

    def fake(*args: object, **kwargs: object) -> None:
        seen.update(kwargs, called=True)

    monkeypatch.setattr(probe, target, fake)
    probe.main(argv)
    assert seen.get("called") is True
    assert seen.get("overwrite") is expected


@pytest.mark.parametrize("cmd", [["labels"], ["scan", "x.json"]])
def test_overwrite_is_not_offered_where_nothing_writes_a_fixture(
    probe: ModuleType, cmd: list[str]
) -> None:
    with pytest.raises(SystemExit) as exc:
        probe.main([*cmd, "--overwrite"])
    assert exc.value.code == 2  # argparse usage error


@pytest.mark.parametrize(
    ("replies", "complete"),
    [
        ([None], False),
        ([(401, {"message": "unauthorized"})], False),
        ([(200, {"news": [], "next_page_token": "t"}), None], False),
        ([(200, {"news": [], "next_page_token": "t"}), (200, {"news": []})], True),
    ],
)
def test_an_alpaca_fetch_is_complete_only_when_its_last_page_was_read(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, replies: list[tuple[int, object] | None], complete: bool
) -> None:
    left = iter(replies)

    class FakeHttp:
        def get(self, *_: object) -> SimpleNamespace | None:
            reply = next(left)
            return None if reply is None else SimpleNamespace(status=reply[0], body=reply[1], text="")

    monkeypatch.setattr(probe, "alpaca_headers", dict)
    start = datetime(2026, 9, 21, tzinfo=timezone.utc)
    _articles, meta = probe.fetch_alpaca_news(FakeHttp(), start, start)
    assert meta["complete"] is complete


@pytest.mark.parametrize(
    ("headline", "expected"),
    [
        ("Acme Beats Q3 Estimates, Raises Full-Year Guidance", "bullish"),
        ("Acme Misses Revenue Expectations", "bearish"),
        ("Goldman Downgrades Acme To Sell", "bearish"),
        ("FDA Approves Acme's Lead Drug", "bullish"),
        ("Acme Receives Complete Response Letter From FDA", "bearish"),
        ("Acme CEO Steps Down Effective Immediately", "bearish"),
        ("Acme Beats Estimates But Cuts Guidance", None),  # both directions -> no label
        ("Acme To Present At Investor Conference", None),
        ("Stifel Upgrades Acme to Buy, Raises Price Target", "bullish"),
        ("Apple's iPhone Upgrade Cycle Looks Strong", None),  # a product, not a rating
        ("Apple To $370? Here Are 10 Top Analyst Forecasts", None),  # a roundup, not a beat
    ],
)
def test_draft_patterns_label_or_abstain(
    probe: ModuleType, headline: str, expected: str | None
) -> None:
    assert probe.draft_label(headline)[0] == expected


def test_draft_attribution_credits_the_subject_and_not_the_broker(probe: ModuleType) -> None:
    headline = "JP Morgan Upgrades Meta Platforms to Overweight"
    assert probe.named_in(headline, {"META", "JPM"}) == {"META"}
    assert probe.named_in("Bank of America Upgrades Oracle to Buy", {"BAC", "ORCL"}) == {"ORCL"}
    assert probe.named_in("Oracle (ORCL) Q1 Earnings Beat", {"ALAB", "ORCL"}) == {"ORCL"}
    assert probe.named_in("Meta Platforms Raises Guidance", {"META"}) == {"META"}


def test_overnight_news_lands_on_the_next_session(probe: ModuleType) -> None:
    sessions = [
        (date(2026, 9, 21), datetime(2026, 9, 21, 20, 0, tzinfo=timezone.utc)),
        (date(2026, 9, 22), datetime(2026, 9, 22, 20, 0, tzinfo=timezone.utc)),
        (date(2026, 9, 23), datetime(2026, 9, 23, 20, 0, tzinfo=timezone.utc)),
    ]
    binner = probe.SessionBinner(sessions)
    assert binner.session(datetime(2026, 9, 22, 2, 0, tzinfo=timezone.utc)) == date(2026, 9, 22)
    assert binner.session(datetime(2026, 9, 22, 20, 0, tzinfo=timezone.utc)) == date(2026, 9, 22)
    assert binner.session(datetime(2026, 9, 22, 20, 1, tzinfo=timezone.utc)) == date(2026, 9, 23)
    assert binner.session(datetime(2026, 9, 21, 19, 0, tzinfo=timezone.utc)) is None
