"""The social store (step 9, U3): one transaction per page, S2's cursor rules, anchors, stalls.

Spec ``2026-12-20-phase-3-step-9-social-consensus.md``, *Testing* -> U3, S2,
S4, S5 and S6. Dates sit around Friday 2026-12-18 (close 16:00 ET = 21:00
UTC, so its anchor bucket is 20:30 UTC) and the Thursday 2026-12-24
half-day (close 13:00 ET = 18:00 UTC, anchor bucket 17:30 UTC; Friday the
25th is a holiday).
"""

import ast
import logging
import sys
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, event, func, select
from sqlalchemy.orm import Session

from corollary.data.news import social_store
from corollary.data.news.social import (
    BucketCounts,
    BucketTally,
    CoverageInterval,
    Message,
    PageTally,
)
from corollary.data.news.social_store import (
    CURSOR_NOT_ADVANCED_RULE,
    CURSOR_REWIND_RULE,
    SINCE_OUTDATED_RULE,
    STALL_AFTER,
    WALK_INCONSISTENT_RULE,
    MisalignedBucket,
    NoProgressKind,
    NoWalk,
    PageResult,
    WalkRefused,
    WalkStart,
    apply_page,
    close_at_or_before,
    load_symbol_counts,
    open_walk,
    read_anchor,
    read_cursor,
    read_front,
    record_no_progress,
    refresh_cursor,
)
from corollary.db.models import Base, SocialBucket, SocialCoverage, SocialCursor
from corollary.db.session import create_db_engine, session_factory, sqlite_url, take_write_lock

T0 = datetime(2026, 12, 18, 14, 0, tzinfo=UTC)  # 09:00 ET, Friday
FRI_CLOSE = datetime(2026, 12, 18, 21, 0, tzinfo=UTC)
FRI_ANCHOR_BUCKET = datetime(2026, 12, 18, 20, 30, tzinfo=UTC)
HALF_DAY_CLOSE = datetime(2026, 12, 24, 18, 0, tzinfo=UTC)
HALF_DAY_ANCHOR_BUCKET = datetime(2026, 12, 24, 17, 30, tzinfo=UTC)
#: The refresh's anchor buckets: one bucket before case 2's (REFRESH_ANCHOR_LEAD).
FRI_REFRESH_BUCKET = FRI_ANCHOR_BUCKET - timedelta(minutes=30)
HALF_DAY_REFRESH_BUCKET = HALF_DAY_ANCHOR_BUCKET - timedelta(minutes=30)


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine]:
    eng = create_db_engine(sqlite_url(tmp_path / "corollary.db"))
    Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


def _msg(id_: int, at: datetime, sentiment: str | None = None) -> Message:
    return Message(id=id_, created_at=at, sentiment=sentiment)


@contextmanager
def _writing(engine: Engine) -> Iterator[Session]:
    """The documented write pattern: one transaction, the write lock first."""
    with Session(engine) as s, s.begin():
        take_write_lock(s)
        yield s


def _open(engine: Engine, ticker: str = "AAPL", *, cursor: int = 100, start: datetime = T0) -> None:
    with _writing(engine) as s:
        open_walk(s, ticker, start_at=start, cursor=cursor, at=start)


def _apply(
    engine: Engine,
    messages: Sequence[Message],
    *,
    ticker: str = "AAPL",
    more: bool | None = False,
    since: int | None = None,
    at: datetime = T0 + timedelta(hours=1),
    requested: int | None = None,
) -> social_store.PageOutcome:
    """U4's pattern: read the cursor, fetch with it (no lock), then write under the lock."""
    sent = _sent(engine, ticker) if requested is None else requested
    with _writing(engine) as s:
        return apply_page(
            s, ticker, messages, more=more, since=since, responded_at=at, requested_since=sent
        )


def _sent(engine: Engine, ticker: str) -> int:
    """The ``since`` a poll would send: the stored cursor, read beforehand (1 with no walk)."""
    with Session(engine) as s:
        state = read_cursor(s, ticker)
    return 1 if state is None else state.last_id


def _no_progress(
    engine: Engine,
    at: datetime,
    ticker: str = "AAPL",
    kind: NoProgressKind = NoProgressKind.SHAPE_ERROR,
    requested: int | None = None,
) -> social_store.PollBookkeeping:
    sent = _sent(engine, ticker) if requested is None else requested
    with _writing(engine) as s:
        return record_no_progress(s, ticker, polled_at=at, kind=kind, requested_since=sent)


def _buckets(engine: Engine) -> list[tuple[str, datetime, int, int, int, int]]:
    with Session(engine) as s:
        rows = s.scalars(select(SocialBucket).order_by(SocialBucket.ticker, SocialBucket.bucket_start))
        return [(r.ticker, r.bucket_start, r.mentions, r.bullish, r.bearish, r.first_id) for r in rows]


def _cursor_row(engine: Engine, ticker: str = "AAPL") -> SocialCursor:
    with Session(engine, expire_on_commit=False) as s:
        row = s.get(SocialCursor, ticker)
        assert row is not None
        s.expunge(row)
        return row


def _intervals(engine: Engine, ticker: str = "AAPL") -> list[tuple[datetime, datetime]]:
    with Session(engine) as s:
        rows = s.scalars(
            select(SocialCoverage).where(SocialCoverage.ticker == ticker).order_by(SocialCoverage.id)
        )
        return [(r.start_at, r.end_at) for r in rows]


def _snapshot(engine: Engine) -> tuple[Any, ...]:
    c = _cursor_row(engine)
    return (
        _buckets(engine),
        _intervals(engine),
        (c.last_id, c.more, c.last_polled_at, c.no_progress, c.stalled_since),
    )


# --------------------------------------------------------------- a page counted


def test_a_page_commits_buckets_coverage_and_cursor_together(engine: Engine) -> None:
    _open(engine)
    at = T0 + timedelta(hours=1)
    outcome = _apply(
        engine,
        [
            _msg(105, T0 + timedelta(minutes=40), "Bullish"),
            _msg(101, T0 + timedelta(minutes=5), "Bearish"),
            _msg(103, T0 + timedelta(minutes=20)),
        ],
        more=False,
        since=105,
        at=at,
    )
    assert outcome.result is PageResult.COUNTED and outcome.progress
    assert outcome.cursor == 105 and outcome.front == at
    assert outcome.since_mismatch is None
    assert _buckets(engine) == [
        ("AAPL", T0, 2, 0, 1, 101),
        ("AAPL", T0 + timedelta(minutes=30), 1, 1, 0, 105),
    ]
    # more: false -> coverage extends to the response time.
    assert _intervals(engine) == [(T0, at)]
    row = _cursor_row(engine)
    assert (row.last_id, row.more, row.last_polled_at) == (105, False, at)


