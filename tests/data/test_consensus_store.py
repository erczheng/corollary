"""The consensus store and job body (step 9, U8; S9, S10, S13).

Spec ``2026-12-20-phase-3-step-9-social-consensus.md``. The schema's CHECKs
are ``tests/db/test_analyst_consensus_tables.py``; this file is the rules no
CHECK can see: every period stored, "no coverage" remembered, a failure never
recorded, which leaders are due, what is served, and the run's summary.

Times are on a fake clock. Monday 2026-12-21 is a trading day; 07:00 ET is
12:00 UTC (EST, UTC-5).
"""

import ast
import asyncio
import logging
from collections.abc import Callable, Iterator
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

import pytest
from sqlalchemy import Engine, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

import corollary.data.consensus_store as consensus_store
from corollary.data.consensus import ConsensusOutcome, RecommendationPeriod
from corollary.data.consensus_store import (
    CONSENSUS_INPUTS,
    CONSENSUS_RULE,
    PACING_SECONDS,
    ConsensusFailures,
    ConsensusNotRun,
    ConsensusRunIncomplete,
    ConsensusRunSummary,
    DueReason,
    FetchRecord,
    current_leaders,
    load_consensus,
    load_fetches,
    plan_fetches,
    run_consensus,
    store_recommendations,
)
from corollary.data.providers.finnhub import (
    ConsensusAccessDenied,
    ConsensusProviderError,
    Recommendations,
)
from corollary.data.seeds import SPDR_FUNDS, SPDR_SECTORS, SpdrHolding, SpdrSeed
from corollary.db.models import AnalystConsensus, AnalystConsensusFetch, Base
from corollary.db.session import create_db_engine, sqlite_url, take_write_lock

UTC = timezone.utc
#: Monday 2026-12-21, 07:00 ET: the launcher's catch-up.
MON_0700 = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
#: The same morning's slot.
MON_0845 = datetime(2026, 12, 21, 13, 45, tzinfo=UTC)
TUE_0700 = MON_0700 + timedelta(days=1)
TUE_0845 = MON_0845 + timedelta(days=1)
LOGGER = "corollary.data.consensus_store"


# --------------------------------------------------------------------------
# fixtures and fakes
# --------------------------------------------------------------------------


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine]:
    eng = create_db_engine(sqlite_url(tmp_path / "corollary.db"))
    Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


@pytest.fixture
def factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False)


def _seed(extra: dict[str, list[tuple[str, str]]] | None = None) -> SpdrSeed:
    """Every fund present (the seed requires all eleven); one filler symbol unless named."""
    extra = extra or {}
    rows: list[SpdrHolding] = []
    for etf in SPDR_FUNDS:
        held = extra.get(etf, [(f"F{etf}", "1.00")])
        rows.extend(
            SpdrHolding(etf=etf, sector=SPDR_SECTORS[etf], symbol=symbol, weight=Decimal(weight))
            for symbol, weight in held
        )
    return SpdrSeed(as_of=date(2026, 6, 30), rows=tuple(rows))


#: AMZN leads both XLY and XLC: one leader, fetched once.
SEED = _seed(
    {
        "XLK": [("AAPL", "14.00"), ("MSFT", "13.00")],
        "XLC": [("GOOGL", "11.00"), ("GOOG", "9.00"), ("AMZN", "4.00")],
        "XLY": [("AMZN", "22.10"), ("TSLA", "15.00")],
    }
)
SEED_LEADERS = current_leaders(SEED)


def _period(symbol: str, month: date, *, counts: tuple[int, int, int, int, int] = (5, 10, 4, 1, 0)) -> RecommendationPeriod:
    sb, b, h, s, ss = counts
    return RecommendationPeriod(
        symbol=symbol, period=month, strong_buy=sb, buy=b, hold=h, sell=s, strong_sell=ss
    )


def _ok(symbol: str, *months: date) -> Recommendations:
    months = months or (date(2026, 12, 1), date(2026, 11, 1))
    return Recommendations(
        symbol=symbol,
        outcome=ConsensusOutcome.OK,
        periods=tuple(_period(symbol, m) for m in sorted(months, reverse=True)),
    )


def _none(symbol: str) -> Recommendations:
    return Recommendations(symbol=symbol, outcome=ConsensusOutcome.NO_COVERAGE, periods=())


class FakeSource:
    """``recommendations`` by symbol: an answer, or an exception to raise."""

    def __init__(self, answers: dict[str, Recommendations | BaseException] | None = None) -> None:
        self.answers = answers or {}
        self.calls: list[str] = []

    async def recommendations(self, symbol: str) -> Recommendations:
        self.calls.append(symbol)
        answer = self.answers.get(symbol)
        if isinstance(answer, BaseException):
            raise answer
        if answer is None:
            return _ok(symbol)
        return answer


class Clock:
    def __init__(self, at: datetime) -> None:
        self.at = at

    def __call__(self) -> datetime:
        return self.at


class FakeSleep:
    """Records each wait and advances the clock by it; optionally stops on the nth."""

    def __init__(self, clock: Clock, stop_on: int | None = None) -> None:
        self.clock = clock
        self.waits: list[float] = []
        self.stop_on = stop_on

    async def __call__(self, seconds: float) -> None:
        self.waits.append(seconds)
        if self.stop_on is not None and len(self.waits) == self.stop_on:
            raise asyncio.CancelledError("stopped")
        self.clock.at += timedelta(seconds=seconds)


def _run(
    factory: sessionmaker[Session],
    source: FakeSource | None,
    at: datetime,
    *,
    phase: str = "catch_up",
    failures: ConsensusFailures | None = None,
    seed: SpdrSeed | None = SEED,
    sleep: FakeSleep | None = None,
) -> ConsensusRunSummary | ConsensusNotRun:
    clock = Clock(at)
    return asyncio.run(
        run_consensus(
            source=source,
            seed_loader=lambda: seed,
            session_factory=factory,
            failures=failures if failures is not None else ConsensusFailures(),
            phase=phase,
            now=clock,
            sleep=sleep or FakeSleep(clock),
        )
    )


