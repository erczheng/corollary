"""``AfterClose``: a slot a fixed offset after the calendar's close (step 8, C13).

The job that uses it is ``AfterClose(timedelta(minutes=60), trading_days)``:
17:00 ET on a full day, 14:00 ET on a half-day, nothing on a holiday. The
close is read from :mod:`corollary.calendars`, never assumed to be 16:00 --
the half-day case is the one that proves it.

Instants are written in UTC, with the ET reading beside each, because the
UTC instant is what the scheduler sleeps towards and is where a DST mistake
would show.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from corollary.calendars import NYSE_TZ, nyse_session_close
from corollary.engine.scheduler import (
    AfterClose,
    every_day,
    on_weekdays,
    trading_days,
)

UTC = timezone.utc
ONE_HOUR = timedelta(minutes=60)
TICK = timedelta(microseconds=1)

#: Wednesday 25 Nov 2026: full day, close 16:00 ET (21:00 UTC), slot 17:00 ET.
WEDNESDAY_SLOT = datetime(2026, 11, 25, 22, 0, tzinfo=UTC)
#: Friday 27 Nov 2026: half-day, close 13:00 ET (18:00 UTC), slot 14:00 ET.
HALF_DAY_SLOT = datetime(2026, 11, 27, 19, 0, tzinfo=UTC)
#: Monday 30 Nov 2026: full day, slot 17:00 ET (22:00 UTC).
MONDAY_SLOT = datetime(2026, 11, 30, 22, 0, tzinfo=UTC)


def test_a_full_day_gives_an_hour_after_the_four_oclock_close() -> None:
    schedule = AfterClose(ONE_HOUR, trading_days)
    # Wednesday 10:00 ET.
    assert schedule.next_run(datetime(2026, 11, 25, 15, 0, tzinfo=UTC)) == (
        WEDNESDAY_SLOT
    )


def test_a_half_day_gives_an_hour_after_the_early_close() -> None:
    """14:00 ET, not 17:00: the close is the calendar's 13:00, not a constant."""
    schedule = AfterClose(ONE_HOUR, trading_days)
    # Friday 09:00 ET.
    assert schedule.next_run(datetime(2026, 11, 27, 14, 0, tzinfo=UTC)) == (
        HALF_DAY_SLOT
    )


def test_a_holiday_has_no_slot_and_the_next_is_the_half_days() -> None:
    """Thanksgiving: past Wednesday's slot, the next is Friday 14:00 ET."""
    schedule = AfterClose(ONE_HOUR, trading_days)
    assert schedule.next_run(WEDNESDAY_SLOT) == HALF_DAY_SLOT
    # Thanksgiving 17:00 ET itself, when a hardcoded close would fire.
    thanksgiving_evening = datetime(2026, 11, 26, 22, 0, tzinfo=UTC)
    assert schedule.next_run(thanksgiving_evening - TICK) == HALF_DAY_SLOT


def test_a_holiday_has_no_slot_even_when_the_day_rule_accepts_it() -> None:
    """``every_day`` admits Thanksgiving and the weekend; the calendar has no close."""
    schedule = AfterClose(ONE_HOUR, every_day)
    assert schedule.next_run(WEDNESDAY_SLOT) == HALF_DAY_SLOT
    assert schedule.next_run(HALF_DAY_SLOT) == MONDAY_SLOT


def test_a_weekend_has_no_slot() -> None:
    schedule = AfterClose(ONE_HOUR, trading_days)
    assert schedule.next_run(HALF_DAY_SLOT) == MONDAY_SLOT
    # Saturday noon ET.
    assert schedule.next_run(datetime(2026, 11, 28, 17, 0, tzinfo=UTC)) == (
        MONDAY_SLOT
    )


def test_a_session_the_day_rule_refuses_has_no_slot() -> None:
    """Fridays only: Wednesday's session is skipped, Friday's half-day is not."""
    schedule = AfterClose(ONE_HOUR, on_weekdays(4))
    assert schedule.next_run(datetime(2026, 11, 23, 15, 0, tzinfo=UTC)) == (
        HALF_DAY_SLOT
    )


