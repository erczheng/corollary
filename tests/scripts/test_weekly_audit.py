"""``scripts/weekly_audit.py``'s pure parts and its flow, with no real server.

What is pinned: the slot the wait is for; the deadline (the latest of now,
the slot and today's close); that a trading day before its close launches
nothing, leaving port 8000 to the owner's ``:app``; whether the status
satisfies the wait, and when it shows the slot passed with no run (exit 4);
the already-running branch; a missing ``.env`` failing fast without being
read; the server's raw output going to ``DEVNULL`` (rule 6 -- whatever it
prints outside logging is unscrubbed) while its records go to the redacted
``logs/app.log`` through ``--log-config``; the script's own log appending;
and that the log carries exception *types*, never messages or bodies.
"""

from __future__ import annotations

import importlib.util
import json
import logging
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from corollary.logpreflight import LogConfigVerdict

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "weekly_audit.py"
UTC = timezone.utc

#: Saturday 21 Nov 2026 (EST): 09:45 ET is 14:45 UTC, the slot 15:00 UTC.
SAT_0945 = datetime(2026, 11, 21, 14, 45, tzinfo=UTC)
SLOT = datetime(2026, 11, 21, 15, 0, tzinfo=UTC)
#: How long the script waits for the run: two hours for the run itself, plus
#: the scheduler's 30-minute wait for the backfill's run lock, which comes
#: before the run starts (2026-11-20). Written out rather than read from the
#: script, so a change to either constant fails here.
RUN_WINDOW = timedelta(hours=2, minutes=30)
NEXT_SLOT = SLOT + timedelta(days=7)
LAST_WEEK = "2026-11-14T15:00:00Z"
#: Last week's run finished last week: ``_body``'s default ``finishedAt`` is
#: this week's, which would make it a run still going at this slot.
LAST_WEEK_DONE = "2026-11-14T15:04:00Z"
#: When the wait reads the status, unless a case says otherwise: past the slot.
AFTER_SLOT = SLOT + timedelta(minutes=30)


@pytest.fixture()
def wa(monkeypatch: pytest.MonkeyPatch) -> Iterator[ModuleType]:
    monkeypatch.setattr(sys, "path", list(sys.path))
    spec = importlib.util.spec_from_file_location("weekly_audit", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "weekly_audit", module)
    spec.loader.exec_module(module)
    # No launch test spawns the real config check; the ones about it say so.
    module.log_config_check = lambda *_a, **_k: LogConfigVerdict(loads=True, exit_code=0)
    yield module


# ------------------------------------------------------------------- the slot


@pytest.mark.parametrize(
    ("now", "slot"),
    [
        # The 09:45 launch waits for today's 10:00, not last week's.
        (SAT_0945, SLOT),
        (SLOT, SLOT),
        (SLOT + timedelta(hours=3), SLOT),
        # A launch missed and run late waits for the Saturday just gone.
        (datetime(2026, 11, 22, 12, 0, tzinfo=UTC), SLOT),
        (datetime(2026, 11, 27, 16, 0, tzinfo=UTC), SLOT),
        # Friday belongs to the week before's Saturday.
        (datetime(2026, 11, 20, 23, 0, tzinfo=UTC), SLOT - timedelta(days=7)),
        # Saturday 00:30 UTC is still Friday evening in New York.
        (datetime(2026, 11, 21, 0, 30, tzinfo=UTC), SLOT - timedelta(days=7)),
        # July is EDT: 10:00 ET is 14:00 UTC.
        (datetime(2026, 7, 4, 13, 45, tzinfo=UTC), datetime(2026, 7, 4, 14, 0, tzinfo=UTC)),
    ],
)
def test_the_slot_is_this_weeks_saturday_1000_eastern(
    wa: ModuleType, now: datetime, slot: datetime
) -> None:
    assert wa.audit_slot_for(now) == slot


def test_the_slot_refuses_a_naive_instant(wa: ModuleType) -> None:
    with pytest.raises(ValueError):
        wa.audit_slot_for(datetime(2026, 11, 21, 9, 45))