def _summary(result: object) -> ConsensusRunSummary:
    assert isinstance(result, ConsensusRunSummary), result
    return result


def _records(caplog: pytest.LogCaptureFixture, event: str) -> list[logging.LogRecord]:
    return [r for r in caplog.records if getattr(r, "event", None) == event]


def _store(factory: sessionmaker[Session], recs: Recommendations, at: datetime) -> None:
    with factory() as session:
        store_recommendations(session, recs, fetched_at=at)
        session.commit()


# --------------------------------------------------------------------------
# the store: every period, "no coverage", and what is served
# --------------------------------------------------------------------------


def test_every_period_a_response_returns_is_stored(factory: sessionmaker[Session]) -> None:
    months = (date(2026, 12, 1), date(2026, 11, 1), date(2026, 10, 1), date(2026, 9, 1))
    _store(factory, _ok("AAPL", *months), MON_0700)
    with factory() as session:
        stored = session.scalars(select(AnalystConsensus.period)).all()
        fetch = session.get(AnalystConsensusFetch, "AAPL")
    assert sorted(stored) == sorted(months)
    assert fetch is not None
    assert (fetch.outcome, fetch.periods, fetch.fetched_at) == ("ok", 4, MON_0700)


def test_a_refetch_updates_a_month_in_place(factory: sessionmaker[Session]) -> None:
    _store(factory, _ok("AAPL", date(2026, 12, 1)), MON_0700)
    revised = Recommendations(
        symbol="AAPL",
        outcome=ConsensusOutcome.OK,
        periods=(_period("AAPL", date(2026, 12, 1), counts=(6, 11, 3, 0, 0)),),
    )
    _store(factory, revised, TUE_0700)
    with factory() as session:
        rows = session.scalars(select(AnalystConsensus)).all()
    assert len(rows) == 1
    assert (rows[0].strong_buy, rows[0].buy, rows[0].hold, rows[0].sell) == (6, 11, 3, 0)
    assert rows[0].fetched_at == TUE_0700


def test_an_answer_that_omits_a_month_never_overwrites_a_newer_one(
    factory: sessionmaker[Session],
) -> None:
    """S10: the served figure stays the newest stored month."""
    _store(factory, _ok("AAPL", date(2026, 12, 1), date(2026, 11, 1)), MON_0700)
    _store(factory, _ok("AAPL", date(2026, 11, 1), date(2026, 10, 1)), TUE_0700)
    with factory() as session:
        loaded = load_consensus(session, ["AAPL"])["AAPL"]
    assert max(p.period for p in loaded.periods) == date(2026, 12, 1)
    assert len(loaded.periods) == 3
    assert loaded.fetch is not None and loaded.fetch.fetched_at == TUE_0700


def test_no_coverage_is_remembered_and_keeps_the_rows(factory: sessionmaker[Session]) -> None:
    _store(factory, _ok("XYZ", date(2026, 10, 1)), MON_0700)
    _store(factory, _none("XYZ"), TUE_0700)
    with factory() as session:
        fetch = session.get(AnalystConsensusFetch, "XYZ")
        kept = session.scalars(select(AnalystConsensus)).all()
    assert fetch is not None and (fetch.outcome, fetch.periods) == ("no_coverage", 0)
    assert fetch.fetched_at == TUE_0700
    assert len(kept) == 1


def test_newest_fetch_no_coverage_serves_no_period_and_says_how_many_are_withheld(
    factory: sessionmaker[Session],
) -> None:
    """Decision 1 (notes): the newest successful fetch governs what is served."""
    _store(factory, _ok("XYZ", date(2026, 10, 1), date(2026, 9, 1)), MON_0700)
    _store(factory, _none("XYZ"), TUE_0700)
    with factory() as session:
        loaded = load_consensus(session, ["XYZ"])["XYZ"]
    assert loaded.periods == ()
    assert loaded.withheld == 2
    assert loaded.fetch is not None and loaded.fetch.outcome is ConsensusOutcome.NO_COVERAGE


def test_a_later_ok_serves_every_stored_period_again(factory: sessionmaker[Session]) -> None:
    _store(factory, _ok("XYZ", date(2026, 10, 1)), MON_0700)
    _store(factory, _none("XYZ"), TUE_0700)
    _store(factory, _ok("XYZ", date(2026, 12, 1)), TUE_0700 + timedelta(days=7))
    with factory() as session:
        loaded = load_consensus(session, ["XYZ"])["XYZ"]
    assert sorted(p.period for p in loaded.periods) == [date(2026, 10, 1), date(2026, 12, 1)]
    assert loaded.withheld == 0


def test_a_never_fetched_symbol_loads_with_no_fetch_and_no_period(
    factory: sessionmaker[Session],
) -> None:
    with factory() as session:
        loaded = load_consensus(session, ["NEW"])
    assert loaded["NEW"].fetch is None
    assert loaded["NEW"].periods == () and loaded["NEW"].withheld == 0


def test_load_returns_periods_as_the_rollup_takes_them(factory: sessionmaker[Session]) -> None:
    _store(factory, _ok("AAPL", date(2026, 12, 1)), MON_0700)
    with factory() as session:
        (period,) = load_consensus(session, ["AAPL"])["AAPL"].periods
    assert period == _period("AAPL", date(2026, 12, 1))


