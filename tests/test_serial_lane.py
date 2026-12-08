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

#: Same-module helpers that read a wall clock only as a hang guard, with
#: seconds of slack. A test calling one is not counted as reading a clock
#: for that call. Any other clock-reading helper counts against every test
#: that calls it.
HELPERS_DESPITE_THE_CLOCK: dict[str, str] = {
    "api/test_sentiment_routes.py::_wait_for_run": "a 10 s hang guard on a background task",
    "data/news/test_pollers.py::wait_for": "a 5 s hang guard on a worker thread",
}

#: ``serial`` tests that read no clock directly.
SERIAL_FOR_ANOTHER_REASON: dict[str, str] = {
    "engine/test_tradeability_backfill.py::test_a_failure_inside_the_stage_never_moves_the_halt_state":
        "its 5 s wait for the stage timed out with two parallel suites running (2026-12-07)",
}


def _parse(path: Path) -> ast.Module:
    with warnings.catch_warnings():
        # A test file's own invalid escapes are its business; pytest
        # already reports them when it collects that file.
        warnings.simplefilter("ignore", SyntaxWarning)
        return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def _calls_a_clock(node: ast.AST, helpers: set[str]) -> bool:
    """A clock call in ``node``, or a call to one of ``helpers`` (which make one)."""
    for call in ast.walk(node):
        if not isinstance(call, ast.Call):
            continue
        func = call.func
        if (
            isinstance(func, ast.Attribute)
            and isinstance(func.value, ast.Name)
            and (func.value.id, func.attr) in _CLOCKS
        ):
            return True
        if isinstance(func, ast.Name) and func.id in helpers:
            return True
    return False


def _clocked_helpers(rel: str, tree: ast.Module) -> set[str]:
    """This module's non-test functions that read a clock, directly or
    through each other, less the ones in :data:`HELPERS_DESPITE_THE_CLOCK`."""
    helpers = {
        node.name: node
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and not node.name.startswith("test_")
        and f"{rel}::{node.name}" not in HELPERS_DESPITE_THE_CLOCK
    }
    clocked: set[str] = set()
    changed = True
    while changed:
        changed = False
        for name, node in helpers.items():
            if name not in clocked and _calls_a_clock(node, clocked):
                clocked.add(name)
                changed = True
    return clocked


def _test_functions() -> list[tuple[str, ast.FunctionDef | ast.AsyncFunctionDef, bool]]:
    """Every module-level test: ``path::name``, its node, and whether it
    reads a wall clock -- itself, or through a helper of its own module
    (``_timed(...)``), which is how the 10 ms headline test went unseen."""
    found = []
    for path in sorted(TESTS.rglob("test_*.py")):
        tree = _parse(path)
        rel = path.relative_to(TESTS).as_posix()
        clocked = _clocked_helpers(rel, tree)
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"):
                found.append((f"{rel}::{node.name}", node, _calls_a_clock(node, clocked)))
    return found


def _is_serial(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    return any(ast.unparse(d) == "pytest.mark.serial" for d in node.decorator_list)


def test_every_test_that_reads_a_wall_clock_is_serial_or_says_why_not() -> None:
    unplaced = [
        name
        for name, node, clocked in _test_functions()
        if clocked and not _is_serial(node) and name not in PARALLEL_DESPITE_THE_CLOCK
    ]
    assert unplaced == [], (
        "these read a wall clock: mark them @pytest.mark.serial if they assert an upper "
        "bound on elapsed time, or add them to PARALLEL_DESPITE_THE_CLOCK with the reason "
        f"load cannot fail them: {unplaced}"
    )


def test_every_serial_test_reads_a_clock_or_says_why() -> None:
    unexplained = [
        name
        for name, node, clocked in _test_functions()
        if _is_serial(node) and not clocked and name not in SERIAL_FOR_ANOTHER_REASON
    ]
    assert unexplained == [], (
        "these are serial but read no clock -- each costs wall clock on every run; "
        f"add the reason to SERIAL_FOR_ANOTHER_REASON or drop the marker: {unexplained}"
    )


def test_the_lists_name_only_tests_that_exist_and_agree_with_their_markers() -> None:
    functions = {name: node for name, node, _ in _test_functions()}
    for name in PARALLEL_DESPITE_THE_CLOCK:
        assert name in functions, f"stale entry: {name}"
        assert not _is_serial(functions[name]), f"listed as parallel but marked serial: {name}"
    for name in SERIAL_FOR_ANOTHER_REASON:
        assert name in functions, f"stale entry: {name}"
        assert _is_serial(functions[name]), f"listed as serial but not marked: {name}"
    for key in HELPERS_DESPITE_THE_CLOCK:
        rel, _, helper = key.partition("::")
        tree = _parse(TESTS / rel)
        nodes = {
            node.name: node
            for node in tree.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        assert helper in nodes, f"stale helper entry: {key}"
        assert _calls_a_clock(nodes[helper], set()), f"listed helper reads no clock: {key}"


def test_a_clock_read_through_a_module_helper_counts() -> None:
    """``_timed`` reads the clock, ``_best`` calls ``_timed``, and the test
    calls ``_best``: the test reads a clock, two helpers removed."""
    tree = ast.parse(
        "import time\n"
        "def _timed(call):\n"
        "    started = time.perf_counter()\n"
        "    call()\n"
        "    return time.perf_counter() - started\n"
        "def _best(call):\n"
        "    return min(_timed(call) for _ in range(3))\n"
        "def _pure(x):\n"
        "    return x + 1\n"
        "def test_fast():\n"
        "    assert _best(lambda: None) < 0.01\n"
        "def test_pure():\n"
        "    assert _pure(1) == 2\n"
    )
    clocked = _clocked_helpers("synthetic/test_x.py", tree)
    assert clocked == {"_timed", "_best"}
    tests = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")}
    assert _calls_a_clock(tests["test_fast"], clocked)
    assert not _calls_a_clock(tests["test_pure"], clocked)