@pytest.mark.parametrize(
    ("now", "deadline"),
    [
        # The 09:45 launch: counted from the 10:00 slot, not from 09:45.
        (SAT_0945, SLOT + RUN_WINDOW),
        # A launch before 08:00 ET would otherwise give up before the slot.
        (datetime(2026, 11, 21, 12, 0, tzinfo=UTC), SLOT + RUN_WINDOW),
        # Later the same Saturday: from now.
        (SLOT + timedelta(hours=1), SLOT + RUN_WINDOW + timedelta(hours=1)),
        # In a Monday session, the catch-up defers to the 16:00 ET close.
        (
            datetime(2026, 11, 23, 16, 0, tzinfo=UTC),
            datetime(2026, 11, 23, 21, 0, tzinfo=UTC) + RUN_WINDOW,
        ),
        # The half-day after Thanksgiving closes at 13:00 ET -- the calendar's.
        (
            datetime(2026, 11, 27, 16, 0, tzinfo=UTC),
            datetime(2026, 11, 27, 18, 0, tzinfo=UTC) + RUN_WINDOW,
        ),
        # After a close, the run window from now.
        (
            datetime(2026, 11, 23, 22, 0, tzinfo=UTC),
            datetime(2026, 11, 23, 22, 0, tzinfo=UTC) + RUN_WINDOW,
        ),
    ],
    ids=["saturday_0945", "saturday_early", "saturday_late", "in_session", "half_day",
         "after_close"],
)
def test_the_deadline_counts_from_the_latest_of_now_the_slot_and_the_close(
    wa: ModuleType, now: datetime, deadline: datetime
) -> None:
    assert wa.wait_deadline(now) == deadline


@pytest.mark.parametrize(
    ("now", "close"),
    [
        # Monday 08:00 ET: before the open is still before the close.
        (datetime(2026, 11, 23, 13, 0, tzinfo=UTC), datetime(2026, 11, 23, 21, 0, tzinfo=UTC)),
        # A moment before the half-day's 13:00 ET close.
        (
            datetime(2026, 11, 27, 17, 59, 59, tzinfo=UTC),
            datetime(2026, 11, 27, 18, 0, tzinfo=UTC),
        ),
        # At the close the session is over.
        (datetime(2026, 11, 27, 18, 0, tzinfo=UTC), None),
        (datetime(2026, 11, 23, 22, 0, tzinfo=UTC), None),
        # Weekend, and Thanksgiving (a market holiday on a Thursday).
        (SAT_0945, None),
        (datetime(2026, 11, 26, 15, 0, tzinfo=UTC), None),
    ],
    ids=["monday_0800", "half_day_before_close", "half_day_at_close", "monday_after_close",
         "saturday", "thanksgiving"],
)
def test_a_session_still_ahead_today_is_read_from_the_calendar(
    wa: ModuleType, now: datetime, close: datetime | None
) -> None:
    assert wa.session_close_ahead(now) == close


# ------------------------------------------------------------- the status


def _body(next_run_at: str | None = None, **run: Any) -> dict[str, Any]:
    base = {
        "id": 7,
        "trigger": "scheduled",
        "status": "succeeded",
        "startedAt": "2026-11-21T15:00:00.000001Z",
        "finishedAt": "2026-11-21T15:04:00Z",
    }
    base.update(run)
    return {"sources": [], "lastRun": base, "accuracyRun": None, "nextRunAt": next_run_at}


def test_last_run_parses_the_route_shape(wa: ModuleType) -> None:
    run = wa.parse_last_run(_body())
    assert run == wa.LastRun(
        id=7,
        trigger="scheduled",
        status="succeeded",
        started_at=datetime(2026, 11, 21, 15, 0, 0, 1, tzinfo=UTC),
        finished_at=datetime(2026, 11, 21, 15, 4, tzinfo=UTC),
    )
    assert wa.parse_last_run({"sources": [], "lastRun": None}) is None
    assert wa.parse_last_run(_body(status="running", finishedAt=None)).finished_at is None


