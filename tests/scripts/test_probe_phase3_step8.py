"""The step 8 probe script (U0): its refusals, its arithmetic, and three offline runs.

The script talks to live vendors and is run by hand. These tests make no
network call: a fake GET-only client answers from synthetic bodies, which is
enough to prove the parts that must not be wrong -- a refusal is a JSON line
with its rule and never a key, the clock gates each check on the market
calendar (half-days and the Dec 4 go-live included), the session filter and
the catch-up verdict say what C4 needs, and every figure is exact.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from typing import Any, Callable, Mapping
from zoneinfo import ZoneInfo

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
FAKE = {
    "ALPACA_PAPER_API_KEY": "fake-alpaca-key-id-0001",
    "ALPACA_PAPER_SECRET_KEY": "SecretFake0987654321zyxwvutsrqp",
    "FRED_API_KEY": "fredfake0123456789abcdef01234567",
}
ET = ZoneInfo("America/New_York")


def _load(monkeypatch: pytest.MonkeyPatch, name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, name, module)
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def probe(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> ModuleType:
    monkeypatch.setattr(sys, "path", [str(SCRIPTS), *sys.path])
    for name, value in FAKE.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("ALPACA_OPTIONS_FEED", "indicative")
    monkeypatch.setenv("ALPACA_STOCK_FEED_HISTORICAL", "sip")
    monkeypatch.setenv("ALPACA_STOCK_FEED_REALTIME", "iex")
    _load(monkeypatch, "probe_phase3")
    module = _load(monkeypatch, "probe_phase3_step8")
    monkeypatch.setattr(module, "FIXTURES", tmp_path / "fixtures")
    monkeypatch.setattr(module, "SCRATCH", tmp_path / "scratch")
    monkeypatch.setattr(module, "app_answers_health", lambda: False)
    return module


def et(year: int, month: int, day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=ET).astimezone(timezone.utc)


def stderr_events(text: str) -> list[dict[str, Any]]:
    return [json.loads(line) for line in text.splitlines() if line.startswith("{")]


def assert_no_key(text: str) -> None:
    for value in FAKE.values():
        assert value.lower() not in text.lower()


# --------------------------------------------------------------------------
# A fake client: GET only, answering from a router
# --------------------------------------------------------------------------


class FakeHttp:
    def __init__(self, probe: ModuleType, route: Callable[[str, Mapping[str, Any]], tuple[int, str]]) -> None:
        self._probe = probe
        self._route = route
        self.requests: Counter[str] = Counter()
        self.throttled: Counter[str] = Counter()
        self.seen: list[tuple[str, dict[str, Any], dict[str, str]]] = []

    def get(self, url: str, params: Mapping[str, Any] | None = None,
            headers: Mapping[str, str] | None = None) -> Any:
        self.requests[url.split("/")[2]] += 1
        self.seen.append((url, dict(params or {}), dict(headers or {})))
        status, text = self._route(url, params or {})
        reply_cls = sys.modules["probe_phase3"].Reply
        query = "&".join(f"{k}={v}" for k, v in (params or {}).items())
        return reply_cls(
            status=status, content_type="application/json",
            url=sys.modules["probe_phase3"].safe_url(f"{url}?{query}"),
            headers={}, text=text, body=json.loads(text) if text[:1] in "[{" else None,
        )

    def close(self) -> None:
        pass


def install(probe: ModuleType, monkeypatch: pytest.MonkeyPatch, now: datetime,
            route: Callable[[str, Mapping[str, Any]], tuple[int, str]]) -> FakeHttp:
    http = FakeHttp(probe, route)
    monkeypatch.setattr(probe, "make_http", lambda: http)
    monkeypatch.setattr(probe, "utc_now", lambda: now)
    return http


# --------------------------------------------------------------------------
# Refusals (rule 8): the app, the keys, the clock
# --------------------------------------------------------------------------


def test_it_refuses_while_the_app_answers_health(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(probe, "app_answers_health", lambda: True)
    monkeypatch.setattr(probe, "make_http", lambda: pytest.fail("no request may be made"))
    with pytest.raises(SystemExit) as refused:
        probe.main(["fred"])
    assert refused.value.code == probe.EXIT_APP_RUNNING
    err = capsys.readouterr().err
    (event,) = stderr_events(err)
    assert event["event"] == "refused" and "per account" in event["rule"]
    assert event["inputs"] == {"check": "fred", "health": probe.APP_HEALTH_URL}
    assert event["at"] and event["exit_code"] == probe.EXIT_APP_RUNNING
    assert_no_key(err)


def test_missing_keys_are_named_and_never_valued(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("ALPACA_PAPER_SECRET_KEY")
    monkeypatch.setenv("ALPACA_OPTIONS_FEED", "  ")
    install(probe, monkeypatch, et(2026, 11, 30, 17, 5), lambda u, p: pytest.fail("no request"))
    with pytest.raises(SystemExit) as refused:
        probe.main(["chain-close"])
    assert refused.value.code == probe.EXIT_KEYS
    err = capsys.readouterr().err
    (event,) = stderr_events(err)
    assert event["inputs"]["missing"] == ["ALPACA_PAPER_SECRET_KEY", "ALPACA_OPTIONS_FEED"]
    assert "rule 6" in event["rule"]
    assert_no_key(err)


@pytest.mark.parametrize(
    ("check", "now", "session"),
    [
        ("chain-close", et(2026, 11, 30, 17, 0), date(2026, 11, 30)),
        ("chain-close", et(2026, 11, 30, 23, 30), date(2026, 11, 30)),
        # Black Friday closes at 13:00, so close + 60 is 14:00 (C13's half-day).
        ("bars-close", et(2026, 11, 27, 14, 0), date(2026, 11, 27)),
        ("chain-preopen", et(2026, 12, 1, 8, 45), date(2026, 11, 30)),
        # Monday morning describes Friday's half-day.
        ("bars-morning", et(2026, 11, 30, 8, 45), date(2026, 11, 27)),
        ("chain-eth", et(2026, 12, 7, 17, 5), date(2026, 12, 7)),
        ("fred", et(2026, 11, 30, 10, 0), date(2026, 11, 30)),
    ],
)
def test_each_check_resolves_its_session_from_the_calendar(
    probe: ModuleType, check: str, now: datetime, session: date
) -> None:
    window = probe.check_window(check, now)
    assert window.session == session, window.reason


@pytest.mark.parametrize(
    ("check", "now", "reason"),
    [
        ("chain-close", et(2026, 11, 30, 16, 30), "close + 60 min (17:00 ET)"),
        ("bars-close", et(2026, 11, 27, 13, 45), "close + 60 min (14:00 ET)"),
        ("chain-close", et(2026, 11, 29, 17, 5), "is not an NYSE session"),
        ("chain-close", et(2026, 11, 26, 17, 5), "is not an NYSE session"),  # Thanksgiving
        ("chain-preopen", et(2026, 12, 1, 9, 31), "opened at 09:30 ET"),
        ("chain-eth", et(2026, 12, 3, 17, 5), "go live on 2026-12-04"),
    ],
)
def test_a_check_outside_its_window_is_refused_with_the_reason(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
    check: str, now: datetime, reason: str,
) -> None:
    install(probe, monkeypatch, now, lambda u, p: pytest.fail("no request"))
    with pytest.raises(SystemExit) as refused:
        probe.main([check])
    assert refused.value.code == probe.EXIT_CLOCK
    (event,) = stderr_events(capsys.readouterr().err)
    assert reason in event["inputs"]["reason"]
    assert "--ignore-clock" in event["rule"]


def test_ignore_clock_probes_the_latest_session_past_close_plus_an_hour(probe: ModuleType) -> None:
    # Sunday: the latest is Friday's half-day.
    assert probe.ignored_clock_window("chain-close", et(2026, 11, 29, 12)).session == date(2026, 11, 27)
    # Monday 16:30: Monday is not past 17:00 yet, so Friday again.
    assert probe.ignored_clock_window("chain-close", et(2026, 11, 30, 16, 30)).session == date(2026, 11, 27)


def test_a_vendor_error_is_logged_with_its_request_and_never_a_key(
    probe: ModuleType, capsys: pytest.CaptureFixture[str]
) -> None:
    run = probe.Run(check="fred", now=et(2026, 11, 30, 10))
    reply = sys.modules["probe_phase3"].Reply(
        status=400, content_type="application/json",
        url=sys.modules["probe_phase3"].safe_url(f"https://api.stlouisfed.org/fred/series?api_key={FAKE['FRED_API_KEY']}&series_id=X"),
        headers={}, text=f'{{"error_message": "Bad key {FAKE["FRED_API_KEY"]}"}}', body=None,
    )
    run.vendor_error("FRED series X", reply)
    err = capsys.readouterr().err
    (event,) = stderr_events(err)
    assert event["event"] == "vendor_error" and event["inputs"]["status"] == 400
    assert event["inputs"]["request"] == "https://api.stlouisfed.org/fred/series?series_id=X"
    assert_no_key(err)
    assert run.vendor_errors == 1


# --------------------------------------------------------------------------
# Parsing
# --------------------------------------------------------------------------


def test_timestamps_with_nanoseconds_parse_and_daily_bars_date_in_new_york(probe: ModuleType) -> None:
    assert probe.parse_ts("2026-11-30T21:10:00.123456789Z") == datetime(
        2026, 11, 30, 21, 10, 0, 123456, tzinfo=timezone.utc)
    assert probe.bar_date({"t": "2026-11-30T05:00:00Z"}) == date(2026, 11, 30)
    assert probe.bar_date({"t": "2026-07-01T04:00:00Z"}) == date(2026, 7, 1)
    assert probe.parse_ts("2026-11-30T21:10:00") is None  # naive: refused
    assert probe.parse_ts(None) is None


def test_volume_is_an_int_or_nothing(probe: ModuleType) -> None:
    assert probe.volume_of(12) == 12
    assert probe.volume_of(Decimal("12.0")) == 12
    assert probe.volume_of(Decimal("12.5")) is None
    assert probe.volume_of(True) is None
    assert probe.volume_of(12.0) is None  # a float never becomes a volume


def test_fred_last_updated_converts_to_eastern(probe: ModuleType) -> None:
    stamp = probe.parse_last_updated("2026-11-17 08:37:13-06")
    assert stamp.astimezone(ET).strftime("%H:%M") == "09:37"
    assert probe.parse_last_updated("2026-11-17 09:44:00-0530") is not None
    assert probe.parse_last_updated("yesterday") is None


# --------------------------------------------------------------------------
# The chain
# --------------------------------------------------------------------------

P0 = "SPY261130P00600000"   # 0DTE put, last trade 16:10 ET (curb)
C0 = "SPY261130C00600000"   # 0DTE call
C_OLD = "SPY261218C00650000"  # last traded 2026-11-20
ADJ = "SPY1261218P00600000"  # adjusted root
P_NONE = "SPY261218P00500000"  # no dailyBar


def chain_snapshots(*, drop: tuple[str, ...] = ()) -> dict[str, Any]:
    snaps = {
        P0: {"dailyBar": {"t": "2026-11-30T05:00:00Z", "v": 100, "c": 1.55},
             "prevDailyBar": {"t": "2026-11-27T05:00:00Z", "v": 7, "c": 2.1},
             "latestTrade": {"t": "2026-11-30T21:10:00.123456789Z", "p": 1.55, "s": 1}},
        C0: {"dailyBar": {"t": "2026-11-30T05:00:00Z", "v": 50, "c": 0.35},
             "prevDailyBar": {"t": "2026-11-25T05:00:00Z", "v": 3, "c": 0.9},
             "latestTrade": {"t": "2026-11-30T20:59:30Z", "p": 0.35, "s": 2}},
        C_OLD: {"dailyBar": {"t": "2026-11-20T05:00:00Z", "v": 999, "c": 3.0}},
        ADJ: {"dailyBar": {"t": "2026-11-30T05:00:00Z", "v": 500, "c": 4.0}},
        P_NONE: {"latestQuote": {"bp": 0.1, "ap": 0.2}},
    }
    return {k: v for k, v in snaps.items() if k not in drop}


def test_analyse_chain_counts_only_session_dated_standard_contracts(probe: ModuleType) -> None:
    rows, unparsed = probe.chain_rows(probe.exact(json.dumps(chain_snapshots())))
    assert unparsed == []
    s = probe.analyse_chain(rows, date(2026, 11, 30))
    assert s["contracts"] == 5 and s["adjusted_root_contracts"] == 1
    assert s["dated_on_session"] == 2
    assert s["put_call_on_session"] == {"value": "2.0000000000", "members": 2}
    # Unfiltered, the old call's 999 drowns the session.
    assert s["put_call_unfiltered"] == str((Decimal(100) / Decimal(1049)).quantize(Decimal("1E-10")))
    assert s["daily_bar_dates"] == {"none": 1, "2026-11-30": 2, "2026-11-20": 1}
    exp = s["expiring_on_session"]
    assert exp["listed"] == 2 and exp["dailyBar_dated_session"] == 2
    assert exp["share_of_session_volume"] == "1.0000000000"
    assert exp["contracts"][0] == [P0, "2026-11-30", 100]
    assert s["latest_trade_in_curb_window"] == 1
    # Friday Nov 27 is the session before Monday Nov 30.
    assert s["prev_daily_bar_of_session_dated_contracts"] == {
        "previous_calendar_session": 1, "older_than_previous_session": 1}


def test_the_daily_close_is_exact(probe: ModuleType) -> None:
    rows, _ = probe.chain_rows(probe.exact('{"%s": {"dailyBar": {"t": "2026-11-30T05:00:00Z", "v": 1, "c": 0.1}}}' % P0))
    assert rows[0].daily_close == Decimal("0.1")


def test_catch_up_is_safe_only_when_the_morning_describes_the_session_exactly(probe: ModuleType) -> None:
    session = date(2026, 11, 30)
    evening_rows, _ = probe.chain_rows(probe.exact(json.dumps(chain_snapshots())))
    evening = {"put_call_on_session": probe.analyse_chain(evening_rows, session)["put_call_on_session"],
               "contracts": probe.compact_chain(evening_rows)}
    evening = json.loads(json.dumps(evening))

    same = probe.compare_preopen(evening, evening_rows, session)
    assert same["verdict"] == "safe" and same["reasons"] == []

    gone_rows, _ = probe.chain_rows(probe.exact(json.dumps(chain_snapshots(drop=(P0,)))))
    gone = probe.compare_preopen(evening, gone_rows, session)
    assert gone["verdict"] == "unsafe"
    assert gone["expired_contracts_gone"] == 1
    assert any("delisted overnight" in r for r in gone["reasons"])
    assert any("ratio moved" in r for r in gone["reasons"])

    none_rows, _ = probe.chain_rows(probe.exact(json.dumps(chain_snapshots(drop=(P0, C0)))))
    assert probe.compare_preopen(None, none_rows, session)["verdict"] == "unsafe"
    assert probe.compare_preopen(None, evening_rows, session)["verdict"] == "no evening snapshot to compare"


def test_minute_volume_is_split_by_part_of_the_session(probe: ModuleType) -> None:
    session = date(2026, 11, 30)
    bars = [
        {"t": "2026-11-30T13:00:00Z", "v": 5},   # 08:00 ET
        {"t": "2026-11-30T20:59:00Z", "v": 60},  # 15:59 ET
        {"t": "2026-11-30T21:05:00Z", "v": 40},  # 16:05 ET
        {"t": "2026-11-30T21:20:00Z", "v": 1},   # 16:20 ET
        {"t": "2026-12-01T14:31:00Z", "v": 9},   # another day: ignored
    ]
    split = probe.minute_split(bars, session)
    assert split == {"before_open": 5, "regular": 60, "curb": 40, "after_curb": 1}
    assert probe.classify_inclusion(106, split, "curb") == "included"
    assert probe.classify_inclusion(66, split, "curb") == "excluded"
    # 70 is 4 off the without-curb sum (66) and 36 off the with-curb one: nearer excluded.
    assert probe.classify_inclusion(70, split, "curb") == "excluded (dailyBar.v off the minute sum)"
    # +1 over the full sum, as the 2026-11-29 smoke run saw: included, residual reported.
    assert probe.classify_inclusion(107, split, "curb") == "included (dailyBar.v off the minute sum)"
    assert probe.classify_inclusion(106, {**split, "curb": 0}, "curb") == "no curb volume"


def test_on_a_half_day_the_curb_follows_the_early_close(probe: ModuleType) -> None:
    assert probe.window_of(et(2026, 11, 27, 13, 5), date(2026, 11, 27)) == "curb"
    assert probe.window_of(et(2026, 11, 27, 12, 59), date(2026, 11, 27)) == "regular"


def chain_route(snaps: Mapping[str, Any]) -> Callable[[str, Mapping[str, Any]], tuple[int, str]]:
    names = sorted(snaps)

    def route(url: str, params: Mapping[str, Any]) -> tuple[int, str]:
        if "/options/snapshots/" in url:
            if "expiration_date" in params:
                exp = params["expiration_date"].replace("-", "")[2:]
                return 200, json.dumps({"snapshots": {k: v for k, v in snaps.items() if exp in k},
                                        "next_page_token": None})
            if params.get("page_token") == "p2":
                return 200, json.dumps({"snapshots": {k: snaps[k] for k in names[2:]},
                                        "next_page_token": None})
            return 200, json.dumps({"snapshots": {k: snaps[k] for k in names[:2]},
                                    "next_page_token": "p2"})
        if url.endswith("/options/bars"):
            bars: dict[str, list[Any]] = {}
            for symbol in params["symbols"].split(","):
                if params["timeframe"] == "1Day":
                    if symbol in (P0, C0):
                        bars[symbol] = [snaps[symbol]["dailyBar"]]
                    elif symbol == C_OLD:
                        bars[symbol] = [{"t": "2026-11-30T05:00:00Z", "v": 7, "c": 2.9}]
                elif symbol == P0:
                    bars[symbol] = [{"t": "2026-11-30T20:59:00Z", "v": 60, "c": 1.5},
                                    {"t": "2026-11-30T21:05:00Z", "v": 40, "c": 1.55}]
            return 200, json.dumps({"bars": bars, "next_page_token": None})
        return 404, "not found"

    return route


def test_chain_close_then_preopen_end_to_end(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    http = install(probe, monkeypatch, et(2026, 11, 30, 17, 5), chain_route(chain_snapshots()))
    assert probe.main(["chain-close"]) == 0
    out = capsys.readouterr().out
    assert "RESULT item 1:" in out and "RESULT item 3 (close half):" in out and "RESULT item 2:" in out
    assert "After-close (curb) volume in dailyBar.v: {'included': 1}" in out
    assert "1 of 2 undated contracts traded on 2026-11-30 anyway" in out
    # Every request is a GET carrying the configured feed on the chain, never a literal.
    chain_calls = [p for u, p, _ in http.seen if "/options/snapshots/" in u]
    assert all(p["feed"] == "indicative" and p["root_symbol"] == "SPY" for p in chain_calls)
    assert all("feed" not in p for u, p, _ in http.seen if u.endswith("/options/bars"))
    assert all(len(p["symbols"].split(",")) <= 100 for u, p, _ in http.seen if u.endswith("/options/bars"))

    fixture = tmp_path / "fixtures" / "alpaca" / "p8_option_chain_spy_close_20261130.json"
    summary = json.loads(fixture.read_text(encoding="utf-8"))["summary"]
    assert summary["pages"] == 2 and summary["pagination_finished"] is True
    raw = json.loads((tmp_path / "fixtures" / "alpaca" / "p8_option_chain_spy_close_expiring_raw_20261130.json")
                     .read_text(encoding="utf-8"))
    assert P0 in raw["body_raw"] and "1.55" in raw["body_raw"]
    for path in (tmp_path / "fixtures").rglob("*.json"):
        assert_no_key(path.read_text(encoding="utf-8"))

    install(probe, monkeypatch, et(2026, 12, 1, 8, 45), chain_route(chain_snapshots()))
    assert probe.main(["chain-preopen"]) == 0
    out = capsys.readouterr().out
    assert "catch-up verdict: safe []" in out
    assert "2 contracts expiring 2026-11-30 still listed (evening: 2)" in out


def test_a_second_chain_close_is_refused_before_any_request_as_a_json_line(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    install(probe, monkeypatch, et(2026, 11, 30, 17, 5), chain_route(chain_snapshots()))
    assert probe.main(["chain-close"]) == 0
    capsys.readouterr()
    http = install(probe, monkeypatch, et(2026, 11, 30, 18, 30), chain_route(chain_snapshots()))
    with pytest.raises(SystemExit) as refused:
        probe.main(["chain-close"])
    assert refused.value.code == probe.EXIT_FIXTURE_EXISTS
    assert http.seen == []  # refused before the chain was read
    (event,) = stderr_events(capsys.readouterr().err)
    assert "alpaca/p8_option_chain_spy_close_20261130" in event["inputs"]["existing"]
    assert "--overwrite" in event["rule"]
    assert probe.main(["chain-close", "--overwrite"]) == 0


def test_preopen_re_runs_carry_their_time_so_they_never_collide(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    install(probe, monkeypatch, et(2026, 11, 30, 17, 5), chain_route(chain_snapshots()))
    assert probe.main(["chain-close"]) == 0
    for minute in (0, 45):
        install(probe, monkeypatch, et(2026, 12, 1, 8, minute), chain_route(chain_snapshots()))
        assert probe.main(["chain-preopen"]) == 0
    names = sorted(p.name for p in (tmp_path / "fixtures" / "alpaca").glob("p8_option_chain_spy_preopen_2*"))
    assert names == ["p8_option_chain_spy_preopen_20261130_at0800.json",
                     "p8_option_chain_spy_preopen_20261130_at0845.json"]


def test_a_preopen_after_go_live_compares_against_the_eth_evening(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Dec 7 runs only chain-eth; Dec 8's pre-open must still get a verdict."""
    snaps = {k.replace("261130", "261207"): v for k, v in chain_snapshots().items()}
    for snap in snaps.values():
        for bar in ("dailyBar", "prevDailyBar"):
            if bar in snap:
                snap[bar] = {**snap[bar], "t": snap[bar]["t"].replace("2026-11-30", "2026-12-07")}
        if "latestTrade" in snap:
            snap["latestTrade"] = {**snap["latestTrade"],
                                   "t": snap["latestTrade"]["t"].replace("2026-11-30", "2026-12-07")}
    install(probe, monkeypatch, et(2026, 12, 7, 18, 30), chain_route(snaps))
    assert probe.main(["chain-eth"]) in (0, probe.EXIT_VENDOR)
    out = capsys.readouterr().out
    assert "RESULT item 4: on 2026-12-07" in out
    install(probe, monkeypatch, et(2026, 12, 8, 7, 15), chain_route(snaps))
    assert probe.main(["chain-preopen"]) == 0
    assert "catch-up verdict: safe []" in capsys.readouterr().out