def test_load_reads_only_the_symbols_asked_for(factory: sessionmaker[Session]) -> None:
    """A leader that left the seed keeps its rows, which are not served (S9)."""
    _store(factory, _ok("GONE"), MON_0700)
    _store(factory, _ok("AAPL"), MON_0700)
    with factory() as session:
        assert set(load_consensus(session, ["AAPL"])) == {"AAPL"}
        assert set(load_fetches(session, ["AAPL", "NEW"])) == {"AAPL"}


def test_load_fetches_round_trips(factory: sessionmaker[Session]) -> None:
    _store(factory, _none("XYZ"), MON_0700)
    with factory() as session:
        record = load_fetches(session, ["XYZ"])["XYZ"]
    assert record == FetchRecord(
        symbol="XYZ", fetched_at=MON_0700, outcome=ConsensusOutcome.NO_COVERAGE, periods=0
    )


def test_the_store_refuses_a_naive_fetch_time(factory: sessionmaker[Session]) -> None:
    with factory() as session, pytest.raises(ValueError):
        store_recommendations(session, _ok("AAPL"), fetched_at=datetime(2026, 12, 21, 12, 0))


def test_the_store_refuses_a_period_for_another_symbol(factory: sessionmaker[Session]) -> None:
    mixed = Recommendations(
        symbol="AAPL",
        outcome=ConsensusOutcome.OK,
        periods=(_period("MSFT", date(2026, 12, 1)),),
    )
    with factory() as session, pytest.raises(ValueError):
        store_recommendations(session, mixed, fetched_at=MON_0700)


def test_the_store_converts_a_fetch_time_to_utc(factory: sessionmaker[Session]) -> None:
    eastern = MON_0700.astimezone(timezone(timedelta(hours=-5)))
    _store(factory, _ok("AAPL"), eastern)
    with factory() as session:
        fetch = session.get(AnalystConsensusFetch, "AAPL")
    assert fetch is not None and fetch.fetched_at == MON_0700
    assert fetch.fetched_at.utcoffset() == timedelta(0)


# --------------------------------------------------------------------------
# the leaders, and which are due (S9)
# --------------------------------------------------------------------------


def test_current_leaders_are_each_symbol_once_in_fund_order() -> None:
    leaders = current_leaders(SEED)
    assert leaders.count("AMZN") == 1
    assert len(leaders) == len(set(leaders))
    assert leaders == current_leaders(SEED)  # deterministic
    # XLK leads with AAPL then MSFT, heaviest first.
    assert leaders.index("AAPL") < leaders.index("MSFT")


def _record(symbol: str, at: datetime, outcome: ConsensusOutcome = ConsensusOutcome.OK) -> FetchRecord:
    return FetchRecord(
        symbol=symbol,
        fetched_at=at,
        outcome=outcome,
        periods=0 if outcome is ConsensusOutcome.NO_COVERAGE else 2,
    )


def test_a_leader_never_fetched_is_due() -> None:
    plan = plan_fetches(["AAPL"], {}, at=MON_0700, failed_earlier=frozenset())
    assert [(d.symbol, d.reason) for d in plan.due] == [("AAPL", DueReason.NEVER_FETCHED)]
    assert plan.fresh == ()


def test_six_days_is_fresh_and_seven_is_due() -> None:
    six = plan_fetches(
        ["AAPL"], {"AAPL": _record("AAPL", MON_0700 - timedelta(days=6))},
        at=MON_0700, failed_earlier=frozenset(),
    )
    assert six.due == () and six.fresh == ("AAPL",)
    seven = plan_fetches(
        ["AAPL"], {"AAPL": _record("AAPL", MON_0700 - timedelta(days=7))},
        at=MON_0700, failed_earlier=frozenset(),
    )
    assert [(d.symbol, d.reason) for d in seven.due] == [("AAPL", DueReason.STALE)]


# Owner, 2026-12-21 (S9, S10): a leader whose newest answer is no coverage is
# re-asked on every later New York day, not after 7 days -- and not again on
# the day it was asked, so the 08:45 slot leaves the 07:00 catch-up's alone.

NONE_ = ConsensusOutcome.NO_COVERAGE


def test_no_coverage_from_an_earlier_new_york_day_is_due() -> None:
    plan = plan_fetches(
        ["XYZ"], {"XYZ": _record("XYZ", MON_0845 - timedelta(days=1), NONE_)},
        at=MON_0700, failed_earlier=frozenset(),
    )
    assert [(d.symbol, d.reason) for d in plan.due] == [("XYZ", DueReason.NO_COVERAGE)]
    assert plan.fresh == ()


def test_no_coverage_from_the_same_new_york_day_is_not_due() -> None:
    plan = plan_fetches(
        ["XYZ"], {"XYZ": _record("XYZ", MON_0700, NONE_)},
        at=MON_0845, failed_earlier=frozenset(),
    )
    assert plan.due == () and plan.fresh == ("XYZ",)


def test_no_coverage_age_is_the_new_york_date_not_the_utc_date() -> None:
    # 18:00 ET Monday is 23:00 UTC Monday; 20:00 ET Monday is 01:00 UTC
    # Tuesday. Different UTC dates, the same New York day: not due.
    evening = datetime(2026, 12, 21, 23, 0, tzinfo=UTC)
    late = datetime(2026, 12, 22, 1, 0, tzinfo=UTC)
    same_day = plan_fetches(
        ["XYZ"], {"XYZ": _record("XYZ", evening, NONE_)}, at=late, failed_earlier=frozenset()
    )
    assert same_day.due == ()
    # 23:30 ET Sunday the 20th is 04:30 UTC Monday the 21st: the same UTC
    # date as Monday's 07:00 catch-up, but an earlier New York day.
    sunday_night = datetime(2026, 12, 21, 4, 30, tzinfo=UTC)
    next_day = plan_fetches(
        ["XYZ"], {"XYZ": _record("XYZ", sunday_night, NONE_)},
        at=MON_0700, failed_earlier=frozenset(),
    )
    assert [d.reason for d in next_day.due] == [DueReason.NO_COVERAGE]