def test_the_status_parses_next_run_at(wa: ModuleType) -> None:
    status = wa.parse_status(_body(next_run_at="2026-11-28T15:00:00Z"))
    assert status.next_run_at == NEXT_SLOT
    assert status.last_run == wa.parse_last_run(_body())
    assert wa.parse_status({"sources": [], "lastRun": None, "nextRunAt": None}) == wa.AuditStatus(
        last_run=None, next_run_at=None
    )


@pytest.mark.parametrize(
    "body",
    [
        [],
        {"lastRun": "SECRET-ish text"},
        _body(id="7"),
        _body(startedAt="SECRET-ish text"),
        _body(startedAt="2026-11-21T15:00:00"),  # naive
        _body(next_run_at="SECRET-ish text"),
        _body(next_run_at="2026-11-28T15:00:00"),  # naive
    ],
)
def test_an_unrecognised_shape_raises_without_echoing_the_value(
    wa: ModuleType, body: object
) -> None:
    with pytest.raises(ValueError) as caught:
        wa.parse_status(body)
    assert "SECRET" not in str(caught.value)


@pytest.mark.parametrize(
    ("run", "state"),
    [
        (None, "WAITING"),
        # A run that finished before the slot is not this week's.
        (dict(startedAt="2026-11-21T14:56:00Z", finishedAt="2026-11-21T14:59:59.999999Z"),
         "WAITING"),
        (dict(status="running", finishedAt=None), "WAITING"),
        (dict(startedAt="2026-11-21T15:00:00Z"), "SUCCEEDED"),
        (dict(status="failed"), "FAILED"),
        # A manual run since the slot graded the same labels.
        (dict(trigger="manual"), "SUCCEEDED"),
        # Still running at the slot -- a start-up catch-up's audit that overran
        # it, which the slot then skips for (2026-12-09): the slot's run.
        (dict(startedAt="2026-11-21T14:40:00Z", finishedAt="2026-11-21T15:00:00Z"),
         "SUCCEEDED"),
        # The same overrun, failed: it does not cover the slot, which runs its
        # own audit -- so the wait goes on for that one.
        (dict(startedAt="2026-11-21T14:40:00Z", finishedAt="2026-11-21T15:10:00Z",
              status="failed"), "WAITING"),
    ],
    ids=["no_run", "before_the_slot", "running", "at_the_slot", "failed", "manual",
         "running_at_the_slot", "running_at_the_slot_failed"],
)
def test_whether_last_run_satisfies_the_wait(
    wa: ModuleType, run: dict[str, Any] | None, state: str
) -> None:
    parsed = None if run is None else wa.parse_last_run(_body(**run))
    assert wa.run_state(parsed, SLOT, now=AFTER_SLOT) is wa.RunState[state]


def test_the_wait_and_the_engine_share_one_definition_of_the_slots_run(
    wa: ModuleType,
) -> None:
    """Both read ``audit_run_covers_slot``: a copy here could drift from the
    catch-up and the slot's skip, and the launcher would then exit 4 for a run
    the engine counts."""
    from corollary.engine import scheduler

    assert wa.audit_run_covers_slot is scheduler.audit_run_covers_slot


