"""Step 9, U5: ``GET /api/news/social`` and Settings' StockTwits row.

Spec ``docs/superpowers/specs/2026-12-20-phase-3-step-9-social-consensus.md``,
*API*, *Testing -> U5*, and S5, S6, S7, S13, S14.

The store is seeded straight through the models (the U3 store's write API is
being revised in another worktree, and these tests must not lean on the
behaviour it is changing). Every seeded walk counts **one message in every
30-minute bucket** it covers, so every baseline is exact by hand: a session
runs at 1/30 of a mention per minute (13 per 390-minute day, 7 per half-day)
and an overnight at 2 an hour, and a uniform symbol's velocity is 1.00 in
both columns. A symbol whose shown session doubles reads 2.00.

Session boundaries come from the real NYSE calendar (``corollary.calendars``
through U2's :data:`NYSE_CALENDAR`); every instant below is written in ET and
converted, so no test hard-codes an open or a close.

The scheduler's record for the ``social_attention`` job is seeded through the
``scheduler_status`` dependency, and the unknown-symbol set through
``app.state.social_unknown_symbols`` -- the two things U4 writes that the
store does not hold (see :mod:`corollary.api.social`).
"""

import json
import logging
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, insert, text
from sqlalchemy.orm import Session

from corollary.api import schemas
from corollary.api import social as social_module
from corollary.api.deps import PositionUnderlyings, position_underlyings, scheduler_status
from corollary.api.routes.markets import UNIVERSE_SYMBOLS
from corollary.api.routes.news import request_now
from corollary.api.routes.settings import environment
from corollary.calendars import nyse_session_close, nyse_session_open, nyse_sessions_between
from corollary.data.news.social import overnight_window, session_window, sessions_before
from corollary.data.providers.stocktwits import Refused
from corollary.db.models import SocialBucket, SocialCoverage, SocialCursor
from corollary.engine.scheduler import EveryInterval, JobStatus
from corollary.logsetup import RedactingJsonFormatter

from .test_schema_contract import ts_interface_fields, ts_union_members, wire_fields

UTC = timezone.utc
ET = ZoneInfo("America/New_York")
BUCKET = timedelta(minutes=30)


def et(year: int, month: int, day: int, hour: int, minute: int = 0) -> datetime:
    """An ET wall-clock instant, as aware UTC."""
    return datetime(year, month, day, hour, minute, tzinfo=ET).astimezone(UTC)


#: Every seeded walk starts here: far enough back for 30 complete windows of
#: each kind within the 45 before any shown one.
WALK_START = datetime(2026, 9, 1, 0, 0, tzinfo=UTC)

MON = date(2026, 12, 7)
TUE = date(2026, 12, 8)
WED = date(2026, 12, 9)
THU = date(2026, 12, 10)
FRI = date(2026, 12, 11)
NEXT_MON = date(2026, 12, 14)

#: Tue 18:30 ET: Tuesday's close passed 2.5 hours ago, so Tuesday is both the
#: expected and (once counted) the shown session. The overnight in progress
#: (Tue close -> Wed open) is 15% elapsed, so the panel's overnight is the one
#: that ended at Tuesday's open.
EVENING = et(2026, 12, 8, 18, 30)
EVENING_FRONT = et(2026, 12, 8, 18, 20)

SOCIAL_JOB = "social_attention"


# --------------------------------------------------------------------------
# Seeding
# --------------------------------------------------------------------------


Counts = tuple[int, int, int]


def doubled(window_start: datetime, window_end: datetime, *, labelled: bool = False) -> Callable[[datetime], Counts | None]:
    """Two mentions per bucket inside ``[start, end)``; one bull and one bear if ``labelled``."""

    def override(bucket: datetime) -> Counts | None:
        if window_start <= bucket < window_end:
            return (2, 1, 1) if labelled else (2, 0, 0)
        return None

    return override


def tripled(window_start: datetime, window_end: datetime) -> Callable[[datetime], Counts | None]:
    def override(bucket: datetime) -> Counts | None:
        return (3, 0, 0) if window_start <= bucket < window_end else None

    return override


def seed(
    engine: Engine,
    ticker: str,
    intervals: Sequence[tuple[datetime, datetime]],
    *,
    more: bool = False,
    stalled_since: datetime | None = None,
    override: Callable[[datetime], Counts | None] | None = None,
) -> None:
    """One walk: its coverage intervals, one bucket per covered grid slot, its cursor.

    A bucket is written for every 30-minute grid start inside an interval and
    before its end (the walk's front), one mention each unless ``override``
    says otherwise. ``last_polled_at`` is the newest interval's end.
    """
    buckets: list[dict[str, Any]] = []
    next_id = 1
    for start, end in intervals:
        slot = start.replace(minute=start.minute - start.minute % 30, second=0, microsecond=0)
        if slot < start:
            slot += BUCKET
        while slot < end:
            counts = override(slot) if override is not None else None
            mentions, bullish, bearish = counts if counts is not None else (1, 0, 0)
            buckets.append(
                {
                    "ticker": ticker,
                    "bucket_start": slot,
                    "mentions": mentions,
                    "bullish": bullish,
                    "bearish": bearish,
                    "first_id": next_id,
                }
            )
            next_id += mentions
            slot += BUCKET
    with Session(engine) as session:
        if buckets:
            session.execute(insert(SocialBucket), buckets)
        for start, end in intervals:
            session.add(SocialCoverage(ticker=ticker, start_at=start, end_at=end))
        session.add(
            SocialCursor(
                ticker=ticker,
                last_id=max(next_id - 1, 1),
                more=more,
                last_polled_at=intervals[-1][1],
                no_progress=5 if stalled_since is not None else 0,
                stalled_since=stalled_since,
            )
        )
        session.commit()


def walk(engine: Engine, ticker: str, front: datetime, **kwargs: Any) -> None:
    """A walk from :data:`WALK_START` to ``front``, one interval."""
    seed(engine, ticker, [(WALK_START, front)], **kwargs)


def job(**fields: Any) -> JobStatus:
    """The ``social_attention`` record, healthy unless told otherwise."""
    base: dict[str, Any] = {
        "name": SOCIAL_JOB,
        "rule": "test",
        "schedule": "test",
        "cadence": EveryInterval(timedelta(seconds=20)),
        "next_run": None,
        "last_started": None,
        "last_success": None,
        "last_failure": None,
        "last_error_type": None,
        "runs": 1,
        "failures": 0,
    }
    base.update(fields)
    return JobStatus(**base)


