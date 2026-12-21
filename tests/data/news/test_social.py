"""Social counting, pure (``corollary.data.news.social``; step 9 U2, S3 and S6-S8).

Every boundary the spec's *Testing* section lists for U2 is pinned here, by
hand computation against the real ``calendars.py`` schedule:

* buckets: the 09:30, 16:00 and half-day 13:00 edges, the UTC grid in EST and
  EDT, and both clock-change days (50 and 46 buckets);
* windows: 13 and 7 session buckets; 35, 131, 133, 137 and 179 overnight
  buckets; every instant in exactly one window;
* coverage: complete, counting, started_late, gap; an empty bucket is a zero
  only inside coverage;
* baselines: 29/30 complete, 15/16 lost in 45, incomplete excluded and
  counted, a zero session a real zero, the overnight compared per hour;
* the provisional overnight at 89%/90% elapsed and 31/30 minutes behind;
* velocity a ``Decimal`` quantized to 0.01, a half-day compared per minute;
* the bull share withheld at 19 labels and shown at 20;
* determinism: the same rows in any order give the same output.

All dates are in the past relative to the schedule's end, so the tests do not
rot as the published calendar moves forward.
"""

from __future__ import annotations

import random
from collections.abc import Iterable
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from corollary.data.news.social import (
    BASELINE_NEEDS,
    BASELINE_SPAN,
    BUCKET_LENGTH,
    LABEL_FLOOR,
    Baseline,
    BucketCounts,
    Counts,
    Coverage,
    CoverageInterval,
    IncompleteReason,
    Message,
    Observation,
    PanelOvernight,
    SymbolCounts,
    WindowKind,
    WindowStatus,
    baseline,
    bucket_start,
    counted_through,
    observe,
    overnight_figure,
    overnight_in_progress,
    overnight_window,
    panel_overnight,
    panel_session,
    previous_session,
    session_figure,
    session_in_progress,
    session_window,
    sessions_before,
    social_panel,
    tally_messages,
    window_counts,
    window_coverage,
)

UTC = timezone.utc
ET = ZoneInfo("America/New_York")


def et(y: int, mo: int, d: int, h: int, mi: int = 0, s: int = 0) -> datetime:
    return datetime(y, mo, d, h, mi, s, tzinfo=ET)


def buckets_over(
    start: datetime, end: datetime, per_bucket: int = 1
) -> list[BucketCounts]:
    """``per_bucket`` mentions in every bucket of ``[start, end)``."""
    rows: list[BucketCounts] = []
    cursor = start
    while cursor < end:
        rows.append(BucketCounts(cursor, per_bucket, 0, 0))
        cursor += BUCKET_LENGTH
    return rows


def all_starts(rows: Iterable[BucketCounts]) -> set[datetime]:
    return {row.start for row in rows}


# --------------------------------------------------------------------------
# Buckets
# --------------------------------------------------------------------------


class TestBuckets:
    @pytest.mark.parametrize(
        ("before", "at"),
        [
            (et(2026, 11, 4, 9, 29, 59), et(2026, 11, 4, 9, 30)),
            (et(2026, 11, 4, 15, 59, 59), et(2026, 11, 4, 16, 0)),
            # 2026-11-27 is the half-day after Thanksgiving: 13:00 close.
            (et(2026, 11, 27, 12, 59, 59), et(2026, 11, 27, 13, 0)),
        ],
    )
    def test_session_edges_fall_in_different_buckets(
        self, before: datetime, at: datetime
    ) -> None:
        assert bucket_start(before) != bucket_start(at)
        assert bucket_start(at) == at.astimezone(UTC)
        assert bucket_start(before) == at.astimezone(UTC) - BUCKET_LENGTH

    def test_half_day_close_is_a_bucket_edge_of_its_session(self) -> None:
        window = session_window(date(2026, 11, 27))
        assert window.end == et(2026, 11, 27, 13, 0)
        assert bucket_start(et(2026, 11, 27, 12, 59, 59)) < window.end
        assert bucket_start(et(2026, 11, 27, 13, 0)) == window.end

    @pytest.mark.parametrize(
        ("instant", "expected"),
        [
            # EDT (UTC-4): 10:47:13.5 ET is 14:47:13.5Z, floored to 14:30Z.
            (
                datetime(2026, 7, 15, 10, 47, 13, 500_000, tzinfo=ET),
                datetime(2026, 7, 15, 14, 30, tzinfo=UTC),
            ),
            # EST (UTC-5): 10:17 ET is 15:17Z, floored to 15:00Z.
            (et(2026, 12, 15, 10, 17), datetime(2026, 12, 15, 15, 0, tzinfo=UTC)),
        ],
    )
    def test_starts_are_on_the_utc_grid_in_edt_and_est(
        self, instant: datetime, expected: datetime
    ) -> None:
        start = bucket_start(instant)
        assert start == expected
        assert start.tzinfo == UTC
        assert start.minute in (0, 30)
        assert (start.second, start.microsecond) == (0, 0)

    @pytest.mark.parametrize(
        ("day", "expected"),
        [(date(2026, 11, 1), 50), (date(2027, 3, 14), 46)],
    )
    def test_clock_change_days_hold_50_and_46_buckets(
        self, day: date, expected: int
    ) -> None:
        first = datetime(day.year, day.month, day.day, tzinfo=ET).astimezone(UTC)
        nxt = day + timedelta(days=1)
        last = datetime(nxt.year, nxt.month, nxt.day, tzinfo=ET).astimezone(UTC)
        starts: set[datetime] = set()
        instant = first
        while instant < last:
            starts.add(bucket_start(instant))
            instant += timedelta(minutes=1)
        assert len(starts) == expected
        # No collision: each bucket is 30 real minutes, every start distinct.
        ordered = sorted(starts)
        assert all(b - a == BUCKET_LENGTH for a, b in zip(ordered, ordered[1:]))

    def test_naive_instant_is_refused(self) -> None:
        with pytest.raises(ValueError, match="aware"):
            bucket_start(datetime(2026, 11, 4, 14, 30))

    def test_misaligned_bucket_row_is_refused(self) -> None:
        with pytest.raises(ValueError, match="grid"):
            BucketCounts(datetime(2026, 11, 4, 14, 31, tzinfo=UTC), 1, 0, 0)

    @pytest.mark.parametrize(
        ("mentions", "bullish", "bearish"), [(0, 0, 0), (2, 2, 1), (1, -1, 0)]
    )
    def test_impossible_bucket_counts_are_refused(
        self, mentions: int, bullish: int, bearish: int
    ) -> None:
        with pytest.raises(ValueError):
            BucketCounts(datetime(2026, 11, 4, 14, 30, tzinfo=UTC), mentions, bullish, bearish)