@pytest.mark.parametrize(
    ("body", "skipped"),
    [
        # The scheduler moved past the slot and nothing ran for it.
        (_body("2026-11-28T15:00:00Z", startedAt=LAST_WEEK, finishedAt=LAST_WEEK_DONE), True),
        ({"sources": [], "lastRun": None, "nextRunAt": "2026-11-28T15:00:00Z"}, True),
        # Still due: the slot itself is next.
        (_body("2026-11-21T15:00:00Z", startedAt=LAST_WEEK, finishedAt=LAST_WEEK_DONE), False),
        # A catch-up in progress: the loop has not asked for a next run yet.
        (_body(None, startedAt=LAST_WEEK, finishedAt=LAST_WEEK_DONE), False),
        # Moved past the slot *because* the slot's run happened.
        (_body("2026-11-28T15:00:00Z"), False),
        (_body("2026-11-28T15:00:00Z", status="running", finishedAt=None), False),
        # Moved past the slot because a run still going at it covered it.
        (_body("2026-11-28T15:00:00Z", startedAt="2026-11-21T14:40:00Z", status="running",
               finishedAt=None), False),
        (_body("2026-11-28T15:00:00Z", startedAt="2026-11-21T14:40:00Z",
               finishedAt="2026-11-21T15:05:00Z"), False),
        # A ``running`` row past the runner's abandonment bound covers nothing.
        (_body("2026-11-28T15:00:00Z", startedAt="2026-11-21T12:00:00Z", status="running",
               finishedAt=None), True),
    ],
    ids=["moved_past_no_run", "moved_past_never_ran", "slot_next", "catch_up_pending",
         "ran", "running", "covered_running", "covered_finished", "abandoned"],
)
def test_whether_the_status_shows_the_slot_passed_with_no_run(
    wa: ModuleType, body: dict[str, Any], skipped: bool
) -> None:
    assert wa.slot_passed_without_run(wa.parse_status(body), SLOT, now=AFTER_SLOT) is skipped


def test_a_dead_run_since_the_slot_times_out_rather_than_exiting_skipped(
    wa: ModuleType,
) -> None:
    """A run started after the slot and died, so exit 4, no run started, would
    be wrong however late it is."""
    dead = _status(wa, "2026-11-28T15:00:00Z", startedAt="2026-11-21T15:01:00Z",
                   status="running", finishedAt=None)
    world = World(now=SLOT + timedelta(hours=3), statuses=[dead])
    assert wa.run_weekly_audit(world.effects(wa)) is wa.Exit.TIMED_OUT
    assert world.server.stops == 1


# ------------------------------------------------------------------ the flow


@dataclass
class FakeServer:
    exit_code: int | None = None
    stops: int = 0

    def exited(self) -> int | None:
        return self.exit_code

    def stop(self) -> str:
        self.stops += 1
        return "graceful"


@dataclass
class World:
    """Fakes for every effect. ``health_after_launch`` and ``statuses`` script answers."""

    now: datetime = SAT_0945
    up_before_launch: bool = False
    health_after_launch: bool = True
    env_file: bool = True
    statuses: list[object] = field(default_factory=list)
    server: FakeServer = field(default_factory=FakeServer)
    launches: int = 0
    reads: int = 0

    def health(self) -> bool:
        return self.up_before_launch if self.launches == 0 else self.health_after_launch

    def read_status(self) -> object:
        self.reads += 1
        if not self.statuses:
            return None
        answer = self.statuses[min(self.reads, len(self.statuses)) - 1]
        if isinstance(answer, BaseException):
            raise answer
        return answer

    def env_file_present(self) -> bool:
        return self.env_file

    def launch(self) -> FakeServer:
        self.launches += 1
        return self.server

    def clock(self) -> datetime:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)

    def effects(self, wa: ModuleType) -> Any:
        return wa.Effects(
            health=self.health,
            read_status=self.read_status,
            env_file_present=self.env_file_present,
            launch=self.launch,
            clock=self.clock,
            sleep=self.sleep,
        )


def _status(wa: ModuleType, next_run_at: str | None = None, **run: Any) -> Any:
    return wa.parse_status(_body(next_run_at, **run))


def _no_run(wa: ModuleType, next_run_at: str | None = None) -> Any:
    return wa.AuditStatus(
        last_run=None, next_run_at=None if next_run_at is None else datetime.fromisoformat(
            next_run_at
        )
    )


def _events(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.fields["event"] for r in caplog.records if hasattr(r, "fields")]


def test_a_corollary_already_running_starts_nothing_and_exits_0(
    wa: ModuleType, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="weekly_audit")
    world = World(up_before_launch=True)
    assert wa.run_weekly_audit(world.effects(wa)) is wa.Exit.OK
    assert world.launches == 0 and world.reads == 0
    assert _events(caplog) == ["already_running"]