class Holder:
    """What U4 hangs on ``app.state.social_unknown_symbols``."""

    def __init__(self, symbols: Iterable[str]) -> None:
        self._symbols = frozenset(symbols)

    def current(self) -> frozenset[str]:
        return self._symbols


ClientFactory = Callable[..., TestClient]


@pytest.fixture
def make_client(app: FastAPI) -> Iterator[ClientFactory]:
    clients: list[TestClient] = []

    def build(
        now: datetime,
        *,
        status: Mapping[str, JobStatus] | None = None,
        no_job: bool = False,
        unknown: Iterable[str] | None = None,
        positions: Iterable[str] | None = None,
    ) -> TestClient:
        records: Mapping[str, JobStatus] | None
        if no_job:
            records = None
        elif status is not None:
            records = status
        else:
            records = {SOCIAL_JOB: job(last_success=now - timedelta(seconds=10))}
        held = PositionUnderlyings()
        if positions is not None:
            held.replace(positions, at=now)
        app.dependency_overrides[request_now] = lambda: now
        app.dependency_overrides[scheduler_status] = lambda: records
        app.dependency_overrides[position_underlyings] = lambda: held
        app.dependency_overrides[environment] = lambda: {}
        client = TestClient(app)
        client.__enter__()
        clients.append(client)
        if unknown is not None:
            app.state.social_unknown_symbols = Holder(unknown)
        return client

    yield build
    for client in clients:
        client.__exit__(None, None, None)