def test_old_no_coverage_is_labelled_no_coverage_not_stale() -> None:
    plan = plan_fetches(
        ["XYZ"], {"XYZ": _record("XYZ", MON_0700 - timedelta(days=9), NONE_)},
        at=MON_0700, failed_earlier=frozenset(),
    )
    assert [d.reason for d in plan.due] == [DueReason.NO_COVERAGE]


def test_a_no_coverage_leader_failed_on_earlier_is_labelled_retry() -> None:
    plan = plan_fetches(
        ["XYZ"], {"XYZ": _record("XYZ", MON_0700 - timedelta(days=1), NONE_)},
        at=MON_0845, failed_earlier=frozenset({"XYZ"}),
    )
    assert [d.reason for d in plan.due] == [DueReason.RETRY]


def test_age_is_counted_in_new_york_days_not_instants() -> None:
    """Decision 3: a leader fetched at 07:03 last Monday is due at 07:00 today.

    By instants it is 6 d 23 h 57 m old and would wait for the 08:45 slot.
    """
    fetched = MON_0700 - timedelta(days=7) + timedelta(minutes=3)
    plan = plan_fetches(
        ["AAPL"], {"AAPL": _record("AAPL", fetched)}, at=MON_0700, failed_earlier=frozenset()
    )
    assert [d.symbol for d in plan.due] == ["AAPL"]


def test_age_uses_the_new_york_date_not_the_utc_date() -> None:
    # 23:30 ET on Monday the 14th is 04:30 UTC on the 15th. By UTC dates
    # Monday the 21st is 6 days later; in New York it is 7.
    fetched = datetime(2026, 12, 15, 4, 30, tzinfo=UTC)
    plan = plan_fetches(
        ["AAPL"], {"AAPL": _record("AAPL", fetched)}, at=MON_0700, failed_earlier=frozenset()
    )
    assert [d.symbol for d in plan.due] == ["AAPL"]


def test_a_late_evening_run_counts_today_as_new_yorks_day() -> None:
    # 23:30 ET on Monday the 21st is 04:30 UTC on the 22nd. A fetch at 07:00
    # ET on the 15th is 6 New York days old then, though 7 by UTC dates.
    fetched = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
    late = datetime(2026, 12, 22, 4, 30, tzinfo=UTC)
    plan = plan_fetches(
        ["AAPL"], {"AAPL": _record("AAPL", fetched)}, at=late, failed_earlier=frozenset()
    )
    assert plan.due == () and plan.fresh == ("AAPL",)


def test_a_failure_in_this_process_labels_a_due_leader_retry() -> None:
    plan = plan_fetches(
        ["AAPL", "MSFT"],
        {"MSFT": _record("MSFT", MON_0700 - timedelta(days=8))},
        at=MON_0845,
        failed_earlier=frozenset({"AAPL", "MSFT"}),
    )
    assert [(d.symbol, d.reason) for d in plan.due] == [
        ("AAPL", DueReason.RETRY),
        ("MSFT", DueReason.RETRY),
    ]


def test_failure_memory_never_makes_a_fresh_leader_due() -> None:
    plan = plan_fetches(
        ["AAPL"],
        {"AAPL": _record("AAPL", MON_0700)},
        at=MON_0845,
        failed_earlier=frozenset({"AAPL"}),
    )
    assert plan.due == () and plan.fresh == ("AAPL",)


def test_the_plan_keeps_the_leaders_order() -> None:
    plan = plan_fetches(["TSLA", "AAPL", "MSFT"], {}, at=MON_0700, failed_earlier=frozenset())
    assert [d.symbol for d in plan.due] == ["TSLA", "AAPL", "MSFT"]


def test_the_plan_refuses_a_naive_instant() -> None:
    with pytest.raises(ValueError):
        plan_fetches(["AAPL"], {}, at=datetime(2026, 12, 21, 12, 0), failed_earlier=frozenset())


# --------------------------------------------------------------------------
# the job body: U8's Done-when, on a fake clock
# --------------------------------------------------------------------------


def test_first_run_fetches_every_leader_and_the_same_mornings_slot_none(
    factory: sessionmaker[Session],
) -> None:
    source = FakeSource()
    failures = ConsensusFailures()
    first = _summary(_run(factory, source, MON_0700, failures=failures))
    assert source.calls == list(SEED_LEADERS)
    assert [d.reason for d in first.due] == [DueReason.NEVER_FETCHED] * len(SEED_LEADERS)
    assert len(first.ok) == len(SEED_LEADERS) and first.failed == ()

    slot = _summary(_run(factory, source, MON_0845, phase="08:45", failures=failures))
    assert source.calls == list(SEED_LEADERS)  # nothing more
    assert slot.due == () and len(slot.fresh) == len(SEED_LEADERS)


def test_later_runs_that_day_and_the_next_fetch_nothing(factory: sessionmaker[Session]) -> None:
    source = FakeSource()
    failures = ConsensusFailures()
    _run(factory, source, MON_0700, failures=failures)
    before = len(source.calls)
    for at, phase in (
        (MON_0845, "08:45"),
        (MON_0700 + timedelta(hours=5), "catch_up"),  # a restart at noon
        (TUE_0700, "catch_up"),
        (TUE_0845, "08:45"),
    ):
        summary = _summary(_run(factory, source, at, phase=phase, failures=failures))
        assert summary.due == ()
    assert len(source.calls) == before