@pytest.mark.parametrize(
    "now",
    [
        # A missed Saturday launch run by Task Scheduler at Monday 08:00 ET.
        datetime(2026, 11, 23, 13, 0, tzinfo=UTC),
        # In session.
        datetime(2026, 11, 23, 16, 0, tzinfo=UTC),
        # A moment before the half-day's 13:00 ET close.
        datetime(2026, 11, 27, 17, 59, 59, tzinfo=UTC),
    ],
    ids=["monday_0800", "in_session", "half_day_before_close"],
)
def test_on_a_trading_day_before_its_close_it_defers_to_the_app_and_launches_nothing(
    wa: ModuleType, caplog: pytest.LogCaptureFixture, now: datetime
) -> None:
    """Launched, ``headless_app`` would hold 127.0.0.1:8000 into the session, and
    the owner's ``:app`` at 09:25 would fail to bind or the browser would reach a
    no-sockets app. ``:app`` carries the same catch-up, so it adds nothing."""
    caplog.set_level(logging.INFO, logger="weekly_audit")
    world = World(now=now)
    assert wa.run_weekly_audit(world.effects(wa)) is wa.Exit.OK
    assert world.launches == 0 and world.reads == 0
    assert _events(caplog) == ["deferred_to_app"]


@pytest.mark.parametrize(
    "now",
    [
        SAT_0945,
        # Thanksgiving: a weekday with no session.
        datetime(2026, 11, 26, 15, 0, tzinfo=UTC),
        # The half-day at its close exactly: the session is over.
        datetime(2026, 11, 27, 18, 0, tzinfo=UTC),
        datetime(2026, 11, 23, 22, 0, tzinfo=UTC),
    ],
    ids=["saturday", "thanksgiving", "half_day_at_close", "monday_after_close"],
)
def test_off_session_it_launches(wa: ModuleType, now: datetime) -> None:
    slot = wa.audit_slot_for(now)
    done = wa.AuditStatus(
        last_run=wa.LastRun(id=1, trigger="scheduled", status="succeeded",
                            started_at=slot, finished_at=slot + timedelta(minutes=4)),
        next_run_at=None,
    )
    world = World(now=now, statuses=[done])
    assert wa.run_weekly_audit(world.effects(wa)) is wa.Exit.OK
    assert world.launches == 1 and world.server.stops == 1


def test_a_missing_env_file_fails_fast_without_launching(
    wa: ModuleType, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="weekly_audit")
    world = World(env_file=False)
    assert wa.run_weekly_audit(world.effects(wa)) is wa.Exit.SERVER_FAILED
    assert world.launches == 0 and world.now == SAT_0945
    assert _events(caplog) == ["env_file_missing"]


def test_it_waits_for_the_slots_run_then_stops_the_server(
    wa: ModuleType, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="weekly_audit")
    last_week = _status(
        wa, "2026-11-21T15:00:00Z", startedAt=LAST_WEEK, finishedAt=LAST_WEEK_DONE
    )
    running = _status(wa, "2026-11-28T15:00:00Z", status="running", finishedAt=None)
    done = _status(wa, "2026-11-28T15:00:00Z")
    world = World(statuses=[last_week, running, done])
    assert wa.run_weekly_audit(world.effects(wa)) is wa.Exit.OK
    assert world.reads == 3 and world.server.stops == 1
    assert _events(caplog) == ["launching", "healthy", "run_finished", "stopped"]


def test_a_failed_run_exits_non_zero(wa: ModuleType) -> None:
    world = World(statuses=[_status(wa, status="failed")])
    assert wa.run_weekly_audit(world.effects(wa)) is wa.Exit.RUN_FAILED
    assert world.server.stops == 1


