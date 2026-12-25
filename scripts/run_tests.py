"""Run the test suite in two lanes: everything parallel, then the serial tests alone.

From the repo root::

    uv run python scripts/run_tests.py              # the whole suite
    uv run python scripts/run_tests.py -m risk      # the risk tests, both lanes
    uv run python scripts/run_tests.py tests/api -x # any other pytest arguments

**Lane 1** runs every test *not* marked ``serial`` across pytest-xdist
workers, one per physical core (10 on the dev machine; see :func:`workers`).
**Lane 2** then runs the
``serial`` tests in one process with xdist switched off, after lane 1 has
exited, so nothing in this run competes with them for the CPU. It loads only
the files that use the marker (:func:`serial_files`). On 2026-12-07
the serial suite took ~15.7 min and the two lanes ~4 min, with all 7,585
tests passing.

``serial`` means the test asserts an upper bound on real elapsed time (a
regex finishing in 0.5 s, an event loop never stalling 0.15 s), or it failed
under parallel load. Those tests are measuring the machine as much as the
code, and under a full set of workers the machine is the variable. Which
tests need the marker is pinned by ``tests/test_serial_lane.py``.

Lane 2 still runs when lane 1 fails, so one run reports every failure. It is
skipped only when lane 1 was interrupted or could not run at all (pytest
exits 2, 3 or 4). Each lane prints its own pytest summary line, and the last
line of output combines them::

    == run_tests: parallel lane exit 0, serial lane exit 0 -> exit 0 ==

A plain ``uv run python -m pytest`` is unchanged: no ``-n`` in addopts, so it
runs every test in one process. Forgetting this script is slow, never
incomplete.

**One whole-suite run at a time.** A run that names no test path, ``-m risk``
included, holds the lock in ``scripts/suite_lock.py`` that ``gate.py`` holds
too. If another run still has it after the wait, this one exits 7 having run
nothing: run the same command again. A run that names paths never waits, so it
can still load the machine under a serial test. Rerun a red serial test on its
own before calling it real.

``sys.executable -m pytest``, never the ``pytest`` console script: the
generated ``.exe`` shim is blocked on this machine (``os error 4551``).
``COROLLARY_TEST_WORKERS`` overrides the worker count (``auto``,
``logical``, or a positive integer). ``COROLLARY_SUITE_WAIT`` overrides the
wait for the lock, in seconds.
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import suite_lock  # noqa: E402  -- a sibling script, not a package

#: pytest's own exit codes (``pytest.ExitCode``), written out so this script
#: needs nothing imported to report on a run that could not start.
OK = 0
TESTS_FAILED = 1
INTERRUPTED = 2
INTERNAL_ERROR = 3
USAGE_ERROR = 4
NO_TESTS = 5

#: Lane 1 exiting with one of these means lane 2 would add nothing: the run
#: was stopped, or pytest could not run it.
_STOP = {INTERRUPTED, INTERNAL_ERROR, USAGE_ERROR}

#: Options this script sets itself. Passed through, they would reach pytest
#: twice. ``-p`` is refused only when it names xdist -- switching it off in
#: the lane that exists to use it -- and passes through otherwise.
_OWNED = ("-n", "--numprocesses", "--dist", "--maxprocesses")


def _unbundled(arg: str) -> list[str]:
    """``-qmrisk`` as ``-q`` and ``-mrisk``: the flags, then the option they were bundled with."""
    if arg.startswith("--") or not arg.startswith("-"):
        return [arg]
    option = arg[1:].lstrip(_SHORT_FLAGS)
    flags = arg[1 : len(arg) - len(option)]
    return [f"-{part}" for part in (flags, option) if part] or [arg]


def split_marker(argv: Sequence[str]) -> tuple[str | None, list[str]]:
    """Lift ``-m EXPR`` out of the arguments; refuse the options the lanes own."""
    marker: str | None = None
    rest: list[str] = []
    args = [part for arg in argv for part in _unbundled(arg)]
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "-m" or (arg.startswith("-m") and not arg.startswith("--")):
            if arg == "-m":
                if i + 1 >= len(args):
                    raise ValueError("-m needs a marker expression")
                value = args[i + 1]
                i += 2
            else:
                value = arg[2:]
                i += 1
            if marker is not None:
                # pytest would keep the last; neither lane would mean what
                # the caller typed.
                raise ValueError("give -m once; combine expressions with 'and' / 'or'")
            marker = value
            continue
        for owned in _OWNED:
            if arg == owned or arg.startswith(owned + "=") or (
                len(owned) == 2 and arg.startswith(owned) and not arg.startswith("--")
            ):
                raise ValueError(f"{arg!r} is set by run_tests.py; run pytest directly to choose it")
        if arg.startswith("-p") and not arg.startswith("--"):
            plugin = arg[2:] or (args[i + 1] if i + 1 < len(args) else "")
            if "xdist" in plugin:
                raise ValueError(f"-p {plugin} is set by run_tests.py; run pytest directly to choose it")
        rest.append(arg)
        i += 1
    return marker, rest


def lane_markers(marker: str | None) -> tuple[str, str]:
    """The ``-m`` expression of each lane, narrowed by the caller's own."""
    if marker is None:
        return "not serial", "serial"
    # Parenthesised so the caller's "a or b" is not rebound by our "and".
    return f"({marker}) and not serial", f"({marker}) and serial"