def test_a_leader_the_catch_up_failed_on_is_fetched_at_0845_as_a_retry(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger=LOGGER)
    failures = ConsensusFailures()
    flaky = FakeSource({"MSFT": ConsensusProviderError("GET /stock/recommendation: 502")})
    with pytest.raises(ConsensusRunIncomplete):
        _run(factory, flaky, MON_0700, failures=failures)
    with factory() as session:
        assert session.get(AnalystConsensusFetch, "MSFT") is None  # never recorded

    healed = FakeSource()
    slot = _summary(_run(factory, healed, MON_0845, phase="08:45", failures=failures))
    assert healed.calls == ["MSFT"]
    assert [(d.symbol, d.reason) for d in slot.due] == [("MSFT", DueReason.RETRY)]
    assert slot.ok == ("MSFT",)
    assert "MSFT" not in failures

    # And the next morning, nothing.
    tuesday = FakeSource()
    _summary(_run(factory, tuesday, TUE_0700, failures=failures))
    assert tuesday.calls == []


def test_a_failed_symbol_is_logged_with_rule_inputs_and_no_body(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger=LOGGER)
    secret_body = "BODY-TEXT-THAT-MUST-NOT-BE-LOGGED"
    source = FakeSource(
        {"MSFT": ConsensusProviderError(f"GET /stock/recommendation: {secret_body}", status=502)}
    )
    with pytest.raises(ConsensusRunIncomplete):
        _run(factory, source, MON_0700)
    (failed,) = _records(caplog, "analyst_consensus_symbol_failed")
    assert failed.status == 502  # type: ignore[attr-defined]
    assert failed.levelno == logging.WARNING
    assert failed.rule == CONSENSUS_RULE  # type: ignore[attr-defined]
    assert failed.inputs == {**CONSENSUS_INPUTS, "symbol": "MSFT"}  # type: ignore[attr-defined]
    assert failed.error_type == "ConsensusProviderError"  # type: ignore[attr-defined]
    assert failed.phase == "catch_up"  # type: ignore[attr-defined]
    assert secret_body not in caplog.text
    assert CONSENSUS_INPUTS["host"] == "finnhub.io"
    assert CONSENSUS_INPUTS["endpoint"] == "/stock/recommendation"


def test_the_run_raises_only_after_storing_and_summarising(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger=LOGGER)
    source = FakeSource({"MSFT": ConsensusProviderError("502")})
    with pytest.raises(ConsensusRunIncomplete) as raised:
        _run(factory, source, MON_0700)
    assert raised.value.summary.failed == ("MSFT",)
    assert "MSFT" in str(raised.value)
    (summary,) = _records(caplog, "analyst_consensus_run")
    assert summary.failed == 1  # type: ignore[attr-defined]
    assert summary.failed_symbols == ["MSFT"]  # type: ignore[attr-defined]
    with factory() as session:
        stored = set(session.scalars(select(AnalystConsensusFetch.symbol)).all())
    assert stored == set(SEED_LEADERS) - {"MSFT"}


def test_one_info_summary_per_run_with_phase_counts_and_correlation_id(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger=LOGGER)
    source = FakeSource({"TSLA": _none("TSLA")})
    _run(factory, source, MON_0700)
    _run(factory, source, MON_0845, phase="08:45")
    first, second = _records(caplog, "analyst_consensus_run")
    assert first.levelno == logging.INFO
    assert first.phase == "catch_up" and second.phase == "08:45"  # type: ignore[attr-defined]
    assert first.correlation_id != second.correlation_id  # type: ignore[attr-defined]
    assert first.fetched == len(SEED_LEADERS)  # type: ignore[attr-defined]
    assert first.no_coverage == 1  # type: ignore[attr-defined]
    assert first.never_fetched == list(SEED_LEADERS)  # type: ignore[attr-defined]
    assert first.retried == [] and first.stale == []  # type: ignore[attr-defined]
    assert first.fresh == 0 and first.failed == 0  # type: ignore[attr-defined]
    assert first.failed_symbols == [] and first.rechecked_no_coverage == []  # type: ignore[attr-defined]
    assert first.stopped is False  # type: ignore[attr-defined]
    assert second.fetched == 0 and second.fresh == len(SEED_LEADERS)  # type: ignore[attr-defined]


def test_a_seed_change_fetches_only_the_new_leader(factory: sessionmaker[Session]) -> None:
    failures = ConsensusFailures()
    _run(factory, FakeSource(), MON_0700, failures=failures)
    changed = _seed(
        {
            "XLK": [("NVDA", "15.00"), ("AAPL", "14.00"), ("MSFT", "13.00")],
            "XLC": [("GOOGL", "11.00"), ("GOOG", "9.00"), ("AMZN", "4.00")],
            "XLY": [("AMZN", "22.10"), ("TSLA", "15.00")],
        }
    )
    source = FakeSource()
    summary = _summary(_run(factory, source, TUE_0700, failures=failures, seed=changed))
    assert source.calls == ["NVDA"]
    assert [(d.symbol, d.reason) for d in summary.due] == [("NVDA", DueReason.NEVER_FETCHED)]