class TestTally:
    def test_messages_count_into_buckets_with_labels_and_first_id(self) -> None:
        a = datetime(2026, 11, 4, 14, 30, tzinfo=UTC)
        messages = [
            Message(105, a + timedelta(minutes=1), "Bullish"),
            Message(101, a + timedelta(minutes=29, seconds=59), "Bearish"),
            Message(110, a + timedelta(minutes=30), None),
            Message(111, a + timedelta(minutes=31), "Neutral"),
            Message(112, a + timedelta(minutes=32), "Bullish"),
        ]
        page = tally_messages(messages)
        assert [(b.start, b.mentions, b.bullish, b.bearish, b.first_id) for b in page.buckets] == [
            (a, 2, 1, 1, 101),
            (a + BUCKET_LENGTH, 3, 1, 0, 110),
        ]
        # Not "Bullish"/"Bearish" and not null: unlabelled, and surfaced once.
        assert page.unknown_labels == ("Neutral",)

    def test_order_does_not_change_the_tally(self) -> None:
        a = datetime(2026, 11, 4, 14, 30, tzinfo=UTC)
        messages = [
            Message(i, a + timedelta(minutes=7 * i), ("Bullish", "Bearish", None, "Odd", "Weird")[i % 5])
            for i in range(1, 60)
        ]
        shuffled = list(messages)
        random.Random(7).shuffle(shuffled)
        assert tally_messages(messages) == tally_messages(shuffled)
        assert tally_messages(messages).unknown_labels == ("Odd", "Weird")

    def test_duplicate_message_id_is_refused(self) -> None:
        a = datetime(2026, 11, 4, 14, 30, tzinfo=UTC)
        with pytest.raises(ValueError, match="duplicate"):
            tally_messages([Message(1, a, None), Message(1, a, None)])

    def test_naive_created_at_is_refused(self) -> None:
        with pytest.raises(ValueError, match="aware"):
            Message(1, datetime(2026, 11, 4, 14, 30), None)


# --------------------------------------------------------------------------
# Windows
# --------------------------------------------------------------------------


class TestWindows:
    def test_full_session_is_13_buckets(self) -> None:
        window = session_window(date(2026, 11, 4))
        assert window.kind is WindowKind.SESSION
        assert (window.start, window.end) == (et(2026, 11, 4, 9, 30), et(2026, 11, 4, 16, 0))
        assert window.bucket_count == 13
        assert window.unit == "minute"
        assert window.length == Decimal(390)

    def test_half_day_session_is_7_buckets(self) -> None:
        window = session_window(date(2026, 11, 27))
        assert window.bucket_count == 7
        assert window.length == Decimal(210)

    @pytest.mark.parametrize(
        ("day", "after", "buckets", "hours"),
        [
            # Tue -> Wed, an ordinary weekday night.
            (date(2026, 11, 4), date(2026, 11, 3), 35, Decimal("17.5")),
            # Fri -> Mon, an ordinary weekend (both EST).
            (date(2026, 11, 9), date(2026, 11, 6), 131, Decimal("65.5")),
            # Fri 2026-10-30 EDT -> Mon 2026-11-02 EST: the fall clock change.
            (date(2026, 11, 2), date(2026, 10, 30), 133, Decimal("66.5")),
            # The 2026-11-27 half-day (13:00) into Monday.
            (date(2026, 11, 30), date(2026, 11, 27), 137, Decimal("68.5")),
            # Fri 2026-01-16 -> Tue 2026-01-20, over the MLK Monday holiday.
            (date(2026, 1, 20), date(2026, 1, 16), 179, Decimal("89.5")),
        ],
    )
    def test_overnight_lengths(
        self, day: date, after: date, buckets: int, hours: Decimal
    ) -> None:
        window = overnight_window(day)
        assert window.kind is WindowKind.OVERNIGHT
        assert window.after_session_date == after
        assert previous_session(day) == after
        assert window.bucket_count == buckets
        assert window.unit == "hour"
        assert window.length == hours
        assert window.end == session_window(day).start

    def test_non_session_date_is_refused(self) -> None:
        with pytest.raises(ValueError, match="not a session"):
            session_window(date(2026, 11, 26))  # Thanksgiving
        with pytest.raises(ValueError, match="not a session"):
            overnight_window(date(2026, 11, 7))  # a Saturday

    def test_every_instant_belongs_to_exactly_one_window(self) -> None:
        days = [d for d in sessions_before(date(2026, 12, 2), 30)] + [date(2026, 12, 2)]
        windows = []
        for day in days:
            windows.append(overnight_window(day))
            windows.append(session_window(day))
        # Contiguous: each window ends where the next begins.
        for earlier, later in zip(windows, windows[1:]):
            assert earlier.end == later.start
        instant = windows[0].start
        while instant < windows[-1].end:
            holders = [w for w in windows if w.start <= instant < w.end]
            assert len(holders) == 1, instant
            instant += timedelta(minutes=7)

    def test_sessions_before_is_ascending_and_exclusive(self) -> None:
        before = sessions_before(date(2026, 11, 30), BASELINE_SPAN)
        assert len(before) == BASELINE_SPAN
        assert list(before) == sorted(before)
        assert before[-1] == date(2026, 11, 27)
        assert date(2026, 11, 26) not in before


# --------------------------------------------------------------------------
# Coverage -> status
# --------------------------------------------------------------------------

WEDNESDAY = date(2026, 11, 4)