#: pytest's common options that take no value: the short ones, which can be
#: bundled (``-xk web``), and the long ones.
_SHORT_FLAGS = "lqsvx"
_LONG_FLAGS = frozenset(
    {"--cache-clear", "--co", "--collect-only", "--disable-warnings", "--exitfirst", "--failed-first", "--ff"}
    | {"--full-trace", "--last-failed", "--lf", "--new-first", "--nf", "--no-header", "--no-summary", "--pdb"}
    | {"--quiet", "--runxfail", "--setup-show", "--showlocals", "--stepwise", "--sw", "--trace", "--verbose"}
)


def _owns_the_next_argument(option: str) -> bool:
    """Whether ``option``'s value is the argument after it.

    A long option this doesn't know is assumed to take one: getting that wrong
    costs a wait, not an overlapping run.
    """
    if option.startswith("--"):
        return "=" not in option and option not in _LONG_FLAGS
    # What is left is the option that takes a value, plus the value if it is attached (-rA).
    return len(option[1:].lstrip(_SHORT_FLAGS)) == 1


def names_a_path(rest: Sequence[str]) -> bool:
    """Whether the arguments pick out part of the suite by path or test id.

    ``tests`` itself is the whole suite. An option's value (``-k web``,
    ``--ignore tests/api``) is no path to run, so a run narrowed only by
    options counts as whole.
    """
    named: list[Path] = []
    is_value = False
    for arg in rest:
        if arg.startswith("-"):
            is_value = _owns_the_next_argument(arg)
        elif is_value:
            is_value = False
        else:
            named.append(Path(arg.split("::")[0]).resolve())
    whole = {Path.cwd().resolve(), (Path.cwd() / "tests").resolve()}
    return any(path.exists() for path in named) and whole.isdisjoint(named)


