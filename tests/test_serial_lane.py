"""Which tests run alone: the ``serial`` marker, pinned in both directions.

``scripts/run_tests.py`` runs the suite across 20 workers, then runs the
``serial`` tests by themselves. A test that asserts an *upper* bound on real
elapsed time is measuring the machine as well as the code, and under 20
workers the machine is the variable, so it belongs in the serial lane.

The failure modes are both silent:

- A new wall-clock test lands without the marker. It passes in the author's
  quiet run and flakes in a loaded gate, and the gate's red reads as a
  regression.
- The serial lane becomes where flakes go to be forgotten. Every serial test
  is one the parallel lane cannot overlap, so each entry costs wall clock on
  every run.

So every test function that reads a wall clock is either marked ``serial`` or
listed in :data:`PARALLEL_DESPITE_THE_CLOCK` with the reason it is safe under
load. Every ``serial`` test either reads a clock or is listed in
:data:`SERIAL_FOR_ANOTHER_REASON` with its reason.
"""

from __future__ import annotations

import ast
import warnings
from pathlib import Path

TESTS = Path(__file__).resolve().parent

#: Calls that read real elapsed time.
_CLOCKS = {
    ("time", "perf_counter"),
    ("time", "perf_counter_ns"),
    ("time", "monotonic"),
    ("time", "monotonic_ns"),
    ("time", "time"),
    ("loop", "time"),
}

#: Tests that read a wall clock but stay parallel. Load only ever makes
#: elapsed time *longer*, so a lower bound, or an upper bound with seconds of
#: slack, cannot be pushed over by it.
PARALLEL_DESPITE_THE_CLOCK: dict[str, str] = {
    "api/test_scheduler_composition.py::test_shutdown_cancels_a_held_manual_audit_again_once_its_grace_has_passed":
        "lower bound, plus 10 s of upper slack",
    "api/test_scheduler_drive.py::test_a_slow_drive_under_the_lifespan_parks_however_long_it_takes_in_total":
        "lower bound only",
    "engine/test_scheduler.py::test_the_drivers_hang_guard_bounds_one_step_not_the_whole_run":
        "lower bound only",
    "engine/test_scheduler.py::test_aclose_cancels_a_held_sentiment_audit_again_once_its_grace_has_passed":
        "lower bound only",
    "engine/test_scheduler.py::test_a_step_ending_just_at_the_grace_leaves_shutdown_waiting_on_the_failure_write":
        "a hang guard, not a measurement",
}

#: ``serial`` tests that read no clock directly.
SERIAL_FOR_ANOTHER_REASON: dict[str, str] = {
    "engine/test_calendar_jobs.py::test_each_shipped_calendar_body_blocks_only_off_the_event_loop":
        "measures event-loop stall (< 0.15 s) through a helper; failed under load in "
        "two committer gates in November 2026 and passed on rerun both times",
    "engine/test_tradeability_backfill.py::test_a_failure_inside_the_stage_never_moves_the_halt_state":
        "its 5 s wait for the stage timed out with two parallel suites running (2026-12-07)",
}


def _test_functions() -> list[tuple[str, ast.FunctionDef | ast.AsyncFunctionDef]]:
    found = []
    for path in sorted(TESTS.rglob("test_*.py")):
        with warnings.catch_warnings():
            # A test file's own invalid escapes are its business; pytest
            # already reports them when it collects that file.
            warnings.simplefilter("ignore", SyntaxWarning)
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        rel = path.relative_to(TESTS).as_posix()
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"):
                found.append((f"{rel}::{node.name}", node))
    return found


def _reads_a_clock(node: ast.AST) -> bool:
    for call in ast.walk(node):
        if (
            isinstance(call, ast.Call)
            and isinstance(call.func, ast.Attribute)
            and isinstance(call.func.value, ast.Name)
            and (call.func.value.id, call.func.attr) in _CLOCKS
        ):
            return True
    return False


def _is_serial(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    return any(ast.unparse(d) == "pytest.mark.serial" for d in node.decorator_list)


def test_every_test_that_reads_a_wall_clock_is_serial_or_says_why_not() -> None:
    unplaced = [
        name
        for name, node in _test_functions()
        if _reads_a_clock(node) and not _is_serial(node) and name not in PARALLEL_DESPITE_THE_CLOCK
    ]
    assert unplaced == [], (
        "these read a wall clock: mark them @pytest.mark.serial if they assert an upper "
        "bound on elapsed time, or add them to PARALLEL_DESPITE_THE_CLOCK with the reason "
        f"load cannot fail them: {unplaced}"
    )


def test_every_serial_test_reads_a_clock_or_says_why() -> None:
    unexplained = [
        name
        for name, node in _test_functions()
        if _is_serial(node) and not _reads_a_clock(node) and name not in SERIAL_FOR_ANOTHER_REASON
    ]
    assert unexplained == [], (
        "these are serial but read no clock -- each costs wall clock on every run; "
        f"add the reason to SERIAL_FOR_ANOTHER_REASON or drop the marker: {unexplained}"
    )


def test_the_lists_name_only_tests_that_exist_and_agree_with_their_markers() -> None:
    functions = dict(_test_functions())
    for name in PARALLEL_DESPITE_THE_CLOCK:
        assert name in functions, f"stale entry: {name}"
        assert not _is_serial(functions[name]), f"listed as parallel but marked serial: {name}"
    for name in SERIAL_FOR_ANOTHER_REASON:
        assert name in functions, f"stale entry: {name}"
        assert _is_serial(functions[name]), f"listed as serial but not marked: {name}"