class TestCoverage:
    def window(self) -> tuple[datetime, datetime]:
        w = session_window(WEDNESDAY)
        return w.start, w.end

    def test_complete_exactly_when_one_interval_spans(self) -> None:
        a, b = self.window()
        w = session_window(WEDNESDAY)
        assert window_coverage(w, [CoverageInterval(a, b)]) == Coverage(WindowStatus.COMPLETE, None)
        # One microsecond short at either end is not complete.
        assert window_coverage(w, [CoverageInterval(a, b - timedelta(microseconds=1))]).status is WindowStatus.COUNTING
        late = window_coverage(w, [CoverageInterval(a + timedelta(microseconds=1), b)])
        assert late == Coverage(WindowStatus.INCOMPLETE, IncompleteReason.STARTED_LATE)

    def test_a_closed_interval_spanning_it_is_complete_despite_a_newer_one(self) -> None:
        a, b = self.window()
        w = session_window(WEDNESDAY)
        intervals = [
            CoverageInterval(a - timedelta(hours=1), b + timedelta(hours=1)),
            CoverageInterval(b + timedelta(days=5), b + timedelta(days=5, hours=1)),
        ]
        assert window_coverage(w, intervals).status is WindowStatus.COMPLETE

    def test_counting_while_the_open_interval_ends_inside(self) -> None:
        a, b = self.window()
        w = session_window(WEDNESDAY)
        open_ = CoverageInterval(a - timedelta(hours=3), a + timedelta(hours=2))
        assert window_coverage(w, [open_]) == Coverage(WindowStatus.COUNTING, None)
        # Still draining: the front has not reached the window yet.
        behind = CoverageInterval(a - timedelta(hours=3), a - timedelta(hours=1))
        assert window_coverage(w, [behind]).status is WindowStatus.COUNTING

    def test_started_late_when_the_first_interval_starts_inside(self) -> None:
        a, b = self.window()
        w = session_window(WEDNESDAY)
        got = window_coverage(w, [CoverageInterval(a + timedelta(hours=1), b + timedelta(hours=1))])
        assert got == Coverage(WindowStatus.INCOMPLETE, IncompleteReason.STARTED_LATE)
        assert window_coverage(w, []) == Coverage(WindowStatus.INCOMPLETE, IncompleteReason.STARTED_LATE)

    def test_gap_across_a_closed_interval_and_its_successor(self) -> None:
        a, b = self.window()
        w = session_window(WEDNESDAY)
        straddles = [
            CoverageInterval(a - timedelta(days=1), a + timedelta(hours=1)),
            CoverageInterval(a + timedelta(hours=3), b + timedelta(days=1)),
        ]
        assert window_coverage(w, straddles) == Coverage(WindowStatus.INCOMPLETE, IncompleteReason.GAP)
        inside_hole = [
            CoverageInterval(a - timedelta(days=3), a - timedelta(days=2)),
            CoverageInterval(b + timedelta(days=1), b + timedelta(days=2)),
        ]
        assert window_coverage(w, inside_hole).reason is IncompleteReason.GAP

    def test_empty_bucket_is_a_zero_inside_coverage_and_nothing_outside(self) -> None:
        a, b = self.window()
        w = session_window(WEDNESDAY)
        inside = observe(w, [], [CoverageInterval(a, b)])
        assert inside.coverage.status is WindowStatus.COMPLETE
        assert inside.counts == Counts(0, 0, 0)
        outside = observe(w, [], [CoverageInterval(b, b + timedelta(hours=1))])
        assert outside.coverage.status is WindowStatus.INCOMPLETE
        # Its counts are a sum of nothing, and its status says so: never a velocity.
        assert session_figure(WEDNESDAY, [], [CoverageInterval(b, b + timedelta(hours=1))]).velocity is None

    def test_stalled_for_a_window_ending_after_the_front(self) -> None:
        a, b = self.window()
        w = session_window(WEDNESDAY)
        front = a + timedelta(hours=2)
        stalled_at = a + timedelta(hours=3)
        open_ = [CoverageInterval(a - timedelta(days=1), front)]
        stalled = Coverage(WindowStatus.INCOMPLETE, IncompleteReason.STALLED)
        assert window_coverage(w, open_, stalled_since=stalled_at) == stalled
        # Cleared: back to counting, and the same interval completes it later.
        assert window_coverage(w, open_).status is WindowStatus.COUNTING
        resumed = [CoverageInterval(a - timedelta(days=1), b)]
        assert window_coverage(w, resumed, stalled_since=stalled_at).status is WindowStatus.COMPLETE
        assert window_coverage(w, resumed).status is WindowStatus.COMPLETE
        # A window that ended at or before the front stays complete while stalled.
        earlier = session_window(date(2026, 11, 3))
        assert window_coverage(earlier, open_, stalled_since=stalled_at).status is WindowStatus.COMPLETE

    def test_stalled_leaves_started_late_and_gap_alone(self) -> None:
        a, b = self.window()
        w = session_window(WEDNESDAY)
        stalled_at = b + timedelta(hours=1)
        late = [CoverageInterval(a + timedelta(hours=1), a + timedelta(hours=2))]
        assert window_coverage(w, late, stalled_since=stalled_at).reason is IncompleteReason.STARTED_LATE
        gap = [
            CoverageInterval(a - timedelta(days=1), a + timedelta(hours=1)),
            CoverageInterval(a + timedelta(hours=3), a + timedelta(hours=4)),
        ]
        assert window_coverage(w, gap, stalled_since=stalled_at).reason is IncompleteReason.GAP

    def test_stalled_window_prints_no_figure(self) -> None:
        history = sessions_before(PROV_DAY, BASELINE_SPAN)
        rows, intervals = provisional_case(NINETY, timedelta(minutes=5))
        figure = overnight_figure(PROV_DAY, rows, intervals, now=NINETY, stalled_since=NINETY)
        assert figure.coverage == Coverage(WindowStatus.INCOMPLETE, IncompleteReason.STALLED)
        assert figure.provisional is False
        assert figure.velocity is None
        # Cleared, the same walk is provisional again.
        assert overnight_figure(PROV_DAY, rows, intervals, now=NINETY).provisional is True
        session = session_figure(
            PROV_DAY, session_rows(history, 1), intervals, stalled_since=NINETY
        )
        assert session.coverage.reason is IncompleteReason.STALLED
        assert session.velocity is None

    def test_naive_stalled_since_is_refused(self) -> None:
        a, _ = self.window()
        with pytest.raises(ValueError, match="aware"):
            window_coverage(
                session_window(WEDNESDAY),
                [CoverageInterval(a, a + timedelta(hours=1))],
                stalled_since=datetime(2026, 11, 4, 15, 0),
            )

    def test_counted_through_is_the_newest_interval_end(self) -> None:
        a, b = self.window()
        assert counted_through([]) is None
        assert counted_through([CoverageInterval(a, b), CoverageInterval(a - timedelta(days=9), a)]) == b

    def test_window_counts_take_only_buckets_inside(self) -> None:
        w = session_window(WEDNESDAY)
        rows = buckets_over(w.start - BUCKET_LENGTH, w.end + BUCKET_LENGTH, per_bucket=2)
        assert window_counts(w, rows).mentions == 2 * 13