def test_no_run_by_the_deadline_times_out_and_still_stops_the_server(wa: ModuleType) -> None:
    world = World(statuses=[_no_run(wa)])
    assert wa.run_weekly_audit(world.effects(wa)) is wa.Exit.TIMED_OUT
    assert world.now >= SLOT + wa.RUN_DEADLINE
    assert world.server.stops == 1


def test_a_slot_passed_with_no_run_exits_skipped_without_waiting_out_the_deadline(
    wa: ModuleType, caplog: pytest.LogCaptureFixture
) -> None:
    """A skip writes no ``audit_run`` row: without this the script waited two
    hours and then reported a timeout for what was a skip."""
    caplog.set_level(logging.INFO, logger="weekly_audit")
    due = _status(wa, "2026-11-21T15:00:00Z", startedAt=LAST_WEEK, finishedAt=LAST_WEEK_DONE)
    moved_on = _status(
        wa, "2026-11-28T15:00:00Z", startedAt=LAST_WEEK, finishedAt=LAST_WEEK_DONE
    )
    world = World(statuses=[due, moved_on, moved_on])
    assert wa.run_weekly_audit(world.effects(wa)) is wa.Exit.SKIPPED
    assert int(wa.Exit.SKIPPED) == 4
    assert world.reads == 3 and world.server.stops == 1
    assert world.now < SLOT + wa.RUN_DEADLINE
    assert _events(caplog) == ["launching", "healthy", "run_skipped", "stopped"]
    skipped = [r for r in caplog.records if getattr(r, "fields", {}).get("event") == "run_skipped"]
    assert skipped[0].levelno == logging.ERROR
    assert skipped[0].fields["next_run_at"] == NEXT_SLOT.isoformat()  # type: ignore[attr-defined]


def test_a_catch_up_run_that_overran_the_slot_is_the_slots_run(
    wa: ModuleType, caplog: pytest.LogCaptureFixture
) -> None:
    """The slot skips for a catch-up audit still running at it, so the
    scheduler moves past the slot while ``lastRun`` started before it. That is
    the slot's run, not a skip: wait for it, and exit on its outcome."""
    caplog.set_level(logging.INFO, logger="weekly_audit")
    before = _status(wa, "2026-11-21T15:00:00Z", startedAt="2026-11-21T14:40:00Z",
                     status="running", finishedAt=None)
    covering = _status(wa, "2026-11-28T15:00:00Z", startedAt="2026-11-21T14:40:00Z",
                       status="running", finishedAt=None)
    done = _status(wa, "2026-11-28T15:00:00Z", startedAt="2026-11-21T14:40:00Z",
                   finishedAt="2026-11-21T15:20:00Z")
    world = World(statuses=[before] * 31 + [covering, covering, covering, done])
    assert wa.run_weekly_audit(world.effects(wa)) is wa.Exit.OK
    assert _events(caplog) == ["launching", "healthy", "run_finished", "stopped"]


def test_one_skip_shaped_read_is_confirmed_before_exiting(wa: ModuleType) -> None:
    """``lastRun`` is read before ``nextRunAt`` in one request, so a run that
    opened and finished between the two looks like a skip once. A second read,
    made after ``nextRunAt`` had moved, sees the run."""
    looks_skipped = _status(
        wa, "2026-11-28T15:00:00Z", startedAt=LAST_WEEK, finishedAt=LAST_WEEK_DONE
    )
    done = _status(wa, "2026-11-28T15:00:00Z")
    world = World(statuses=[looks_skipped, done])
    assert wa.run_weekly_audit(world.effects(wa)) is wa.Exit.OK
    assert world.reads == 2


def test_a_server_that_dies_before_health_fails_fast(wa: ModuleType) -> None:
    world = World(health_after_launch=False, server=FakeServer(exit_code=1))
    assert wa.run_weekly_audit(world.effects(wa)) is wa.Exit.SERVER_FAILED
    assert world.reads == 0 and world.server.stops == 1