@pytest.mark.parametrize(
    ("asked", "expected"),
    [
        # Thu 2 Jul 17:00 EDT (21:00 UTC); Fri 3 Jul is the Independence Day
        # holiday, so the next slot is Mon 6 Jul 17:00 EDT.
        (
            datetime(2026, 7, 2, 21, 0, tzinfo=UTC),
            datetime(2026, 7, 6, 21, 0, tzinfo=UTC),
        ),
        # Fri 3 Jul 17:00 EDT itself, where a hardcoded close would fire.
        (
            datetime(2026, 7, 3, 21, 0, tzinfo=UTC) - TICK,
            datetime(2026, 7, 6, 21, 0, tzinfo=UTC),
        ),
        # Fri 4 Sep 17:00 EDT; Mon 7 Sep is Labor Day, so Tue 8 Sep 17:00 EDT.
        (
            datetime(2026, 9, 4, 21, 0, tzinfo=UTC),
            datetime(2026, 9, 8, 21, 0, tzinfo=UTC),
        ),
    ],
    ids=["independence-day", "independence-day-evening", "labor-day"],
)
def test_a_daylight_time_holiday_has_no_slot(
    asked: datetime, expected: datetime
) -> None:
    """The November cases above are all EST; these are EDT, an hour earlier in UTC."""
    assert AfterClose(ONE_HOUR, trading_days).next_run(asked) == expected


def test_a_sparse_day_rule_reaches_past_two_friday_holidays() -> None:
    """Fridays only: 25 Dec 2026 and 1 Jan 2027 are both holidays.

    The next accepted session is 8 Jan 2027, fifteen days after 24 Dec -- past
    a fixed fifteen-day search. ``None`` would tell the runner the calendar had
    run out, which it has not: it publishes to December 2027.
    """
    schedule = AfterClose(ONE_HOUR, on_weekdays(4))
    eight_january_slot = datetime(2027, 1, 8, 22, 0, tzinfo=UTC)  # 17:00 EST
    assert schedule.next_run(datetime(2026, 12, 24, 21, 10, tzinfo=UTC)) == (
        eight_january_slot
    )
    # Straight from 18 Dec's own slot, too.
    assert schedule.next_run(datetime(2026, 12, 18, 22, 0, tzinfo=UTC)) == (
        eight_january_slot
    )


def test_the_day_rule_is_read_against_the_sessions_date_not_the_run_date() -> None:
    """Fridays only, 9h after the close: Friday's session fires on Saturday ET.

    Fri 20 Nov closes 16:00 EST (21:00 UTC); +9h is Sat 21 Nov 01:00 EST. A
    rule read against the run date would refuse that slot and fire instead for
    Thursday 3 Dec's session, whose slot lands on Friday 4 Dec.
    """
    schedule = AfterClose(timedelta(hours=9), on_weekdays(4))
    slot = schedule.next_run(datetime(2026, 11, 20, 15, 0, tzinfo=UTC))
    assert slot == datetime(2026, 11, 21, 6, 0, tzinfo=UTC)
    assert slot.astimezone(NYSE_TZ).weekday() == 5


def test_a_saturday_rule_never_fires_and_is_only_asked_about_sessions() -> None:
    """No session is Saturday-dated, so a Saturday rule has no slot at all.

    Read against the run date, 9h after Friday's close would fire every
    Saturday. The rule is only ever asked about a session's date -- never a
    weekend, a holiday, or the date a slot happens to land on.
    """
    asked: list[date] = []
    saturdays = on_weekdays(5)

    def recording(day: date) -> bool:
        asked.append(day)
        return saturdays(day)

    schedule = AfterClose(timedelta(hours=9), recording)
    assert schedule.next_run(datetime(2026, 11, 20, 15, 0, tzinfo=UTC)) is None
    assert asked
    assert all(nyse_session_close(day) is not None for day in asked)


def test_the_slot_follows_the_close_across_the_autumn_dst_change() -> None:
    """17:00 ET is 21:00 UTC on Fri 30 Oct (EDT) and 22:00 UTC on Mon 2 Nov (EST)."""
    schedule = AfterClose(ONE_HOUR, trading_days)
    friday = schedule.next_run(datetime(2026, 10, 30, 14, 0, tzinfo=UTC))
    assert friday == datetime(2026, 10, 30, 21, 0, tzinfo=UTC)
    monday = schedule.next_run(friday)
    assert monday == datetime(2026, 11, 2, 22, 0, tzinfo=UTC)