# --------------------------------------------------------------------------
# Baselines and velocities
# --------------------------------------------------------------------------

# A Friday with 45 ordinary full sessions before it (back into October; the
# 2026-11-27 half-day is among them, which the per-minute comparison absorbs).
SHOWN = date(2026, 12, 4)


def covered_from(day: date) -> list[CoverageInterval]:
    """One interval from ``day``'s overnight start until well after ``SHOWN``."""
    return [CoverageInterval(overnight_window(day).start, session_window(SHOWN).end + timedelta(hours=2))]


def session_rows(days: Iterable[date], per_bucket: int) -> list[BucketCounts]:
    rows: list[BucketCounts] = []
    for day in days:
        w = session_window(day)
        rows += buckets_over(w.start, w.end, per_bucket)
    return rows


def overnight_rows(days: Iterable[date], per_bucket: int) -> list[BucketCounts]:
    rows: list[BucketCounts] = []
    for day in days:
        w = overnight_window(day)
        rows += buckets_over(w.start, w.end, per_bucket)
    return rows


class TestSessionBaseline:
    @pytest.mark.parametrize(("complete", "forming"), [(29, True), (30, False)])
    def test_29_is_forming_and_30_forms(self, complete: int, forming: bool) -> None:
        history = sessions_before(SHOWN, BASELINE_SPAN)
        first_covered = history[-complete]
        rows = session_rows(history, 1) + session_rows([SHOWN], 2)
        figure = session_figure(SHOWN, rows, covered_from(first_covered))
        assert figure.baseline.complete == complete
        # The sessions before the walk began predate it: not incomplete.
        assert figure.baseline.incomplete == 0
        assert figure.baseline.forming is forming
        if forming:
            assert figure.velocity is None
            assert figure.baseline.rate is None
            assert figure.baseline_per_window is None
        else:
            assert figure.velocity == Decimal("2.00")
            assert figure.baseline_per_window == Decimal("13.00")

    @pytest.mark.parametrize(("lost", "forming"), [(15, False), (16, True)])
    def test_15_lost_in_45_forms_and_16_is_forming(self, lost: int, forming: bool) -> None:
        windows = [session_window(d) for d in sessions_before(SHOWN, BASELINE_SPAN)]
        # Lose every third window first, so the losses interleave the span.
        lost_idx = set(sorted(range(BASELINE_SPAN), key=lambda i: (i % 3 != 0, i))[:lost])
        history = [
            Observation(
                w,
                Coverage(WindowStatus.INCOMPLETE, IncompleteReason.GAP)
                if i in lost_idx
                else Coverage(WindowStatus.COMPLETE, None),
                Counts(13, 0, 0),
            )
            for i, w in enumerate(windows)
        ]
        got = baseline(history, walk_start=windows[0].start)
        assert got.forming is forming
        assert got.complete == BASELINE_SPAN - lost
        assert got.incomplete == lost
        assert (got.rate is None) is forming

    def test_walk_begun_12_sessions_ago_with_3_lost_reads_12_of_30_3_incomplete(self) -> None:
        history = sessions_before(SHOWN, BASELINE_SPAN)
        since = history[-15:]
        # Three sessions inside the walk lost to gaps: each interval stops an
        # hour into the session, and the next resumes at its close.
        lost = [since[2], since[7], since[11]]
        cuts: list[CoverageInterval] = []
        start = overnight_window(since[0]).start
        for day in lost:
            w = session_window(day)
            cuts.append(CoverageInterval(start, w.start + timedelta(hours=1)))
            start = w.end
        cuts.append(CoverageInterval(start, session_window(SHOWN).end + timedelta(hours=1)))
        figure = session_figure(SHOWN, session_rows(history, 1), cuts)
        assert figure.baseline == Baseline(complete=12, incomplete=3, forming=True, rate=None)
        assert figure.velocity is None

    def test_the_window_holding_the_first_start_counts_and_those_before_do_not(self) -> None:
        history = sessions_before(SHOWN, BASELINE_SPAN)
        end = session_window(SHOWN).end + timedelta(hours=1)
        first = session_window(history[-12])
        # The walk began an hour into history[-12]: that session is started_late
        # and counts; the 33 sessions wholly before it do not.
        inside = session_figure(SHOWN, [], [CoverageInterval(first.start + timedelta(hours=1), end)])
        assert inside.baseline.complete == 11
        assert inside.baseline.incomplete == 1
        # Begun exactly at its close: history[-12] ends at the walk's start, so
        # it predates the walk too.
        at_close = session_figure(SHOWN, [], [CoverageInterval(first.end, end)])
        assert at_close.baseline.complete == 11
        assert at_close.baseline.incomplete == 0
        # Each predating window is still served as started_late on its own.
        assert window_coverage(session_window(history[0]), [CoverageInterval(first.end, end)]).reason is (
            IncompleteReason.STARTED_LATE
        )

    def test_no_coverage_at_all_counts_nothing_as_incomplete(self) -> None:
        figure = session_figure(SHOWN, [], [])
        assert figure.baseline == Baseline(complete=0, incomplete=0, forming=True, rate=None)

    def test_uses_the_30_most_recent_complete_windows(self) -> None:
        history = sessions_before(SHOWN, BASELINE_SPAN)
        # The oldest 15 are loud; only the newest 30 may count.
        rows = session_rows(history[:15], 9) + session_rows(history[15:], 1) + session_rows([SHOWN], 1)
        figure = session_figure(SHOWN, rows, covered_from(history[0]))
        assert figure.baseline.complete == BASELINE_NEEDS
        assert figure.baseline.incomplete == 0
        assert figure.velocity == Decimal("1.00")

    def test_incomplete_windows_are_excluded_and_counted(self) -> None:
        history = sessions_before(SHOWN, BASELINE_SPAN)
        # A gap swallows history[40] (loud), so it must not move the mean.
        hole_start = session_window(history[40]).start + timedelta(minutes=5)
        hole_end = session_window(history[40]).end + timedelta(hours=1)
        intervals = [
            CoverageInterval(overnight_window(history[0]).start, hole_start),
            CoverageInterval(hole_end, session_window(SHOWN).end + timedelta(hours=1)),
        ]
        rows = session_rows(history, 1) + session_rows([history[40]], 50) + session_rows([SHOWN], 1)
        figure = session_figure(SHOWN, _dedupe(rows), intervals)
        assert figure.baseline.incomplete == 1
        assert figure.baseline.complete == 30
        assert figure.velocity == Decimal("1.00")

    def test_a_zero_mention_complete_session_is_a_real_zero(self) -> None:
        history = sessions_before(SHOWN, BASELINE_SPAN)
        newest = history[-30:]
        # Half the 30 baseline sessions are silent; the mean halves with them.
        rows = session_rows(newest[::2], 2) + session_rows([SHOWN], 1)
        figure = session_figure(SHOWN, rows, covered_from(newest[0]))
        assert figure.baseline.complete == 30
        assert figure.baseline.forming is False
        # 15 of 30 sessions at 2/bucket and 15 at 0: mean 1/bucket.
        assert figure.velocity == Decimal("1.00")
        silent = session_figure(SHOWN, session_rows(newest[::2], 2), covered_from(newest[0]))
        assert silent.counts.mentions == 0
        assert silent.velocity == Decimal("0.00")

    def test_all_zero_baseline_is_formed_but_prints_no_velocity(self) -> None:
        history = sessions_before(SHOWN, BASELINE_SPAN)
        figure = session_figure(SHOWN, session_rows([SHOWN], 1), covered_from(history[-30]))
        assert figure.baseline.forming is False
        assert figure.baseline.rate == Decimal(0)
        assert figure.velocity is None
        assert figure.baseline_per_window == Decimal("0.00")

    def test_full_day_velocity_is_mentions_over_mean(self) -> None:
        history = sessions_before(SHOWN, BASELINE_SPAN)
        rows = session_rows(history, 3) + [BucketCounts(session_window(SHOWN).start, 7, 0, 0)]
        figure = session_figure(SHOWN, rows, covered_from(history[0]))
        # 7 mentions against a mean of 39: 0.1794... -> 0.18.
        assert figure.velocity == Decimal("0.18")
        assert figure.baseline_per_window == Decimal("39.00")
        assert figure.velocity is not None
        assert figure.velocity.as_tuple().exponent == -2

    def test_half_day_compares_per_minute_rates(self) -> None:
        half_day = date(2026, 11, 27)
        history = sessions_before(half_day, BASELINE_SPAN)
        rows = session_rows(history, 1) + session_rows([half_day], 1)
        intervals = [CoverageInterval(overnight_window(history[0]).start, session_window(half_day).end)]
        figure = session_figure(half_day, rows, intervals)
        # 7 mentions in 210 minutes against 13 in 390: the same rate, 1.00,
        # where a raw count would read 0.54.
        assert figure.counts.mentions == 7
        assert figure.velocity == Decimal("1.00")
        assert figure.baseline_per_window == Decimal("7.00")

    def test_today_in_session_has_counts_and_no_velocity(self) -> None:
        history = sessions_before(SHOWN, BASELINE_SPAN)
        w = session_window(SHOWN)
        front = w.start + timedelta(hours=2)
        rows = session_rows(history, 1) + buckets_over(w.start, front, 4)
        intervals = [CoverageInterval(overnight_window(history[0]).start, front)]
        figure = session_figure(SHOWN, rows, intervals)
        assert figure.coverage.status is WindowStatus.COUNTING
        assert figure.counts.mentions == 16
        assert figure.velocity is None
        assert figure.provisional is False

    def test_baseline_refuses_mixed_or_duplicate_history(self) -> None:
        s = session_window(SHOWN)
        o = overnight_window(SHOWN)
        ok = Coverage(WindowStatus.COMPLETE, None)
        with pytest.raises(ValueError, match="kind"):
            baseline([Observation(s, ok, Counts(1, 0, 0)), Observation(o, ok, Counts(1, 0, 0))], walk_start=o.start)
        with pytest.raises(ValueError, match="duplicate"):
            baseline([Observation(s, ok, Counts(1, 0, 0)), Observation(s, ok, Counts(1, 0, 0))], walk_start=s.start)