@pytest.mark.parametrize("more", [True, None], ids=["more-true", "more-absent"])
def test_a_page_still_behind_extends_coverage_to_its_newest_message(
    engine: Engine, more: bool | None
) -> None:
    _open(engine)
    newest = T0 + timedelta(minutes=50)
    outcome = _apply(engine, [_msg(110, newest), _msg(101, T0 + timedelta(minutes=1))], more=more)
    assert outcome.front == newest
    assert _intervals(engine) == [(T0, newest)]
    # An absent ``more`` on a non-empty page is treated as behind (S2).
    assert _cursor_row(engine).more is True


def test_first_id_keeps_the_minimum_and_counts_add_across_pages(engine: Engine) -> None:
    _open(engine, cursor=10)
    _apply(engine, [_msg(20, T0 + timedelta(minutes=1), "Bullish")], more=True)
    _apply(engine, [_msg(25, T0 + timedelta(minutes=2), "Bearish"), _msg(30, T0 + timedelta(minutes=3))])
    assert _buckets(engine) == [("AAPL", T0, 3, 1, 1, 20)]


def test_first_id_takes_a_smaller_id_than_the_stored_one(engine: Engine) -> None:
    # The upsert keeps min(stored, page), not whichever arrived first: a row
    # seeded with a larger first_id than the page's must come down to it.
    _open(engine, cursor=10)
    _seed_buckets(engine, [("AAPL", T0, 50)])
    _apply(engine, [_msg(45, T0 + timedelta(minutes=10))], more=True)
    assert _buckets(engine) == [("AAPL", T0, 2, 0, 0, 45)]


def test_the_cursor_is_the_largest_id_never_cursor_since(engine: Engine) -> None:
    _open(engine)
    outcome = _apply(engine, [_msg(150, T0 + timedelta(minutes=1)), _msg(140, T0)], since=999)
    assert _cursor_row(engine).last_id == 150
    assert outcome.cursor == 150
    # Reported for U4's once-per-symbol-per-day WARNING, with both ids.
    assert outcome.since_mismatch == 999


def test_a_since_of_zero_on_a_full_page_is_a_mismatch(engine: Engine) -> None:
    _open(engine)
    outcome = _apply(engine, [_msg(150, T0)], since=0)
    assert outcome.since_mismatch == 0 and outcome.cursor == 150


def test_unknown_labels_are_returned_for_the_caller_to_log(engine: Engine) -> None:
    _open(engine)
    outcome = _apply(engine, [_msg(150, T0, "Neutral"), _msg(151, T0, "Bullish")])
    assert outcome.unknown_labels == ("Neutral",)
    assert _buckets(engine) == [("AAPL", T0, 2, 1, 0, 150)]


def test_coverage_never_moves_backwards(engine: Engine) -> None:
    _open(engine)
    later = T0 + timedelta(hours=2)
    _apply(engine, [], at=later)  # empty: front to the response time
    # A page still behind whose newest message predates that front.
    outcome = _apply(engine, [_msg(120, T0 + timedelta(minutes=5))], more=True)
    assert outcome.front == later
    assert _intervals(engine) == [(T0, later)]


def test_an_empty_page_never_moves_coverage_backwards(engine: Engine) -> None:
    # A page still behind whose newest message carries a vendor timestamp
    # past the next response's own time (clock skew): the front stays.
    _open(engine)
    ahead = T0 + timedelta(hours=2)
    _apply(engine, [_msg(120, ahead)], more=True, at=T0 + timedelta(hours=1))
    outcome = _apply(engine, [], at=T0 + timedelta(hours=1, minutes=1))
    assert outcome.front == ahead
    assert _intervals(engine) == [(T0, ahead)]


# ------------------------------------------------------------ all or nothing