def test_a_server_that_never_answers_health_is_bounded(wa: ModuleType) -> None:
    world = World(health_after_launch=False)
    assert wa.run_weekly_audit(world.effects(wa)) is wa.Exit.SERVER_FAILED
    assert world.now >= SAT_0945 + wa.HEALTH_TIMEOUT
    assert world.now < SAT_0945 + wa.HEALTH_TIMEOUT + timedelta(minutes=1)


def test_a_failed_status_read_logs_its_type_and_never_its_message(
    wa: ModuleType, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="weekly_audit")
    world = World(statuses=[RuntimeError("SECRET body from somewhere"), _status(wa)])
    assert wa.run_weekly_audit(world.effects(wa)) is wa.Exit.OK
    formatter = wa._JsonLines()
    lines = [formatter.format(r) for r in caplog.records]
    assert any('"error_type": "RuntimeError"' in line for line in lines)
    assert not any("SECRET" in line for line in lines)


# ------------------------------------------------------------ the real effects


def test_the_launch_command_reads_no_env_file_itself(wa: ModuleType) -> None:
    """The keys are the launcher's to load (rule 6): ``--env-file`` is handed to
    uvicorn, and nothing in the script opens or parses it. ``exists()`` is a
    stat, not a read."""
    source = SCRIPT.read_text(encoding="utf-8")
    assert '"--env-file", str(ENV_FILE)' in source
    assert "dotenv" not in source and "os.environ" not in source and "getenv" not in source
    assert "ENV_FILE.open" not in source and "ENV_FILE.read" not in source
    assert "env_file_present=ENV_FILE.exists" in source
    assert '"corollary.api:headless_app"' in source
    assert "sys.executable" in source