def _dedupe(rows: list[BucketCounts]) -> list[BucketCounts]:
    """Keep the last row per start, so a test can overwrite a window's counts."""
    by_start: dict[datetime, BucketCounts] = {}
    for row in rows:
        by_start[row.start] = row
    return list(by_start.values())


class TestOvernightBaseline:
    MONDAY = date(2026, 11, 9)  # after a 65.5-hour weekend

    def intervals(self, first: date) -> list[CoverageInterval]:
        return [CoverageInterval(overnight_window(first).start, session_window(self.MONDAY).end)]

    @pytest.mark.parametrize(("complete", "forming"), [(29, True), (30, False)])
    def test_29_is_forming_and_30_forms(self, complete: int, forming: bool) -> None:
        history = sessions_before(self.MONDAY, BASELINE_SPAN)
        rows = overnight_rows([*history, self.MONDAY], 1)
        figure = overnight_figure(self.MONDAY, rows, self.intervals(history[-complete]), now=session_window(self.MONDAY).end)
        assert figure.baseline.complete == complete
        assert figure.baseline.incomplete == 0
        assert figure.baseline.forming is forming
        assert (figure.velocity is None) is forming

    @pytest.mark.parametrize(("lost", "forming"), [(15, False), (16, True)])
    def test_15_lost_in_45_forms_and_16_is_forming(self, lost: int, forming: bool) -> None:
        windows = [overnight_window(d) for d in sessions_before(self.MONDAY, BASELINE_SPAN)]
        history = [
            Observation(
                w,
                Coverage(WindowStatus.INCOMPLETE, IncompleteReason.STARTED_LATE)
                if i < lost
                else Coverage(WindowStatus.COMPLETE, None),
                Counts(35, 0, 0),
            )
            for i, w in enumerate(windows)
        ]
        got = baseline(history, walk_start=windows[0].start)
        assert got.forming is forming
        assert got.incomplete == lost

    def test_weekend_at_the_weekday_per_hour_mean_is_1_00_not_3_74(self) -> None:
        history = sessions_before(self.MONDAY, BASELINE_SPAN)
        # Two mentions an hour in every overnight, weeknight or weekend.
        rows = overnight_rows([*history, self.MONDAY], 1)
        figure = overnight_figure(self.MONDAY, rows, self.intervals(history[0]), now=session_window(self.MONDAY).end)
        assert figure.window.length == Decimal("65.5")
        assert figure.counts.mentions == 131
        assert figure.velocity == Decimal("1.00")
        assert figure.baseline.rate == Decimal(2)
        assert figure.baseline_per_window == Decimal("131.00")
        assert figure.provisional is False


# --------------------------------------------------------------------------
# The provisional overnight
# --------------------------------------------------------------------------