def test_the_slot_follows_the_close_across_the_spring_dst_change() -> None:
    """17:00 ET is 22:00 UTC on Fri 6 Mar (EST) and 21:00 UTC on Mon 9 Mar (EDT)."""
    schedule = AfterClose(ONE_HOUR, trading_days)
    friday = schedule.next_run(datetime(2026, 3, 6, 15, 0, tzinfo=UTC))
    assert friday == datetime(2026, 3, 6, 22, 0, tzinfo=UTC)
    monday = schedule.next_run(friday)
    assert monday == datetime(2026, 3, 9, 21, 0, tzinfo=UTC)


def test_next_run_is_strictly_after_like_at_time() -> None:
    """Asked at the slot, the answer is the next one; a microsecond before, this one.

    ``Schedule.next_run`` is strictly after, which :class:`AtTime` also honours.
    """
    schedule = AfterClose(ONE_HOUR, trading_days)
    assert schedule.next_run(WEDNESDAY_SLOT - TICK) == WEDNESDAY_SLOT
    assert schedule.next_run(WEDNESDAY_SLOT) == HALF_DAY_SLOT
    assert schedule.next_run(HALF_DAY_SLOT - TICK) == HALF_DAY_SLOT
    assert schedule.next_run(HALF_DAY_SLOT) == MONDAY_SLOT


def test_a_zero_offset_runs_at_the_close_itself() -> None:
    schedule = AfterClose(timedelta(0), trading_days)
    half_day_close = datetime(2026, 11, 27, 18, 0, tzinfo=UTC)
    assert schedule.next_run(WEDNESDAY_SLOT) == half_day_close


def test_an_offset_past_midnight_is_still_found_on_the_next_et_date() -> None:
    """Close 16:00 + 9h is 01:00 ET the next day; asked at 00:30 ET, it is still ahead.

    The session's date is the day before the asking instant's ET date, so the
    search has to start a day back rather than at "today".
    """
    schedule = AfterClose(timedelta(hours=9), trading_days)
    # Tuesday 24 Nov 00:30 ET = 05:30 UTC; Monday's slot is 01:00 ET = 06:00 UTC.
    assert schedule.next_run(datetime(2026, 11, 24, 5, 30, tzinfo=UTC)) == (
        datetime(2026, 11, 24, 6, 0, tzinfo=UTC)
    )


def test_a_date_past_the_published_calendar_has_no_next_run() -> None:
    far = datetime(2100, 1, 4, 12, 0, tzinfo=UTC)
    assert AfterClose(ONE_HOUR, trading_days).next_run(far) is None


def test_a_calendar_build_failure_raises_rather_than_reading_as_exhausted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A ValueError from building the calendar is not "past the published
    # schedule". Answered as None, the runner would stop the job for good;
    # raised, it records a failure and retries at the next planning pass.
    import corollary.calendars as calendars

    class _BuildFailed(ValueError):
        pass

    def _broken() -> dict[date, object]:
        raise _BuildFailed("calendar build failed")

    monkeypatch.setattr(calendars, "_sessions", _broken)
    with pytest.raises(_BuildFailed):
        AfterClose(ONE_HOUR, trading_days).next_run(
            datetime(2026, 11, 25, 12, 0, tzinfo=UTC)
        )


def test_a_naive_instant_is_refused() -> None:
    with pytest.raises(ValueError):
        AfterClose(ONE_HOUR, trading_days).next_run(datetime(2026, 11, 25, 12))


@pytest.mark.parametrize(
    "offset",
    [-TICK, timedelta(minutes=-60), timedelta(hours=24), timedelta(days=2)],
    ids=["minus-1us", "minus-60m", "24h", "2d"],
)
def test_an_offset_outside_zero_to_a_day_is_refused(offset: timedelta) -> None:
    with pytest.raises(ValueError):
        AfterClose(offset, trading_days)


def test_the_largest_offset_under_a_day_is_accepted() -> None:
    AfterClose(timedelta(hours=24) - TICK, trading_days)


def test_describe_names_the_offset_and_the_day_rule() -> None:
    assert AfterClose(ONE_HOUR, trading_days).describe() == (
        "1:00:00 after the NYSE close on trading_days"
    )


def test_two_equal_schedules_compare_equal() -> None:
    """A job list asserts its schedule by equality, as it does for AtTime."""
    assert AfterClose(ONE_HOUR, trading_days) == AfterClose(
        timedelta(hours=1), trading_days
    )
