"""The step 9 probe script (U0): request shapes, pacing, refusals, redaction, RESULT lines.

No network call. Every request goes through an ``httpx.MockTransport`` that
answers from a simulated StockTwits (a global, time-ordered id sequence, as
the spec's *Constraints* found) or a scripted Finnhub, and the clock is a
fake that moves only when the script sleeps. So pacing is asserted on exact
timestamps, and a whole trading day's drain runs in seconds.
"""

from __future__ import annotations

import hashlib
import os
import re
import importlib.util
import subprocess
import json
import sys
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import ModuleType
from typing import Any, Callable, Mapping
from urllib.parse import parse_qs
from zoneinfo import ZoneInfo

import httpx
import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
REPO = Path(__file__).resolve().parents[2]
ET = ZoneInfo("America/New_York")
FAKE_KEY = "finnhubfake0123456789abcdefghij"
U1_TESTS = REPO / "tests" / "data" / "providers" / "test_stocktwits.py"


def et(year: int, month: int, day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=ET).astimezone(timezone.utc)


def _load(monkeypatch: pytest.MonkeyPatch, name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, name, module)
    spec.loader.exec_module(module)
    return module


class FakeClock:
    def __init__(self, start: datetime) -> None:
        self.at = start
        self.sleeps: list[float] = []

    def now(self) -> datetime:
        return self.at

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        if seconds > 0:
            self.at += timedelta(seconds=seconds)


@dataclass
class Message:
    id: int
    created_at: datetime
    symbols: tuple[str, ...]
    label: str | None