# Overnight Tue 2026-11-03 16:00 EST -> Wed 2026-11-04 09:30 EST: 17.5 h, so
# 90% has elapsed at 07:45 ET (12:45Z) and 89% at 07:34:30 ET.
PROV_DAY = date(2026, 11, 4)
NINETY = datetime(2026, 11, 4, 12, 45, tzinfo=UTC)
EIGHTY_NINE = datetime(2026, 11, 4, 12, 34, 30, tzinfo=UTC)


def provisional_case(now: datetime, behind: timedelta) -> tuple[list[BucketCounts], list[CoverageInterval]]:
    history = sessions_before(PROV_DAY, BASELINE_SPAN)
    w = overnight_window(PROV_DAY)
    front = now - behind
    rows = overnight_rows(history, 1) + buckets_over(w.start, bucket_start(front) + BUCKET_LENGTH, 1)
    return rows, [CoverageInterval(overnight_window(history[0]).start, front)]


class TestProvisionalOvernight:
    @pytest.mark.parametrize(
        ("now", "printed"),
        [(EIGHTY_NINE, False), (NINETY - timedelta(microseconds=1), False), (NINETY, True)],
    )
    def test_89_percent_is_not_printed_and_90_is(self, now: datetime, printed: bool) -> None:
        rows, intervals = provisional_case(now, timedelta(minutes=5))
        figure = overnight_figure(PROV_DAY, rows, intervals, now=now)
        assert figure.coverage.status is WindowStatus.COUNTING
        assert figure.provisional is printed
        assert (figure.velocity is not None) is printed

    @pytest.mark.parametrize(
        ("behind", "printed"),
        [(timedelta(minutes=31), False), (timedelta(minutes=30), True)],
    )
    def test_31_minutes_behind_is_not_printed_and_30_is(self, behind: timedelta, printed: bool) -> None:
        now = NINETY + timedelta(minutes=40)
        rows, intervals = provisional_case(now, behind)
        figure = overnight_figure(PROV_DAY, rows, intervals, now=now)
        assert figure.provisional is printed

    def test_provisional_rate_is_over_the_time_counted(self) -> None:
        now = NINETY
        rows, intervals = provisional_case(now, timedelta(minutes=30))
        figure = overnight_figure(PROV_DAY, rows, intervals, now=now)
        # Counted through 12:15Z: 15.25 h seen, buckets 21:00Z..12:00Z = 31.
        assert figure.measured_through == datetime(2026, 11, 4, 12, 15, tzinfo=UTC)
        assert figure.counts.mentions == 31
        # 31 / 15.25 = 2.0328 an hour against 2: 1.0164 -> 1.02.
        assert figure.velocity == Decimal("1.02")
        assert figure.baseline_per_window == Decimal("30.50")

    def test_not_provisional_once_the_open_has_passed(self) -> None:
        w = overnight_window(PROV_DAY)
        now = w.end + timedelta(minutes=10)
        rows, intervals = provisional_case(now, timedelta(minutes=20))
        # The walk is still before 09:30: draining, not provisional.
        intervals = [CoverageInterval(intervals[0].start, w.end - timedelta(minutes=1))]
        figure = overnight_figure(PROV_DAY, rows, intervals, now=now)
        assert figure.coverage.status is WindowStatus.COUNTING
        assert figure.provisional is False
        assert figure.velocity is None

    def test_not_provisional_when_started_late(self) -> None:
        w = overnight_window(PROV_DAY)
        rows, _ = provisional_case(NINETY, timedelta(minutes=5))
        intervals = [CoverageInterval(w.start + timedelta(hours=1), NINETY)]
        figure = overnight_figure(PROV_DAY, rows, intervals, now=NINETY)
        assert figure.provisional is False
        assert figure.velocity is None


# --------------------------------------------------------------------------
# The panel's two windows (S7)
# --------------------------------------------------------------------------


def symbol(
    ticker: str,
    rows: Iterable[BucketCounts],
    intervals: Iterable[CoverageInterval],
    stalled_since: datetime | None = None,
) -> SymbolCounts:
    return SymbolCounts(ticker, tuple(rows), tuple(intervals), stalled_since)


class TestPanelOvernight:
    @pytest.mark.parametrize(
        ("now", "day", "in_progress"),
        [
            # Wed 2026-11-04: until 07:45 the panel shows the overnight that
            # ended at Tuesday's open; from 07:45:00 the one in progress.
            (et(2026, 11, 4, 7, 44), date(2026, 11, 3), False),
            (et(2026, 11, 4, 7, 44, 59), date(2026, 11, 3), False),
            (et(2026, 11, 4, 7, 45), date(2026, 11, 4), True),
            (et(2026, 11, 4, 9, 29, 59), date(2026, 11, 4), True),
            # From the open it is the one that ended at the latest open.
            (et(2026, 11, 4, 9, 30), date(2026, 11, 4), False),
            # The evening: the night has begun but is under 90%: still this morning's.
            (et(2026, 11, 4, 17, 0), date(2026, 11, 4), False),
            # Monday after a weekend: 90% of 65.5 h is 02:57 ET, so from launch.
            (et(2026, 11, 9, 2, 56), date(2026, 11, 6), False),
            (et(2026, 11, 9, 2, 57), date(2026, 11, 9), True),
            (et(2026, 11, 9, 7, 0), date(2026, 11, 9), True),
            # Saturday: the weekend is in progress but short of 90%.
            (et(2026, 11, 7, 12, 0), date(2026, 11, 6), False),
        ],
    )
    def test_from_the_clock_and_calendar(self, now: datetime, day: date, in_progress: bool) -> None:
        got = panel_overnight(now)
        assert got == PanelOvernight(overnight_window(day), in_progress)

    def test_overnight_in_progress(self) -> None:
        assert overnight_in_progress(et(2026, 11, 7, 15, 0)) == date(2026, 11, 9)
        assert overnight_in_progress(et(2026, 11, 6, 16, 0)) == date(2026, 11, 9)
        assert overnight_in_progress(et(2026, 11, 4, 9, 29, 59)) == date(2026, 11, 4)
        # Inside a session there is no overnight in progress.
        assert overnight_in_progress(et(2026, 11, 4, 9, 30)) is None

    def test_session_in_progress(self) -> None:
        assert session_in_progress(et(2026, 11, 4, 9, 30)) == date(2026, 11, 4)
        assert session_in_progress(et(2026, 11, 4, 15, 59, 59)) == date(2026, 11, 4)
        assert session_in_progress(et(2026, 11, 4, 16, 0)) is None
        assert session_in_progress(et(2026, 11, 27, 13, 0)) is None  # half-day closed
        assert session_in_progress(et(2026, 11, 7, 12, 0)) is None  # Saturday