def test_the_servers_output_is_never_written_to_disk(
    wa: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule 6. Whatever the server writes to its raw streams bypasses the
    redacting formatter -- uvicorn's own prints, and the traceback of a
    start-up that dies before the log config loads, chained causes included,
    where an httpx transport error can name a URL with ``api_key=`` in it.
    So the raw streams go to ``DEVNULL`` rather than to a file; the app's
    *records* reach ``logs/app.log`` redacted (next test)."""
    seen: dict[str, Any] = {}

    class FakePopen:
        def __init__(self, command: list[str], **kwargs: Any) -> None:
            seen.update(kwargs, command=command)

    monkeypatch.setattr(wa.subprocess, "Popen", FakePopen)
    server = wa.UvicornServer.launch()
    assert server.process is not None
    assert seen["stdout"] is subprocess.DEVNULL
    assert seen["stderr"] is subprocess.DEVNULL
    assert seen["stdin"] is subprocess.DEVNULL
    source = SCRIPT.read_text(encoding="utf-8")
    assert "SERVER_LOG_FILE" not in source and "weekly-audit-server.log" not in source


def test_the_servers_records_go_to_the_redacted_app_log(
    wa: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``--log-config`` routes the app's records through ``corollary.logsetup``
    to ``logs/app.log``. The path is absolute from the repo, so the
    launcher's cwd cannot move it; ``--no-access-log`` stays."""
    seen: dict[str, Any] = {}

    class FakePopen:
        def __init__(self, command: list[str], **kwargs: Any) -> None:
            seen.update(kwargs, command=command)

    monkeypatch.setattr(wa.subprocess, "Popen", FakePopen)
    wa.UvicornServer.launch()
    command: list[str] = seen["command"]
    assert command[1:4] == ["-m", "uvicorn", "corollary.api:headless_app"]
    assert command.count("--log-config") == 1
    assert command[command.index("--log-config") + 1] == str(wa.LOG_CONFIG)
    assert wa.LOG_CONFIG == wa.REPO_ROOT / "corollary" / "logconfig.json"
    assert wa.LOG_CONFIG.is_file()
    assert "--no-access-log" in command
    assert '"--log-config", str(LOG_CONFIG)' in SCRIPT.read_text(encoding="utf-8")
    doc = wa.__doc__
    assert doc is not None
    assert "logs/app.log" in doc and "corollary.logsetup" in doc and "DEVNULL" in doc


def test_the_scripts_own_log_appends(
    wa: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    log_file = tmp_path / "weekly-audit.log"
    log_file.write_text('{"event": "last_week"}\n', encoding="utf-8")
    monkeypatch.setattr(wa, "LOG_DIR", tmp_path)
    monkeypatch.setattr(wa, "LOG_FILE", log_file)
    wa.configure_logging()
    try:
        wa._log("this_week", "a line", at=SAT_0945)
    finally:
        for handler in wa.logger.handlers:
            handler.close()
        wa.logger.handlers[:] = []
    lines = log_file.read_text(encoding="utf-8").splitlines()
    assert json.loads(lines[0]) == {"event": "last_week"}
    assert json.loads(lines[-1])["event"] == "this_week"


def test_a_client_that_cannot_be_built_is_logged_as_a_crash(
    wa: ModuleType, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """``httpx.Client()`` raises when ``SSL_CERT_FILE`` names a missing file."""

    def no_client() -> None:
        raise FileNotFoundError("SECRET path")

    monkeypatch.setattr(wa, "configure_logging", lambda: None)
    monkeypatch.setattr(wa.httpx, "Client", no_client)
    caplog.set_level(logging.INFO, logger="weekly_audit")
    assert wa.main() == int(wa.Exit.SERVER_FAILED)
    assert _events(caplog) == ["crashed"]


# ------------------------------------------------- a log config that cannot load


def _launched_command(wa: ModuleType, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    seen: dict[str, Any] = {}

    class FakePopen:
        pid = 1

        def __init__(self, command: list[str], **kwargs: Any) -> None:
            seen.update(kwargs, command=command)

    monkeypatch.setattr(wa.subprocess, "Popen", FakePopen)
    wa.UvicornServer.launch()
    command: list[str] = seen["command"]
    return command


def test_a_log_config_that_cannot_load_launches_without_it_and_says_why(
    wa: ModuleType, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """uvicorn would exit at start-up on it, and the run with it. The server
    runs instead, uncaptured, and this script's own log records why; the
    next launch checks again."""
    caplog.set_level(logging.INFO, logger="weekly_audit")
    asked: list[tuple[Any, Any]] = []

    def broken(config: Any, *, cwd: Any) -> LogConfigVerdict:
        asked.append((config, cwd))
        return LogConfigVerdict(loads=False, exit_code=1)

    monkeypatch.setattr(wa, "log_config_check", broken)
    command = _launched_command(wa, monkeypatch)
    assert "--log-config" not in command
    assert command[1:4] == ["-m", "uvicorn", "corollary.api:headless_app"]
    assert "--no-access-log" in command
    assert asked == [(wa.LOG_CONFIG, wa.REPO_ROOT)]
    [record] = [r for r in caplog.records if getattr(r, "fields", {}).get("event") == "app_log_config_unloadable"]
    assert record.levelno == logging.ERROR
    assert record.fields["exit_code"] == 1  # type: ignore[attr-defined]


def test_a_log_config_check_that_cannot_run_keeps_the_flag(
    wa: ModuleType, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Not knowing is not a no: dropping the app log on a slow start would
    trade a real record for a guess."""
    caplog.set_level(logging.INFO, logger="weekly_audit")
    monkeypatch.setattr(
        wa,
        "log_config_check",
        lambda *_a, **_k: LogConfigVerdict(loads=None, exit_code=None, error_type="TimeoutExpired"),
    )
    command = _launched_command(wa, monkeypatch)
    assert command[command.index("--log-config") + 1] == str(wa.LOG_CONFIG)
    [record] = [r for r in caplog.records if getattr(r, "fields", {}).get("event") == "app_log_config_unchecked"]
    assert record.fields["error_type"] == "TimeoutExpired"  # type: ignore[attr-defined]


def test_the_launcher_asks_the_real_check_by_default() -> None:
    source = SCRIPT.read_text(encoding="utf-8")
    assert "from corollary.logpreflight import check_log_config" in source
    assert "log_config_check = check_log_config" in source
    assert "*_app_log_args()," in source