def workers() -> str:
    """The parallel lane's ``-n`` value, from ``COROLLARY_TEST_WORKERS``.

    By default one worker per physical core, taken as half the logical ones.
    On the dev machine's 10 cores, 10 workers finished a sample of the suite
    in 50 s and 20 in 53 s, and each worker costs a few hundred MB
    (2026-12-24). xdist's own ``auto`` gives 20 there.
    """
    value = os.environ.get("COROLLARY_TEST_WORKERS")
    if value is None:
        return str(max(1, (os.cpu_count() or 2) // 2))
    if value in ("auto", "logical"):
        return value
    if value.isdigit() and int(value) > 0:
        return value
    raise ValueError(
        f"COROLLARY_TEST_WORKERS={value!r}: expected auto, logical or a positive integer"
    )


#: The long options that end a run at a failure.
_STOPS_EARLY = frozenset(
    {"--exitfirst", "--maxfail", "--stepwise", "--sw"}
    | {"--stepwise-reset", "--stepwise-skip", "--sw-reset", "--sw-skip"}
)


def stops_early(rest: Sequence[str]) -> bool:
    """Whether the caller asked for the run to end at a failure (``-x``, ``--maxfail``)."""
    for arg in rest:
        if arg.startswith("--"):
            if arg.split("=")[0] in _STOPS_EARLY:
                return True
        elif arg.startswith("-"):
            letters = arg[1:]
            value = letters.lstrip(_SHORT_FLAGS)  # -rx: the x belongs to -r
            if "x" in letters[: len(letters) - len(value)]:
                return True
    return False


def serial_files(root: Path) -> list[str]:
    """The test files the serial lane has to load, relative to ``root``; none means all of them.

    ``-m serial`` alone imports the whole suite to find its two dozen tests,
    which took longer than running them. A file that uses the marker spells it
    ``mark.serial``, so the rest are left out. When a file that holds no tests
    spells it (a conftest, a shared helper), it could reach any test, so
    nothing is left out. ``tests/conftest.py`` fails any run that finds a
    serial test this would miss.
    """
    found = [path for path in sorted((root / "tests").rglob("*.py")) if b"mark.serial" in path.read_bytes()]
    if not all(path.name.startswith("test_") for path in found):
        return []
    return [path.relative_to(root).as_posix() for path in found]


def ignores_a_path(rest: Sequence[str]) -> bool:
    """Whether the caller left files out with ``--ignore`` or ``--ignore-glob``."""
    return any(arg.split("=")[0] in ("--ignore", "--ignore-glob") for arg in rest)


def commands(
    rest: Sequence[str], *, marker: str | None, workers: str, root: Path | None = None
) -> tuple[list[str], list[str]]:
    """The two pytest command lines, parallel lane first. ``root``: where they will run, if not here."""
    parallel_marker, serial_marker = lane_markers(marker)
    # pytest runs a file it is given even when --ignore covers it, so then none are named.
    files = [] if names_a_path(rest) or ignores_a_path(rest) else serial_files(root or Path.cwd())
    pytest = [sys.executable, "-m", "pytest"]
    # worksteal, not the default load: load hands out big chunks early, so one
    # worker can finish the slowest tests alone while the others sit idle. But
    # worksteal hands out every test at the start, and a worker told to stop
    # finishes what it holds: under -x that ran 300 of 400 tests, not 75.
    dist = [] if stops_early(rest) else ["--dist", "worksteal"]
    return (
        [*pytest, "-n", workers, *dist, "-m", parallel_marker, *rest],
        # The files come before the caller's options: one that ends in an
        # optional value (--debug) would take the first file as its log and
        # write over it.
        [*pytest, "-p", "no:xdist", "-m", serial_marker, *files, *rest],
    )


def combine(parallel: int, serial: int) -> int:
    """One exit code for the run.

    "No tests collected" (5) in one lane is ordinary -- ``tests/api`` holds
    no serial tests -- so it defers to the other lane. Only a run where
    neither lane collected anything reports 5.
    """
    codes = [code for code in (parallel, serial) if code != NO_TESTS]
    if not codes:
        return NO_TESTS
    if all(code == OK for code in codes):
        return OK
    if TESTS_FAILED in codes:
        return TESTS_FAILED
    return max(codes)


def _banner(text: str) -> None:
    print(f"== run_tests: {text} ==", flush=True)


def _run(argv: list[str]) -> int:
    try:
        return subprocess.run(argv, check=False).returncode
    except KeyboardInterrupt:
        return INTERRUPTED


def main(argv: Sequence[str]) -> int:
    try:
        marker, rest = split_marker(argv)
        count = workers()
        suite_lock.wait_seconds()  # refuse a bad value now, not after the wait
    except ValueError as exc:
        print(f"run_tests: {exc}", file=sys.stderr)
        return USAGE_ERROR
    parallel_cmd, serial_cmd = commands(rest, marker=marker, workers=count)
    if names_a_path(rest):
        return run_lanes(parallel_cmd, serial_cmd, marker=marker, count=count)
    try:
        with suite_lock.held(Path.cwd(), "run_tests.py", say=_banner):
            return run_lanes(parallel_cmd, serial_cmd, marker=marker, count=count)
    except suite_lock.SuiteBusy as exc:
        _banner(f"BUSY: {exc}. Nothing ran; run the same command again -> exit {suite_lock.BUSY}")
        return suite_lock.BUSY
    except KeyboardInterrupt:
        return INTERRUPTED


def run_lanes(parallel_cmd: list[str], serial_cmd: list[str], *, marker: str | None, count: str) -> int:
    """Both lanes, one after the other, and their combined exit code."""
    _banner(f"parallel lane: -n {count} -m {lane_markers(marker)[0]!r}")
    parallel = _run(parallel_cmd)
    if parallel in _STOP:
        _banner(f"parallel lane exit {parallel}; serial lane not run -> exit {parallel}")
        return parallel

    _banner(f"serial lane: one process -m {lane_markers(marker)[1]!r}")
    serial = _run(serial_cmd)
    result = combine(parallel, serial)
    _banner(f"parallel lane exit {parallel}, serial lane exit {serial} -> exit {result}")
    return result


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