def social(client: TestClient) -> dict[str, Any]:
    response = client.get("/api/news/social")
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def rows_of(body: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {row["ticker"]: row for row in body["rows"]}


def stocktwits_row(client: TestClient) -> dict[str, Any]:
    response = client.get("/api/settings/sources")
    assert response.status_code == 200, response.text
    body: list[dict[str, Any]] = response.json()
    return next(row for row in body if row["name"].startswith("StockTwits"))


def iso(instant: datetime) -> str:
    return instant.astimezone(UTC).isoformat().replace("+00:00", "Z")


def same_instant(served: str, expected: datetime) -> bool:
    parsed = datetime.fromisoformat(served.replace("Z", "+00:00"))
    return parsed.tzinfo is not None and parsed.utcoffset() == timedelta(0) and parsed == expected


def number(value: Any) -> Decimal:
    return Decimal(str(value))


def assert_window(served: dict[str, Any], start: datetime, end: datetime) -> None:
    assert same_instant(served["start"], start), (served["start"], start)
    assert same_instant(served["end"], end), (served["end"], end)


# --------------------------------------------------------------------------
# Populated, and what every field carries
# --------------------------------------------------------------------------


def test_populated_store_serves_both_velocities_and_their_baselines(
    make_client: ClientFactory, db_engine: Engine
) -> None:
    shown = session_window(TUE)
    walk(db_engine, "AAPL", EVENING_FRONT, override=doubled(shown.start, shown.end, labelled=True))
    walk(db_engine, "HD", EVENING_FRONT)
    client = make_client(EVENING)

    body = social(client)

    assert body["asOf"] == "2026-12-08"
    assert body["expectedAsOf"] == "2026-12-08"
    assert body["stale"] is False
    assert body["staleNote"] is None
    assert body["inSession"] is None
    assert body["refusedUntil"] is None
    assert body["baselineNeeds"] == 30
    assert body["baselineWindow"] == 45

    night = overnight_window(TUE)
    top = body["overnight"]
    assert_window(top, night.start, night.end)
    assert number(top["hours"]) == Decimal("17.5")
    assert top["afterSessionDate"] == "2026-12-07"
    assert top["inProgress"] is False

    rows = rows_of(body)
    aapl = rows["AAPL"]
    assert aapl["reasons"] == ["markets"]
    assert aapl["unknownSymbol"] is False
    assert same_instant(aapl["countedThrough"], EVENING_FRONT)
    assert aapl["today"] is None

    session = aapl["session"]
    assert_window(session, shown.start, shown.end)
    assert session["unit"] == "minute"
    assert number(session["length"]) == 390
    assert session["mentions"] == 26
    assert session["bullish"] == 13
    assert session["bearish"] == 13
    assert session["labeled"] == 26
    assert session["bullShare"] == 50
    assert session["status"] == "complete"
    assert session["incompleteReason"] is None
    assert session["baseline"] == {
        "complete": 30,
        "incomplete": 0,
        "forming": False,
        "perWindow": 13.0,
    }
    assert number(session["velocity"]) == Decimal("2.00")
    assert session["provisional"] is False

    overnight = aapl["overnight"]
    assert_window(overnight, night.start, night.end)
    assert overnight["unit"] == "hour"
    assert number(overnight["length"]) == Decimal("17.5")
    assert overnight["mentions"] == 35
    assert overnight["labeled"] == 0
    assert overnight["bullShare"] is None
    assert overnight["status"] == "complete"
    assert number(overnight["baseline"]["perWindow"]) == 35
    assert number(overnight["velocity"]) == Decimal("1.00")
    assert overnight["provisional"] is False

    hd = rows["HD"]
    assert number(hd["session"]["velocity"]) == Decimal("1.00")
    assert hd["session"]["bullShare"] is None
    assert number(hd["overnight"]["velocity"]) == Decimal("1.00")


def test_the_social_set_is_the_markets_universe_plus_paper_position_underlyings(
    make_client: ClientFactory,
) -> None:
    """S1: 26 Markets names plus held underlyings, each with its reasons, no MARKET."""
    client = make_client(EVENING, positions=["HD", "ZM", "GME.WS"])

    rows = rows_of(social(client))

    assert set(rows) == set(UNIVERSE_SYMBOLS) | {"ZM"}
    assert rows["HD"]["reasons"] == ["markets", "position"]
    assert rows["ZM"]["reasons"] == ["position"]
    assert rows["AAPL"]["reasons"] == ["markets"]


def test_a_forming_session_and_overnight_say_how_far_along_and_print_no_velocity(
    make_client: ClientFactory, db_engine: Engine
) -> None:
    start = datetime(2026, 11, 20, 0, 0, tzinfo=UTC)
    seed(db_engine, "NVDA", [(start, EVENING_FRONT)])
    client = make_client(EVENING)

    nvda = rows_of(social(client))["NVDA"]

    # Sessions from the walk's start up to the shown one, all complete.
    sessions = len(nyse_sessions_between(date(2026, 11, 20), MON))
    session = nvda["session"]
    assert session["status"] == "complete"
    assert session["baseline"] == {
        "complete": sessions,
        "incomplete": 0,
        "forming": True,
        "perWindow": None,
    }
    assert session["velocity"] is None
    # The overnight before the 20th began before the walk: started late, and
    # counted as one incomplete; the rest are complete.
    overnight = nvda["overnight"]
    assert overnight["status"] == "complete"
    assert overnight["baseline"]["complete"] == sessions - 1
    assert overnight["baseline"]["incomplete"] == 1
    assert overnight["baseline"]["forming"] is True
    assert overnight["baseline"]["perWindow"] is None
    assert overnight["velocity"] is None


def test_an_empty_store_answers_200_with_every_row_and_no_session(
    make_client: ClientFactory,
) -> None:
    client = make_client(EVENING)

    body = social(client)

    assert body["asOf"] is None
    assert body["expectedAsOf"] == "2026-12-08"
    # Nothing was ever counted, so nothing is overdue.
    assert body["stale"] is False
    assert body["staleNote"] is None
    night = overnight_window(TUE)
    assert_window(body["overnight"], night.start, night.end)
    assert len(body["rows"]) == len(UNIVERSE_SYMBOLS)
    for row in body["rows"]:
        assert row["session"] is None
        assert row["countedThrough"] is None
        assert row["today"] is None
        overnight = row["overnight"]
        assert_window(overnight, night.start, night.end)
        assert overnight["status"] == "incomplete"
        assert overnight["incompleteReason"] == "started_late"
        assert overnight["velocity"] is None
        assert overnight["mentions"] == 0


def test_an_unknown_symbol_is_flagged_on_its_row(
    make_client: ClientFactory, db_engine: Engine
) -> None:
    walk(db_engine, "HD", EVENING_FRONT)
    client = make_client(EVENING, unknown=["RBRK"])

    rows = rows_of(social(client))

    assert rows["RBRK"]["unknownSymbol"] is True
    assert rows["RBRK"]["countedThrough"] is None
    assert rows["HD"]["unknownSymbol"] is False
    assert all(row["unknownSymbol"] is False for ticker, row in rows.items() if ticker != "RBRK")


# --------------------------------------------------------------------------
# Overnight states
# --------------------------------------------------------------------------


#: Wed 08:00 ET: the Tue close -> Wed open overnight is past 90% (07:45 ET).
MORNING = et(2026, 12, 9, 8, 0)


def test_a_caught_up_walk_prints_a_provisional_overnight_at_its_rate_so_far(
    make_client: ClientFactory, db_engine: Engine
) -> None:
    # Exactly 30 minutes behind: printed (inclusive).
    walk(db_engine, "HD", MORNING - timedelta(minutes=30))
    client = make_client(MORNING)

    body = social(client)

    night = overnight_window(WED)
    assert body["overnight"]["inProgress"] is True
    assert_window(body["overnight"], night.start, night.end)
    assert body["overnight"]["afterSessionDate"] == "2026-12-08"
    hd = rows_of(body)["HD"]["overnight"]
    assert_window(hd, night.start, night.end)
    assert hd["status"] == "counting"
    assert hd["provisional"] is True
    # 31 buckets over the 15.5 hours counted: 2 an hour, the baseline's rate.
    assert hd["mentions"] == 31
    assert number(hd["velocity"]) == Decimal("1.00")
    assert number(hd["baseline"]["perWindow"]) == 31


def test_a_draining_walk_counts_with_no_number(
    make_client: ClientFactory, db_engine: Engine
) -> None:
    walk(db_engine, "HD", MORNING - timedelta(minutes=10))
    front = et(2026, 12, 9, 2, 0)
    walk(db_engine, "AAPL", front, more=True)
    client = make_client(MORNING)

    rows = rows_of(social(client))

    aapl = rows["AAPL"]
    assert same_instant(aapl["countedThrough"], front)
    assert aapl["overnight"]["status"] == "counting"
    assert aapl["overnight"]["velocity"] is None
    assert aapl["overnight"]["provisional"] is False
    assert aapl["overnight"]["incompleteReason"] is None
    # The session it already passed is still its own, with its velocity.
    assert aapl["session"]["status"] == "complete"
    assert number(aapl["session"]["velocity"]) == Decimal("1.00")


def test_in_session_today_is_served_as_counts_with_no_velocity(
    make_client: ClientFactory, db_engine: Engine
) -> None:
    now = et(2026, 12, 9, 11, 0)
    front = et(2026, 12, 9, 10, 55)
    walk(db_engine, "HD", front)
    client = make_client(now)

    body = social(client)

    assert body["inSession"] == "2026-12-09"
    assert body["asOf"] == "2026-12-08"
    night = overnight_window(WED)
    assert_window(body["overnight"], night.start, night.end)
    assert body["overnight"]["inProgress"] is False
    hd = rows_of(body)["HD"]
    today = hd["today"]
    assert today["date"] == "2026-12-09"
    # 09:30, 10:00 and 10:30 buckets.
    assert today["mentions"] == 3
    assert today["bullish"] == 0
    assert today["bearish"] == 0
    assert today["labeled"] == 0
    assert today["status"] == "counting"
    assert same_instant(today["countedThrough"], front)
    assert "velocity" not in today
    assert hd["session"]["status"] == "complete"
    assert hd["overnight"]["status"] == "complete"


# --------------------------------------------------------------------------
# Stale and refused
# --------------------------------------------------------------------------


def test_stale_when_the_newest_complete_session_is_behind_the_expected_one(
    make_client: ClientFactory, db_engine: Engine
) -> None:
    walk(db_engine, "HD", et(2026, 12, 8, 17, 0))
    client = make_client(et(2026, 12, 10, 19, 0))

    body = social(client)

    assert body["asOf"] == "2026-12-08"
    assert body["expectedAsOf"] == "2026-12-10"
    assert body["stale"] is True
    note = body["staleNote"]
    assert note is not None
    assert "Dec 8" in note and "Dec 10" in note


def test_the_expected_session_turns_over_two_hours_after_the_close(
    make_client: ClientFactory, db_engine: Engine
) -> None:
    close = nyse_session_close(WED)
    assert close is not None
    walk(db_engine, "HD", et(2026, 12, 8, 17, 0))

    client = make_client(close + timedelta(hours=2) - timedelta(seconds=1))
    before = social(client)
    client.app.dependency_overrides[request_now] = lambda: close + timedelta(hours=2)  # type: ignore[attr-defined]
    at = social(client)

    assert before["expectedAsOf"] == "2026-12-08"
    assert before["stale"] is False
    assert at["expectedAsOf"] == "2026-12-09"
    assert at["stale"] is True


def test_no_session_complete_after_a_walk_that_could_have_completed_one_is_stale(
    make_client: ClientFactory, db_engine: Engine
) -> None:
    # Began before Tuesday's open, never reached its close.
    seed(db_engine, "HD", [(et(2026, 12, 8, 6, 0), et(2026, 12, 8, 11, 0))])
    client = make_client(et(2026, 12, 10, 19, 0))

    body = social(client)

    assert body["asOf"] is None
    assert body["stale"] is True
    assert body["staleNote"] is not None
    assert "Dec 10" in body["staleNote"]


def test_a_refusal_serves_when_counts_resume(
    make_client: ClientFactory, db_engine: Engine
) -> None:
    walk(db_engine, "HD", EVENING_FRONT)
    resume = EVENING + timedelta(minutes=14)
    status = {
        SOCIAL_JOB: job(
            last_success=EVENING - timedelta(minutes=3),
            last_failure=EVENING - timedelta(minutes=1),
            last_error_type=Refused.__name__,
            failures=1,
            next_run=resume,
        )
    }
    client = make_client(EVENING, status=status)

    body = social(client)

    assert same_instant(body["refusedUntil"], resume)
    # The rows still serve what is stored: a refusal only delays.
    assert number(rows_of(body)["HD"]["session"]["velocity"]) == Decimal("1.00")


@pytest.mark.parametrize(
    "fields",
    [
        # The pause is over: the next slot is not in the future.
        {"next_run": EVENING - timedelta(seconds=1), "last_error_type": "Refused"},
        # A different failure is not a refusal.
        {"next_run": EVENING + timedelta(minutes=14), "last_error_type": "TransportFailed"},
    ],
)
def test_no_refusal_is_served_when_there_is_none(
    make_client: ClientFactory, fields: dict[str, Any]
) -> None:
    status = {
        SOCIAL_JOB: job(
            last_success=EVENING - timedelta(minutes=3),
            last_failure=EVENING - timedelta(minutes=1),
            failures=1,
            **fields,
        )
    }
    client = make_client(EVENING, status=status)

    assert social(client)["refusedUntil"] is None


def test_a_refusal_followed_by_a_success_is_over(
    make_client: ClientFactory,
) -> None:
    status = {
        SOCIAL_JOB: job(
            last_failure=EVENING - timedelta(minutes=3),
            last_success=EVENING - timedelta(minutes=1),
            last_error_type=Refused.__name__,
            failures=1,
            next_run=EVENING + timedelta(minutes=14),
        )
    }
    client = make_client(EVENING, status=status)

    assert social(client)["refusedUntil"] is None


def test_a_skip_at_the_resume_slot_ends_the_refusal(
    make_client: ClientFactory, db_engine: Engine
) -> None:
    """U4's false positive: a skip does not clear ``failing``, so the refusal
    must be the job's *latest* outcome -- later than any success or skip."""
    walk(db_engine, "HD", EVENING_FRONT)
    status = {
        SOCIAL_JOB: job(
            last_success=EVENING - timedelta(minutes=30),
            last_failure=EVENING - timedelta(minutes=16),
            last_error_type=Refused.__name__,
            failures=1,
            # The resume slot found nothing to poll and skipped ...
            last_skipped=EVENING - timedelta(minutes=1),
            last_skip_reason="nothing to poll",
            skips=1,
            # ... and the next slot is an ordinary one, a minute on.
            next_run=EVENING + timedelta(minutes=1),
        )
    }
    client = make_client(EVENING, status=status)

    assert social(client)["refusedUntil"] is None
    assert "refused" not in stocktwits_row(client)["detail"].lower()


# --------------------------------------------------------------------------
# Pinning (S7)
# --------------------------------------------------------------------------


def test_every_row_is_pinned_to_the_panel_windows_whatever_its_status(
    make_client: ClientFactory, db_engine: Engine
) -> None:
    walk(db_engine, "AAPL", EVENING_FRONT)
    # Draining before Tuesday's close: counting.
    walk(db_engine, "TSLA", et(2026, 12, 8, 11, 0), more=True)
    # Forming.
    seed(db_engine, "NVDA", [(datetime(2026, 11, 20, tzinfo=UTC), EVENING_FRONT)])
    # A gap over Tuesday's session.
    seed(
        db_engine,
        "HD",
        [(WALK_START, et(2026, 12, 8, 10, 0)), (et(2026, 12, 8, 15, 0), EVENING_FRONT)],
    )
    client = make_client(EVENING)

    body = social(client)

    shown = session_window(TUE)
    night = overnight_window(TUE)
    statuses: set[str] = set()
    for row in body["rows"]:
        assert_window(row["session"], shown.start, shown.end)
        assert_window(row["overnight"], night.start, night.end)
        assert number(row["overnight"]["length"]) == number(body["overnight"]["hours"])
        statuses.add(row["session"]["status"])
    assert statuses == {"complete", "counting", "incomplete"}


def test_the_overnight_is_one_window_served_once(
    make_client: ClientFactory, db_engine: Engine
) -> None:
    walk(db_engine, "HD", MORNING - timedelta(minutes=10))
    walk(db_engine, "AAPL", et(2026, 12, 8, 20, 0), more=True)
    client = make_client(MORNING)

    body = social(client)

    top = body["overnight"]
    edges = {
        (row["overnight"]["start"], row["overnight"]["end"], number(row["overnight"]["length"]))
        for row in body["rows"]
    }
    assert edges == {(top["start"], top["end"], number(top["hours"]))}
    assert {row["overnight"]["unit"] for row in body["rows"]} == {"hour"}


#: Monday 08:10 ET after a weekend: the 65.5-hour Fri close -> Mon open
#: overnight is past 90% (about 03:00 ET), so it is the panel's, in progress.
MONDAY_MORNING = et(2026, 12, 14, 8, 10)
SATURDAY_FRONT = et(2026, 12, 12, 9, 58)


def test_the_monday_mixed_case(make_client: ClientFactory, db_engine: Engine) -> None:
    """HD caught up and provisional beside AAPL still draining, under one weekend window."""
    walk(db_engine, "HD", MONDAY_MORNING - timedelta(minutes=10))
    walk(db_engine, "AAPL", SATURDAY_FRONT, more=True)
    client = make_client(MONDAY_MORNING)

    body = social(client)

    weekend = overnight_window(NEXT_MON)
    thursday_night = overnight_window(FRI)
    top = body["overnight"]
    assert_window(top, weekend.start, weekend.end)
    assert number(top["hours"]) == Decimal("65.5")
    assert top["afterSessionDate"] == "2026-12-11"
    assert top["inProgress"] is True
    assert body["asOf"] == "2026-12-11"

    rows = rows_of(body)
    hd = rows["HD"]["overnight"]
    assert_window(hd, weekend.start, weekend.end)
    assert hd["status"] == "counting"
    assert hd["provisional"] is True
    # 128 buckets over the 64 hours counted: 2 an hour.
    assert number(hd["velocity"]) == Decimal("1.00")

    aapl = rows["AAPL"]
    assert_window(aapl["overnight"], weekend.start, weekend.end)
    assert aapl["overnight"]["status"] == "counting"
    assert aapl["overnight"]["velocity"] is None
    assert aapl["overnight"]["provisional"] is False
    assert same_instant(aapl["countedThrough"], SATURDAY_FRONT)
    # No Thursday-night figure anywhere on AAPL's row.
    served = repr(aapl)
    assert iso(thursday_night.start) not in served
    assert not same_instant(aapl["overnight"]["start"], thursday_night.start)
    # Both rows show the panel's session, Friday, complete.
    friday = session_window(FRI)
    for ticker in ("HD", "AAPL"):
        assert_window(rows[ticker]["session"], friday.start, friday.end)
        assert rows[ticker]["session"]["status"] == "complete"


def test_a_gap_row_shows_the_gap_and_never_its_older_complete_session(
    make_client: ClientFactory, db_engine: Engine
) -> None:
    walk(db_engine, "AAPL", EVENING_FRONT)
    seed(
        db_engine,
        "HD",
        [(WALK_START, et(2026, 12, 8, 10, 0)), (et(2026, 12, 8, 15, 0), EVENING_FRONT)],
    )
    client = make_client(EVENING)

    hd = rows_of(social(client))["HD"]["session"]

    shown = session_window(TUE)
    assert_window(hd, shown.start, shown.end)
    assert hd["status"] == "incomplete"
    assert hd["incompleteReason"] == "gap"
    assert hd["velocity"] is None
    assert hd["provisional"] is False


def test_a_stalled_row_is_stalled_in_both_windows_past_its_front(
    make_client: ClientFactory, db_engine: Engine
) -> None:
    walk(db_engine, "AAPL", EVENING_FRONT)
    front = et(2026, 12, 8, 9, 12)
    walk(db_engine, "HD", front, more=True, stalled_since=et(2026, 12, 8, 10, 30))
    client = make_client(EVENING)

    hd = rows_of(social(client))["HD"]

    assert same_instant(hd["countedThrough"], front)
    for window in ("session", "overnight"):
        assert hd[window]["status"] == "incomplete"
        assert hd[window]["incompleteReason"] == "stalled"
        assert hd[window]["velocity"] is None
    # No stall-time field: the row's front is what the panel words it from.
    assert set(hd) == {"ticker", "reasons", "unknownSymbol", "session", "overnight", "today", "countedThrough"}


# --------------------------------------------------------------------------
# Server order
# --------------------------------------------------------------------------


def test_rows_come_back_in_the_server_order(
    make_client: ClientFactory, db_engine: Engine
) -> None:
    shown = session_window(TUE)
    walk(db_engine, "MSFT", EVENING_FRONT, override=tripled(shown.start, shown.end))
    walk(db_engine, "AAPL", EVENING_FRONT, override=doubled(shown.start, shown.end))
    walk(db_engine, "HD", EVENING_FRONT)
    walk(db_engine, "COST", EVENING_FRONT)
    # Formed baselines with no velocity: counting, and stalled.
    walk(db_engine, "TSLA", et(2026, 12, 8, 11, 0), more=True)
    walk(db_engine, "JPM", et(2026, 12, 8, 9, 12), stalled_since=et(2026, 12, 8, 10, 30))
    client = make_client(EVENING)

    tickers = [row["ticker"] for row in social(client)["rows"]]

    velocity = ["MSFT", "AAPL", "COST", "HD"]
    no_number = ["JPM", "TSLA"]
    forming = sorted(set(UNIVERSE_SYMBOLS) - set(velocity) - set(no_number))
    assert tickers == velocity + forming + no_number


# --------------------------------------------------------------------------
# Nothing but numbers, and no history
# --------------------------------------------------------------------------


def _keys(value: Any) -> set[str]:
    found: set[str] = set()
    if isinstance(value, dict):
        for key, inner in value.items():
            found.add(key)
            found |= _keys(inner)
    elif isinstance(value, list):
        for inner in value:
            found |= _keys(inner)
    return found


def test_no_message_text_is_served(make_client: ClientFactory, db_engine: Engine) -> None:
    walk(db_engine, "HD", EVENING_FRONT)
    client = make_client(EVENING)

    keys = _keys(social(client))

    for word in ("body", "text", "message", "messages", "content", "user", "username", "id"):
        assert word not in keys


def test_no_route_serves_a_social_history(make_client: ClientFactory) -> None:
    client = make_client(EVENING)
    app = client.app
    assert isinstance(app, FastAPI)
    paths: dict[str, dict[str, Any]] = app.openapi()["paths"]

    social_routes = {
        path
        for path in paths
        if any(word in path.lower() for word in ("social", "stocktwits", "attention"))
    }
    assert social_routes == {"/api/news/social"}
    assert set(paths["/api/news/social"]) == {"get"}
    assert not paths["/api/news/social"]["get"].get("parameters")


# --------------------------------------------------------------------------
# The contract against types.ts
# --------------------------------------------------------------------------


SOCIAL_INTERFACES = {
    "SocialAttention": schemas.SocialAttention,
    "SocialRow": schemas.SocialRow,
    "SocialWindow": schemas.SocialWindow,
    "SocialBaseline": schemas.SocialBaseline,
    "SocialOvernight": schemas.SocialOvernight,
    "SocialToday": schemas.SocialToday,
}

SOCIAL_UNIONS = {
    "SocialWindowStatus": schemas.SocialWindowStatus,
    "SocialIncompleteReason": schemas.SocialIncompleteReason,
    "SocialWindowUnit": schemas.SocialWindowUnit,
    "SocialReason": schemas.SocialReason,
}


@pytest.mark.parametrize("name", sorted(SOCIAL_INTERFACES))
def test_types_ts_declares_exactly_what_the_route_serves(name: str) -> None:
    assert ts_interface_fields(name) == wire_fields(SOCIAL_INTERFACES[name])


@pytest.mark.parametrize("name", sorted(SOCIAL_UNIONS))
def test_types_ts_unions_match(name: str) -> None:
    from typing import get_args

    assert ts_union_members(name) == frozenset(get_args(SOCIAL_UNIONS[name]))


def test_the_api_block_shape_and_nothing_more() -> None:
    """The spec's *API* block, field for field: no field added."""
    assert wire_fields(schemas.SocialAttention) == {
        "asOf", "expectedAsOf", "stale", "staleNote", "overnight", "inSession",
        "refusedUntil", "baselineNeeds", "baselineWindow", "rows",
    }
    assert wire_fields(schemas.SocialOvernight) == {
        "start", "end", "hours", "afterSessionDate", "inProgress",
    }
    assert wire_fields(schemas.SocialRow) == {
        "ticker", "reasons", "unknownSymbol", "session", "overnight", "today", "countedThrough",
    }
    assert wire_fields(schemas.SocialToday) == {
        "date", "mentions", "bullish", "bearish", "labeled", "countedThrough", "status",
    }
    assert wire_fields(schemas.SocialWindow) == {
        "start", "end", "unit", "length", "mentions", "bullish", "bearish", "labeled",
        "bullShare", "status", "incompleteReason", "baseline", "velocity", "provisional",
    }
    assert wire_fields(schemas.SocialBaseline) == {"complete", "incomplete", "forming", "perWindow"}


# --------------------------------------------------------------------------
# Settings: the StockTwits row
# --------------------------------------------------------------------------


def test_stocktwits_is_disconnected_before_the_first_request(
    make_client: ClientFactory,
) -> None:
    client = make_client(EVENING, status={SOCIAL_JOB: job(runs=0)})

    row = stocktwits_row(client)

    assert row["status"] == "disconnected"
    assert "first request" in row["detail"]


def test_stocktwits_is_disconnected_with_no_job_and_nothing_counted(
    make_client: ClientFactory,
) -> None:
    client = make_client(EVENING, no_job=True)

    row = stocktwits_row(client)

    assert row["status"] == "disconnected"
    assert "social_attention" in row["detail"]


def test_stocktwits_is_connected_once_a_window_has_completed(
    make_client: ClientFactory, db_engine: Engine
) -> None:
    walk(db_engine, "HD", EVENING_FRONT)
    walk(db_engine, "AAPL", EVENING_FRONT)
    client = make_client(EVENING)

    row = stocktwits_row(client)

    assert row["status"] == "connected"
    assert "Dec 8" in row["detail"]
    assert "sample data" not in row["detail"].lower()


def test_stocktwits_is_degraded_while_a_walk_is_stalled(
    make_client: ClientFactory, db_engine: Engine
) -> None:
    walk(db_engine, "AAPL", EVENING_FRONT)
    walk(db_engine, "HD", et(2026, 12, 8, 9, 12), stalled_since=et(2026, 12, 8, 10, 30))
    client = make_client(EVENING)

    row = stocktwits_row(client)

    assert row["status"] == "degraded"
    assert "HD" in row["detail"]
    assert "stalled" in row["detail"]
    assert "09:12" in row["detail"]


def test_stocktwits_is_degraded_while_refused_and_says_when_counts_resume(
    make_client: ClientFactory, db_engine: Engine
) -> None:
    walk(db_engine, "HD", EVENING_FRONT)
    status = {
        SOCIAL_JOB: job(
            last_success=et(2026, 12, 8, 18, 0),
            last_failure=et(2026, 12, 8, 18, 5),
            last_error_type=Refused.__name__,
            failures=3,
            next_run=et(2026, 12, 8, 20, 5),
        )
    }
    client = make_client(EVENING, status=status)

    row = stocktwits_row(client)

    assert row["status"] == "degraded"
    # The job status records only the latest refusal, not when the pause
    # began, and the detail says which it is.
    assert "last refused a request at 18:05 ET" in row["detail"]
    assert "counts resume by 20:05" in row["detail"]


def test_a_refusal_past_its_retry_time_still_reads_as_a_refusal(
    make_client: ClientFactory, db_engine: Engine
) -> None:
    """The latest outcome is a refusal whose retry slot has passed, with no
    newer outcome yet: still a refusal, with no future resume time, and never
    worded as a failed run."""
    walk(db_engine, "HD", EVENING_FRONT)
    status = {
        SOCIAL_JOB: job(
            last_success=et(2026, 12, 8, 17, 50),
            last_failure=et(2026, 12, 8, 18, 5),
            last_error_type=Refused.__name__,
            failures=1,
            next_run=et(2026, 12, 8, 18, 20),
        )
    }
    client = make_client(EVENING, status=status)

    assert social(client)["refusedUntil"] is None
    row = stocktwits_row(client)
    assert row["status"] == "degraded"
    assert "StockTwits last refused a request at 18:05 ET; the job retries on its next run." in row["detail"]
    assert "resume by" not in row["detail"]
    assert "latest run failed" not in row["detail"]


@pytest.mark.parametrize("next_run", [None, et(2026, 12, 8, 20, 5)])
def test_a_stopped_job_whose_last_outcome_was_a_refusal_promises_no_retry(
    make_client: ClientFactory, db_engine: Engine, next_run: datetime | None
) -> None:
    """Stopped means no further run, so no retry and no resume time are promised;
    the refusal is still stated as a fact."""
    walk(db_engine, "HD", EVENING_FRONT)
    status = {
        SOCIAL_JOB: job(
            last_success=et(2026, 12, 8, 17, 50),
            last_failure=et(2026, 12, 8, 18, 5),
            last_error_type=Refused.__name__,
            failures=1,
            stopped=True,
            next_run=next_run,
        )
    }
    client = make_client(EVENING, status=status)

    row = stocktwits_row(client)

    assert row["status"] == "degraded"
    assert "will not run again until the app restarts" in row["detail"]
    assert "StockTwits last refused a request at 18:05 ET." in row["detail"]
    assert "retries" not in row["detail"]
    assert "resume by" not in row["detail"]


def test_stocktwits_is_degraded_while_stale(
    make_client: ClientFactory, db_engine: Engine
) -> None:
    walk(db_engine, "HD", et(2026, 12, 8, 17, 0))
    client = make_client(et(2026, 12, 10, 19, 0))

    row = stocktwits_row(client)

    assert row["status"] == "degraded"
    assert "Dec 10" in row["detail"]


def test_stocktwits_is_degraded_while_draining_past_the_open(
    make_client: ClientFactory, db_engine: Engine
) -> None:
    now = et(2026, 12, 9, 10, 0)
    walk(db_engine, "HD", now - timedelta(minutes=2))
    walk(db_engine, "AAPL", et(2026, 12, 9, 6, 0), more=True)
    client = make_client(now)

    row = stocktwits_row(client)

    assert row["status"] == "degraded"
    assert "AAPL" in row["detail"]
    assert "HD" not in row["detail"]


def test_a_walk_behind_before_the_open_is_not_degraded(
    make_client: ClientFactory, db_engine: Engine
) -> None:
    """The morning drain is ordinary; only draining *past the open* degrades."""
    walk(db_engine, "HD", MORNING - timedelta(minutes=2))
    walk(db_engine, "AAPL", et(2026, 12, 9, 6, 0), more=True)
    client = make_client(MORNING)

    assert stocktwits_row(client)["status"] == "connected"


def test_stored_counts_with_no_job_are_not_connected(
    make_client: ClientFactory, db_engine: Engine
) -> None:
    walk(db_engine, "HD", EVENING_FRONT)
    client = make_client(EVENING, no_job=True)

    row = stocktwits_row(client)

    assert row["status"] == "degraded"
    assert "social_attention" in row["detail"]


def test_finnhub_without_a_key_names_what_it_serves(
    make_client: ClientFactory,
) -> None:
    client = make_client(EVENING)
    body: list[dict[str, Any]] = client.get("/api/settings/sources").json()

    finnhub = next(row for row in body if row["name"].startswith("Finnhub"))

    assert finnhub["status"] == "disconnected"
    detail = finnhub["detail"]
    assert "FINNHUB_API_KEY not set" in detail
    for served in ("news", "earnings calendar"):
        assert served in detail.lower()
    # Nothing reads consensus in this tree; U9 adds it with its job and route.
    assert "consensus" not in detail.lower()
    assert "later step" not in detail.lower()


# --------------------------------------------------------------------------
# Settings: failures that must not read as connected
# --------------------------------------------------------------------------


def test_a_social_read_failure_degrades_only_the_stocktwits_row(
    make_client: ClientFactory, db_engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    with db_engine.begin() as connection:
        connection.execute(text("DROP TABLE social_bucket"))
    client = make_client(EVENING)

    with caplog.at_level(logging.ERROR, logger="corollary.api.routes.settings"):
        response = client.get("/api/settings/sources")

    assert response.status_code == 200, response.text
    body: list[dict[str, Any]] = response.json()
    names = [row["name"] for row in body]
    assert any(name.startswith("Alpaca") for name in names)
    assert any(name.startswith("Finnhub") for name in names)
    assert any(name.startswith("FRED") for name in names)
    row = next(row for row in body if row["name"].startswith("StockTwits"))
    assert row["status"] == "degraded"
    assert "could not be read" in row["detail"]
    assert "OperationalError" in row["detail"]
    # Logged with its rule, inputs and error type -- never the error's text.
    [record] = [r for r in caplog.records if getattr(r, "event", None) == "social_source_read_failed"]
    assert record.levelno == logging.ERROR
    assert getattr(record, "error_type") == "OperationalError"
    assert getattr(record, "rule")
    assert getattr(record, "inputs")
    # The traceback is logged, so a fault on this path has a file and line;
    # RedactingJsonFormatter scrubs each of its lines (rule 6).
    assert record.exc_info is not None
    rendered = json.loads(RedactingJsonFormatter().format(record))
    assert rendered["exc_type"].endswith("OperationalError")
    assert any("social" in each for each in rendered["exc_traceback"])
    # The response carries the error type and never the exception's text.
    assert "no such table" not in response.text
    assert "social_bucket" not in response.text


class RaisingPublisher:
    """A U4 unknown-symbol publisher whose ``current()`` raises."""

    def current(self) -> frozenset[str]:
        raise RuntimeError("publisher broke")


def test_a_failing_unknown_symbol_publisher_degrades_only_the_stocktwits_row(
    make_client: ClientFactory, db_engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    walk(db_engine, "HD", EVENING_FRONT)
    client = make_client(EVENING)
    app = client.app
    assert isinstance(app, FastAPI)
    app.state.social_unknown_symbols = RaisingPublisher()

    with caplog.at_level(logging.ERROR, logger="corollary.api.routes.settings"):
        response = client.get("/api/settings/sources")

    assert response.status_code == 200, response.text
    body: list[dict[str, Any]] = response.json()
    names = [row["name"] for row in body]
    for source in ("Alpaca", "Finnhub", "FRED"):
        assert any(name.startswith(source) for name in names), source
    row = next(row for row in body if row["name"].startswith("StockTwits"))
    assert row["status"] == "degraded"
    assert "RuntimeError" in row["detail"]
    assert "publisher broke" not in response.text
    [record] = [r for r in caplog.records if getattr(r, "event", None) == "social_source_read_failed"]
    assert getattr(record, "error_type") == "RuntimeError"
    assert record.exc_info is not None


def test_a_stopped_job_is_degraded(make_client: ClientFactory, db_engine: Engine) -> None:
    walk(db_engine, "HD", EVENING_FRONT)
    status = {SOCIAL_JOB: job(last_success=EVENING - timedelta(minutes=5), stopped=True)}
    client = make_client(EVENING, status=status)

    row = stocktwits_row(client)

    assert row["status"] == "degraded"
    assert "stopped" in row["detail"]


def test_a_job_whose_latest_outcome_is_a_failure_is_degraded(
    make_client: ClientFactory, db_engine: Engine
) -> None:
    walk(db_engine, "HD", EVENING_FRONT)
    status = {
        SOCIAL_JOB: job(
            last_success=et(2026, 12, 8, 18, 0),
            last_failure=et(2026, 12, 8, 18, 25),
            last_error_type="TransportFailed",
            failures=7,
            next_run=EVENING + timedelta(seconds=20),
        )
    }
    client = make_client(EVENING, status=status)

    row = stocktwits_row(client)

    assert row["status"] == "degraded"
    assert "TransportFailed" in row["detail"]
    assert "18:25 ET" in row["detail"]
    assert "since its last success at 18:00 ET" in row["detail"]
    assert "refused" not in row["detail"].lower()


def test_a_failure_that_never_succeeded_says_so(
    make_client: ClientFactory,
) -> None:
    status = {
        SOCIAL_JOB: job(
            runs=0,
            last_failure=et(2026, 12, 8, 18, 25),
            last_error_type="ShapeError",
            failures=2,
        )
    }
    client = make_client(EVENING, status=status)

    row = stocktwits_row(client)

    assert row["status"] == "degraded"
    assert "ShapeError" in row["detail"]
    assert "no run has succeeded" in row["detail"]


@pytest.mark.parametrize("later", ["last_success", "last_skipped"])
def test_a_failure_followed_by_another_outcome_is_over(
    make_client: ClientFactory, db_engine: Engine, later: str
) -> None:
    walk(db_engine, "HD", EVENING_FRONT)
    status = {
        SOCIAL_JOB: job(
            last_failure=et(2026, 12, 8, 18, 25),
            last_error_type="TransportFailed",
            failures=1,
            **{later: et(2026, 12, 8, 18, 26)},
        )
    }
    client = make_client(EVENING, status=status)

    assert stocktwits_row(client)["status"] == "connected"


def test_an_unknown_symbol_is_not_called_stalled_or_catching_up(
    make_client: ClientFactory, db_engine: Engine
) -> None:
    now = et(2026, 12, 9, 10, 0)
    walk(db_engine, "HD", now - timedelta(minutes=2))
    walk(db_engine, "RBRK", et(2026, 12, 9, 6, 0), more=True)
    walk(db_engine, "ARM", et(2026, 12, 9, 6, 0), stalled_since=et(2026, 12, 9, 7, 0))
    client = make_client(now, unknown=["RBRK", "ARM"])

    row = stocktwits_row(client)

    assert row["status"] == "connected"
    assert "RBRK" not in row["detail"]
    assert "ARM" not in row["detail"]


# --------------------------------------------------------------------------
# The rows bound: every row a baseline reads is loaded, or the read fails
# --------------------------------------------------------------------------
#
# U2 reads a missing bucket inside a complete window as a real zero, so a
# ``rows_from`` that is too late lowers the baseline and inflates every
# velocity with no error. Two tests: one where the *oldest* window of the 45
# carries weight (the 15 newest are lost to a gap, so the mean is the oldest
# 30), with the oldest overnight spanning Labor Day; one proving the read
# refuses a bound that misses a single bucket.

#: The first session after Labor Day (Mon 2026-09-07): its overnight runs from
#: Friday's close across the holiday.
AFTER_LABOR_DAY = date(2026, 9, 8)


def _oldest_window_weighs() -> tuple[date, datetime]:
    """Seed nothing; return the shown session and an evening after it.

    The shown session ``D`` is the one whose 45-session span starts at
    :data:`AFTER_LABOR_DAY`, from the calendar.
    """
    shown = nyse_sessions_between(AFTER_LABOR_DAY, date(2026, 12, 31))[45]
    assert sessions_before(shown, 45)[0] == AFTER_LABOR_DAY
    close = nyse_session_close(shown)
    assert close is not None
    return shown, close + timedelta(hours=2, minutes=30)


def _seed_oldest_thirty(engine: Engine, shown: date, now: datetime) -> None:
    span = sessions_before(shown, 45)
    first_close = nyse_session_close(span[29])
    last_close = nyse_session_close(span[44])
    assert first_close is not None and last_close is not None
    # Complete through the 30th session of the span, a gap over the newest 15,
    # then complete again from the close before the shown session's overnight.
    seed(engine, "HD", [(WALK_START, first_close), (last_close, now - timedelta(minutes=10))])


def test_the_oldest_baseline_window_is_loaded_across_the_holiday_break(
    make_client: ClientFactory, db_engine: Engine
) -> None:
    shown, now = _oldest_window_weighs()
    _seed_oldest_thirty(db_engine, shown, now)
    client = make_client(now)

    body = social(client)

    assert body["asOf"] == shown.isoformat()
    hd = rows_of(body)["HD"]
    for window in ("session", "overnight"):
        assert hd[window]["status"] == "complete"
        assert hd[window]["baseline"]["complete"] == 30
        assert hd[window]["baseline"]["incomplete"] == 15
        # Uniform counts: exactly 1.00 only if the Labor Day overnight's rows
        # were loaded. Missing, they read as zeros and inflate this.
        assert number(hd[window]["velocity"]) == Decimal("1.00")


def test_a_rows_bound_one_bucket_late_fails_the_read(
    make_client: ClientFactory, db_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    shown, now = _oldest_window_weighs()
    _seed_oldest_thirty(db_engine, shown, now)
    correct = social_module._rows_from

    def one_bucket_late(*args: Any, **kwargs: Any) -> datetime:
        return correct(*args, **kwargs) + BUCKET

    monkeypatch.setattr(social_module, "_rows_from", one_bucket_late)
    client = make_client(now)

    with pytest.raises(social_module.RowsBoundTooLate):
        client.get("/api/news/social")


def test_the_session_open_used_here_is_the_calendar_s() -> None:
    """Guard on the fixtures' own arithmetic: Tuesday opens 09:30 ET, closes 16:00."""
    assert nyse_session_open(TUE) == et(2026, 12, 8, 9, 30)
    assert nyse_session_close(TUE) == et(2026, 12, 8, 16, 0)
