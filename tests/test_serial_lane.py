"""Which tests run alone: the ``serial`` marker, pinned in both directions.

``scripts/run_tests.py`` runs the suite across many workers, then runs the
``serial`` tests by themselves. A test that asserts an *upper* bound on real
elapsed time is measuring the machine as well as the code, and under many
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
import functools
import warnings
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any, TypeGuard

import pytest

from scripts import run_tests
from tests.conftest import pytest_collection_modifyitems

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


#: The modules in :data:`_CLOCKS`, as against ``loop``, which is a variable.
_CLOCK_MODULES = frozenset({"time"})


@dataclass(frozen=True)
class _ClockNames:
    """How one module spells the clocks: the names its imports bind.

    ``modules`` maps a local name to the clock module it is (``import time as
    wallclock`` binds ``wallclock`` to ``time``). ``functions`` holds the bare
    names bound to a clock (``from time import perf_counter as pc`` binds
    ``pc``). Without these, a clock read under a renamed import goes unseen.
    """

    modules: Mapping[str, str] = field(default_factory=dict)
    functions: frozenset[str] = frozenset()


def _clock_names(tree: ast.AST) -> _ClockNames:
    """The clock names ``tree``'s imports bind, at any depth (an import inside
    a test function counts too)."""
    modules: dict[str, str] = {}
    functions: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name in _CLOCK_MODULES:
                    modules[alias.asname or alias.name] = alias.name
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module in _CLOCK_MODULES:
            for alias in node.names:
                if (node.module, alias.name) in _CLOCKS:
                    functions.add(alias.asname or alias.name)
    return _ClockNames(modules=modules, functions=frozenset(functions))


def _calls_a_clock(
    node: ast.AST, helpers: set[str], names: _ClockNames = _ClockNames()
) -> bool:
    """A clock call in ``node``, or a call to one of ``helpers`` (which make one).

    ``names`` is the module's own spelling of the clocks (:func:`_clock_names`).
    The literal ``time.perf_counter()`` and ``loop.time()`` count whatever it
    says, so a module that rebinds ``time`` to ``datetime.time`` is still read
    the conservative way.
    """
    for call in ast.walk(node):
        if not isinstance(call, ast.Call):
            continue
        func = call.func
        if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
            base = func.value.id
            if (base, func.attr) in _CLOCKS:
                return True
            module = names.modules.get(base)
            if module is not None and (module, func.attr) in _CLOCKS:
                return True
        if isinstance(func, ast.Name) and (func.id in helpers or func.id in names.functions):
            return True
    return False


def _clocked_helpers(rel: str, tree: ast.Module) -> set[str]:
    """This module's non-test functions that read a clock, directly or
    through each other, less the ones in :data:`HELPERS_DESPITE_THE_CLOCK`."""
    names = _clock_names(tree)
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
            if name not in clocked and _calls_a_clock(node, clocked, names):
                clocked.add(name)
                changed = True
    return clocked


def _tests_in(tree: ast.Module) -> Iterator[tuple[str, bool, ast.AST]]:
    """Every test in one module, methods of a ``Test`` class included: its
    name (``Class::method`` for those), whether it is ``serial``, its node."""
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
            for method in node.body:
                if _is_test(method):
                    yield f"{node.name}::{method.name}", _is_serial(node) or _is_serial(method), method
        elif _is_test(node):
            yield node.name, _is_serial(node), node


def _is_test(node: ast.AST) -> TypeGuard[ast.FunctionDef | ast.AsyncFunctionDef]:
    return isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_")


@functools.cache
def _test_functions() -> tuple[tuple[str, bool, bool], ...]:
    """Every test: ``path::name``, whether it is ``serial``, and
    whether it reads a wall clock -- itself, or through a helper of its own
    module (``_timed(...)``).

    Scanned once for the three tests below. It keeps no tree: every test
    file's would stay in the worker's memory for the rest of the run."""
    found = []
    for path in sorted(TESTS.rglob("test_*.py")):
        tree = _parse(path)
        rel = path.relative_to(TESTS).as_posix()
        clocked = _clocked_helpers(rel, tree)
        names = _clock_names(tree)
        for name, serial, node in _tests_in(tree):
            found.append((f"{rel}::{name}", serial, _calls_a_clock(node, clocked, names)))
    return tuple(found)


def _is_serial(node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) -> bool:
    return any(ast.unparse(d) == "pytest.mark.serial" for d in node.decorator_list)


def test_every_test_that_reads_a_wall_clock_is_serial_or_says_why_not() -> None:
    unplaced = [
        name
        for name, serial, clocked in _test_functions()
        if clocked and not serial and name not in PARALLEL_DESPITE_THE_CLOCK
    ]
    assert unplaced == [], (
        "these read a wall clock: mark them @pytest.mark.serial if they assert an upper "
        "bound on elapsed time, or add them to PARALLEL_DESPITE_THE_CLOCK with the reason "
        f"load cannot fail them: {unplaced}"
    )


def test_every_serial_test_reads_a_clock_or_says_why() -> None:
    unexplained = [
        name
        for name, serial, clocked in _test_functions()
        if serial and not clocked and name not in SERIAL_FOR_ANOTHER_REASON
    ]
    assert unexplained == [], (
        "these are serial but read no clock -- each costs wall clock on every run; "
        f"add the reason to SERIAL_FOR_ANOTHER_REASON or drop the marker: {unexplained}"
    )


def test_the_serial_lane_loads_every_file_that_holds_a_serial_test() -> None:
    """The lane is handed files, not the whole suite, so one it misses holds a test that never runs."""
    loads = run_tests.serial_files(TESTS.parent)
    marked = {"tests/" + name.split("::")[0] for name, serial, _ in _test_functions() if serial}
    assert marked, "found no serial test at all"
    assert loads, "a file that is not a test spells the marker, so the serial lane loads the whole suite"
    assert marked <= set(loads)


def test_a_serial_test_the_lane_would_miss_fails_the_run() -> None:
    """A marker imported from another test file: left out by ``-m``, and its file is not loaded."""

    def item(path: Path) -> Any:
        return SimpleNamespace(path=path, get_closest_marker=lambda name: name == "serial")

    spelled = item(TESTS.parent / run_tests.serial_files(TESTS.parent)[0])
    borrowed = item(TESTS / "test_borrows_it.py")
    alone: Any = SimpleNamespace(config=SimpleNamespace(), shouldfail=False)
    worker: Any = SimpleNamespace(config=SimpleNamespace(workerinput={}), shouldfail=False)

    pytest_collection_modifyitems(alone, [spelled])
    with pytest.raises(pytest.UsageError, match="test_borrows_it.py"):
        pytest_collection_modifyitems(alone, [spelled, borrowed])
    pytest_collection_modifyitems(worker, [spelled])
    assert worker.shouldfail is False
    pytest_collection_modifyitems(worker, [spelled, borrowed])
    assert "test_borrows_it.py" in worker.shouldfail


def test_the_lists_name_only_tests_that_exist_and_agree_with_their_markers() -> None:
    is_serial = {name: serial for name, serial, _ in _test_functions()}
    for name in PARALLEL_DESPITE_THE_CLOCK:
        assert name in is_serial, f"stale entry: {name}"
        assert not is_serial[name], f"listed as parallel but marked serial: {name}"
    for name in SERIAL_FOR_ANOTHER_REASON:
        assert name in is_serial, f"stale entry: {name}"
        assert is_serial[name], f"listed as serial but not marked: {name}"
    for key in HELPERS_DESPITE_THE_CLOCK:
        rel, _, helper = key.partition("::")
        tree = _parse(TESTS / rel)
        nodes = {
            node.name: node
            for node in tree.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        assert helper in nodes, f"stale helper entry: {key}"
        assert _calls_a_clock(nodes[helper], set(), _clock_names(tree)), (
            f"listed helper reads no clock: {key}"
        )


def test_a_test_written_as_a_method_is_seen() -> None:
    tree = ast.parse(
        "class TestBuckets:\n"
        "    def test_fast(self):\n"
        "        assert time.perf_counter() < 1\n"
        "    @pytest.mark.serial\n"
        "    async def test_marked(self): ...\n"
        "    def helper(self): ...\n"
        "@pytest.mark.serial\n"
        "class TestMarked:\n"
        "    def test_inherits(self): ...\n"
        "class NotATest:\n"
        "    def test_ignored(self): ...\n"
        "def test_plain(): ...\n"
    )
    found = {name: (serial, _calls_a_clock(node, set())) for name, serial, node in _tests_in(tree)}
    assert found == {
        "TestBuckets::test_fast": (False, True),
        "TestBuckets::test_marked": (True, False),
        "TestMarked::test_inherits": (True, False),
        "test_plain": (False, False),
    }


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


def test_a_clock_read_under_a_renamed_import_counts() -> None:
    """``import time as wallclock`` and ``from time import perf_counter as pc``
    both read the clock; ``datetime.time`` imported as ``time`` does not
    hide the literal spelling."""
    tree = ast.parse(
        "import time as wallclock\n"
        "from time import perf_counter as pc, sleep\n"
        "from datetime import time\n"
        "def test_aliased_module():\n"
        "    assert wallclock.perf_counter() > 0\n"
        "def test_aliased_function():\n"
        "    assert pc() > 0\n"
        "def test_not_a_clock():\n"
        "    sleep(0)\n"
        "    assert wallclock.sleep(0) is None\n"
        "    assert time(9, 30).hour == 9\n"
    )
    names = _clock_names(tree)
    assert names.modules == {"wallclock": "time"}
    assert names.functions == {"pc"}
    tests = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
    assert _calls_a_clock(tests["test_aliased_module"], set(), names)
    assert _calls_a_clock(tests["test_aliased_function"], set(), names)
    assert not _calls_a_clock(tests["test_not_a_clock"], set(), names)