def test_no_coverage_is_reasked_the_next_new_york_day_and_not_the_same_day(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    """Owner, 2026-12-21: re-asked each trading day, so a returning rating
    is served from the next morning; the 08:45 slot leaves 07:00's answer be."""
    caplog.set_level(logging.INFO, logger=LOGGER)
    failures = ConsensusFailures()
    _run(factory, FakeSource({"TSLA": _none("TSLA")}), MON_0700, failures=failures)

    slot = FakeSource({"TSLA": _none("TSLA")})
    _run(factory, slot, MON_0845, phase="08:45", failures=failures)
    assert slot.calls == []

    tuesday = FakeSource({"TSLA": _none("TSLA")})
    summary = _summary(_run(factory, tuesday, TUE_0700, failures=failures))
    assert tuesday.calls == ["TSLA"]
    assert [(d.symbol, d.reason) for d in summary.due] == [("TSLA", DueReason.NO_COVERAGE)]
    assert summary.no_coverage == ("TSLA",)
    logged = _records(caplog, "analyst_consensus_run")[-1]
    assert logged.rechecked_no_coverage == ["TSLA"]  # type: ignore[attr-defined]

    # Still no coverage: asked again on Wednesday, not at Tuesday's slot.
    tue_slot = FakeSource()
    _run(factory, tue_slot, TUE_0845, phase="08:45", failures=failures)
    assert tue_slot.calls == []
    wednesday = FakeSource()  # the rating returns
    _run(factory, wednesday, TUE_0700 + timedelta(days=1), failures=failures)
    assert wednesday.calls == ["TSLA"]
    with factory() as session:
        assert load_consensus(session, ["TSLA"])["TSLA"].periods != ()
    # And, answered ok, it waits the ordinary 7 days.
    thursday = FakeSource()
    _run(factory, thursday, TUE_0700 + timedelta(days=2), failures=failures)
    assert thursday.calls == []


def test_a_no_coverage_answer_withholds_older_periods_until_a_later_ok(
    factory: sessionmaker[Session],
) -> None:
    """Owner, 2026-12-21: dropped while its newest answer is no coverage,
    even with older periods stored; served again once an answer is ok."""
    failures = ConsensusFailures()
    _run(factory, FakeSource(), MON_0700, failures=failures)
    week_on = MON_0700 + timedelta(days=7)
    _run(factory, FakeSource({"TSLA": _none("TSLA")}), week_on, failures=failures)
    with factory() as session:
        dropped = load_consensus(session, ["TSLA"])["TSLA"]
    assert dropped.periods == () and dropped.withheld == 2
    assert dropped.fetch is not None and dropped.fetch.outcome is ConsensusOutcome.NO_COVERAGE

    back = FakeSource()
    _run(factory, back, week_on + timedelta(days=1), failures=failures)
    assert back.calls == ["TSLA"]
    with factory() as session:
        served = load_consensus(session, ["TSLA"])["TSLA"]
    assert len(served.periods) == 2 and served.withheld == 0


def test_a_stop_partway_is_recorded_and_leaves_the_rest_due(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger=LOGGER)
    clock = Clock(MON_0700)
    source = FakeSource()
    # The third pacing wait is cut short: three leaders fetched, the rest not.
    sleep = FakeSleep(clock, stop_on=3)
    failures = ConsensusFailures()
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(
            run_consensus(
                source=source,
                seed_loader=lambda: SEED,
                session_factory=factory,
                failures=failures,
                phase="catch_up",
                now=clock,
                sleep=sleep,
            )
        )
    assert source.calls == list(SEED_LEADERS[:3])
    (summary,) = _records(caplog, "analyst_consensus_run")
    assert summary.stopped is True  # type: ignore[attr-defined]
    assert summary.stopped_by == "CancelledError"  # type: ignore[attr-defined]
    assert summary.fetched == 3  # type: ignore[attr-defined]
    assert summary.not_attempted == list(SEED_LEADERS[3:])  # type: ignore[attr-defined]

    rest = FakeSource()
    _run(factory, rest, MON_0700 + timedelta(hours=1), failures=failures)
    assert rest.calls == list(SEED_LEADERS[3:])


def test_requests_are_spaced_five_seconds_apart(factory: sessionmaker[Session]) -> None:
    clock = Clock(MON_0700)
    sleep = FakeSleep(clock)
    stamps: list[datetime] = []

    class Stamped(FakeSource):
        async def recommendations(self, symbol: str) -> Recommendations:
            stamps.append(clock())
            return await super().recommendations(symbol)

    asyncio.run(
        run_consensus(
            source=Stamped(),
            seed_loader=lambda: SEED,
            session_factory=factory,
            failures=ConsensusFailures(),
            phase="catch_up",
            now=clock,
            sleep=sleep,
        )
    )
    assert PACING_SECONDS == 5
    assert sleep.waits == [PACING_SECONDS] * (len(SEED_LEADERS) - 1)
    gaps = {b - a for a, b in zip(stamps, stamps[1:])}
    assert gaps == {timedelta(seconds=5)}


def test_a_run_with_nothing_due_makes_no_request_and_no_wait(
    factory: sessionmaker[Session],
) -> None:
    failures = ConsensusFailures()
    _run(factory, FakeSource(), MON_0700, failures=failures)
    clock = Clock(MON_0845)
    sleep = FakeSleep(clock)
    _run(factory, FakeSource(), MON_0845, failures=failures, sleep=sleep)
    assert sleep.waits == []


def test_a_refusal_stops_the_run_and_leaves_the_rest_due(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger=LOGGER)
    first = SEED_LEADERS[0]
    source = FakeSource(
        {first: ConsensusAccessDenied("GET /stock/recommendation returned 403", status=403)}
    )
    failures = ConsensusFailures()
    with pytest.raises(ConsensusRunIncomplete) as raised:
        _run(factory, source, MON_0700, failures=failures)
    assert source.calls == [first]
    assert raised.value.summary.refused is True
    assert raised.value.summary.not_attempted == SEED_LEADERS[1:]
    (refused,) = _records(caplog, "consensus_refused")
    assert refused.levelno == logging.WARNING
    assert refused.rule == CONSENSUS_RULE  # type: ignore[attr-defined]
    assert refused.inputs == {**CONSENSUS_INPUTS, "symbol": first}  # type: ignore[attr-defined]
    # S9: "logged with the status" -- a 403 (plan) is told from a 401 (key).
    assert refused.status == 403  # type: ignore[attr-defined]

    later = FakeSource()
    _run(factory, later, MON_0845, phase="08:45", failures=failures)
    assert later.calls == list(SEED_LEADERS)
    assert later.calls[0] == first


def test_a_refusal_after_a_failure_calls_only_the_refused_symbol_refused(
    factory: sessionmaker[Session],
) -> None:
    flaky, denied = SEED_LEADERS[0], SEED_LEADERS[1]
    source = FakeSource(
        {
            flaky: ConsensusProviderError("502", status=502),
            denied: ConsensusAccessDenied("403", status=403),
        }
    )
    with pytest.raises(ConsensusRunIncomplete) as raised:
        _run(factory, source, MON_0700)
    assert raised.value.summary.failed == (flaky, denied)
    message = str(raised.value)
    assert f"failed for {flaky};" in message
    assert f"refused (401/403) for {denied};" in message
    assert f"refused (401/403) for {flaky}" not in message


def test_the_rows_already_stored_stay_on_a_refusal(factory: sessionmaker[Session]) -> None:
    failures = ConsensusFailures()
    _run(factory, FakeSource(), MON_0700, failures=failures)
    denied = FakeSource({s: ConsensusAccessDenied("403") for s in SEED_LEADERS})
    with pytest.raises(ConsensusRunIncomplete):
        _run(factory, denied, MON_0700 + timedelta(days=7), failures=failures)
    with factory() as session:
        loaded = load_consensus(session, SEED_LEADERS)
    assert all(loaded[s].periods for s in SEED_LEADERS)


SECRET_BODY = "BODY-TEXT-THAT-MUST-NOT-BE-LOGGED"


@pytest.mark.parametrize(
    "error",
    [
        # decode_json's own errors, before PR #72 wraps them (not on this branch)
        pytest.param(ValueError(f"bad JSON: {SECRET_BODY}"), id="ValueError"),
        pytest.param(InvalidOperation(f"[<class 'decimal.ConversionSyntax'>] {SECRET_BODY}"), id="InvalidOperation"),
        pytest.param(KeyError(SECRET_BODY), id="KeyError"),
        pytest.param(RuntimeError(SECRET_BODY), id="RuntimeError"),
        pytest.param(ConsensusProviderError(f"GET /stock/recommendation: {SECRET_BODY}"), id="ConsensusProviderError"),
    ],
)
def test_any_exception_from_one_request_fails_that_symbol_and_the_run_goes_on(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture, error: Exception
) -> None:
    caplog.set_level(logging.INFO, logger=LOGGER)
    bad = SEED_LEADERS[1]
    clock = Clock(MON_0700)
    sleep = FakeSleep(clock)
    source = FakeSource({bad: error})
    failures = ConsensusFailures()
    with pytest.raises(ConsensusRunIncomplete) as raised:
        asyncio.run(
            run_consensus(
                source=source, seed_loader=lambda: SEED, session_factory=factory,
                failures=failures, phase="catch_up", now=clock, sleep=sleep,
            )
        )
    summary = raised.value.summary
    assert source.calls == list(SEED_LEADERS)  # every one asked
    assert summary.failed == (bad,) and summary.stopped_by is None
    assert summary.not_attempted == ()
    assert len(summary.ok) == len(SEED_LEADERS) - 1
    assert sleep.waits == [PACING_SECONDS] * (len(SEED_LEADERS) - 1)  # pacing kept
    assert bad in failures
    with factory() as session:
        assert session.get(AnalystConsensusFetch, bad) is None  # never recorded

    (failed,) = _records(caplog, "analyst_consensus_symbol_failed")
    assert failed.levelno == logging.WARNING
    assert failed.rule == CONSENSUS_RULE  # type: ignore[attr-defined]
    assert failed.inputs == {**CONSENSUS_INPUTS, "symbol": bad}  # type: ignore[attr-defined]
    assert failed.error_type == type(error).__name__  # type: ignore[attr-defined]
    assert failed.at == (MON_0700 + timedelta(seconds=5)).isoformat()  # type: ignore[attr-defined]
    assert failed.exc_info is None
    assert SECRET_BODY not in caplog.text
    (run,) = _records(caplog, "analyst_consensus_run")
    assert run.failed == 1 and run.failed_symbols == [bad]  # type: ignore[attr-defined]


def _mismatched(asked: str) -> Recommendations:
    return _ok("OTHER")


def _foreign_period(asked: str) -> Recommendations:
    return Recommendations(
        symbol=asked, outcome=ConsensusOutcome.OK,
        periods=(_period(asked, date(2026, 12, 1)), _period("OTHER", date(2026, 11, 1))),
    )


def _mid_month(asked: str) -> Recommendations:
    return Recommendations(
        symbol=asked, outcome=ConsensusOutcome.OK, periods=(_period(asked, date(2026, 12, 15)),)
    )


@pytest.mark.parametrize(
    ("build", "detail_word"),
    [
        pytest.param(_mismatched, "OTHER", id="answered-for-another-symbol"),
        pytest.param(_foreign_period, "OTHER", id="a-period-for-another-symbol"),
        pytest.param(_mid_month, "2026-12-15", id="a-period-off-the-first"),
    ],
)
def test_an_answer_that_does_not_fit_fails_that_symbol_before_any_write(
    factory: sessionmaker[Session],
    caplog: pytest.LogCaptureFixture,
    build: Callable[[str], Recommendations],
    detail_word: str,
) -> None:
    caplog.set_level(logging.INFO, logger=LOGGER)
    bad = SEED_LEADERS[1]
    source = FakeSource({bad: build(bad)})
    with pytest.raises(ConsensusRunIncomplete) as raised:
        _run(factory, source, MON_0700)
    assert raised.value.summary.failed == (bad,)
    assert source.calls == list(SEED_LEADERS)
    with factory() as session:
        assert session.get(AnalystConsensusFetch, bad) is None
        assert session.scalars(
            select(AnalystConsensus).where(AnalystConsensus.symbol.in_([bad, "OTHER"]))
        ).all() == []
    (failed,) = _records(caplog, "analyst_consensus_symbol_failed")
    assert failed.rule == CONSENSUS_RULE  # type: ignore[attr-defined]
    assert failed.inputs == {**CONSENSUS_INPUTS, "symbol": bad}  # type: ignore[attr-defined]
    assert failed.error_type == "answer_mismatch"  # type: ignore[attr-defined]
    assert detail_word in failed.detail  # type: ignore[attr-defined]


class _Stop(BaseException):
    """Not an ``Exception``: must stop the run, never be counted as a symbol's failure."""


@pytest.mark.parametrize(
    "stop",
    [
        pytest.param(asyncio.CancelledError("stopped"), id="CancelledError"),
        pytest.param(_Stop(), id="a-BaseException-subclass"),
    ],
)
def test_a_base_exception_mid_request_is_summarised_as_a_stop_and_raised(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture, stop: BaseException
) -> None:
    caplog.set_level(logging.INFO, logger=LOGGER)
    source = FakeSource({SEED_LEADERS[1]: stop})
    failures = ConsensusFailures()
    with pytest.raises(type(stop)):
        _run(factory, source, MON_0700, failures=failures)
    assert source.calls == list(SEED_LEADERS[:2])
    (summary,) = _records(caplog, "analyst_consensus_run")
    assert summary.stopped is True  # type: ignore[attr-defined]
    assert summary.stopped_by == type(stop).__name__  # type: ignore[attr-defined]
    assert summary.fetched == 1 and summary.failed == 0  # type: ignore[attr-defined]
    assert summary.not_attempted == list(SEED_LEADERS[1:])  # type: ignore[attr-defined]
    assert _records(caplog, "analyst_consensus_symbol_failed") == []
    assert SEED_LEADERS[1] not in failures  # a stop is not a failure


def test_a_store_write_failure_stops_the_run(
    factory: sessionmaker[Session],
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A write that fails after the answer was checked is the database, not
    the symbol (locked past the busy timeout, disk, an unapplied migration):
    asking the other leaders would spend the Finnhub bucket to store nothing."""
    caplog.set_level(logging.INFO, logger=LOGGER)
    real = consensus_store._store_one
    writes: list[str] = []

    def failing(
        session_factory: sessionmaker[Session], answer: Recommendations, fetched_at: datetime
    ) -> None:
        writes.append(answer.symbol)
        if len(writes) == 2:
            raise OperationalError("INSERT ...", {}, Exception("database is locked"))
        real(session_factory, answer, fetched_at)

    monkeypatch.setattr(consensus_store, "_store_one", failing)
    failures = ConsensusFailures()
    source = FakeSource()
    with pytest.raises(OperationalError):
        _run(factory, source, MON_0700, failures=failures)
    second = SEED_LEADERS[1]
    assert source.calls == list(SEED_LEADERS[:2])
    assert second in failures  # labelled retry at the next run
    (failed,) = _records(caplog, "analyst_consensus_store_failed")
    assert failed.rule == CONSENSUS_RULE  # type: ignore[attr-defined]
    assert failed.inputs == {**CONSENSUS_INPUTS, "symbol": second}  # type: ignore[attr-defined]
    assert failed.error_type == "OperationalError"  # type: ignore[attr-defined]
    (summary,) = _records(caplog, "analyst_consensus_run")
    assert summary.stopped_by == "OperationalError"  # type: ignore[attr-defined]
    assert summary.fetched == 1 and summary.failed_symbols == [second]  # type: ignore[attr-defined]
    assert summary.not_attempted == list(SEED_LEADERS[2:])  # type: ignore[attr-defined]
    with factory() as session:
        assert session.get(AnalystConsensusFetch, second) is None

    monkeypatch.setattr(consensus_store, "_store_one", real)
    healed = FakeSource()
    slot = _summary(_run(factory, healed, MON_0845, phase="08:45", failures=failures))
    assert healed.calls == list(SEED_LEADERS[1:])
    assert slot.due[0].reason is DueReason.RETRY


@pytest.mark.parametrize(
    ("source", "seed", "reason_word"),
    [
        pytest.param(None, SEED, "FINNHUB_API_KEY", id="no-provider"),
        pytest.param(FakeSource(), None, "seed", id="no-seed"),
    ],
)
def test_without_a_provider_or_a_seed_nothing_runs(
    factory: sessionmaker[Session],
    source: FakeSource | None,
    seed: SpdrSeed | None,
    reason_word: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger=LOGGER)
    result = _run(factory, source, MON_0700, seed=seed)
    assert isinstance(result, ConsensusNotRun)
    assert reason_word in result.reason
    assert _records(caplog, "analyst_consensus_run") == []
    if source is not None:
        assert source.calls == []


def test_the_phase_must_be_named(factory: sessionmaker[Session]) -> None:
    with pytest.raises(ValueError):
        _run(factory, FakeSource(), MON_0700, phase=" ")


def test_writes_take_the_write_lock(
    factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    locked: list[Session] = []
    real = take_write_lock

    def spy(session: Session) -> None:
        locked.append(session)
        real(session)

    monkeypatch.setattr(consensus_store, "take_write_lock", spy)
    _run(factory, FakeSource(), MON_0700)
    assert len(locked) == len(SEED_LEADERS)


# --------------------------------------------------------------------------
# rule 9: a context job is never a producer
# --------------------------------------------------------------------------


def test_the_module_imports_no_runtime_engine_state_socket_or_api() -> None:
    tree = ast.parse(Path(consensus_store.__file__).read_text(encoding="utf-8"))
    imported: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            imported.append(node.module)
    banned = ("corollary.engine", "corollary.api", "corollary.sockets")
    assert [m for m in imported if m.startswith(banned)] == []