class FakeTwits:
    """A StockTwits that answers ``since``, ``max`` and plain asks, seeing only the past."""

    def __init__(self, clock: FakeClock, messages: list[Message]) -> None:
        self.clock = clock
        self.messages = sorted(messages, key=lambda m: m.id)
        # Each request asks about one symbol; a drive makes ~1,500 of them.
        self.by_symbol: dict[str, list[Message]] = {}
        for message in self.messages:
            for symbol in set(message.symbols):
                self.by_symbol.setdefault(symbol, []).append(message)
        self.seen: list[tuple[str, dict[str, str], dict[str, str], datetime]] = []
        self.override: Callable[[str, dict[str, str]], httpx.Response | None] | None = None

    def visible(self, symbol: str) -> list[Message]:
        now = self.clock.now()
        return [m for m in self.by_symbol.get(symbol, []) if m.created_at <= now]

    def handler(self, request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        symbol = request.url.path.rsplit("/", 1)[-1].removesuffix(".json")
        params = {k: v[0] for k, v in parse_qs(request.url.query.decode()).items()}
        self.seen.append((symbol, params, dict(request.headers), self.clock.now()))
        if self.override is not None:
            answer = self.override(symbol, params)
            if answer is not None:
                return answer
        pool = self.visible(symbol)
        if symbol not in self.by_symbol:
            return httpx.Response(404, json={"response": {"status": 404},
                                             "errors": [{"message": "Symbol not found"}]})
        if "since" in params:
            after = [m for m in pool if m.id > int(params["since"])]
            page, more = after[:30], len(after) > 30
        elif "max" in params:
            before = [m for m in pool if m.id < int(params["max"])]
            page, more = before[-30:], len(before) > 30
        else:
            page, more = pool[-30:], len(pool) > 30
        page = sorted(page, key=lambda m: -m.id)
        body = {
            "symbol": {"id": 1, "symbol": symbol, "title": "Company Name Inc"},
            "cursor": {"more": more, "since": page[0].id if page else None,
                       "max": page[-1].id if page else None},
            "response": {"status": 200},
            "messages": [
                {"id": m.id, "body": "third-party text $AAPL", "created_at":
                 m.created_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
                 "user": {"id": 9, "username": "someone"},
                 "entities": {"sentiment": {"basic": m.label} if m.label else None, "links": []},
                 "symbols": [{"id": 2, "symbol": s, "title": "x"} for s in m.symbols]}
                for m in page
            ],
        }
        return httpx.Response(200, json=body)


def build_messages(spec: Mapping[str, timedelta], start: datetime, end: datetime) -> list[Message]:
    """Each symbol posts every ``spec[symbol]``; ids follow time across symbols (S4)."""
    events: list[tuple[datetime, str]] = []
    for symbol, every in spec.items():
        at = start
        while at <= end:
            events.append((at, symbol))
            at += every
    events.sort()
    return [Message(id=100_000 + 7 * i, created_at=t, symbols=(s,),
                    label="Bullish" if i % 3 == 0 else None) for i, (t, s) in enumerate(events)]


@pytest.fixture()
def probe(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> ModuleType:
    monkeypatch.setattr(sys, "path", [str(SCRIPTS), *sys.path])
    monkeypatch.setenv("FINNHUB_API_KEY", FAKE_KEY)
    _load(monkeypatch, "probe_phase3", SCRIPTS / "probe_phase3.py")
    module = _load(monkeypatch, "probe_phase3_step9", SCRIPTS / "probe_phase3_step9.py")
    monkeypatch.setattr(module, "FIXTURES", tmp_path / "fixtures")
    monkeypatch.setattr(module, "SCRATCH", tmp_path / "scratch")
    monkeypatch.setattr(module, "app_answers_health", lambda: False)
    monkeypatch.setattr(module, "u4_merged", lambda: (False, "test"))
    return module


def install(probe: ModuleType, monkeypatch: pytest.MonkeyPatch, clock: FakeClock,
            handler: Callable[[httpx.Request], httpx.Response]) -> None:
    monkeypatch.setattr(probe, "make_clock", lambda: clock)
    monkeypatch.setattr(probe, "make_transport", lambda: httpx.MockTransport(handler))


def stderr_events(text: str) -> list[dict[str, Any]]:
    return [json.loads(line) for line in text.splitlines() if line.startswith("{")]


def written(tmp_path: Path) -> list[Path]:
    return sorted(p for p in tmp_path.rglob("*.json"))


def assert_clean(probe: ModuleType, tmp_path: Path) -> None:
    """Every written file: no key value, no credential shape; StockTwits ones and summaries, no body/user."""
    files = written(tmp_path)
    assert files
    for path in files:
        text = path.read_text(encoding="utf-8")
        assert FAKE_KEY not in text, path
        assert probe.credential_hits(text) == [], path
        if "finnhub" not in path.parts:
            assert probe.forbidden_keys(json.loads(text)) == [], path
            assert "third-party text" not in text and "someone" not in text, path


# --------------------------------------------------------------------------
# Item 1: finnhub
# --------------------------------------------------------------------------


class FakeSeed:
    as_of = date(2026, 6, 30)

    def leaders(self) -> dict[str, tuple[str, ...]]:
        return {"XLF": ("BRK.B", "JPM"), "XLC": ("GOOGL", "GOOG"), "XLB": ("LIN",)}


def finnhub_handler(seen: list[httpx.Request]) -> Callable[[httpx.Request], httpx.Response]:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        seen.append(request)
        symbol = request.url.params["symbol"]
        if symbol == "TSM":
            return httpx.Response(403, json={"error": "You don't have access to this resource."})
        if symbol in ("ZZZZQ", "BRK-B", "BRK/B"):
            return httpx.Response(200, json=[])
        return httpx.Response(200, json=[
            {"symbol": symbol, "period": "2026-12-01", "strongBuy": 3, "buy": 4, "hold": 5,
             "sell": 1, "strongSell": 0},
            {"symbol": symbol, "period": "2026-11-01", "strongBuy": 2, "buy": 4, "hold": 6,
             "sell": 1, "strongSell": 0}])
    return handler


def test_finnhub_asks_leaders_then_extras_paced_keyed_in_the_header(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    clock = FakeClock(et(2026, 12, 21, 19, 0))
    seen: list[httpx.Request] = []
    health: list[int] = []
    install(probe, monkeypatch, clock, finnhub_handler(seen))
    monkeypatch.setattr(probe, "open_seed", lambda database: FakeSeed())
    monkeypatch.setattr(probe, "app_answers_health", lambda: health.append(1) or False)
    db = tmp_path / "corollary.db"
    db.write_bytes(b"")
    assert probe.main(["finnhub", "--database", str(db)]) == probe.EXIT_VENDOR  # TSM's 403
    symbols = [r.url.params["symbol"] for r in seen]
    assert symbols == ["BRK.B", "JPM", "GOOGL", "GOOG", "LIN", "SPY", "TSM", "ZZZZQ", "BRK-B", "BRK/B"]
    for request in seen:
        assert request.headers["X-Finnhub-Token"] == FAKE_KEY
        assert FAKE_KEY not in str(request.url)
        assert str(request.url).startswith("https://finnhub.io/api/v1/stock/recommendation?")
    assert clock.sleeps == [5.0] * (len(seen) - 1)
    assert len(health) == len(seen) + 1  # at launch, then before every call
    out = capsys.readouterr()
    assert FAKE_KEY not in out.out + out.err
    assert "RESULT item 1 brk.b: BRK.B -> 200 periods" in out.out
    assert "Spellings with data: ['BRK.B']" in out.out
    assert "RESULT item 1 unknown: ZZZZQ -> 200 empty_list" in out.out
    assert "RESULT item 1 fund-adr: SPY -> 200 periods" in out.out and "403 error_body" in out.out
    assert "RESULT item 1 empty-leaders: 0 of 5" in out.out
    assert "lag days min 20, max 20" in out.out
    names = {p.name for p in (tmp_path / "fixtures" / "finnhub").iterdir()}
    assert "p9_stock_recommendation_brk_slash_b_20261221.json" in names
    assert "p9_stock_recommendation_summary_20261221.json" in names
    recorded = json.loads((tmp_path / "fixtures" / "finnhub" /
                           "p9_stock_recommendation_spy_20261221.json").read_text())
    assert recorded["status_code"] == 200 and recorded["body"][0]["period"] == "2026-12-01"
    assert_clean(probe, tmp_path)


def test_finnhub_refuses_while_the_app_answers(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    install(probe, monkeypatch, FakeClock(et(2026, 12, 21, 19)), lambda r: pytest.fail("no request"))
    monkeypatch.setattr(probe, "app_answers_health", lambda: True)
    with pytest.raises(SystemExit) as refused:
        probe.main(["finnhub"])
    assert refused.value.code == probe.EXIT_APP_RUNNING
    (event,) = stderr_events(capsys.readouterr().err)
    assert event["inputs"] == {"item": "finnhub", "health": probe.APP_HEALTH_URL}


def test_finnhub_names_a_missing_key_and_never_a_value(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("FINNHUB_API_KEY", "  ")
    install(probe, monkeypatch, FakeClock(et(2026, 12, 21, 19)), lambda r: pytest.fail("no request"))
    with pytest.raises(SystemExit) as refused:
        probe.main(["finnhub"])
    assert refused.value.code == probe.EXIT_KEYS
    (event,) = stderr_events(capsys.readouterr().err)
    assert event["inputs"]["missing"] == ["FINNHUB_API_KEY"]


def test_the_seed_is_read_without_writing_the_database(probe: ModuleType, tmp_path: Path) -> None:
    from sqlalchemy import create_engine

    from corollary.db.models import Base

    db = tmp_path / "corollary.db"
    engine = create_engine(f"sqlite+pysqlite:///{db.as_posix()}")
    Base.metadata.create_all(engine)
    engine.dispose()
    before = hashlib.sha256(db.read_bytes()).hexdigest()
    assert probe.open_seed(db) is None  # no accepted snapshot
    assert hashlib.sha256(db.read_bytes()).hexdigest() == before


def test_finnhub_refuses_without_a_seed(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    install(probe, monkeypatch, FakeClock(et(2026, 12, 21, 19)), lambda r: pytest.fail("no request"))
    monkeypatch.setattr(probe, "open_seed", lambda database: None)
    db = tmp_path / "x.db"
    db.write_bytes(b"")
    with pytest.raises(SystemExit) as refused:
        probe.main(["finnhub", "--database", str(db)])
    assert refused.value.code == probe.EXIT_NO_INPUT
    assert "no accepted SPDR snapshot" in capsys.readouterr().err


# --------------------------------------------------------------------------
# The U4 switch
# --------------------------------------------------------------------------


def test_stocktwits_runs_beside_the_app_until_u4_and_refuses_after(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    clock = FakeClock(et(2026, 12, 21, 12))
    twits = FakeTwits(clock, build_messages({"HD": timedelta(hours=5), "SPY": timedelta(minutes=7)},
                                            et(2026, 12, 18, 0), et(2026, 12, 21, 11)))
    install(probe, monkeypatch, clock, twits.handler)
    monkeypatch.setattr(probe, "app_answers_health", lambda: True)
    assert probe.main(["stocktwits-empty"]) == 0  # U4 not merged: the app makes no call
    with pytest.raises(SystemExit) as refused:
        probe.main(["stocktwits-empty", "--u4-merged", "--overwrite"])
    assert refused.value.code == probe.EXIT_APP_RUNNING
    monkeypatch.setattr(probe, "u4_merged", lambda: (True, "master"))
    with pytest.raises(SystemExit):
        probe.main(["stocktwits-old-cursor"])


def test_u4_merged_reads_the_scheduler(probe: ModuleType, monkeypatch: pytest.MonkeyPatch,
                                       tmp_path: Path) -> None:
    # The fixture replaced ``u4_merged``; a fresh copy of the module has the real one.
    reloaded = _load(monkeypatch, "probe_phase3_step9_u4", SCRIPTS / "probe_phase3_step9.py")
    (tmp_path / "corollary" / "engine").mkdir(parents=True)
    scheduler = tmp_path / "corollary" / "engine" / "scheduler.py"
    scheduler.write_text("def other_job(): ...\n", encoding="utf-8")
    monkeypatch.setattr(reloaded, "REPO_ROOT", tmp_path)
    scheduler.write_text("JOB = 'social_attention'\n", encoding="utf-8")
    assert reloaded.u4_merged() == (True, "this checkout")


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                    *args], check=True, capture_output=True)


def test_u4_merged_fails_closed_when_git_cannot_answer(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(sys, "path", [str(SCRIPTS), *sys.path])
    reloaded = _load(monkeypatch, "probe_phase3_step9_u4", SCRIPTS / "probe_phase3_step9.py")
    engine = tmp_path / "corollary" / "engine"
    engine.mkdir(parents=True)
    (engine / "scheduler.py").write_text("def other_job(): ...\n", encoding="utf-8")
    monkeypatch.setattr(reloaded, "REPO_ROOT", tmp_path)
    # No git repository at all: neither ref can be read, so the answer is "merged".
    merged, why = reloaded.u4_merged()
    assert merged is True and "read as merged" in why
    (event,) = stderr_events(capsys.readouterr().err)
    assert event["event"] == "u4_check_incomplete" and set(event["inputs"]["unread"]) == {
        "master", "origin/master"}
    # git missing from the machine: the same.
    def no_git(*args: Any, **kwargs: Any) -> Any:
        raise FileNotFoundError("git")
    monkeypatch.setattr(reloaded.subprocess, "run", no_git)
    assert reloaded.u4_merged()[0] is True


def test_u4_unmerged_only_when_both_refs_were_read(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(sys, "path", [str(SCRIPTS), *sys.path])
    reloaded = _load(monkeypatch, "probe_phase3_step9_u4", SCRIPTS / "probe_phase3_step9.py")
    engine = tmp_path / "corollary" / "engine"
    engine.mkdir(parents=True)
    (engine / "scheduler.py").write_text("def other_job(): ...\n", encoding="utf-8")
    _git(tmp_path, "init", "-q", "-b", "master")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-q", "-m", "x")
    monkeypatch.setattr(reloaded, "REPO_ROOT", tmp_path)
    assert reloaded.u4_merged()[0] is True  # origin/master missing: incomplete, fails closed
    _git(tmp_path, "update-ref", "refs/remotes/origin/master", "HEAD")
    capsys.readouterr()
    assert reloaded.u4_merged()[0] is False
    assert stderr_events(capsys.readouterr().err) == []


# --------------------------------------------------------------------------
# Item 2: the drain
# --------------------------------------------------------------------------

DRAIN_RATES = {"AAPL": timedelta(minutes=10), "HD": timedelta(hours=5), "SPY": timedelta(minutes=2)}


def drain_world(clock: FakeClock) -> FakeTwits:
    return FakeTwits(clock, build_messages(DRAIN_RATES, et(2026, 12, 14, 0), et(2026, 12, 22, 20)))


def test_the_snapshot_asks_every_markets_name_plainly_at_s5s_pace(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    clock = FakeClock(et(2026, 12, 17, 18, 5))
    twits = drain_world(clock)
    install(probe, monkeypatch, clock, twits.handler)
    assert probe.main(["stocktwits-drain", "snapshot"]) == 0
    assert [s for s, *_ in twits.seen] == list(probe.MARKETS_UNIVERSE)
    assert all(params == {} for _, params, _, _ in twits.seen)
    assert all("cookie" not in headers for _, _, headers, _ in twits.seen)
    assert clock.sleeps == [20.0] * 25
    snap = json.loads((tmp_path / "scratch" / "drain_snapshot_20261217.json").read_text())
    assert set(k for k, v in snap["symbols"].items() if "newest_id" in v) == set(DRAIN_RATES)
    newest_spy = max(m.id for m in twits.visible("SPY") if m.created_at <= et(2026, 12, 17, 18, 5))
    assert snap["symbols"]["SPY"]["newest_id"] >= newest_spy
    assert "RESULT item 2(i) snapshot: 3 of 26" in capsys.readouterr().out
    assert_clean(probe, tmp_path)


@pytest.mark.parametrize(
    ("phase", "now", "reason"),
    [
        ("snapshot", et(2026, 12, 17, 17, 0), "18:05"),
        ("snapshot", et(2026, 12, 19, 18, 10), "not an NYSE session"),
        ("weekday", et(2026, 12, 21, 7, 5), "'monday' phase"),
        ("weekday", et(2026, 12, 18, 8, 30), "07:00"),
        ("saturday", et(2026, 12, 19, 10, 2), "09:45-10:01"),
        ("monday", et(2026, 12, 22, 7, 5), "Monday after a Friday"),
    ],
)
def test_each_drain_phase_is_refused_outside_its_window(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
    phase: str, now: datetime, reason: str,
) -> None:
    install(probe, monkeypatch, FakeClock(now), lambda r: pytest.fail("no request"))
    with pytest.raises(SystemExit) as refused:
        probe.main(["stocktwits-drain", phase])
    assert refused.value.code == probe.EXIT_CLOCK
    (event,) = stderr_events(capsys.readouterr().err)
    assert reason in event["inputs"]["reason"]


def write_snapshot(probe: ModuleType, twits: FakeTwits, day: date, at: datetime) -> dict[str, Any]:
    symbols = {}
    for symbol in DRAIN_RATES:
        newest = max((m for m in twits.messages if symbol in m.symbols and m.created_at <= at),
                     key=lambda m: m.id)
        symbols[symbol] = {"newest_id": newest.id, "newest_created_at": newest.created_at.isoformat(),
                           "polled_at": at.isoformat()}
    probe.save_scratch(probe.snapshot_name(day), {"taken": at.isoformat(), "symbols": symbols})
    return symbols


def truth(twits: FakeTwits, symbol: str, after_id: int, lo: datetime | None, hi: datetime) -> int:
    return sum(1 for m in twits.messages if symbol in m.symbols and m.id > after_id
               and (lo is None or m.created_at >= lo) and m.created_at < hi)


def test_the_weekday_drain_walks_forward_from_the_snapshot_through_the_close(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    clock = FakeClock(et(2026, 12, 18, 7, 0))
    twits = drain_world(clock)
    install(probe, monkeypatch, clock, twits.handler)
    snap = write_snapshot(probe, twits, date(2026, 12, 17), et(2026, 12, 17, 18, 5))
    assert probe.main(["stocktwits-drain", "weekday"]) == 0

    # Each symbol's since= follows its own cursor: the snapshot's id, then each page's largest.
    cursors = {s: v["newest_id"] for s, v in snap.items()}
    for symbol, params, _, at in twits.seen:
        assert params == {"since": str(cursors[symbol])}
        page = [m.id for m in twits.by_symbol[symbol]
                if m.id > cursors[symbol] and m.created_at <= at][:30]
        if page:
            cursors[symbol] = max(page)
    # S5's pace: 20 s while behind or from 07:45 until past the close, 60 s otherwise.
    gaps = [(b - a).total_seconds() for (*_, a), (*_, b) in zip(twits.seen, twits.seen[1:])]
    assert set(gaps) <= {20.0, 60.0} and 60.0 in gaps
    late = [g for (*_, t), g in zip(twits.seen[1:], gaps) if et(2026, 12, 18, 7, 46) <= t <= et(2026, 12, 18, 16)]
    assert late and set(late) == {20.0}

    summary = json.loads((tmp_path / "scratch" / "drain_summary_20261218_weekday.json").read_text())
    s_open, s_close = et(2026, 12, 18, 9, 30), et(2026, 12, 18, 16)
    for symbol in DRAIN_RATES:
        tally = summary["per_symbol"][symbol]
        assert tally["overnight"] == truth(twits, symbol, snap[symbol]["newest_id"], None, s_open)
        assert tally["session"] == truth(twits, symbol, snap[symbol]["newest_id"], s_open, s_close)
    assert summary["recount_symbol"] == "RDDT" and summary["passed_close_at"]
    assert summary["order"]["inversions"] == 0
    caught = datetime.fromisoformat(summary["caught_up_at"])
    assert et(2026, 12, 18, 7) < caught < et(2026, 12, 18, 7, 45)
    assert datetime.fromisoformat(summary["passed_open_at"]) >= s_open
    assert clock.now() < s_close + timedelta(minutes=15)
    out = capsys.readouterr().out
    assert "RESULT item 2(ii) weekday [NV4, S5 weekday row]" in out
    assert "RESULT item 2(iv) session [NV4]" in out and "kept up (<= 30 min): yes" in out
    assert "RESULT item 2 order [NV3]" in out and "0 id/time inversions" in out
    assert_clean(probe, tmp_path)


def test_saturday_stops_at_10_01_and_monday_resumes_from_its_cursors(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    clock = FakeClock(et(2026, 12, 19, 9, 45))
    twits = drain_world(clock)
    install(probe, monkeypatch, clock, twits.handler)
    snap = write_snapshot(probe, twits, date(2026, 12, 18), et(2026, 12, 18, 18, 5))
    assert probe.main(["stocktwits-drain", "saturday"]) == 0
    assert twits.seen and max(at for *_, at in twits.seen) < et(2026, 12, 19, 10, 1)
    assert len(twits.seen) <= 48  # 16 minutes at 20 s at most
    saturday = json.loads((tmp_path / "scratch" / "drain_cursor_20261219_saturday.json").read_text())
    out = capsys.readouterr().out
    assert "RESULT item 2(iii) saturday" in out and "reached the stop time" in out

    clock.at = et(2026, 12, 21, 7, 0)
    twits.seen.clear()
    assert probe.main(["stocktwits-drain", "monday", "--until", "open"]) == 0
    first_hd = twits.seen[0]
    assert first_hd[0] == "HD" and first_hd[1] == {"since": str(snap["HD"]["newest_id"])}
    spy_asks = [p for s, p, *_ in twits.seen if s == "SPY"]
    assert spy_asks[0] == {"since": str(saturday["symbols"]["SPY"]["cursor"])}
    summary = json.loads((tmp_path / "scratch" / "drain_summary_20261221_monday.json").read_text())
    assert summary["saturday_ran"] is True
    assert summary["old_id_ask"]["follows"] is True
    assert 60 < summary["old_id_ask"]["age_hours"] < 62
    out = capsys.readouterr().out
    assert "S5 Monday row: ordinary week" in out and "RESULT item 2(iii) old id [NV7]" in out
    assert_clean(probe, tmp_path)


def test_monday_without_a_saturday_run_says_so(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    clock = FakeClock(et(2026, 12, 21, 7, 0))
    twits = drain_world(clock)
    install(probe, monkeypatch, clock, twits.handler)
    write_snapshot(probe, twits, date(2026, 12, 18), et(2026, 12, 18, 18, 5))
    assert probe.main(["stocktwits-drain", "monday", "--until", "open"]) == 0
    assert "S5 Monday row: no Saturday run" in capsys.readouterr().out


def test_a_drain_without_its_snapshot_is_refused(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch,
) -> None:
    install(probe, monkeypatch, FakeClock(et(2026, 12, 18, 7)), lambda r: pytest.fail("no request"))
    with pytest.raises(SystemExit) as refused:
        probe.main(["stocktwits-drain", "weekday"])
    assert refused.value.code == probe.EXIT_NO_INPUT


def _answer(probe: ModuleType, symbol: str, at: datetime, error: type | None = None,
            ids: tuple[int, ...] = ()) -> Any:
    """An answer as U1 reads it: an error of ``error``'s class, or a page of ``ids``."""
    if error is not None:
        return probe.Answer(symbol, {}, at, None, error("x", symbol=symbol, status=None,
                                                         content_type=None), {})
    from corollary.data.providers.stocktwits import StreamCursor, StreamMessage, StreamPage
    page = StreamPage(symbol, tuple(StreamMessage(i, at, None) for i in sorted(ids, reverse=True)),
                      StreamCursor(False, max(ids, default=None), min(ids, default=None)), ())
    return probe.Answer(symbol, {}, at, page, None, {})


def _drain(probe: ModuleType, walks: list[Any], t0: datetime) -> Any:
    return probe.Drain("weekday", None, None, None, t0 + timedelta(hours=9), "close", "RDDT", walks)


def test_selection_rotation_stall_hourly_poll_and_recovery(probe: ModuleType) -> None:
    t0 = et(2026, 12, 18, 7)
    walks = [probe.Walk("AAA", 1, 1, t0 + timedelta(minutes=5)),
             probe.Walk("BBB", 1, 1, t0), probe.Walk("CCC", 1, 1, t0)]
    assert probe.select_walk(walks, t0).symbol == "BBB"  # oldest front, then symbol
    drain = _drain(probe, walks, t0)
    from corollary.data.providers.stocktwits import ShapeError as shape
    assert probe.apply_answer(drain, walks[1], _answer(probe, "BBB", t0, shape), 1) is False
    assert probe.select_walk(walks, t0).symbol == "CCC"  # BBB rotated to the back
    for seq in range(2, probe.STALL_AFTER):  # polls 2-4; the fifth is below
        probe.apply_answer(drain, walks[1], _answer(probe, "BBB", t0, shape), seq)
    stalled_at = t0 + timedelta(minutes=1)
    probe.apply_answer(drain, walks[1], _answer(probe, "BBB", stalled_at, shape), 9)
    assert walks[1].stalled_at == stalled_at and not walks[1].behind
    assert walks[1].stalls == [[stalled_at, None]]
    # Not polled within the hour...
    for minutes in (2, 30, 60):
        assert probe.select_walk(walks, stalled_at + timedelta(minutes=minutes - 1)).symbol != "BBB"
    # ...polled once it is up, ahead of the others, and a progress poll recovers it.
    hour = stalled_at + timedelta(hours=1)
    assert probe.select_walk(walks, hour).symbol == "BBB"
    assert probe.apply_answer(drain, walks[1], _answer(probe, "BBB", hour, ids=(5, 6)), 10) is True
    assert walks[1].stalled_at is None and walks[1].no_progress == 0
    assert walks[1].stalls == [[stalled_at, hour]]


def test_a_vendor_refusal_is_job_wide_not_one_symbols_failure(probe: ModuleType) -> None:
    t0 = et(2026, 12, 18, 7)
    walks = [probe.Walk("AAA", 1, 1, t0), probe.Walk("BBB", 1, 1, t0)]
    drain = _drain(probe, walks, t0)
    for seq in range(1, 2 * probe.STALL_AFTER):
        assert probe.apply_answer(drain, walks[0], _answer(probe, "AAA", t0, probe.Refused), seq) is False
    assert walks[0].no_progress == 0 and walks[0].benched_seq is None and walks[0].stalled_at is None
    # S5: 15 minutes; the third within an hour pauses to the first + two hours.
    rule = _drain(probe, walks, t0)
    rule.refusal_times = [t0]
    assert probe.refusal_pause(rule, t0) == timedelta(minutes=15)
    rule.refusal_times = [t0, t0 + timedelta(minutes=20)]
    assert probe.refusal_pause(rule, t0 + timedelta(minutes=20)) == timedelta(minutes=15)
    rule.refusal_times = [t0, t0 + timedelta(minutes=20), t0 + timedelta(minutes=40)]
    assert probe.refusal_pause(rule, t0 + timedelta(minutes=40)) == timedelta(minutes=80)
    rule.refusal_times = [t0 - timedelta(minutes=61), t0, t0 + timedelta(minutes=1)]
    assert probe.refusal_pause(rule, t0 + timedelta(minutes=1)) == timedelta(minutes=15)


def test_a_transport_error_counts_only_after_another_symbols_success(probe: ModuleType) -> None:
    t0 = et(2026, 12, 18, 7)
    walks = [probe.Walk("AAA", 1, 1, t0), probe.Walk("BBB", 1, 1, t0)]
    drain = _drain(probe, walks, t0)
    failed = probe.TransportFailed
    # A network-wide outage: every symbol fails, nothing counts, nothing stalls.
    for seq in range(1, 21):
        walk = walks[seq % 2]
        probe.apply_answer(drain, walk, _answer(probe, walk.symbol, t0, failed), seq)
    assert [w.no_progress for w in walks] == [0, 0] and all(w.stalled_at is None for w in walks)
    # BBB succeeds, so AAA's next failure is AAA's own.
    probe.apply_answer(drain, walks[1], _answer(probe, "BBB", t0, ids=(10,)), 21)
    probe.apply_answer(drain, walks[0], _answer(probe, "AAA", t0, failed), 22)
    assert walks[0].no_progress == 1
    # A second failure with no success in between does not count.
    probe.apply_answer(drain, walks[0], _answer(probe, "AAA", t0, failed), 23)
    assert walks[0].no_progress == 1


# --------------------------------------------------------------------------
# Items 3-6
# --------------------------------------------------------------------------


def small_world(clock: FakeClock) -> FakeTwits:
    rates = {"HD": timedelta(hours=5), "SPY": timedelta(minutes=3), "RBRK": timedelta(hours=1),
             "RDDT": timedelta(minutes=20)}
    return FakeTwits(clock, build_messages(rates, et(2026, 11, 1, 0), et(2026, 12, 18, 23)))


def test_filter_pairs_the_plain_stream_with_filter_all(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    clock = FakeClock(et(2026, 12, 18, 12))
    twits = small_world(clock)
    install(probe, monkeypatch, clock, twits.handler)
    assert probe.main(["stocktwits-filter"]) == 0
    assert [(s, p) for s, p, *_ in twits.seen] == [
        ("HD", {}), ("HD", {"filter": "all"}), ("SPY", {}), ("SPY", {"filter": "all"}),
        ("RBRK", {}), ("RBRK", {"filter": "all"})]
    assert clock.sleeps == [20.0] * 5
    out = capsys.readouterr().out
    assert "RESULT item 3 verdict [NV2]" in out and "'HD': True" in out
    assert_clean(probe, tmp_path)


def test_the_recount_walks_back_with_max_and_matches_the_forward_count(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    clock = FakeClock(et(2026, 12, 18, 17, 0))
    twits = small_world(clock)
    install(probe, monkeypatch, clock, twits.handler)
    s_open, s_close = et(2026, 12, 18, 9, 30), et(2026, 12, 18, 16)
    ids = [m.id for m in twits.messages if "RDDT" in m.symbols and s_open <= m.created_at < s_close]
    probe.save_scratch("drain_summary_20261218_weekday.json", {
        "passed_close_at": s_close.isoformat(), "recount_symbol": "RDDT",
        "recount_session_ids": ids,
        "per_symbol": {"RDDT": {"session": len(ids), "front": s_close.isoformat(), "stalls": []}}})
    assert probe.main(["stocktwits-recount"]) == 0
    params = [p for _, p, *_ in twits.seen]
    assert params[0] == {} and all("max" in p for p in params[1:])
    for before, after in zip(params[1:], params[2:]):
        assert int(after["max"]) < int(before["max"])
    out = capsys.readouterr().out
    assert f"backward max walk {len(ids)} session messages" in out and "equal: True" in out
    assert "CUT SHORT" not in out
    assert "RESULT item 4 order [NV3]" in out


def test_the_empty_page_is_recorded_for_u1_and_retried_when_not_empty(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    clock = FakeClock(et(2026, 12, 18, 12))
    twits = small_world(clock)
    install(probe, monkeypatch, clock, twits.handler)
    hd_newest = max(m.id for m in twits.visible("HD"))
    calls = {"n": 0}

    def first_not_empty(symbol: str, params: dict[str, str]) -> httpx.Response | None:
        if symbol == "HD" and params.get("since") == str(hd_newest) and calls["n"] == 0:
            calls["n"] += 1
            return httpx.Response(200, json={
                "cursor": {"more": False, "since": hd_newest + 1, "max": hd_newest + 1},
                "messages": [{"id": hd_newest + 1, "created_at": "2026-12-18T17:00:00Z",
                              "body": "x", "user": {"username": "u"}, "entities": {"sentiment": None},
                              "symbols": [{"symbol": "HD"}]}]})
        return None

    twits.override = first_not_empty
    assert probe.main(["stocktwits-empty"]) == 0
    hd_since = [p for s, p, *_ in twits.seen if s == "HD" and "since" in p]
    assert len(hd_since) == 3  # own id twice (retried), SPY's id once
    spy_newest = max(m.id for m in twits.visible("SPY"))
    assert hd_since[-1] == {"since": str(spy_newest)}
    own = json.loads((tmp_path / "fixtures" / "stocktwits" / "p9_empty_page_hd_own_id.json").read_text())
    assert own["payload"]["messages"] == [] and own["shape"]["u1_reads_it_as"] == "StreamPage"
    assert own["shape"]["cursor"] == {"more": False, "since": None, "max": None}
    assert own["attempts"] == 2
    out = capsys.readouterr().out
    assert "RESULT item 5 own [NV10]" in out and "RESULT item 5 spy [NV10]" in out
    assert_clean(probe, tmp_path)


def test_old_cursors_walk_back_then_ask_since_each_age(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    clock = FakeClock(et(2026, 12, 18, 12))
    twits = small_world(clock)
    install(probe, monkeypatch, clock, twits.handler)
    assert probe.main(["stocktwits-old-cursor"]) == 0
    walk = [p for s, p, *_ in twits.seen if "since" not in p]
    asks = [p for s, p, *_ in twits.seen if "since" in p]
    assert all(s == "HD" for s, *_ in twits.seen)
    assert walk[0] == {} and all("max" in p for p in walk[1:])
    assert len(asks) == 5 and len(twits.seen) <= 5 + probe.OLD_CURSOR_MAX_PAGES
    record = json.loads((tmp_path / "fixtures" / "stocktwits" / "p9_old_cursor_hd_20261218.json").read_text())
    for days in ("1.0", "3.5", "4.0", "8.0", "30.0"):
        row = record["ages"][days]
        assert row["follows"] is True and row["sensible_more"] is True and row["newest_first"] is True
        assert row["age_hours"] >= float(days) * 24
    assert "RESULT item 6 4.0d [NV7]" in capsys.readouterr().out
    assert_clean(probe, tmp_path)


# --------------------------------------------------------------------------
# Redaction, and U1's own fixture checks over what this script writes
# --------------------------------------------------------------------------


def test_a_stocktwits_recording_with_a_body_key_is_never_written(
    probe: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    run = probe.Run(item="t", clock=FakeClock(et(2026, 12, 18, 12)), started=et(2026, 12, 18, 12))
    with pytest.raises(SystemExit) as refused:
        probe.save_fixture(run, "stocktwits", "p9_x", {"payload": {"messages": [{"body": "t"}]}})
    assert refused.value.code == probe.EXIT_UNSAFE_WRITE
    (event,) = stderr_events(capsys.readouterr().err)
    assert event["event"] == "refused" and event["exit_code"] == probe.EXIT_UNSAFE_WRITE
    assert event["inputs"]["body_or_user_keys"] == ["$.payload.messages[0].body"] and event["at"]
    with pytest.raises(SystemExit) as refused:
        probe.save_fixture(run, "stocktwits", "x_not_p9", {})
    assert refused.value.code == probe.EXIT_UNSAFE_WRITE
    (event,) = stderr_events(capsys.readouterr().err)
    assert "p9_" in event["inputs"]["name"]
    with pytest.raises(SystemExit) as refused:
        probe.save_scratch("s.json", {"user": {"id": 1}})
    assert refused.value.code == probe.EXIT_UNSAFE_WRITE
    capsys.readouterr()
    assert not (tmp_path / "fixtures").exists()
    # A key this process holds is scrubbed before the scan, so it is never written...
    probe.save_fixture(run, "finnhub", "p9_y", {"note": f"saw {FAKE_KEY} here"})
    text = (tmp_path / "fixtures" / "finnhub" / "p9_y.json").read_text(encoding="utf-8")
    assert FAKE_KEY not in text and "<redacted>" in text
    # ...and a credential shape it does not hold aborts the write outright.
    with pytest.raises(SystemExit) as refused:
        probe.save_fixture(run, "finnhub", "p9_z", {"note": "AK" + "Q" * 18})
    assert refused.value.code == probe.EXIT_UNSAFE_WRITE
    (event,) = stderr_events(capsys.readouterr().err)
    assert event["inputs"]["still_holds"] and "AK" + "Q" * 18 not in json.dumps(event)
    assert not (tmp_path / "fixtures" / "finnhub" / "p9_z.json").exists()


def test_an_existing_fixture_is_refused_before_any_request(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    install(probe, monkeypatch, FakeClock(et(2026, 12, 18, 12)), lambda r: pytest.fail("no request"))
    target = tmp_path / "fixtures" / "stocktwits" / "p9_empty_page_hd_own_id.json"
    target.parent.mkdir(parents=True)
    target.write_text("{}", encoding="utf-8")
    with pytest.raises(SystemExit) as refused:
        probe.main(["stocktwits-empty"])
    assert refused.value.code == probe.EXIT_FIXTURE_EXISTS


def test_every_recording_passes_u1s_fixture_checks_and_replays_through_u1(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    clock = FakeClock(et(2026, 12, 18, 12))
    twits = small_world(clock)
    install(probe, monkeypatch, clock, twits.handler)
    assert probe.main(["stocktwits-filter"]) == 0
    assert probe.main(["stocktwits-empty"]) == 0
    assert probe.main(["stocktwits-old-cursor"]) == 0
    recorded = tmp_path / "fixtures" / "stocktwits"
    assert len(list(recorded.glob("p9_*.json"))) == 9

    u1 = _load(monkeypatch, "u1_stocktwits_fixture_checks", U1_TESTS)
    monkeypatch.setattr(u1, "FIXTURES", recorded)
    u1.test_no_fixture_carries_a_body_or_a_user_key()
    u1.test_every_fixture_message_holds_only_the_redacted_fields()
    u1.test_no_fixture_carries_a_credential_shape_or_a_full_sha()

    from corollary.data.providers.stocktwits import _read_response

    for path in recorded.glob("p9_filter_*.json"):
        fixture = u1.load(path.name)
        response = httpx.Response(fixture["status_code"], content=json.dumps(fixture["payload"]).encode(),
                                  headers={"content-type": fixture["content_type"]})
        page = _read_response("HD", response)
        assert len(page.messages) == len(fixture["payload"]["messages"]) > 0
    empty = u1.load("p9_empty_page_hd_own_id.json")
    page = _read_response("HD", httpx.Response(200, content=json.dumps(empty["payload"]).encode(),
                                               headers={"content-type": empty["content_type"]}))
    assert page.messages == ()


# --------------------------------------------------------------------------
# Gate-round fixes: stalls in the drain, partial snapshots, item 5, item 4
# --------------------------------------------------------------------------


def test_a_stalled_walk_is_polled_hourly_recovers_and_every_result_names_it(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    clock = FakeClock(et(2026, 12, 18, 7, 0))
    twits = drain_world(clock)
    install(probe, monkeypatch, clock, twits.handler)
    write_snapshot(probe, twits, date(2026, 12, 17), et(2026, 12, 17, 18, 5))
    broken_until = et(2026, 12, 18, 10, 0)

    def hd_broken(symbol: str, params: dict[str, str]) -> httpx.Response | None:
        if symbol == "HD" and clock.now() < broken_until:
            return httpx.Response(500, json={"response": {"status": 500}})
        return None

    twits.override = hd_broken
    probe.main(["stocktwits-drain", "weekday"])
    hd = [at for s, _, _, at in twits.seen if s == "HD"]
    stalled = hd[probe.STALL_AFTER - 1]
    after = [at for at in hd if at > stalled and at <= broken_until + timedelta(hours=1)]
    assert after and all((b - a) >= timedelta(hours=1) for a, b in zip([stalled, *after], after[:2]))
    summary = json.loads((tmp_path / "scratch" / "drain_summary_20261218_weekday.json").read_text())
    stalls = summary["per_symbol"]["HD"]["stalls"]
    assert len(stalls) == 1 and stalls[0][1] is not None
    assert datetime.fromisoformat(stalls[0][1]) >= broken_until
    assert summary["per_symbol"]["HD"]["front"] >= et(2026, 12, 18, 16).isoformat()
    out = capsys.readouterr().out
    results = [line for line in out.splitlines() if line.startswith("RESULT item 2")]
    assert len(results) == 3
    assert all("stalled walks: HD" in line for line in results), results


def test_a_partial_snapshot_is_marked_and_the_skipped_names_are_listed(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    clock = FakeClock(et(2026, 12, 18, 7, 0))
    twits = drain_world(clock)
    install(probe, monkeypatch, clock, twits.handler)
    at = et(2026, 12, 17, 18, 5)
    newest = max(m.id for m in twits.messages if "AAPL" in m.symbols and m.created_at <= at)
    probe.save_scratch(probe.snapshot_name(date(2026, 12, 17)), {"taken": at.isoformat(), "symbols": {
        "AAPL": {"newest_id": newest, "polled_at": at.isoformat()},
        "SPY": {"error": {"status": 500, "error": "ShapeError"}}}})
    assert probe.main(["stocktwits-drain", "weekday", "--until", "open"]) == 0
    out = capsys.readouterr().out
    line = next(x for x in out.splitlines() if x.startswith("RESULT item 2(ii)"))
    assert "[SNAPSHOT UNFINISHED" in line and "walked 1 of 26" in line
    assert "'SPY': 'snapshot ask failed: ShapeError'" in line
    assert "'HD': 'absent from the snapshot'" in line


def test_item_5_writes_nothing_under_the_empty_name_without_an_empty_page(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    clock = FakeClock(et(2026, 12, 18, 12))
    twits = small_world(clock)
    install(probe, monkeypatch, clock, twits.handler)

    def never_empty(symbol: str, params: dict[str, str]) -> httpx.Response | None:
        if symbol == "HD" and "since" in params:
            new = int(params["since"]) + 1
            return httpx.Response(200, json={"cursor": {"more": False, "since": new, "max": new},
                                             "messages": [{"id": new, "created_at": "2026-12-18T17:00:00Z",
                                                           "symbols": [{"symbol": "HD"}]}]})
        return None

    twits.override = never_empty
    assert probe.main(["stocktwits-empty"]) == 0
    assert len([p for s, p, *_ in twits.seen if s == "HD" and "since" in p]) == 6
    assert not (tmp_path / "fixtures" / "stocktwits").exists()
    out = capsys.readouterr().out
    assert out.count("FAILED to get an empty page") == 2


def test_the_recount_says_when_the_forward_count_was_cut_short(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    clock = FakeClock(et(2026, 12, 18, 17, 0))
    twits = small_world(clock)
    install(probe, monkeypatch, clock, twits.handler)
    s_close = et(2026, 12, 18, 16)
    probe.save_scratch("drain_summary_20261218_weekday.json", {
        "passed_close_at": s_close.isoformat(), "recount_symbol": "RDDT", "recount_session_ids": [],
        "per_symbol": {"RDDT": {"session": 3, "front": (s_close - timedelta(hours=2)).isoformat(),
                                "stalls": [[et(2026, 12, 18, 13).isoformat(), None]]}}})
    probe.main(["stocktwits-recount"])
    line = next(x for x in capsys.readouterr().out.splitlines() if x.startswith("RESULT item 4 recount"))
    assert "[CUT SHORT: stalled 13:00:00 ET-end" in line and "before the close" in line


# --------------------------------------------------------------------------
# Second gate round: item 5's shape errors, the capped refusal pause, 404s
# --------------------------------------------------------------------------


def test_item_5_records_a_200_that_u1_rejects_under_a_shape_name(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    clock = FakeClock(et(2026, 12, 18, 12))
    twits = small_world(clock)
    install(probe, monkeypatch, clock, twits.handler)

    def no_messages_array(symbol: str, params: dict[str, str]) -> httpx.Response | None:
        if symbol == "HD" and "since" in params:
            return httpx.Response(200, json={"cursor": {"more": False, "since": None, "max": None},
                                             "response": {"status": 200}})
        return None

    twits.override = no_messages_array
    assert probe.main(["stocktwits-empty"]) == probe.EXIT_VENDOR  # a ShapeError is a vendor error
    # Not retried: a shape error is not "a message arrived in between".
    assert len([p for s, p, *_ in twits.seen if s == "HD" and "since" in p]) == 2
    recorded = tmp_path / "fixtures" / "stocktwits"
    assert sorted(p.name for p in recorded.iterdir()) == [
        "p9_empty_page_hd_shape_own_id.json", "p9_empty_page_hd_shape_spy_id.json"]
    own = json.loads((recorded / "p9_empty_page_hd_shape_own_id.json").read_text())
    assert own["status_code"] == 200 and "messages" not in own["payload"]
    assert own["shape"]["u1_reads_it_as"] == "ShapeError" and "messages is not a list" in own["u1_error"]
    out = capsys.readouterr().out
    assert out.count("U1 REJECTED it (ShapeError") == 2 and "messages is not a list" in out
    u1 = _load(monkeypatch, "u1_stocktwits_fixture_checks", U1_TESTS)
    monkeypatch.setattr(u1, "FIXTURES", recorded)
    u1.test_no_fixture_carries_a_body_or_a_user_key()
    u1.test_every_fixture_message_holds_only_the_redacted_fields()
    u1.test_no_fixture_carries_a_credential_shape_or_a_full_sha()
    assert_clean(probe, tmp_path)


def test_item_5_records_nothing_for_a_refusal(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    clock = FakeClock(et(2026, 12, 18, 12))
    twits = small_world(clock)
    install(probe, monkeypatch, clock, twits.handler)
    twits.override = lambda symbol, params: (httpx.Response(429, json={})
                                             if symbol == "HD" and "since" in params else None)
    probe.main(["stocktwits-empty"])
    assert not (tmp_path / "fixtures" / "stocktwits").exists()
    assert capsys.readouterr().out.count("FAILED to get an empty page") == 2


def test_the_long_refusal_pause_stops_at_the_drains_stop_time(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    # --ignore-clock at 10:50 with --until open: the stop is 09:30 + 2 h = 11:30.
    clock = FakeClock(et(2026, 12, 18, 10, 50))
    twits = drain_world(clock)
    install(probe, monkeypatch, clock, twits.handler)
    write_snapshot(probe, twits, date(2026, 12, 17), et(2026, 12, 17, 18, 5))
    twits.override = lambda symbol, params: httpx.Response(429, json={})
    probe.main(["stocktwits-drain", "weekday", "--until", "open", "--ignore-clock"])
    asked = [at for *_, at in twits.seen]
    assert asked == [et(2026, 12, 18, 10, 50), et(2026, 12, 18, 11, 5), et(2026, 12, 18, 11, 20)]
    assert clock.now() == et(2026, 12, 18, 11, 30)  # the third's 2-hour pause, cut at the stop
    summary = json.loads((tmp_path / "scratch" / "drain_summary_20261218_weekday.json").read_text())
    assert "stop time" in summary["stopped_because"]


def test_a_404_symbol_is_dropped_once_and_named_not_stalled(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    clock = FakeClock(et(2026, 12, 18, 7, 0))
    twits = drain_world(clock)
    install(probe, monkeypatch, clock, twits.handler)
    write_snapshot(probe, twits, date(2026, 12, 17), et(2026, 12, 17, 18, 5))
    twits.override = lambda symbol, params: (
        httpx.Response(404, json={"response": {"status": 404},
                                  "errors": [{"message": "Symbol not found"}]})
        if symbol == "AAPL" else None)
    assert probe.main(["stocktwits-drain", "weekday", "--until", "open"]) == 0
    assert [s for s, *_ in twits.seen].count("AAPL") == 1
    summary = json.loads((tmp_path / "scratch" / "drain_summary_20261218_weekday.json").read_text())
    assert summary["per_symbol"]["AAPL"]["stalls"] == []
    assert summary["per_symbol"]["AAPL"]["dropped"].startswith("404 Symbol not found")
    assert "every walk passed the open" in summary["stopped_because"]
    err = capsys.readouterr()
    assert [e["event"] for e in stderr_events(err.err)].count("social_symbol_unknown") == 1
    results = [line for line in err.out.splitlines() if line.startswith("RESULT item 2")]
    assert results and all("dropped: {'AAPL': '404 Symbol not found" in line for line in results)


def test_every_walk_dropped_ends_the_drain(probe: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    clock = FakeClock(et(2026, 12, 18, 7, 0))
    twits = drain_world(clock)
    install(probe, monkeypatch, clock, twits.handler)
    write_snapshot(probe, twits, date(2026, 12, 17), et(2026, 12, 17, 18, 5))
    twits.override = lambda symbol, params: httpx.Response(
        404, json={"response": {"status": 404}, "errors": [{"message": "Symbol not found"}]})
    probe.main(["stocktwits-drain", "weekday"])
    assert len(twits.seen) == 3 and clock.now() < et(2026, 12, 18, 7, 5)


# --------------------------------------------------------------------------
# Third gate round: the 2(iv) line, a stalled walk dropped, item 5's non-200s
# --------------------------------------------------------------------------


def test_every_drain_line_names_a_walk_stalled_then_dropped_under_until_close(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    clock = FakeClock(et(2026, 12, 18, 7, 0))
    twits = drain_world(clock)
    install(probe, monkeypatch, clock, twits.handler)
    write_snapshot(probe, twits, date(2026, 12, 17), et(2026, 12, 17, 18, 5))
    calls = {"HD": 0}

    def hd_fails_then_unknown(symbol: str, params: dict[str, str]) -> httpx.Response | None:
        if symbol != "HD":
            return None
        calls["HD"] += 1
        if calls["HD"] <= probe.STALL_AFTER:
            return httpx.Response(500, json={"response": {"status": 500}})
        return httpx.Response(404, json={"response": {"status": 404},
                                         "errors": [{"message": "Symbol not found"}]})

    twits.override = hd_fails_then_unknown
    probe.main(["stocktwits-drain", "weekday"])  # --until close is the default
    assert calls["HD"] == probe.STALL_AFTER + 1  # five failures, one hourly poll, then dropped
    summary = json.loads((tmp_path / "scratch" / "drain_summary_20261218_weekday.json").read_text())
    hd = summary["per_symbol"]["HD"]
    assert hd["dropped"] and hd["stalled_at"] is None
    assert len(hd["stalls"]) == 1 and hd["stalls"][0][1] is not None  # the stall is closed
    out = capsys.readouterr().out
    lines = [x for x in out.splitlines() if x.startswith("RESULT item 2")]
    assert any(x.startswith("RESULT item 2(iv) session") for x in lines)
    for line in lines:
        assert "dropped: {'HD': '404 Symbol not found" in line, line
        assert "stalled walks: HD" in line and "still stalled" not in line, line


def test_item_5_asks_again_after_a_503_and_records_nothing(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    clock = FakeClock(et(2026, 12, 18, 12))
    twits = small_world(clock)
    install(probe, monkeypatch, clock, twits.handler)
    twits.override = lambda symbol, params: (
        httpx.Response(503, text="Service Unavailable", headers={"content-type": "text/plain"})
        if symbol == "HD" and "since" in params else None)
    probe.main(["stocktwits-empty"])
    # Three tries per case, as for a transport failure; no fixture under any name.
    assert len([p for s, p, *_ in twits.seen if s == "HD" and "since" in p]) == 6
    assert not (tmp_path / "fixtures" / "stocktwits").exists()
    out = capsys.readouterr().out
    assert out.count("FAILED to get an empty page") == 2 and "'status': 503" in out
    assert "U1: ShapeError" in out
    assert "Service Unavailable" not in out  # the body is never quoted
    assert_clean(probe, tmp_path)


@pytest.mark.parametrize("status", [204, 304])
def test_item_5_records_a_2xx_or_3xx_that_u1_rejects_as_a_shape(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
    capsys: pytest.CaptureFixture[str], status: int,
) -> None:
    clock = FakeClock(et(2026, 12, 18, 12))
    twits = small_world(clock)
    install(probe, monkeypatch, clock, twits.handler)
    twits.override = lambda symbol, params: (
        httpx.Response(status) if symbol == "HD" and "since" in params else None)
    probe.main(["stocktwits-empty"])
    # Not asked again: a steady 204 or 304 is the finding.
    assert len([p for s, p, *_ in twits.seen if s == "HD" and "since" in p]) == 2
    recorded = tmp_path / "fixtures" / "stocktwits"
    assert sorted(p.name for p in recorded.iterdir()) == [
        "p9_empty_page_hd_shape_own_id.json", "p9_empty_page_hd_shape_spy_id.json"]
    own = json.loads((recorded / "p9_empty_page_hd_shape_own_id.json").read_text())
    assert own["status_code"] == status and own["shape"]["u1_reads_it_as"] == "ShapeError"
    out = capsys.readouterr().out
    assert out.count("U1 REJECTED it (ShapeError") == 2 and f"'status': {status}" in out
    assert_clean(probe, tmp_path)


# --------------------------------------------------------------------------
# PR #67 round: odd `messages`, the Monday line, the lock, U7's two fixtures
# --------------------------------------------------------------------------


@pytest.mark.parametrize("messages", [None, {"a": 1}])
def test_an_empty_page_with_odd_messages_is_kept_and_passes_u1s_checks(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, messages: Any,
) -> None:
    clock = FakeClock(et(2026, 12, 18, 12))
    twits = small_world(clock)
    install(probe, monkeypatch, clock, twits.handler)
    twits.override = lambda symbol, params: (
        httpx.Response(200, json={"cursor": {"more": False, "since": None, "max": None},
                                  "messages": messages})
        if symbol == "HD" and "since" in params else None)
    probe.main(["stocktwits-empty"])
    recorded = tmp_path / "fixtures" / "stocktwits"
    own = json.loads((recorded / "p9_empty_page_hd_shape_own_id.json").read_text())
    assert "messages" in own["payload"]  # the shape is preserved, not dropped
    u1 = _load(monkeypatch, "u1_stocktwits_fixture_checks", U1_TESTS)
    monkeypatch.setattr(u1, "FIXTURES", recorded)
    u1.test_no_fixture_carries_a_body_or_a_user_key()
    u1.test_every_fixture_message_holds_only_the_redacted_fields()
    u1.test_no_fixture_carries_a_credential_shape_or_a_full_sha()


def test_u1s_key_scan_still_covers_a_payload_whose_messages_is_not_a_list(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    u1 = _load(monkeypatch, "u1_stocktwits_fixture_checks", U1_TESTS)
    monkeypatch.setattr(u1, "FIXTURES", tmp_path)
    (tmp_path / "p9_x.json").write_text(json.dumps(
        {"payload": {"messages": {"m": {"user": {"id": 1}}}}}), encoding="utf-8")
    with pytest.raises(AssertionError):  # a dict under messages is not a shape the probe writes
        u1.test_every_fixture_message_holds_only_the_redacted_fields()
    with pytest.raises(AssertionError):  # and the key scan still walks into it
        u1.test_no_fixture_carries_a_body_or_a_user_key()
    (tmp_path / "p9_x.json").write_text(json.dumps(
        {"payload": {"messages": "<dict>", "cursor": {"user": 1}}}), encoding="utf-8")
    u1.test_every_fixture_message_holds_only_the_redacted_fields()  # the scalar is skipped...
    with pytest.raises(AssertionError):  # ...and the key scan still covers the whole payload
        u1.test_no_fixture_carries_a_body_or_a_user_key()


def test_the_monday_line_says_it_started_from_saturdays_cursors(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    clock = FakeClock(et(2026, 12, 19, 9, 45))
    twits = drain_world(clock)
    install(probe, monkeypatch, clock, twits.handler)
    write_snapshot(probe, twits, date(2026, 12, 18), et(2026, 12, 18, 18, 5))
    probe.main(["stocktwits-drain", "saturday"])
    saturday = json.loads((tmp_path / "scratch" / "drain_summary_20261219_saturday.json").read_text())
    sat_count = sum(v["overnight"] for v in saturday["per_symbol"].values())
    capsys.readouterr()
    clock.at = et(2026, 12, 21, 7, 0)
    probe.main(["stocktwits-drain", "monday", "--until", "open"])
    monday = json.loads((tmp_path / "scratch" / "drain_summary_20261221_monday.json").read_text())
    mon_count = sum(v["overnight"] for v in monday["per_symbol"].values())
    line = next(x for x in capsys.readouterr().out.splitlines()
                if x.startswith("RESULT item 2(iii) monday"))
    assert "from Saturday's cursors" in line and "Friday's 18:05 ids" not in line
    # Each end of the fronts' range carries its own ET date: they can fall on
    # Friday evening and Saturday morning, and bare times would read backwards.
    assert re.search(r"fronts Sat 12-19 09:58:40 to Sat 12-19 10:00:40 ET\)",
                     line), line
    assert f"overnight messages {mon_count} after Saturday's fronts" in line
    assert (f"Saturday's drain counted {sat_count} (from its cursor file, as the fronts are), "
            f"so {mon_count + sat_count} since 2026-12-18 18:05") in line


def test_monday_without_saturday_says_it_started_from_fridays_ids(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    clock = FakeClock(et(2026, 12, 21, 7, 0))
    twits = drain_world(clock)
    install(probe, monkeypatch, clock, twits.handler)
    write_snapshot(probe, twits, date(2026, 12, 18), et(2026, 12, 18, 18, 5))
    probe.main(["stocktwits-drain", "monday", "--until", "open"])
    line = next(x for x in capsys.readouterr().out.splitlines()
                if x.startswith("RESULT item 2(iii) monday"))
    assert "from 2026-12-18's 18:05 ids" in line and "since 2026-12-18 18:05" in line


def test_a_second_stocktwits_item_refuses_while_the_lock_is_held(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    install(probe, monkeypatch, FakeClock(et(2026, 12, 18, 12)), lambda r: pytest.fail("no request"))
    lock = tmp_path / "scratch" / "stocktwits.lock"
    lock.parent.mkdir(parents=True)
    lock.write_text(json.dumps({"pid": 424242, "started": et(2026, 12, 18, 11).isoformat(),
                                "item": "stocktwits-drain weekday"}), encoding="utf-8")
    monkeypatch.setattr(probe, "query_process", lambda pid: (pid == 424242, None))
    with pytest.raises(SystemExit) as refused:
        probe.main(["stocktwits-filter"])
    assert refused.value.code == probe.EXIT_LOCKED
    (event,) = stderr_events(capsys.readouterr().err)
    assert event["event"] == "refused" and event["inputs"]["holder"]["pid"] == 424242
    assert json.loads(lock.read_text())["pid"] == 424242  # the holder's lock is untouched
    assert event["inputs"]["lock"] == str(lock)
    # Both remedies: nothing running -> delete the lock; a hung holder -> end
    # that PID, after which the next run takes the lock over on its own.
    stuck = event["inputs"]["if_stuck"]
    assert f"if no probe item is running, delete {lock}" in stuck
    assert "if PID 424242 is a hung probe item, end that process" in stuck
    assert "the next run takes the lock over" in stuck
    # Why it was trusted: the OS's answer, and that identity was not confirmed.
    assert event["inputs"]["holder_process"] == {
        "running": True, "created": None,
        "identity": "unconfirmed: the lock records no created"}


@pytest.mark.parametrize("recorded_created", [False, True])
def test_a_dead_holders_lock_is_taken_over_logged_and_released(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
    capsys: pytest.CaptureFixture[str], recorded_created: bool,
) -> None:
    clock = FakeClock(et(2026, 12, 18, 12))
    twits = small_world(clock)
    install(probe, monkeypatch, clock, twits.handler)
    lock = tmp_path / "scratch" / "stocktwits.lock"
    lock.parent.mkdir(parents=True)
    record: dict[str, Any] = {"pid": 424242, "started": et(2026, 12, 18, 3).isoformat(),
                              "item": "stocktwits-drain weekday"}
    if recorded_created:  # what a crashed Windows run leaves behind
        record["created"] = (et(2026, 12, 18, 3) - timedelta(microseconds=450_123)).isoformat()
    lock.write_text(json.dumps(record), encoding="utf-8")
    # An exited PID gets no creation time from the OS, like a denied query.
    monkeypatch.setattr(probe, "query_process", lambda pid: (pid != 424242, None))
    held: list[dict[str, Any]] = []
    real_get = probe.StockTwits.get

    def spy(self: Any, *args: Any, **kwargs: Any) -> Any:
        held.append(json.loads(lock.read_text()))
        return real_get(self, *args, **kwargs)

    monkeypatch.setattr(probe.StockTwits, "get", spy)
    assert probe.main(["stocktwits-filter"]) == 0
    assert held and all(h["pid"] == os.getpid() and h["item"] == "stocktwits-filter" for h in held)
    events = stderr_events(capsys.readouterr().err)
    assert [e["event"] for e in events] == ["stocktwits_lock_taken_over"]
    assert events[0]["inputs"]["previous"]["pid"] == 424242
    # Not running is its own answer -- never "query denied" or "no created".
    assert events[0]["inputs"]["holder_process"] == {
        "running": False, "created": None, "identity": "not running"}
    assert not lock.exists()  # released at the end


def test_the_lock_is_released_when_an_item_refuses_midway(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    install(probe, monkeypatch, FakeClock(et(2026, 12, 18, 7)), lambda r: pytest.fail("no request"))
    with pytest.raises(SystemExit):
        probe.main(["stocktwits-drain", "weekday"])  # no snapshot: exit 6 after taking the lock
    assert not (tmp_path / "scratch" / "stocktwits.lock").exists()


def test_pid_alive_is_a_real_liveness_check(probe: ModuleType) -> None:
    assert probe.pid_alive(os.getpid()) is True
    finished = subprocess.run([sys.executable, "-c", "pass"], check=True)
    assert finished.returncode == 0
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait()
    assert probe.pid_alive(child.pid) is False


def _u7_fixture(monkeypatch: pytest.MonkeyPatch, directory: Path, name: str) -> tuple[int, Any]:
    """What U7's ``make_provider`` would serve for ``name``: its status and body bytes."""
    finnhub_tests = _load(monkeypatch, "u7_finnhub_fixture_reader",
                          REPO / "tests" / "data" / "providers" / "test_finnhub_provider.py")
    monkeypatch.setattr(finnhub_tests, "FIXTURE_DIR", directory)
    return finnhub_tests.fixture_status(name), json.loads(finnhub_tests.fixture_body_bytes(name))


def test_item_1_also_writes_u7s_brk_b_and_no_coverage_fixtures(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    clock = FakeClock(et(2026, 12, 21, 19, 0))
    install(probe, monkeypatch, clock, finnhub_handler([]))
    monkeypatch.setattr(probe, "open_seed", lambda database: FakeSeed())
    db = tmp_path / "corollary.db"
    db.write_bytes(b"")
    probe.main(["finnhub", "--database", str(db)])
    directory = tmp_path / "fixtures" / "finnhub"
    status, body = _u7_fixture(monkeypatch, directory, "p9_stock_recommendation_brk_b")
    assert status == 200 and body[0]["symbol"] == "BRK.B"
    brk = json.loads((directory / "p9_stock_recommendation_brk_b.json").read_text())
    assert brk["spelling"] == "BRK.B"
    status, body = _u7_fixture(monkeypatch, directory, "p9_stock_recommendation_no_coverage")
    assert status == 200 and body == []
    assert json.loads((directory / "p9_stock_recommendation_no_coverage.json").read_text())[
        "symbol_asked"] == "ZZZZQ"
    out = capsys.readouterr().out
    assert "RESULT item 1 u7-fixtures" in out and "wrote brk_b (BRK.B), no_coverage (ZZZZQ: 200 empty_list)" in out
    assert_clean(probe, tmp_path)


def test_item_1_writes_neither_u7_fixture_when_it_cannot_tell(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    clock = FakeClock(et(2026, 12, 21, 19, 0))
    base = finnhub_handler([])

    def two_spellings_and_a_refused_unknown(request: httpx.Request) -> httpx.Response:
        symbol = request.url.params["symbol"]
        if symbol == "BRK-B":
            return base(httpx.Request("GET", "https://finnhub.io/api/v1/stock/recommendation?symbol=JPM"))
        if symbol == "ZZZZQ":
            return httpx.Response(403, json={"error": "You don't have access to this resource."})
        return base(request)

    install(probe, monkeypatch, clock, two_spellings_and_a_refused_unknown)
    monkeypatch.setattr(probe, "open_seed", lambda database: FakeSeed())
    db = tmp_path / "corollary.db"
    db.write_bytes(b"")
    probe.main(["finnhub", "--database", str(db)])
    directory = tmp_path / "fixtures" / "finnhub"
    assert not (directory / "p9_stock_recommendation_brk_b.json").exists()
    assert not (directory / "p9_stock_recommendation_no_coverage.json").exists()
    out = capsys.readouterr().out
    assert "2 BRK spellings answered with data (BRK.B, BRK-B)" in out
    assert "ZZZZQ answered 403 error_body, not a no-coverage shape" in out


# --------------------------------------------------------------------------
# PR #67 delta: the takeover race, PID reuse, the Monday source, U1's skip
# --------------------------------------------------------------------------


def assert_no_pid_remedy(stuck: str, lock: Path) -> None:
    """A refusal with no holder PID names none, and points at the lock file for it."""
    assert f"if no probe item is running, delete {lock}" in stuck
    assert "PID shown" not in stuck and "if PID" not in stuck
    assert f"otherwise read the holder's PID from {lock}" in stuck
    assert "end that process" in stuck


def _locked(probe: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    install(probe, monkeypatch, FakeClock(et(2026, 12, 18, 12)), lambda r: pytest.fail("no request"))
    lock = tmp_path / "scratch" / "stocktwits.lock"
    lock.parent.mkdir(parents=True)
    return lock


def test_a_fresh_empty_lock_is_held_not_taken_over(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    lock = _locked(probe, monkeypatch, tmp_path)
    lock.write_text("", encoding="utf-8")  # created, PID not written yet
    with pytest.raises(SystemExit) as refused:
        probe.main(["stocktwits-filter"])
    assert refused.value.code == probe.EXIT_LOCKED
    (event,) = stderr_events(capsys.readouterr().err)
    assert event["event"] == "refused" and event["inputs"]["lock"] == str(lock)
    assert lock.exists() and lock.read_text() == ""
    assert_no_pid_remedy(event["inputs"]["if_stuck"], lock)


def test_an_old_unreadable_lock_is_taken_over(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    lock = _locked(probe, monkeypatch, tmp_path)
    lock.write_text("{not json", encoding="utf-8")
    os.utime(lock, (1_000_000_000, 1_000_000_000))  # 2001: far older than 60 s
    monkeypatch.setattr(probe, "run_filter", lambda run, client: None)
    assert probe.main(["stocktwits-filter"]) == 0
    events = stderr_events(capsys.readouterr().err)
    assert [e["event"] for e in events] == ["stocktwits_lock_taken_over"]
    assert not lock.exists()


@pytest.mark.parametrize("failing", ["_remove_lock", "_create_lock"])
def test_a_takeover_that_cannot_remove_or_recreate_the_lock_refuses(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
    capsys: pytest.CaptureFixture[str], failing: str,
) -> None:
    lock = _locked(probe, monkeypatch, tmp_path)
    lock.write_text(json.dumps({"pid": 424242, "started": et(2026, 12, 18, 3).isoformat()}),
                    encoding="utf-8")
    monkeypatch.setattr(probe, "query_process", lambda pid: (False, None))
    real_create = probe._create_lock

    def denied(path: Path) -> int:
        raise PermissionError(13, "in use by another process")

    if failing == "_remove_lock":
        monkeypatch.setattr(probe, "_remove_lock", denied)
    else:
        calls = {"n": 0}

        def create_once_then_deny(path: Path) -> int:
            calls["n"] += 1
            return real_create(path) if calls["n"] == 1 else denied(path)

        monkeypatch.setattr(probe, "_create_lock", create_once_then_deny)
    with pytest.raises(SystemExit) as refused:
        probe.main(["stocktwits-filter"])
    assert refused.value.code == probe.EXIT_LOCKED
    events = stderr_events(capsys.readouterr().err)
    assert events[-1]["event"] == "refused" and events[-1]["inputs"]["lock"] == str(lock)
    assert "PermissionError" in events[-1]["inputs"]["error"]
    if failing == "_create_lock":  # the failed creation names no holder
        assert_no_pid_remedy(events[-1]["inputs"]["if_stuck"], lock)


def test_a_reused_pid_is_not_the_holder(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    lock = _locked(probe, monkeypatch, tmp_path)
    started = et(2026, 12, 18, 7, 0)  # under LOCK_MAX_AGE before the 12:00 run
    holder_created = started - timedelta(microseconds=450_123)
    lock.write_text(json.dumps({"pid": 424242, "started": started.isoformat(), "item": "x",
                                "created": holder_created.isoformat()}), encoding="utf-8")
    # Alive, but not the process that wrote the lock: another program reusing the PID.
    monkeypatch.setattr(probe, "query_process",
                        lambda pid: (True, holder_created + timedelta(microseconds=1)))
    monkeypatch.setattr(probe, "run_filter", lambda run, client: None)
    assert probe.main(["stocktwits-filter"]) == 0
    (event,) = stderr_events(capsys.readouterr().err)
    assert event["event"] == "stocktwits_lock_taken_over"
    assert "not the lock's holder" in event["inputs"]["why"]


def test_a_running_pid_without_a_recorded_creation_time_is_held(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    lock = _locked(probe, monkeypatch, tmp_path)
    started = et(2026, 12, 18, 7)
    lock.write_text(json.dumps({"pid": 424242, "started": started.isoformat()}), encoding="utf-8")
    # Off Windows, or the old format: no ``created``, so plain liveness decides,
    # whatever the PID's creation time says.
    monkeypatch.setattr(probe, "query_process", lambda pid: (True, started + timedelta(hours=3)))
    with pytest.raises(SystemExit) as refused:
        probe.main(["stocktwits-filter"])
    assert refused.value.code == probe.EXIT_LOCKED


@pytest.mark.skipif(sys.platform != "win32", reason="GetProcessTimes is Windows-only")
def test_a_live_holder_is_held_whatever_second_its_lock_was_started_in(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    """The reviewer's case: ``started`` is cut to whole seconds and the process is
    created a fraction of a second before it. Each start below falls a further
    50 ms after this process's real creation time, so the same-second case and
    the next-second case are both exercised against the real GetProcessTimes."""
    monkeypatch.setattr(probe, "SCRATCH", tmp_path / "scratch")
    _, created = probe.query_process(os.getpid())
    assert created is not None
    for step in range(20):
        started = created + timedelta(milliseconds=50 * step)
        run = probe.Run(item="stocktwits-drain weekday", clock=FakeClock(started), started=started)
        path = probe.acquire_lock(run)
        held = json.loads(path.read_text(encoding="utf-8"))
        assert probe.parse_iso(held["created"]) == created
        assert probe.stale_because(held, path, started + timedelta(seconds=1)).why is None, step
        probe.release_lock(path)
        assert not path.exists()


def test_a_live_holder_created_before_its_lock_is_still_the_holder(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    lock = _locked(probe, monkeypatch, tmp_path)
    started = et(2026, 12, 18, 7)
    lock.write_text(json.dumps({"pid": 424242, "started": started.isoformat()}), encoding="utf-8")
    monkeypatch.setattr(probe, "query_process", lambda pid: (True, started - timedelta(seconds=2)))
    with pytest.raises(SystemExit) as refused:
        probe.main(["stocktwits-filter"])
    assert refused.value.code == probe.EXIT_LOCKED


@pytest.mark.skipif(sys.platform != "win32", reason="GetProcessTimes is Windows-only")
def test_query_process_reads_this_processs_creation_time(probe: ModuleType) -> None:
    alive, created = probe.query_process(os.getpid())
    assert alive is True and created is not None and created.tzinfo is not None
    assert created < probe.Clock().now()


def test_the_monday_line_takes_saturdays_count_from_its_cursor_file(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    clock = FakeClock(et(2026, 12, 19, 9, 45))
    twits = drain_world(clock)
    install(probe, monkeypatch, clock, twits.handler)
    write_snapshot(probe, twits, date(2026, 12, 18), et(2026, 12, 18, 18, 5))
    probe.main(["stocktwits-drain", "saturday"])
    cursors = json.loads((tmp_path / "scratch" / "drain_cursor_20261219_saturday.json").read_text())
    sat_count = sum(v["overnight"] for v in cursors["symbols"].values())
    assert sat_count > 0
    # The summary lags or is lost; the Monday line must not depend on it.
    (tmp_path / "scratch" / "drain_summary_20261219_saturday.json").unlink()
    capsys.readouterr()
    clock.at = et(2026, 12, 21, 7, 0)
    probe.main(["stocktwits-drain", "monday", "--until", "open"])
    line = next(x for x in capsys.readouterr().out.splitlines()
                if x.startswith("RESULT item 2(iii) monday"))
    assert f"Saturday's drain counted {sat_count}" in line and "its cursor file" in line


@pytest.mark.parametrize(("messages", "passes"), [
    (None, True), (7, True), ("<dict>", True), ("<list>", True),
    ({"a": 1}, False), (["x"], False), ([1], False),
])
def test_u1s_message_check_skips_only_the_scalars_the_probe_writes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, messages: Any, passes: bool,
) -> None:
    u1 = _load(monkeypatch, "u1_stocktwits_fixture_checks", U1_TESTS)
    monkeypatch.setattr(u1, "FIXTURES", tmp_path)
    (tmp_path / "p9_x.json").write_text(json.dumps({"payload": {"messages": messages}}),
                                        encoding="utf-8")
    if passes:
        u1.test_every_fixture_message_holds_only_the_redacted_fields()
    else:
        with pytest.raises((AssertionError, TypeError)):
            u1.test_every_fixture_message_holds_only_the_redacted_fields()



@pytest.mark.parametrize(("recorded", "now_created", "held"), [
    # Confirmed: running, and its creation time matches the one it recorded.
    ("same", "same", True),
    # Unconfirmed: nothing recorded (off Windows, old format) -- the age rule applies.
    (None, "same", False),
    # Unconfirmed: the query was denied, so the creation time is unknown.
    ("same", None, False),
])
def test_the_age_rule_applies_only_when_the_holder_cannot_be_confirmed(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    recorded: str | None, now_created: str | None, held: bool,
) -> None:
    lock = _locked(probe, monkeypatch, tmp_path)  # the run starts 2026-12-18 12:00 ET
    started = et(2026, 12, 17, 18, 0)  # 18 h earlier: past LOCK_MAX_AGE
    created = started - timedelta(microseconds=450_123)
    record: dict[str, Any] = {"pid": 424242, "started": started.isoformat(), "item": "x"}
    if recorded:
        record["created"] = created.isoformat()
    lock.write_text(json.dumps(record), encoding="utf-8")
    monkeypatch.setattr(probe, "query_process",
                        lambda pid: (True, created if now_created else None) if pid == 424242
                        else (True, None))
    monkeypatch.setattr(probe, "run_filter", lambda run, client: None)
    if held:
        with pytest.raises(SystemExit) as refused:
            probe.main(["stocktwits-filter"])
        assert refused.value.code == probe.EXIT_LOCKED
        assert json.loads(lock.read_text())["pid"] == 424242
        # The line says why an 18-hour-old lock was trusted: the OS confirmed it.
        (event,) = stderr_events(capsys.readouterr().err)
        assert event["inputs"]["holder_process"] == {
            "running": True, "created": created.isoformat(),
            "identity": "confirmed: matches the lock's created"}
    else:
        assert probe.main(["stocktwits-filter"]) == 0


def test_a_refusal_says_when_the_os_gave_no_creation_time(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    lock = _locked(probe, monkeypatch, tmp_path)
    started = et(2026, 12, 18, 7)
    lock.write_text(json.dumps({"pid": 424242, "started": started.isoformat(),
                                "created": started.isoformat()}), encoding="utf-8")
    monkeypatch.setattr(probe, "query_process", lambda pid: (True, None))  # denied, or off Windows
    with pytest.raises(SystemExit) as refused:
        probe.main(["stocktwits-filter"])
    assert refused.value.code == probe.EXIT_LOCKED
    (event,) = stderr_events(capsys.readouterr().err)
    assert event["inputs"]["holder_process"] == {
        "running": True, "created": None,
        "identity": ("unconfirmed: the operating system gave no creation time "
                     "(off Windows, or the query was denied)")}


def test_a_lost_takeover_race_names_no_pid(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    lock = _locked(probe, monkeypatch, tmp_path)
    lock.write_text(json.dumps({"pid": 424242, "started": et(2026, 12, 18, 3).isoformat()}),
                    encoding="utf-8")
    monkeypatch.setattr(probe, "query_process", lambda pid: (False, None))

    def lose(path: Path) -> int:  # another run re-creates it between our remove and create
        raise FileExistsError(17, "exists")

    monkeypatch.setattr(probe, "_remove_lock", lambda path: None)
    monkeypatch.setattr(probe, "_create_lock", lose)
    with pytest.raises(SystemExit) as refused:
        probe.main(["stocktwits-filter"])
    assert refused.value.code == probe.EXIT_LOCKED
    event = stderr_events(capsys.readouterr().err)[-1]
    assert event["event"] == "refused" and "during the takeover" in event["inputs"]["error"]
    assert_no_pid_remedy(event["inputs"]["if_stuck"], lock)