class TestPanelSession:
    def test_newest_session_complete_for_any_row(self) -> None:
        w = session_window(SHOWN)
        now = w.end + timedelta(minutes=5)
        behind = [CoverageInterval(w.start - timedelta(days=10), w.end - timedelta(minutes=20))]
        through = [CoverageInterval(w.start - timedelta(days=10), w.end + timedelta(minutes=1))]
        # Nobody through Friday's close yet: Thursday.
        assert panel_session(now, [behind]) == date(2026, 12, 3)
        # One row through it is enough.
        assert panel_session(now, [behind, through]) == SHOWN
        assert panel_session(now, []) is None
        assert panel_session(now, [[]]) is None

    def test_a_complete_session_older_than_45_sessions_is_still_as_of(self) -> None:
        old = sessions_before(SHOWN, 50)[0]
        w = session_window(old)
        now = session_window(SHOWN).end + timedelta(hours=1)
        # Covered through that one session and never since: every later
        # session is counting, so the old one is the newest complete.
        assert panel_session(now, [[CoverageInterval(w.start, w.end)]]) == old
        # Covered from just after its open: nothing is complete, so null.
        assert panel_session(now, [[CoverageInterval(w.start + timedelta(minutes=1), w.end)]]) is None

    def test_a_session_still_open_is_never_as_of(self) -> None:
        w = session_window(SHOWN)
        future = [CoverageInterval(w.start - timedelta(days=10), w.end + timedelta(days=1))]
        assert panel_session(w.start + timedelta(hours=1), [future]) == date(2026, 12, 3)


class TestSocialPanel:
    MONDAY = date(2026, 11, 9)
    NOW = et(2026, 11, 9, 7, 0)  # the launcher's start, during the drain

    def test_monday_mixed_case_every_row_on_one_window(self) -> None:
        history = sessions_before(self.MONDAY, BASELINE_SPAN)
        friday = date(2026, 11, 6)
        weekend = overnight_window(self.MONDAY)
        start = overnight_window(history[0]).start
        # Two an hour in every overnight, five a bucket in every session.
        base = overnight_rows(history, 1) + session_rows(history, 5)
        # SPY is caught up (5 minutes behind): provisional on the weekend.
        spy_front = self.NOW - timedelta(minutes=5)
        spy = symbol(
            "SPY",
            base + buckets_over(weekend.start, bucket_start(spy_front) + BUCKET_LENGTH, 1),
            [CoverageInterval(start, spy_front)],
        )
        # AAPL is still draining, through Sat 09:58: counting, no number.
        aapl_front = et(2026, 11, 7, 9, 58)
        aapl = symbol(
            "AAPL",
            base + buckets_over(weekend.start, bucket_start(aapl_front) + BUCKET_LENGTH, 1),
            [CoverageInterval(start, aapl_front)],
        )
        # HD's walk stopped inside Friday's session: Friday is counting for it.
        hd_front = et(2026, 11, 6, 14, 0)
        hd = symbol("HD", base, [CoverageInterval(start, hd_front)])
        panel = social_panel([hd, aapl, spy], self.NOW)

        assert panel.as_of == friday
        assert panel.overnight == PanelOvernight(weekend, in_progress=True)
        assert panel.in_session is None
        by = {row.ticker: row for row in panel.rows}
        for row in panel.rows:
            # Pinned: every row carries exactly the panel's two windows.
            assert row.session is not None and row.session.window == session_window(friday)
            assert row.overnight is not None and row.overnight.window == weekend
            assert row.today is None

        spy_night = by["SPY"].overnight
        assert spy_night is not None
        assert spy_night.provisional is True
        assert spy_night.velocity is not None
        assert spy_night.coverage.status is WindowStatus.COUNTING

        aapl_night = by["AAPL"].overnight
        assert aapl_night is not None
        assert aapl_night.coverage.status is WindowStatus.COUNTING
        assert aapl_night.provisional is False
        assert aapl_night.velocity is None
        assert by["AAPL"].counted_through == aapl_front

        hd_session = by["HD"].session
        assert hd_session is not None
        assert hd_session.coverage.status is WindowStatus.COUNTING
        assert hd_session.velocity is None
        hd_night = by["HD"].overnight
        assert hd_night is not None and hd_night.velocity is None

        # AAPL and SPY completed Friday: 5 a bucket against 5 a bucket.
        for ticker in ("AAPL", "SPY"):
            session = by[ticker].session
            assert session is not None
            assert session.coverage.status is WindowStatus.COMPLETE
            assert session.velocity == Decimal("1.00")

    def test_in_session_carries_today_counts_and_no_velocity(self) -> None:
        history = sessions_before(SHOWN, BASELINE_SPAN)
        w = session_window(SHOWN)
        now = w.start + timedelta(hours=2, minutes=5)
        front = w.start + timedelta(hours=2)
        rows = session_rows(history, 1) + buckets_over(w.start, front, 4)
        panel = social_panel([symbol("SPY", rows, [CoverageInterval(overnight_window(history[0]).start, front)])], now)
        assert panel.in_session == SHOWN
        assert panel.as_of == date(2026, 12, 3)
        assert panel.overnight == PanelOvernight(overnight_window(SHOWN), in_progress=False)
        (row,) = panel.rows
        assert row.today is not None
        assert row.today.counts.mentions == 16
        assert row.today.coverage.status is WindowStatus.COUNTING
        assert row.session is not None and row.session.window == session_window(date(2026, 12, 3))

    def test_no_complete_session_leaves_as_of_and_session_null(self) -> None:
        panel = social_panel([symbol("SPY", [], [])], et(2026, 11, 4, 12, 0))
        assert panel.as_of is None
        (row,) = panel.rows
        assert row.session is None
        assert row.overnight is not None
        assert row.overnight.coverage.reason is IncompleteReason.STARTED_LATE
        assert row.counted_through is None

    def test_server_order_velocity_desc_then_forming_then_none(self) -> None:
        history = sessions_before(SHOWN, BASELINE_SPAN)
        end = session_window(SHOWN).end + timedelta(hours=1)
        full = [CoverageInterval(overnight_window(history[0]).start, end)]
        young = [CoverageInterval(overnight_window(history[-3]).start, end)]
        quiet = session_rows(history, 1)
        symbols = [
            symbol("ZZZ", quiet + session_rows([SHOWN], 1), full),   # 1.00
            symbol("AAA", quiet + session_rows([SHOWN], 3), full),   # 3.00
            symbol("MMM", quiet + session_rows([SHOWN], 3), full),   # 3.00, after AAA
            symbol("BBB", quiet, young),                             # forming
            symbol("CCC", quiet, [CoverageInterval(end, end)]),      # forming (nothing seen)
            # Formed, but its walk stopped inside the session: no velocity, last.
            symbol("ABC", quiet, [CoverageInterval(full[0].start, session_window(SHOWN).start + timedelta(hours=1))]),
        ]
        panel = social_panel(symbols, end)
        assert panel.as_of == SHOWN
        assert [row.ticker for row in panel.rows] == ["AAA", "MMM", "ZZZ", "BBB", "CCC", "ABC"]
        abc = panel.rows[-1].session
        assert abc is not None and abc.baseline.forming is False and abc.velocity is None

    def test_a_stalled_row_is_stalled_for_both_windows_past_its_front(self) -> None:
        # Wed 2026-11-04 at 08:00 ET: asOf is Tuesday, the overnight in progress.
        now = et(2026, 11, 4, 8, 0)
        history = sessions_before(PROV_DAY, BASELINE_SPAN)
        start = overnight_window(history[0]).start
        rows = overnight_rows(history, 1) + session_rows(history, 1)
        # HD's walk stalled at 09:12 Tuesday, inside Tuesday's session.
        hd_front = et(2026, 11, 3, 9, 12)
        spy_front = now - timedelta(minutes=5)
        panel = social_panel(
            [
                symbol("HD", rows, [CoverageInterval(start, hd_front)], stalled_since=et(2026, 11, 3, 11, 0)),
                symbol("SPY", rows, [CoverageInterval(start, spy_front)]),
            ],
            now,
        )
        assert panel.as_of == date(2026, 11, 3)
        by = {row.ticker: row for row in panel.rows}
        hd = by["HD"]
        assert hd.stalled_since == et(2026, 11, 3, 11, 0)
        for figure in (hd.session, hd.overnight):
            assert figure is not None
            assert figure.coverage == Coverage(WindowStatus.INCOMPLETE, IncompleteReason.STALLED)
            assert figure.velocity is None
        assert by["SPY"].stalled_since is None
        spy_night = by["SPY"].overnight
        assert spy_night is not None and spy_night.provisional is True

    def test_duplicate_ticker_is_refused(self) -> None:
        with pytest.raises(ValueError, match="duplicate ticker"):
            social_panel([symbol("SPY", [], []), symbol("SPY", [], [])], et(2026, 11, 4, 12, 0))