def test_a_raise_between_the_writes_leaves_none_written(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    _open(engine)
    before = _snapshot(engine)

    def boom(*args: object, **kwargs: object) -> None:
        raise RuntimeError("disk fell off")

    monkeypatch.setattr(social_store, "_extend_coverage", boom)
    with pytest.raises(RuntimeError, match="disk fell off"):
        _apply(engine, [_msg(150, T0 + timedelta(minutes=1))])
    assert _snapshot(engine) == before


def test_a_raise_after_coverage_leaves_none_written(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    _open(engine)
    before = _snapshot(engine)

    def boom(*args: object, **kwargs: object) -> None:
        raise RuntimeError("cursor write failed")

    monkeypatch.setattr(social_store, "_advance_cursor", boom)
    with pytest.raises(RuntimeError, match="cursor write failed"):
        _apply(engine, [_msg(150, T0 + timedelta(minutes=1))])
    assert _snapshot(engine) == before


def test_a_misaligned_bucket_is_refused_and_nothing_is_written(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    _open(engine)
    before = _snapshot(engine)
    good = BucketTally(start=T0, mentions=1, bullish=0, bearish=0, first_id=150)
    bad = BucketTally(start=T0 + timedelta(minutes=45), mentions=1, bullish=0, bearish=0, first_id=151)
    monkeypatch.setattr(
        social_store, "tally_messages", lambda _messages: PageTally(buckets=(good, bad), unknown_labels=())
    )
    with pytest.raises(MisalignedBucket):
        _apply(engine, [_msg(150, T0), _msg(151, T0 + timedelta(minutes=45))])
    assert _snapshot(engine) == before


# ------------------------------------------------------------- the empty page


@pytest.mark.parametrize("since", [None, 0, 100, 4242], ids=["null-or-absent", "zero", "stored", "other"])
@pytest.mark.parametrize("more", [False, None], ids=["more-false", "more-absent"])
def test_an_empty_page_keeps_the_cursor_and_extends_coverage(
    engine: Engine, since: int | None, more: bool | None
) -> None:
    _open(engine, cursor=100)
    _no_progress(engine, T0 + timedelta(minutes=10))  # so the reset is visible
    at = T0 + timedelta(hours=3)
    outcome = _apply(engine, [], since=since, more=more, at=at)
    assert outcome.result is PageResult.EMPTY and outcome.progress
    assert outcome.cursor == 100 and outcome.front == at
    assert _buckets(engine) == []
    assert _intervals(engine) == [(T0, at)]
    row = _cursor_row(engine)
    # last_id untouched (so CHECK last_id > 0 is never at stake), caught up.
    assert (row.last_id, row.more, row.last_polled_at, row.no_progress) == (100, False, at, 0)


def test_an_empty_page_saying_more_is_no_progress(engine: Engine) -> None:
    _open(engine, cursor=100)
    front = T0 + timedelta(hours=1)
    _apply(engine, [], at=front)
    at = T0 + timedelta(hours=2)
    outcome = _apply(engine, [], more=True, since=0, at=at)
    assert outcome.result is PageResult.EMPTY_MORE and not outcome.progress
    assert outcome.cursor == 100 and outcome.front == front
    assert _intervals(engine) == [(T0, front)]
    row = _cursor_row(engine)
    assert (row.last_id, row.last_polled_at, row.no_progress) == (100, at, 1)


def test_an_empty_page_saying_more_marks_a_caught_up_walk_behind(engine: Engine) -> None:
    # ``more`` is the last answer's cursor.more, and S2 says this page's
    # symbol "stays behind": a walk stored as caught up must not ignore it.
    _open(engine, cursor=100)
    front = T0 + timedelta(hours=1)
    _apply(engine, [], at=front)
    assert _cursor_row(engine).more is False
    buckets, intervals, _ = _snapshot(engine)
    _apply(engine, [], more=True, at=T0 + timedelta(hours=2))
    row = _cursor_row(engine)
    assert (row.more, row.last_id, row.no_progress) == (True, 100, 1)
    assert _buckets(engine) == buckets and _intervals(engine) == intervals


@pytest.mark.parametrize(
    "kind", [NoProgressKind.SHAPE_ERROR, NoProgressKind.TRANSPORT_ERROR], ids=["shape", "transport"]
)
def test_other_no_progress_polls_leave_more_alone(engine: Engine, kind: NoProgressKind) -> None:
    _open(engine, cursor=100)
    _apply(engine, [], at=T0 + timedelta(hours=1))
    _no_progress(engine, T0 + timedelta(hours=2), kind=kind)
    _apply(engine, [_msg(100, T0)], at=T0 + timedelta(hours=3))  # stale
    assert _cursor_row(engine).more is False


# ------------------------------------------------------------------ no rewind


@pytest.mark.parametrize("largest", [90, 100], ids=["below", "equal"])
def test_a_page_at_or_below_the_stored_cursor_is_refused_whole(
    engine: Engine, largest: int, caplog: pytest.LogCaptureFixture
) -> None:
    _open(engine, cursor=100)
    buckets, intervals, _ = _snapshot(engine)
    at = T0 + timedelta(hours=1)
    with caplog.at_level(logging.WARNING, logger=social_store.__name__):
        outcome = _apply(engine, [_msg(largest, T0), _msg(50, T0)], more=False, at=at)
    assert outcome.result is PageResult.STALE and not outcome.progress
    assert outcome.cursor == 100 and outcome.front == T0
    assert _buckets(engine) == buckets and _intervals(engine) == intervals
    row = _cursor_row(engine)
    assert (row.last_id, row.last_polled_at, row.no_progress) == (100, at, 1)
    # Rule 8: the refusal is logged with its rule and inputs.
    (record,) = [r for r in caplog.records if getattr(r, "event", None) == "social_page_refused"]
    assert record.rule == CURSOR_NOT_ADVANCED_RULE  # type: ignore[attr-defined]
    assert (record.ticker, record.page_largest_id, record.stored_cursor) == (  # type: ignore[attr-defined]
        "AAPL",
        largest,
        100,
    )
    assert record.page_smallest_id == 50  # type: ignore[attr-defined]
    assert record.result == "stale"  # type: ignore[attr-defined]


def test_a_page_overlapping_the_stored_cursor_is_refused_whole(
    engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    # The reviewer's case: ids 101..125 arriving after the cursor reached
    # 120. Its largest id is past the cursor, but 101..120 were counted
    # already; counting the page would store 45 mentions for 25 messages.
    _open(engine, cursor=100)
    _apply(
        engine,
        [_msg(i, T0 + timedelta(seconds=i)) for i in range(101, 121)],
        more=True,
        at=T0 + timedelta(minutes=30),
    )
    before = _snapshot(engine)
    assert before[0][0][2] == 20
    at = T0 + timedelta(hours=1)
    with caplog.at_level(logging.WARNING, logger=social_store.__name__):
        outcome = _apply(
            engine, [_msg(i, T0 + timedelta(seconds=i)) for i in range(101, 126)], more=False, at=at
        )
    assert outcome.result is PageResult.STALE and not outcome.progress
    assert outcome.cursor == 120
    buckets, intervals, cursor = _snapshot(engine)
    assert (buckets, intervals) == before[:2]
    assert cursor[0] == 120 and cursor[2:4] == (at, 1)
    (record,) = [r for r in caplog.records if getattr(r, "event", None) == "social_page_refused"]
    assert record.rule == CURSOR_NOT_ADVANCED_RULE  # type: ignore[attr-defined]
    assert (record.page_smallest_id, record.page_largest_id, record.stored_cursor) == (  # type: ignore[attr-defined]
        101,
        125,
        120,
    )


def _refusal(caplog: pytest.LogCaptureFixture) -> logging.LogRecord:
    (record,) = [r for r in caplog.records if getattr(r, "event", None) == "social_walk_refused"]
    assert record.levelno == logging.WARNING
    return record


def test_open_walk_refuses_to_rewind_the_cursor(
    engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    _open(engine, cursor=100)
    restart = T0 + timedelta(days=5)
    with caplog.at_level(logging.WARNING, logger=social_store.__name__):
        with _writing(engine) as s, pytest.raises(WalkRefused):
            open_walk(s, "AAPL", start_at=restart, cursor=99, at=restart)
    assert _cursor_row(engine).last_id == 100
    assert len(_intervals(engine)) == 1
    record = _refusal(caplog)
    assert (
        record.rule,  # type: ignore[attr-defined]
        record.ticker,  # type: ignore[attr-defined]
        record.stored_cursor,  # type: ignore[attr-defined]
        record.cursor,  # type: ignore[attr-defined]
        record.front,  # type: ignore[attr-defined]
        record.start_at,  # type: ignore[attr-defined]
    ) == (CURSOR_REWIND_RULE, "AAPL", 100, 99, T0.isoformat(), restart.isoformat())


def test_open_walk_refuses_a_cursor_row_without_an_interval(
    engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    # The store never writes one without the other; seeded through the model.
    with _writing(engine) as s:
        s.add(SocialCursor(ticker="AAPL", last_id=100, more=False, last_polled_at=T0, no_progress=0))
    start = T0 + timedelta(hours=1)
    with caplog.at_level(logging.WARNING, logger=social_store.__name__):
        with _writing(engine) as s, pytest.raises(WalkRefused):
            open_walk(s, "AAPL", start_at=start, cursor=200, at=start)
    assert _cursor_row(engine).last_id == 100
    assert _intervals(engine) == []
    record = _refusal(caplog)
    assert (
        record.rule,  # type: ignore[attr-defined]
        record.ticker,  # type: ignore[attr-defined]
        record.stored_cursor,  # type: ignore[attr-defined]
        record.cursor,  # type: ignore[attr-defined]
        record.front,  # type: ignore[attr-defined]
        record.start_at,  # type: ignore[attr-defined]
    ) == (WALK_INCONSISTENT_RULE, "AAPL", 100, 200, None, start.isoformat())


@pytest.mark.parametrize(
    "start_offset", [timedelta(hours=-1), timedelta(0)], ids=["before-front", "at-front"]
)
def test_a_case_3_start_at_or_before_the_front_continues_the_walk(
    engine: Engine, start_offset: timedelta, caplog: pytest.LogCaptureFixture
) -> None:
    # A quiet symbol: its newest message (id 90, created before the front)
    # proves nothing exists after the front, so the walk continues: no new
    # interval, no gap, the cursor kept, the walk's state untouched.
    _open(engine, cursor=100)
    front = T0 + timedelta(hours=2)
    _apply(engine, [], at=front)
    for i in range(5):
        _no_progress(engine, front + timedelta(minutes=i + 1))
    before = _cursor_row(engine)
    with caplog.at_level(logging.INFO, logger=social_store.__name__):
        with _writing(engine) as s:
            started = open_walk(
                s, "AAPL", start_at=front + start_offset, cursor=90, at=T0 + timedelta(days=5)
            )
    assert started is WalkStart.CONTINUED
    assert _intervals(engine) == [(T0, front)]
    row = _cursor_row(engine)
    assert (row.last_id, row.more, row.no_progress, row.stalled_since, row.last_polled_at) == (
        100,
        before.more,
        5,
        before.stalled_since,
        before.last_polled_at,
    )
    (record,) = [r for r in caplog.records if getattr(r, "event", None) == "social_walk_continued"]
    assert record.levelno == logging.INFO
    assert (
        record.ticker,  # type: ignore[attr-defined]
        record.start_at,  # type: ignore[attr-defined]
        record.front,  # type: ignore[attr-defined]
        record.more,  # type: ignore[attr-defined]
        record.stored_cursor,  # type: ignore[attr-defined]
        record.offered_cursor,  # type: ignore[attr-defined]
    ) == ("AAPL", (front + start_offset).isoformat(), front.isoformat(), False, 100, 90)
    assert "kept" in record.getMessage()
    assert not [r for r in caplog.records if getattr(r, "event", None) == "social_walk_resumed"]


def test_a_behind_walk_continued_at_its_front_keeps_its_cursor(engine: Engine) -> None:
    # Behind (``more`` true), the front is the newest created_at counted. A
    # newest message stamped exactly there with a larger id was not counted,
    # so raising the cursor to it would skip it; the next poll drains it.
    _open(engine, cursor=100)
    front = T0 + timedelta(minutes=40)
    _apply(engine, [_msg(110, front)], more=True)
    assert _cursor_row(engine).more is True
    with _writing(engine) as s:
        started = open_walk(s, "AAPL", start_at=front, cursor=111, at=front + timedelta(days=5))
    assert started is WalkStart.CONTINUED
    assert _cursor_row(engine).last_id == 110
    assert _intervals(engine) == [(T0, front)]


@pytest.mark.parametrize(
    ("more", "offset"),
    [
        pytest.param(True, timedelta(seconds=-1), id="behind-before-front"),
        pytest.param(False, timedelta(seconds=-1), id="caught-up-before-front"),
        pytest.param(False, timedelta(0), id="caught-up-at-front"),
    ],
)
def test_a_continuation_never_moves_the_cursor(
    engine: Engine, more: bool, offset: timedelta, caplog: pytest.LogCaptureFixture
) -> None:
    # Every counted id is at or below the stored cursor, so a larger offered
    # cursor names a message never counted; ``since`` is exclusive, so
    # raising to it would lose that message inside "complete" coverage.
    _open(engine, cursor=100)
    front = T0 + timedelta(minutes=40)
    _apply(engine, [_msg(110, front)], more=more, at=front)
    with caplog.at_level(logging.INFO, logger=social_store.__name__):
        with _writing(engine) as s:
            started = open_walk(
                s, "AAPL", start_at=front + offset, cursor=111, at=front + timedelta(days=5)
            )
    assert started is WalkStart.CONTINUED
    assert _cursor_row(engine).last_id == 110
    assert _intervals(engine) == [(T0, front)]
    (record,) = [r for r in caplog.records if getattr(r, "event", None) == "social_walk_continued"]
    assert (record.more, record.stored_cursor, record.offered_cursor) == (more, 110, 111)  # type: ignore[attr-defined]


def test_a_late_message_inside_complete_coverage_is_still_counted(engine: Engine) -> None:
    # The reviewer's case: a caught-up walk at front R; a message created just
    # before R arrives late, and a case-3 start sees it as the newest. The
    # walk continues with its cursor kept, so the next since=stored poll
    # fetches that message and counts it.
    _open(engine, cursor=100)
    front = T0 + timedelta(minutes=40)
    _apply(engine, [], at=front)
    late = _msg(105, front - timedelta(seconds=1), "Bullish")
    with _writing(engine) as s:
        started = open_walk(s, "AAPL", start_at=late.created_at, cursor=late.id, at=front + timedelta(days=5))
    assert started is WalkStart.CONTINUED
    assert _cursor_row(engine).last_id == 100
    outcome = _apply(engine, [late], more=False, since=105, at=front + timedelta(days=5, minutes=1))
    assert outcome.result is PageResult.COUNTED and outcome.cursor == 105
    assert _buckets(engine) == [("AAPL", T0 + timedelta(minutes=30), 1, 1, 0, 105)]
    assert _intervals(engine) == [(T0, front + timedelta(days=5, minutes=1))]


# ------------------------------------------------------- no-progress and stalls


def test_a_no_progress_poll_touches_neither_cursor_nor_coverage(engine: Engine) -> None:
    _open(engine, cursor=100)
    buckets, intervals, _ = _snapshot(engine)
    at = T0 + timedelta(minutes=7)
    book = _no_progress(engine, at)
    assert (book.no_progress, book.stalled_since, book.stalled, book.outdated) == (1, None, False, False)
    assert _buckets(engine) == buckets and _intervals(engine) == intervals
    row = _cursor_row(engine)
    assert (row.last_id, row.last_polled_at, row.no_progress, row.more) == (100, at, 1, True)


def test_the_fifth_no_progress_poll_sets_stalled_since_to_its_own_time(
    engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    assert STALL_AFTER == 5
    _open(engine, cursor=100)
    times = [T0 + timedelta(minutes=i) for i in range(1, 8)]
    with caplog.at_level(logging.WARNING, logger=social_store.__name__):
        books = [_no_progress(engine, at) for at in times[:4]]
        assert all(b.stalled_since is None and not b.stalled for b in books)
        fifth = _no_progress(engine, times[4], kind=NoProgressKind.EMPTY_MORE)
    assert (fifth.no_progress, fifth.stalled_since, fifth.stalled) == (5, times[4], True)
    (record,) = [r for r in caplog.records if getattr(r, "event", None) == "social_walk_stalled"]
    assert (record.ticker, record.cursor, record.kind, record.count) == (  # type: ignore[attr-defined]
        "AAPL",
        100,
        "empty_more",
        5,
    )
    # The sixth and seventh keep the fifth's time and declare nothing new.
    sixth = _no_progress(engine, times[5])
    seventh = _no_progress(engine, times[6])
    assert (sixth.no_progress, sixth.stalled_since, sixth.stalled) == (6, times[4], False)
    assert (seventh.no_progress, seventh.stalled_since) == (7, times[4])
    assert _cursor_row(engine).stalled_since == times[4]


def test_a_stale_page_counts_toward_the_stall(engine: Engine) -> None:
    _open(engine, cursor=100)
    for i in range(4):
        _no_progress(engine, T0 + timedelta(minutes=i + 1))
    at = T0 + timedelta(minutes=9)
    outcome = _apply(engine, [_msg(100, T0)], at=at)
    assert (outcome.no_progress, outcome.stalled_since, outcome.stalled) == (5, at, True)


def test_progress_resets_both_in_the_same_transaction_as_the_page(
    engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    _open(engine, cursor=100)
    for i in range(5):
        _no_progress(engine, T0 + timedelta(minutes=i + 1))
    assert _cursor_row(engine).stalled_since is not None
    with caplog.at_level(logging.INFO, logger=social_store.__name__):
        outcome = _apply(engine, [_msg(150, T0 + timedelta(minutes=20))], more=True)
    assert (outcome.no_progress, outcome.stalled_since, outcome.resumed) == (0, None, True)
    row = _cursor_row(engine)
    assert (row.no_progress, row.stalled_since, row.last_id) == (0, None, 150)
    assert [r for r in caplog.records if getattr(r, "event", None) == "social_walk_resumed"]


def test_the_reset_rolls_back_with_a_failed_page(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    _open(engine, cursor=100)
    for i in range(5):
        _no_progress(engine, T0 + timedelta(minutes=i + 1))
    before = _snapshot(engine)

    def boom(*args: object, **kwargs: object) -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(social_store, "_extend_coverage", boom)
    with pytest.raises(RuntimeError):
        _apply(engine, [_msg(150, T0 + timedelta(minutes=20))])
    assert _snapshot(engine) == before


def test_an_empty_page_is_progress_and_clears_a_stall(engine: Engine) -> None:
    _open(engine, cursor=100)
    for i in range(5):
        _no_progress(engine, T0 + timedelta(minutes=i + 1))
    outcome = _apply(engine, [], at=T0 + timedelta(hours=1))
    assert (outcome.no_progress, outcome.stalled_since, outcome.resumed) == (0, None, True)


def test_no_progress_without_a_walk_is_refused(engine: Engine) -> None:
    with _writing(engine) as s, pytest.raises(NoWalk):
        record_no_progress(
            s, "AAPL", polled_at=T0, kind=NoProgressKind.TRANSPORT_ERROR, requested_since=1
        )


def test_a_page_without_a_walk_is_refused(engine: Engine) -> None:
    with pytest.raises(NoWalk):
        _apply(engine, [_msg(5, T0)])
    with Session(engine) as s:
        assert s.scalar(select(func.count()).select_from(SocialBucket)) == 0


# -------------------------------------------------------------- opening a walk


def test_a_restart_that_clears_a_stall_logs_the_resolution(
    engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    _open(engine, cursor=100)
    for i in range(5):
        _no_progress(engine, T0 + timedelta(minutes=i + 1))
    stalled_since = T0 + timedelta(minutes=5)
    restart = T0 + timedelta(days=5)
    with caplog.at_level(logging.INFO, logger=social_store.__name__):
        with _writing(engine) as s:
            open_walk(s, "AAPL", start_at=restart, cursor=5000, at=restart)
    (record,) = [r for r in caplog.records if getattr(r, "event", None) == "social_walk_resumed"]
    assert (record.ticker, record.stalled_since, record.reason) == (  # type: ignore[attr-defined]
        "AAPL",
        stalled_since.isoformat(),
        "restart",
    )


def test_a_restart_without_a_stall_logs_no_resolution(
    engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    _open(engine, cursor=100)
    with caplog.at_level(logging.INFO, logger=social_store.__name__):
        with _writing(engine) as s:
            open_walk(s, "AAPL", start_at=T0 + timedelta(days=5), cursor=5000, at=T0)
    assert not [r for r in caplog.records if getattr(r, "event", None) == "social_walk_resumed"]


def test_open_walk_places_a_new_symbols_cursor_and_interval(engine: Engine) -> None:
    with _writing(engine) as s:
        assert open_walk(s, "HD", start_at=FRI_CLOSE, cursor=777, at=FRI_CLOSE) is WalkStart.NEW
    row = _cursor_row(engine, "HD")
    assert (row.last_id, row.more, row.last_polled_at, row.no_progress, row.stalled_since) == (
        777,
        True,
        FRI_CLOSE,
        0,
        None,
    )
    assert _intervals(engine, "HD") == [(FRI_CLOSE, FRI_CLOSE)]
    with Session(engine) as s:
        assert read_front(s, "HD") == FRI_CLOSE
        state = read_cursor(s, "HD")
        assert state is not None and state.last_id == 777


def test_a_restart_opens_a_new_interval_and_the_front_follows_it(engine: Engine) -> None:
    _open(engine, cursor=100)
    _apply(engine, [], at=T0 + timedelta(hours=1))
    for i in range(5):
        _no_progress(engine, T0 + timedelta(hours=2, minutes=i))
    restart = T0 + timedelta(days=5)
    with _writing(engine) as s:
        started = open_walk(s, "AAPL", start_at=restart, cursor=5000, at=restart + timedelta(minutes=1))
    assert started is WalkStart.RESTARTED
    assert _intervals(engine) == [(T0, T0 + timedelta(hours=1)), (restart, restart)]
    row = _cursor_row(engine)
    # A new walk: the old walk's stall and count do not carry over; the poll
    # time does, since placing a cursor is not a poll.
    assert (row.last_id, row.more, row.no_progress, row.stalled_since) == (5000, True, 0, None)
    assert row.last_polled_at == T0 + timedelta(hours=2, minutes=4)
    with Session(engine) as s:
        assert read_front(s, "AAPL") == restart
        assert read_front(s, "MSFT") is None
        assert read_cursor(s, "MSFT") is None


# ---------------------------------------------------------------------- anchors


def _seed_buckets(engine: Engine, rows: Sequence[tuple[str, datetime, int]]) -> None:
    with _writing(engine) as s:
        for ticker, start, first_id in rows:
            s.add(
                SocialBucket(
                    ticker=ticker, bucket_start=start, mentions=1, bullish=0, bearish=0, first_id=first_id
                )
            )


def test_the_anchor_is_the_minimum_first_id_over_all_symbols_in_the_bucket(engine: Engine) -> None:
    _seed_buckets(
        engine,
        [
            ("AAPL", FRI_ANCHOR_BUCKET, 9_000),
            ("SPY", FRI_ANCHOR_BUCKET, 8_500),
            ("HD", FRI_ANCHOR_BUCKET, 8_700),
            # Neighbouring buckets do not count, however small their ids.
            ("SPY", FRI_ANCHOR_BUCKET - timedelta(minutes=30), 100),
            ("SPY", FRI_CLOSE, 50),
        ],
    )
    with Session(engine) as s:
        assert read_anchor(s, FRI_ANCHOR_BUCKET) == 8_500
        assert read_anchor(s, FRI_ANCHOR_BUCKET + timedelta(days=1)) is None


def test_the_anchor_refuses_a_misaligned_bucket(engine: Engine) -> None:
    with Session(engine) as s, pytest.raises(MisalignedBucket):
        read_anchor(s, FRI_ANCHOR_BUCKET + timedelta(minutes=10))


@pytest.mark.parametrize(
    ("front", "close"),
    [
        pytest.param(FRI_CLOSE, FRI_CLOSE, id="exactly-at-close"),
        pytest.param(FRI_CLOSE - timedelta(seconds=1), datetime(2026, 12, 17, 21, 0, tzinfo=UTC), id="just-before"),
        pytest.param(datetime(2026, 12, 20, 15, 0, tzinfo=UTC), FRI_CLOSE, id="sunday"),
        pytest.param(datetime(2026, 12, 25, 15, 0, tzinfo=UTC), HALF_DAY_CLOSE, id="after-half-day"),
        pytest.param(datetime(2026, 12, 24, 17, 59, tzinfo=UTC), datetime(2026, 12, 23, 21, 0, tzinfo=UTC), id="half-day-before-close"),
    ],
)
def test_close_at_or_before(front: datetime, close: datetime) -> None:
    assert close_at_or_before(front) == close


# ------------------------------------------------------------- cursor refresh


def test_refresh_raises_the_cursor_to_the_anchor_when_larger(engine: Engine) -> None:
    # HD: last message Monday-ish, front carried to Friday evening by empty pages.
    _open(engine, "HD", cursor=1_000, start=T0)
    _apply(engine, [], ticker="HD", at=FRI_CLOSE + timedelta(hours=2))
    _seed_buckets(engine, [("SPY", FRI_REFRESH_BUCKET, 8_500), ("AAPL", FRI_REFRESH_BUCKET, 9_000)])
    with _writing(engine) as s:
        assert refresh_cursor(s, "HD") == 8_500
    row = _cursor_row(engine, "HD")
    assert row.last_id == 8_500
    # Coverage is untouched: the refresh is lossless, not a jump.
    assert _intervals(engine, "HD") == [(T0, FRI_CLOSE + timedelta(hours=2))]


def test_refresh_uses_the_latest_close_at_or_before_the_front(engine: Engine) -> None:
    # Front after the half-day close: 12:00-12:30 ET is the refresh's bucket.
    _open(engine, "HD", cursor=1_000, start=T0)
    _apply(engine, [], ticker="HD", at=datetime(2026, 12, 26, 15, 0, tzinfo=UTC))
    _seed_buckets(
        engine,
        [
            ("SPY", HALF_DAY_REFRESH_BUCKET, 20_000),
            # 15:00-15:30 ET on the half-day is after the close: not an anchor.
            ("SPY", datetime(2026, 12, 24, 20, 0, tzinfo=UTC), 25_000),
            ("SPY", FRI_REFRESH_BUCKET, 8_500),
        ],
    )
    with _writing(engine) as s:
        assert refresh_cursor(s, "HD") == 20_000


def test_refresh_keeps_a_cursor_already_past_the_anchor(engine: Engine) -> None:
    _open(engine, "AAPL", cursor=9_500, start=T0)
    _apply(engine, [], at=FRI_CLOSE + timedelta(hours=1))
    _seed_buckets(engine, [("SPY", FRI_REFRESH_BUCKET, 8_500)])
    with _writing(engine) as s:
        assert refresh_cursor(s, "AAPL") is None
    assert _cursor_row(engine).last_id == 9_500


def test_refresh_keeps_the_cursor_with_no_anchor(engine: Engine) -> None:
    _open(engine, "HD", cursor=1_000, start=T0)
    _apply(engine, [], ticker="HD", at=FRI_CLOSE + timedelta(hours=1))
    with _writing(engine) as s:
        assert refresh_cursor(s, "HD") is None
        assert refresh_cursor(s, "NOWALK") is None
    assert _cursor_row(engine, "HD").last_id == 1_000


def test_refresh_never_reads_case_2s_bucket(engine: Engine) -> None:
    """PR #66's edge, closed: the last half hour's ids leave seconds of margin, so they never raise it.

    With only 15:30-16:00 ET stored, a 15:59 anchor would step over a 15:58
    message that turned visible just after a front at the close.
    """
    _open(engine, "HD", cursor=1_000, start=T0)
    _apply(engine, [], ticker="HD", at=FRI_CLOSE)
    _seed_buckets(engine, [("SPY", FRI_ANCHOR_BUCKET, 8_500)])
    with _writing(engine) as s:
        assert refresh_cursor(s, "HD") is None
    assert _cursor_row(engine, "HD").last_id == 1_000


# ---------------------------------------------------------------------- loading


def test_load_symbol_counts_returns_rows_intervals_and_stall(engine: Engine) -> None:
    _open(engine, "AAPL", cursor=100)
    _apply(
        engine,
        [_msg(101, T0 - timedelta(hours=2)), _msg(102, T0 + timedelta(minutes=1), "Bullish")],
        more=True,
    )
    _open(engine, "HD", cursor=100)
    for i in range(5):
        _no_progress(engine, T0 + timedelta(minutes=i + 1), ticker="HD")
    with Session(engine) as s:
        loaded = load_symbol_counts(s, ["HD", "AAPL", "MSFT", "AAPL"], rows_from=T0 - timedelta(hours=1))
    assert [c.ticker for c in loaded] == ["AAPL", "HD", "MSFT"]
    aapl, hd, msft = loaded
    # The 12:00 UTC bucket is before rows_from.
    assert aapl.rows == (BucketCounts(start=T0, mentions=1, bullish=1, bearish=0),)
    assert aapl.intervals == (CoverageInterval(start=T0, end=T0 + timedelta(minutes=1)),)
    assert aapl.stalled_since is None
    assert hd.rows == () and hd.stalled_since == T0 + timedelta(minutes=5)
    assert (msft.rows, msft.intervals, msft.stalled_since) == ((), (), None)


def test_a_page_committed_between_the_reads_never_completes_coverage_without_its_bucket(
    engine: Engine,
) -> None:
    # Plain reads run outside any transaction, one snapshot per SELECT. The
    # job may commit a page (bucket and coverage end together) between two of
    # them. Read coverage first and the buckets after, and any coverage end
    # the read sees comes with at least its own page's buckets.
    _open(engine, cursor=100)
    writer = create_db_engine(engine.url.render_as_string(hide_password=False))
    fired: list[str] = []

    def commit_a_page(*args: object) -> None:
        if fired:
            return
        fired.append("once")
        with _writing(writer) as w:
            apply_page(
                w,
                "AAPL",
                [_msg(150, T0 + timedelta(minutes=5), "Bullish")],
                more=False,
                since=None,
                responded_at=T0 + timedelta(hours=1),
                requested_since=100,
            )

    event.listen(engine, "after_cursor_execute", commit_a_page)
    try:
        with Session(engine) as s:
            (loaded,) = load_symbol_counts(s, ["AAPL"], rows_from=T0 - timedelta(days=1))
    finally:
        event.remove(engine, "after_cursor_execute", commit_a_page)
        writer.dispose()
    assert fired
    stored = _buckets(engine)
    assert stored == [("AAPL", T0, 1, 1, 0, 150)]
    # Pin the race: the reader saw coverage from before the commit and the
    # bucket from after it. Without this, a reader that missed the race
    # entirely would pass the loop below having checked nothing.
    assert loaded.intervals == (CoverageInterval(start=T0, end=T0),)
    assert loaded.rows == (BucketCounts(start=T0, mentions=1, bullish=1, bearish=0),)
    loaded_starts = {row.start for row in loaded.rows}
    for interval in loaded.intervals:
        for _ticker, start, *_ in stored:
            if interval.start <= start and start + timedelta(minutes=30) <= interval.end:
                assert start in loaded_starts, (interval, start)


# ------------------------------------------- reads under the lock hit the db
#
# ``session_factory`` sets ``expire_on_commit=False``, so a session that read a
# row keeps the object in its identity map. A plain ``session.get`` or ORM
# ``select`` would hand back that cached object after another writer's commit
# instead of re-reading it, and a writer would decide on stale state.


@contextmanager
def _held(engine: Engine) -> Iterator[Session]:
    """A session built like the app's, holding the walk's rows it has read.

    The identity map is weak: a row nothing references is collected and the
    next ``get`` re-queries. Held here, as any caller holding an ORM object
    holds it, the session would return the cached copy.
    """
    held = session_factory(engine)()
    try:
        kept: list[object] = [held.get(SocialCursor, "AAPL")]
        kept.extend(held.scalars(select(SocialCoverage).where(SocialCoverage.ticker == "AAPL")))
        kept.extend(held.scalars(select(SocialBucket).where(SocialBucket.ticker == "AAPL")))
        assert kept[0] is not None
        yield held
        del kept
    finally:
        held.close()


def test_apply_page_rereads_a_cursor_the_session_has_cached(engine: Engine) -> None:
    # The held session fetched with since=100, as a real caller would; the
    # other writer then moved the cursor to 101. Re-read, the stored 101 makes
    # the page OUTDATED; read from the cached row, 100 would match and the
    # page would be counted a second time.
    _open(engine, cursor=100)
    page = [_msg(101, T0 + timedelta(minutes=5))]
    with _held(engine) as held:
        _apply(engine, page)  # another writer counts it first
        take_write_lock(held)
        outcome = apply_page(
            held,
            "AAPL",
            page,
            more=False,
            since=None,
            responded_at=T0 + timedelta(hours=1),
            requested_since=100,
        )
        held.commit()
    assert outcome.result is PageResult.OUTDATED
    assert _buckets(engine) == [("AAPL", T0, 1, 0, 0, 101)]
    assert _cursor_row(engine).last_id == 101


def test_record_no_progress_rereads_the_count(engine: Engine) -> None:
    _open(engine, cursor=100)
    with _held(engine) as held:
        for i in range(4):
            _no_progress(engine, T0 + timedelta(minutes=i + 1))
        take_write_lock(held)
        book = record_no_progress(
            held,
            "AAPL",
            polled_at=T0 + timedelta(minutes=5),
            kind=NoProgressKind.SHAPE_ERROR,
            requested_since=100,
        )
        held.commit()
    assert (book.no_progress, book.stalled, book.outdated) == (5, True, False)
    row = _cursor_row(engine)
    assert (row.no_progress, row.stalled_since) == (5, T0 + timedelta(minutes=5))


def test_refresh_cursor_never_lowers_a_cursor_another_writer_raised(engine: Engine) -> None:
    _open(engine, cursor=100)
    _apply(engine, [], at=FRI_CLOSE + timedelta(hours=1))
    _seed_buckets(engine, [("SPY", FRI_REFRESH_BUCKET, 8_500)])
    with _held(engine) as held:
        _apply(engine, [_msg(9_000, FRI_CLOSE + timedelta(minutes=90))], at=FRI_CLOSE + timedelta(hours=2))
        take_write_lock(held)
        raised = refresh_cursor(held, "AAPL")
        held.commit()
    assert raised is None
    assert _cursor_row(engine).last_id == 9_000


def test_open_walk_rereads_a_front_another_writer_moved(engine: Engine) -> None:
    _open(engine, cursor=100)
    _apply(engine, [], at=T0 + timedelta(hours=1))
    with _held(engine) as held:
        _apply(engine, [], at=T0 + timedelta(hours=3))
        take_write_lock(held)
        started = open_walk(held, "AAPL", start_at=T0 + timedelta(hours=2), cursor=200, at=T0)
        held.commit()
    # Inside the coverage the other writer committed: a continuation, never a
    # new interval starting inside existing coverage.
    assert started is WalkStart.CONTINUED
    assert _intervals(engine) == [(T0, T0 + timedelta(hours=3))]


def test_load_symbol_counts_rereads_rows_the_session_has_cached(engine: Engine) -> None:
    _open(engine, cursor=100)
    with _held(engine) as held:
        assert load_symbol_counts(held, ["AAPL"], rows_from=T0)[0].intervals == (
            CoverageInterval(start=T0, end=T0),
        )
        _apply(engine, [_msg(101, T0 + timedelta(minutes=5))], at=T0 + timedelta(hours=1))
        (loaded,) = load_symbol_counts(held, ["AAPL"], rows_from=T0)
    assert loaded.intervals == (CoverageInterval(start=T0, end=T0 + timedelta(hours=1)),)
    assert loaded.rows == (BucketCounts(start=T0, mentions=1, bullish=0, bearish=0),)


# ------------------------------------ a page fetched against an outdated cursor


def _behind_and_stalled(engine: Engine) -> None:
    """Cursor 120, ``more`` true, stalled: the state the second writer left."""
    _open(engine, cursor=100)
    for i in range(5):
        _no_progress(engine, T0 + timedelta(minutes=i + 1))
    _apply(
        engine,
        [_msg(120, T0 + timedelta(minutes=10))],
        more=True,
        at=T0 + timedelta(minutes=20),
    )
    for i in range(5):
        _no_progress(engine, T0 + timedelta(minutes=30 + i))


def test_an_empty_page_from_an_outdated_cursor_is_refused_and_writes_nothing(
    engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    # Writer A sent since=100 and got an empty page; meanwhile writer B
    # stored a page to 120 that said more is waiting. A's answer arrives
    # later, carrying an earlier response time.
    _behind_and_stalled(engine)
    before = _snapshot(engine)
    with caplog.at_level(logging.WARNING, logger=social_store.__name__):
        outcome = _apply(engine, [], more=False, at=T0 + timedelta(minutes=15), requested=100)
    assert outcome.result is PageResult.OUTDATED and not outcome.progress
    assert (outcome.cursor, outcome.no_progress, outcome.resumed) == (120, 5, False)
    # Not caught up, the stall not cleared, the poll time not moved back.
    assert _snapshot(engine) == before
    row = _cursor_row(engine)
    assert row.more is True and row.stalled_since is not None
    (record,) = [r for r in caplog.records if getattr(r, "event", None) == "social_page_refused"]
    assert (record.rule, record.requested_since, record.stored_cursor) == (  # type: ignore[attr-defined]
        SINCE_OUTDATED_RULE,
        100,
        120,
    )
    assert record.result == "outdated"  # type: ignore[attr-defined]


def test_a_full_page_from_an_outdated_cursor_is_refused(engine: Engine) -> None:
    # Ids all past the stored cursor, but fetched against an older one: what
    # lies between is unaccounted for by this answer, so it is not counted.
    _behind_and_stalled(engine)
    before = _snapshot(engine)
    outcome = _apply(engine, [_msg(130, T0 + timedelta(minutes=40))], requested=100)
    assert outcome.result is PageResult.OUTDATED
    assert _snapshot(engine) == before


def test_a_no_progress_poll_from_an_outdated_cursor_is_not_counted(
    engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    _open(engine, cursor=100)
    _apply(engine, [_msg(120, T0 + timedelta(minutes=10))], more=True, at=T0 + timedelta(minutes=20))
    before = _snapshot(engine)
    with caplog.at_level(logging.WARNING, logger=social_store.__name__):
        book = _no_progress(engine, T0 + timedelta(minutes=30), requested=100)
    assert (book.no_progress, book.stalled_since, book.stalled, book.outdated) == (0, None, False, True)
    assert _snapshot(engine) == before
    (record,) = [r for r in caplog.records if getattr(r, "event", None) == "social_poll_refused"]
    assert (record.rule, record.requested_since, record.stored_cursor) == (  # type: ignore[attr-defined]
        SINCE_OUTDATED_RULE,
        100,
        120,
    )


def test_a_duplicate_id_on_a_page_raises_before_anything_is_written(engine: Engine) -> None:
    # The rule U4 relies on: a repeated id is a ValueError from the tally,
    # raised before any write and before any bookkeeping.
    _open(engine, cursor=100)
    before = _snapshot(engine)
    with pytest.raises(ValueError, match="duplicate message id 101"):
        _apply(engine, [_msg(101, T0), _msg(101, T0)])
    assert _snapshot(engine) == before


@pytest.mark.parametrize("requested", [0, -1, True])
def test_requested_since_must_be_a_positive_id(engine: Engine, requested: int) -> None:
    _open(engine, cursor=100)
    with pytest.raises((TypeError, ValueError)):
        _apply(engine, [], requested=requested)


# ---------------------------------------------------------------------- inputs


def test_load_symbol_counts_refuses_a_bare_string(engine: Engine) -> None:
    # A str is an Iterable[str] of its characters: "AAPL" would load A, L, P.
    with Session(engine) as s, pytest.raises(TypeError):
        load_symbol_counts(s, "AAPL", rows_from=T0)


@pytest.mark.parametrize("ticker", ["", "aapl", " AAPL", "A" * 17])
def test_a_malformed_ticker_is_refused(engine: Engine, ticker: str) -> None:
    with Session(engine) as s, pytest.raises(ValueError):
        open_walk(s, ticker, start_at=T0, cursor=1, at=T0)


def test_a_naive_response_time_is_refused(engine: Engine) -> None:
    _open(engine)
    with pytest.raises(ValueError):
        _apply(engine, [], at=datetime(2026, 12, 18, 15, 0))


# ---------------------------------------------------------------------- rule 9


def test_the_store_imports_only_the_db_the_calendar_and_its_pure_sibling() -> None:
    tree = ast.parse(Path(social_store.__file__).read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
        elif isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
    ours = {m for m in imported if m.split(".")[0] == "corollary"}
    allowed = ("corollary.db", "corollary.calendars", "corollary.data.news.social")
    assert ours, imported
    for module in ours:
        assert any(module == a or module.startswith(a + ".") for a in allowed), module
    assert "corollary.data.news.social_store" not in ours
    third_party = {m.split(".")[0] for m in imported} - {"corollary", "__future__"}
    assert third_party <= set(sys.stdlib_module_names) | {"sqlalchemy"}, third_party