def test_ignore_clock_never_lifts_the_go_live_gate_and_marks_its_lines(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    install(probe, monkeypatch, et(2026, 12, 2, 18, 30), lambda u, p: pytest.fail("no request"))
    with pytest.raises(SystemExit) as refused:
        probe.main(["chain-eth", "--ignore-clock"])
    assert refused.value.code == probe.EXIT_CLOCK
    capsys.readouterr()
    install(probe, monkeypatch, et(2026, 11, 29, 12), chain_route(chain_snapshots()))
    probe.main(["chain-close", "--ignore-clock"])  # Sunday: probes Friday's half-day
    out = capsys.readouterr().out
    assert all(line.startswith("RESULT item") and "[--ignore-clock, run 2026-11-29 12:00 ET]" in line
               for line in out.splitlines() if line.startswith("RESULT"))


def test_a_slow_health_answer_counts_as_running_and_a_refusal_as_absent(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    import httpx

    def raises(exc: Exception) -> Callable[..., Any]:
        def get(*args: Any, **kwargs: Any) -> Any:
            raise exc
        return get

    loaded = _load(monkeypatch, "probe_phase3_step8")  # the fixture stubs the check out; this does not
    monkeypatch.setattr(httpx, "get", raises(httpx.ReadTimeout("slow")))
    assert loaded.app_answers_health() is True
    monkeypatch.setattr(httpx, "get", raises(httpx.ConnectError("refused")))
    assert loaded.app_answers_health() is False


def test_an_app_started_mid_run_stops_the_probe_at_the_next_page(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    calls = iter([False, False, True])  # launch, page 1, page 2
    monkeypatch.setattr(probe, "app_answers_health", lambda: next(calls))
    install(probe, monkeypatch, et(2026, 11, 30, 17, 5), chain_route(chain_snapshots()))
    with pytest.raises(SystemExit) as refused:
        probe.main(["chain-close"])
    assert refused.value.code == probe.EXIT_APP_RUNNING


def test_a_body_is_redacted_before_it_is_cut(probe: ModuleType, capsys: pytest.CaptureFixture[str]) -> None:
    secret = FAKE["ALPACA_PAPER_SECRET_KEY"]
    text = "x" * 195 + f"invalid secret {secret}"
    assert secret[:5] not in probe.head(text, 215)
    run = probe.Run(check="chain-close", now=et(2026, 11, 30, 17, 5))
    reply = sys.modules["probe_phase3"].Reply(status=401, content_type="text/plain", url="https://x.test/a",
                                              headers={}, text=text, body=None)
    run.vendor_error("x", reply)
    assert secret[:5] not in capsys.readouterr().err
    assert secret[:5] not in json.dumps(probe.summary_envelope(reply, {}))


def test_a_failed_chain_page_exits_seven_and_reports_what_it_had(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    base = chain_route(chain_snapshots())

    def route(url: str, params: Mapping[str, Any]) -> tuple[int, str]:
        if "/options/snapshots/" in url and params.get("page_token") == "p2":
            return 500, "upstream"
        return base(url, params)

    install(probe, monkeypatch, et(2026, 11, 30, 17, 5), route)
    assert probe.main(["chain-close"]) == probe.EXIT_VENDOR
    captured = capsys.readouterr()
    assert any(e["event"] == "vendor_error" for e in stderr_events(captured.err))
    assert "(finished=False)" in captured.out


# --------------------------------------------------------------------------
# Bars
# --------------------------------------------------------------------------


def test_close_vs_minute_says_equal_and_whether_it_could_have_differed(probe: ModuleType) -> None:
    out = probe.close_vs_minute({"c": Decimal("600.10")}, [{"t": "x", "c": Decimal("600.1")}],
                                [{"t": "y", "c": Decimal("600.4"), "v": 10}])
    assert out["daily_close_equals_last_regular_minute"] is True
    assert out["after_close_differs"] is True
    assert probe.close_vs_minute(None, [], [])["daily_close_equals_last_regular_minute"] is False


def test_compare_bars_reports_the_largest_moves_and_changed_raws(probe: ModuleType) -> None:
    evening = {"bars": {"AAA": {"2026-11-30": ["10.00", 1000]}, "BBB": {"2026-11-30": ["20", 3000]}},
               "raws": {"2026-11-30": {"breadth": {"value": "0.5", "members": 2}}}}
    morning = {"bars": {"AAA": {"2026-11-30": ["10.05", 1200]}, "BBB": {"2026-11-30": ["20", 3000]}},
               "raws": {"2026-11-30": {"breadth": {"value": "0.45", "members": 2}}}}
    out = probe.compare_bars(evening, morning)
    assert out["bars_with_close_changed"] == 1
    assert out["largest_close_changes"][0] == ["0.005", "AAA", "2026-11-30", "10.00", "10.05"]
    assert out["largest_volume_changes"][0][1:] == ["AAA", "2026-11-30", 1000, 1200]
    assert out["largest_volume_share_changes"][0][1] in ("AAA", "BBB")
    assert out["raw_values_changed"]["2026-11-30"]["breadth"]["morning"]["value"] == "0.45"


def daily_close(symbol: str, i: int) -> str:
    return f"{100 + (sum(map(ord, symbol)) % 17) + (i % 23) * 0.25:.2f}"


def bars_route(probe: ModuleType, *, bump: int = 0) -> Callable[[str, Mapping[str, Any]], tuple[int, str]]:
    def route(url: str, params: Mapping[str, Any]) -> tuple[int, str]:
        if url.endswith("/v2/stocks/trades"):
            close = probe.nyse_session_close(date(2026, 11, 30))
            spy_i = len(probe.nyse_sessions_between(date(2024, 1, 1), date(2026, 11, 30))) - 1
            prints = [{"t": probe.rfc3339(close), "p": float(daily_close("SPY", spy_i)), "s": 900,
                       "x": "P", "c": ["@", "6"]},
                      {"t": probe.rfc3339(close + timedelta(minutes=3)), "p": 1.0, "s": 5, "x": "D",
                       "c": ["@", "T"]}]
            return 200, json.dumps({"trades": {"SPY": prints}, "next_page_token": None})
        if url.endswith("/v2/stocks/bars"):
            start = probe.parse_ts(params["start"])
            end = probe.parse_ts(params["end"])
            symbols = params["symbols"].split(",")
            if params["timeframe"] == "1Min":
                close = probe.nyse_session_close(date(2026, 11, 30))
                spy_i = len(probe.nyse_sessions_between(date(2024, 1, 1), date(2026, 11, 30))) - 1
                c = daily_close("SPY", spy_i)
                bars = [{"t": probe.rfc3339(close - timedelta(minutes=1)), "o": 1, "h": 1, "l": 1,
                         "c": float(c), "v": 900},
                        {"t": probe.rfc3339(close + timedelta(minutes=5)), "o": 1, "h": 1, "l": 1,
                         "c": float(c) + 0.3, "v": 40}]
                return 200, json.dumps({"bars": {"SPY": bars}, "next_page_token": None})
            sessions = probe.nyse_sessions_between(date(2024, 1, 1), date(2026, 12, 31))
            out: dict[str, list[Any]] = {}
            for symbol in symbols:
                rows = []
                for i, day in enumerate(sessions):
                    stamp = datetime(day.year, day.month, day.day, tzinfo=ET).astimezone(timezone.utc)
                    if not (start <= stamp <= end):
                        continue
                    c = float(daily_close(symbol, i))
                    v = 1000 + i + (bump if day == date(2026, 11, 30) and symbol == "AAA" else 0)
                    rows.append({"t": probe.rfc3339(stamp), "o": c, "h": c + 0.5, "l": c - 0.5,
                                 "c": c, "v": v, "n": 1, "vw": c})
                if rows:
                    out[symbol] = rows
            return 200, json.dumps({"bars": out, "next_page_token": None})
        return 404, "not found"

    return route


def test_bars_close_then_morning_end_to_end(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(probe, "load_universe", lambda run: (["AAA", "BBB", "NEW"], date(2026, 6, 30)))
    http = install(probe, monkeypatch, et(2026, 11, 30, 17, 5), bars_route(probe))
    assert probe.main(["bars-close"]) == 0
    out = capsys.readouterr().out
    assert "RESULT item 7:" in out and "RESULT item 5:" in out and "RESULT item 10:" in out
    assert "equal=True" in out
    assert "prints at the daily close: {'6,@': 1}" in out
    bars_calls = [p for u, p, _ in http.seen if u.endswith("/v2/stocks/bars")]
    assert all(p["feed"] == "sip" for p in bars_calls)
    assert {p["adjustment"] for p in bars_calls} == {"split", "all"}
    scratch = json.loads((tmp_path / "scratch" / "bars_2026-11-30_close.json").read_text(encoding="utf-8"))
    raws = scratch["raws"]["2026-11-30"]
    assert set(raws) == {"momentum", "strength", "breadth", "safe_haven"}
    assert "value" in raws["momentum"] and "value" in raws["breadth"]
    assert scratch["depth"]["full_window"] == 3
    raw = json.loads((tmp_path / "fixtures" / "alpaca" / "p8_stock_bars_spy_tlt_close_raw_20261130.json")
                     .read_text(encoding="utf-8"))
    assert '"SPY"' in raw["body_raw"]

    install(probe, monkeypatch, et(2026, 12, 1, 8, 45), bars_route(probe, bump=250))
    assert probe.main(["bars-morning"]) == 0
    out = capsys.readouterr().out
    assert "RESULT item 6: 0 closes and 1 volumes moved overnight" in out
    assert "'AAA', '2026-11-30'" in out


def test_a_lost_universe_batch_marks_every_bars_result_line(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(probe, "load_universe", lambda run: (["AAA", "BBB", "NEW"], date(2026, 6, 30)))
    monkeypatch.setattr(probe, "BARS_BATCH", 1)
    base = bars_route(probe)

    def route(url: str, params: Mapping[str, Any]) -> tuple[int, str]:
        if params.get("symbols") == "BBB":
            return 500, "upstream"
        return base(url, params)

    install(probe, monkeypatch, et(2026, 11, 30, 17, 5), route)
    assert probe.main(["bars-close"]) == probe.EXIT_VENDOR
    lines = [l for l in capsys.readouterr().out.splitlines() if l.startswith("RESULT")]
    assert lines and all("[INCOMPLETE" in l for l in lines)
    assert any("'BBB'" in l for l in lines if l.startswith("RESULT item 10"))


def test_bars_refuse_anything_but_the_sip_feed(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("ALPACA_STOCK_FEED_HISTORICAL", "iex")
    install(probe, monkeypatch, et(2026, 11, 30, 17, 5), lambda u, p: pytest.fail("no request"))
    with pytest.raises(SystemExit) as refused:
        probe.main(["bars-close"])
    assert refused.value.code == probe.EXIT_NO_UNIVERSE
    (event,) = stderr_events(capsys.readouterr().err)
    assert event["rule"].startswith("C2")


def test_bars_refuse_without_a_database(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("COROLLARY_DATABASE_URL", f"sqlite+pysqlite:///{(tmp_path / 'absent.db').as_posix()}")
    install(probe, monkeypatch, et(2026, 11, 30, 17, 5), lambda u, p: pytest.fail("no request"))
    with pytest.raises(SystemExit) as refused:
        probe.main(["bars-close"])
    assert refused.value.code == probe.EXIT_NO_UNIVERSE
    assert not (tmp_path / "absent.db").exists()
    (event,) = stderr_events(capsys.readouterr().err)
    assert event["rule"].startswith("C3")


# --------------------------------------------------------------------------
# FRED and sectors
# --------------------------------------------------------------------------


def fred_route(latest: str, updated: str) -> Callable[[str, Mapping[str, Any]], tuple[int, str]]:
    def route(url: str, params: Mapping[str, Any]) -> tuple[int, str]:
        assert params["api_key"] == FAKE["FRED_API_KEY"]
        sid = params["series_id"]
        if url.endswith("/series"):
            return 200, json.dumps({"seriess": [{"id": sid, "last_updated": updated,
                                                  "observation_end": latest}]})
        if params.get("sort_order") == "desc":
            return 200, ('{"count": 9000, "limit": 400, "observations": ['
                         f'{{"date": "{latest}", "value": "."}}, {{"date": "2026-11-27", "value": "22.91"}}]}}')
        days = [d.isoformat() for d in sys.modules["probe_phase3_step8"].nyse_sessions_between(
            date(2023, 12, 1), date(2026, 11, 27))]
        obs = ",".join(f'{{"date": "{d}", "value": "3.34"}}' for d in days)
        return 200, f'{{"count": {len(days)}, "observations": [{obs}]}}'

    return route


def test_fred_end_to_end_records_each_run_and_keeps_its_first_fixture(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    install(probe, monkeypatch, et(2026, 11, 30, 10, 0), fred_route("2026-11-27", "2026-11-30 08:37:13-06"))
    assert probe.main(["fred"]) == 0
    install(probe, monkeypatch, et(2026, 11, 30, 11, 15), fred_route("2026-11-27", "2026-11-30 09:44:02-06"))
    assert probe.main(["fred"]) == 0
    out = capsys.readouterr().out
    assert "kept existing tests/fixtures/fred/p8_observations_vixcls.json" in out
    assert "2026-11-30T10:00 ET" in out and "2026-11-30T11:15 ET" in out
    assert "updated 2026-11-30T10:44-05:00" in out
    assert "252 of the last 252 sessions" in out
    runs = (tmp_path / "scratch" / "fred_runs.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(runs) == 2
    fixture = json.loads((tmp_path / "fixtures" / "fred" / "p8_observations_vixcls.json")
                         .read_text(encoding="utf-8"))
    assert '"22.91"' in fixture["body_raw"]
    assert "api_key" not in fixture["request"]
    for path in tmp_path.rglob("*.json*"):
        assert_no_key(path.read_text(encoding="utf-8"))


def test_sectors_rank_by_change_with_ties_by_symbol_and_say_who_answered(probe: ModuleType) -> None:
    body = probe.exact(json.dumps({
        "XLK": {"latestQuote": {"bp": 101, "ap": 103}, "prevDailyBar": {"t": "2026-11-27T05:00:00Z", "c": 100}},
        "XLE": {"latestTrade": {"p": 102, "t": "2026-11-30T15:00:00Z"}, "prevDailyBar": {"c": 100}},
        "XLB": {"latestTrade": {"p": 102}, "prevDailyBar": {"c": 100}},
        "XLU": {"dailyBar": {"c": 99}, "prevDailyBar": {"c": 100}},
        "XLF": {"latestTrade": {"p": 50}},
    }))
    ranked = probe.rank_sectors(body)
    assert [r["symbol"] for r in ranked] == ["XLB", "XLE", "XLK", "XLU", "XLF"]
    assert ranked[0]["change_pct"] == "2.00" and ranked[2]["change_pct"] == "2.00"
    assert ranked[-1]["change_pct"] is None
    assert "latestQuote" in ranked[0]["missing"]


def test_save_fixture_enforces_the_p8_prefix_and_scrubs(probe: ModuleType, tmp_path: Path) -> None:
    with pytest.raises(SystemExit, match="must start with p8_"):
        probe.save_fixture("alpaca", "p3_option_snapshots_spy_indicative", {}, overwrite=True)
    path = probe.save_fixture("fred", "p8_x", {"note": FAKE["FRED_API_KEY"]}, overwrite=False)
    assert FAKE["FRED_API_KEY"] not in path.read_text(encoding="utf-8")
    assert probe.save_fixture("fred", "p8_x", {"n": 2}, overwrite=False, keep_existing=True) is None


# --------------------------------------------------------------------------
# The repository is public: fixtures are samples (PUBLIC_SAMPLE)
# --------------------------------------------------------------------------


def test_per_symbol_maps_are_cut_to_a_sample(probe: ModuleType) -> None:
    body = {"bars": {f"S{i:03d}": [{"t": "x", "c": 1}] for i in range(499)}, "next_page_token": None}
    trimmed, cut = probe._cut(body, 5)
    assert len(trimmed["bars"]) == 5 and cut[".bars"] == 499
    assert len(body["bars"]) == 499  # the caller's body is not mutated


def test_the_fred_fixture_is_a_small_request_and_carries_no_notes(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    http = install(probe, monkeypatch, et(2026, 11, 30, 10, 0),
                   fred_route("2026-11-27", "2026-11-30 08:37:13-06"))
    assert probe.main(["fred"]) == 0
    obs = json.loads((tmp_path / "fixtures" / "fred" / "p8_observations_bamlh0a0hym2.json")
                     .read_text(encoding="utf-8"))
    assert f"limit={probe.PUBLIC_SAMPLE}" in obs["request"]
    assert any(p.get("limit") == probe.FRED_LIMIT for _, p, _ in http.seen)  # the analysis still reads 400
    series = json.loads((tmp_path / "fixtures" / "fred" / "p8_series_bamlh0a0hym2.json")
                        .read_text(encoding="utf-8"))
    assert "notes" not in json.dumps(series) and "body_raw" not in series