# --------------------------------------------------------------------------
# Bull share
# --------------------------------------------------------------------------


class TestBullShare:
    def test_19_labelled_is_withheld_and_20_is_shown(self) -> None:
        assert LABEL_FLOOR == 20
        assert Counts(40, 15, 4).labeled == 19
        assert Counts(40, 15, 4).bull_share is None
        assert Counts(40, 15, 5).labeled == 20
        assert Counts(40, 15, 5).bull_share == 75

    def test_share_is_an_integer_percentage(self) -> None:
        share = Counts(300, 215, 63).bull_share
        assert share == 77  # 215 / 278 = 77.34%
        assert type(share) is int

    def test_an_exact_half_rounds_up(self) -> None:
        # 13 / 40 = 32.5%: ROUND_HALF_UP, the codebase's display rounding.
        assert Counts(40, 13, 27).bull_share == 33

    def test_labeled_is_bullish_plus_bearish(self) -> None:
        counts = window_counts(
            session_window(WEDNESDAY),
            [
                BucketCounts(session_window(WEDNESDAY).start, 10, 6, 3),
                BucketCounts(session_window(WEDNESDAY).start + BUCKET_LENGTH, 30, 9, 2),
            ],
        )
        assert counts == Counts(40, 15, 5)
        assert counts.labeled == 20

    def test_impossible_counts_are_refused(self) -> None:
        with pytest.raises(ValueError):
            Counts(3, 2, 2)


# --------------------------------------------------------------------------
# Determinism
# --------------------------------------------------------------------------


class TestDeterminism:
    def test_same_rows_in_any_order_give_the_same_figures(self) -> None:
        history = sessions_before(SHOWN, BASELINE_SPAN)
        rows = session_rows(history, 2) + overnight_rows([*history, SHOWN], 1) + session_rows([SHOWN], 3)
        hole = session_window(history[20])
        intervals = [
            CoverageInterval(overnight_window(history[0]).start, hole.start + timedelta(hours=1)),
            CoverageInterval(hole.end, session_window(SHOWN).end + timedelta(hours=1)),
        ]
        now = session_window(SHOWN).end + timedelta(hours=1)
        expected_s = session_figure(SHOWN, rows, intervals)
        expected_o = overnight_figure(SHOWN, rows, intervals, now=now)
        rng = random.Random(20261220)
        for _ in range(5):
            r, i = list(rows), list(intervals)
            rng.shuffle(r)
            rng.shuffle(i)
            assert session_figure(SHOWN, r, i) == expected_s
            assert overnight_figure(SHOWN, r, i, now=now) == expected_o
        assert all_starts(rows)  # non-trivial input

    def test_panel_is_the_same_for_symbols_in_any_order(self) -> None:
        history = sessions_before(SHOWN, BASELINE_SPAN)
        end = session_window(SHOWN).end + timedelta(hours=1)
        start = overnight_window(history[0]).start
        symbols = [
            SymbolCounts(t, tuple(session_rows([*history, SHOWN], k)), (CoverageInterval(start, end - timedelta(hours=h)),), None)
            for t, k, h in [("SPY", 1, 0), ("AAPL", 2, 0), ("HD", 1, 2), ("NVDA", 3, 0), ("MSFT", 1, 0)]
        ]
        expected = social_panel(symbols, end)
        rng = random.Random(31)
        for _ in range(5):
            shuffled = list(symbols)
            rng.shuffle(shuffled)
            assert social_panel(shuffled, end) == expected

    def test_duplicate_bucket_rows_are_refused(self) -> None:
        w = session_window(SHOWN)
        rows = [BucketCounts(w.start, 1, 0, 0), BucketCounts(w.start, 2, 0, 0)]
        with pytest.raises(ValueError, match="duplicate"):
            window_counts(w, rows)
