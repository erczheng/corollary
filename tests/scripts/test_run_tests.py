"""scripts/run_tests.py: the two-lane runner -- parallel, then serial.

What can go wrong with a runner like this is never a crash. It is a lane that
quietly selects nothing, an exit code that reads green over a red lane, or an
argument that reaches pytest twice and changes what ran. Each test below pins
one of those.
"""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "run_tests.py"


@pytest.fixture()
def rt(monkeypatch: pytest.MonkeyPatch) -> Iterator[ModuleType]:
    spec = importlib.util.spec_from_file_location("run_tests", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "run_tests", module)
    spec.loader.exec_module(module)
    yield module


# ------------------------------------------------------------- the markers


def test_with_no_marker_the_lanes_split_the_whole_suite(rt: ModuleType) -> None:
    assert rt.lane_markers(None) == ("not serial", "serial")


def test_a_callers_marker_narrows_both_lanes_and_keeps_its_precedence(rt: ModuleType) -> None:
    # Parenthesised: unwrapped, "risk or api and not serial" would bind as
    # "risk or (api and not serial)" and run serial risk tests in parallel.
    assert rt.lane_markers("risk or api") == (
        "(risk or api) and not serial",
        "(risk or api) and serial",
    )


@pytest.mark.parametrize(
    ("argv", "marker", "rest"),
    [
        (["-m", "risk"], "risk", []),
        (["-mrisk"], "risk", []),
        (["tests/api", "-m", "risk", "-x"], "risk", ["tests/api", "-x"]),
        # Bundled behind pytest's short flags. Missed, it reached pytest beside the
        # lanes' own -m, which it replaced: both lanes then ran every risk test.
        (["-qm", "risk"], "risk", ["-q"]),
        (["-xqmrisk"], "risk", ["-xq"]),
        (["-xk", "web"], None, ["-x", "-k", "web"]),
        (["-rA", "-vv"], None, ["-rA", "-vv"]),
        (["tests/api", "-q"], None, ["tests/api", "-q"]),
        # Only an xdist toggle is the runner's; other plugins pass through.
        (["-p", "no:cacheprovider"], None, ["-p", "no:cacheprovider"]),
    ],
)
def test_the_marker_is_lifted_out_of_the_arguments(
    rt: ModuleType, argv: list[str], marker: str | None, rest: list[str]
) -> None:
    assert rt.split_marker(argv) == (marker, rest)


@pytest.mark.parametrize(
    "argv",
    [
        ["-m", "risk", "-m", "api"],  # pytest keeps the last; the runner would AND neither
        ["-m"],
        ["-n", "4"],
        ["-n4"],
        ["-qn", "4"],
        ["-qm", "risk", "-m", "api"],
        ["--numprocesses=4"],
        ["-p", "no:xdist"],
        ["-pno:xdist"],
        ["--dist", "load"],
    ],
)
def test_arguments_the_runner_owns_are_refused_not_passed_twice(
    rt: ModuleType, argv: list[str]
) -> None:
    with pytest.raises(ValueError):
        rt.split_marker(argv)


# ---------------------------------------------------------- the exit code


@pytest.mark.parametrize(
    ("parallel", "serial", "combined"),
    [
        (0, 0, 0),
        (1, 0, 1),
        (0, 1, 1),
        # 5 is "no tests collected": a path or marker that selects nothing
        # serial is ordinary, and must not turn a green run red...
        (0, 5, 0),
        (5, 0, 0),
        (1, 5, 1),
        # ...but a run that selected nothing at all is still reported as such.
        (5, 5, 5),
        (0, 3, 3),
    ],
)
def test_the_lanes_combine_into_one_exit_code(
    rt: ModuleType, parallel: int, serial: int, combined: int
) -> None:
    assert rt.combine(parallel, serial) == combined


# ------------------------------------------------------------- the workers


@pytest.mark.parametrize(("logical", "expected"), [(20, "10"), (8, "4"), (1, "1"), (None, "1")])
def test_the_worker_count_defaults_to_one_per_physical_core(
    rt: ModuleType, monkeypatch: pytest.MonkeyPatch, logical: int | None, expected: str
) -> None:
    monkeypatch.delenv("COROLLARY_TEST_WORKERS", raising=False)
    monkeypatch.setattr(rt.os, "cpu_count", lambda: logical)
    assert rt.workers() == expected


@pytest.mark.parametrize("value", ["8", "logical", "auto"])
def test_the_worker_count_can_be_set(rt: ModuleType, monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("COROLLARY_TEST_WORKERS", value)
    assert rt.workers() == value


@pytest.mark.parametrize("value", ["0", "-2", "many", ""])
def test_a_worker_count_that_is_not_one_is_refused(
    rt: ModuleType, monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    # 0 would mean "xdist off", which is a serial run of the parallel lane
    # under a name that says otherwise.
    monkeypatch.setenv("COROLLARY_TEST_WORKERS", value)
    with pytest.raises(ValueError):
        rt.workers()


def test_the_lanes_go_through_the_interpreter_not_a_console_shim(rt: ModuleType) -> None:
    parallel, serial = rt.commands(["tests/api"], marker="risk", workers="4")
    assert parallel == [
        sys.executable, "-m", "pytest", "-n", "4", "--dist", "worksteal",
        "-m", "(risk) and not serial", "tests/api",
    ]
    assert serial == [
        sys.executable, "-m", "pytest", "-p", "no:xdist", "-m", "(risk) and serial", "tests/api",
    ]


@pytest.mark.parametrize(
    ("rest", "stealing"),
    [
        ([], True),
        (["-q", "tests/api"], True),
        (["--lf"], True),
        (["-rx"], True),  # x is -r's value here
        (["-k", "x"], True),
        (["-x"], False),
        (["-qx", "tests/api"], False),
        (["-xk", "halt"], False),
        (["--exitfirst"], False),
        (["--maxfail=2"], False),
        (["--maxfail", "2"], False),
        (["--sw"], False),
        (["--stepwise-skip"], False),
    ],
)
def test_a_run_that_stops_early_keeps_the_scheduler_that_can(
    rt: ModuleType, rest: list[str], stealing: bool
) -> None:
    parallel, _ = rt.commands(rest, marker=None, workers="4")
    assert ("--dist" in parallel) is stealing


# ------------------------------------------------- one full run at a time


@pytest.mark.parametrize(
    ("rest", "narrowed"),
    [
        ([], False),
        (["-q"], False),
        (["-k", "halt"], False),
        (["tests"], False),
        (["."], False),
        # A value that is also a path on disk is still a value.
        (["-k", "tests/api"], False),
        (["--ignore", "tests/api"], False),
        (["--ignore=tests/api"], False),
        (["-c", "tests/api/test_a.py"], False),
        (["-xk", "tests/api"], False),
        (["tests", "tests/api"], False),
        (["--ignore", "tests/api", "tests/api/test_a.py"], True),
        (["-rA", "tests/api"], True),
        (["--lf", "-q", "tests/api"], True),
        (["-xvs", "--disable-warnings", "tests/api"], True),
        (["--sw-skip", "tests/api"], True),
        (["--strict-config", "tests/api"], True),
        (["--debug", "tests/api"], False),  # pytest takes the path as its log file
        (["tests/api"], True),
        (["-x", "tests/api"], True),
        (["tests/api/test_a.py::test_one[x]"], True),
    ],
)
def test_only_a_run_that_names_part_of_the_suite_skips_the_lock(
    rt: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, rest: list[str], narrowed: bool
) -> None:
    (tmp_path / "tests" / "api").mkdir(parents=True)
    (tmp_path / "tests" / "api" / "test_a.py").touch()
    monkeypatch.chdir(tmp_path)
    assert rt.names_a_path(rest) is narrowed


def test_a_full_run_that_finds_another_one_exits_busy_and_runs_nothing(
    rt: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "tests" / "api").mkdir(parents=True)
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv(rt.suite_lock.WAIT_ENV, "0")
    monkeypatch.delenv(rt.suite_lock.HELD_ENV, raising=False)
    ran: list[list[str]] = []
    monkeypatch.setattr(rt, "_run", lambda argv: ran.append(argv) or 0)

    with rt.suite_lock.held(tmp_path, "the other run", say=print):
        monkeypatch.delenv(rt.suite_lock.HELD_ENV)
        assert rt.main(["-m", "risk"]) == 7
        assert ran == []
        assert "the other run" in capsys.readouterr().out
        assert rt.main(["tests/api"]) == rt.OK  # part of the suite never waits
    assert len(ran) == 2


def _suite(root: Path, **files: str) -> Path:
    (root / "tests" / "api").mkdir(parents=True)
    for name, text in files.items():
        (root / "tests" / f"{name.replace('__', '/')}.py").write_text(text, encoding="utf-8")
    return root


def test_the_serial_lane_loads_only_the_files_that_use_the_marker(rt: ModuleType, tmp_path: Path) -> None:
    root = _suite(tmp_path, test_a="@pytest.mark.serial\n", api__test_b="pytestmark = pytest.mark.serial\n", test_c="")
    parallel, serial = rt.commands([], marker=None, workers="2", root=root)
    assert serial[-3:] == ["serial", "tests/api/test_b.py", "tests/test_a.py"]
    assert parallel[-1] == "not serial", "the parallel lane still loads everything"


def test_an_option_never_takes_a_test_file_as_its_value(rt: ModuleType, tmp_path: Path) -> None:
    # --debug's file name is optional: with a test file after it, pytest wrote
    # its trace over the test file and the run stayed green.
    root = _suite(tmp_path, test_a="@pytest.mark.serial\n")
    _, serial = rt.commands(["-q", "--debug"], marker=None, workers="2", root=root)
    assert serial[-3:] == ["tests/test_a.py", "-q", "--debug"]


@pytest.mark.parametrize("rest", [["--ignore", "tests/api"], ["--ignore=tests/api"], ["--ignore-glob=tests/a*"]])
def test_an_ignored_folder_is_ignored_in_the_serial_lane_too(rt: ModuleType, tmp_path: Path, rest: list[str]) -> None:
    # pytest runs a file it is given by name whatever --ignore says.
    root = _suite(tmp_path, api__test_b="@pytest.mark.serial\n")
    _, serial = rt.commands(rest, marker=None, workers="2", root=root)
    assert serial[-len(rest) - 1 :] == ["serial", *rest]


@pytest.mark.parametrize("shared", ["conftest", "api__helpers"])
def test_a_marker_in_a_shared_file_loads_the_whole_suite(rt: ModuleType, tmp_path: Path, shared: str) -> None:
    # Any test could take the marker from there, so no file can be left out.
    root = _suite(tmp_path, test_a="@pytest.mark.serial\n", **{shared: "slow = pytest.mark.serial\n"})
    assert rt.serial_files(root) == []


# ------------------------------------------------------------- end to end


def _project(tmp_path: Path, serial_body: str) -> Path:
    (tmp_path / "pytest.ini").write_text(
        "[pytest]\naddopts = --strict-markers\nmarkers =\n    serial: alone\n    risk: money\n",
        encoding="utf-8",
    )
    (tmp_path / "test_lanes.py").write_text(
        "import os, pytest\n"
        "def test_parallel():\n"
        "    assert os.environ.get('PYTEST_XDIST_WORKER')\n"
        "@pytest.mark.serial\n"
        "def test_serial():\n"
        "    assert not os.environ.get('PYTEST_XDIST_WORKER')\n"
        f"    {serial_body}\n",
        encoding="utf-8",
    )
    return tmp_path


def _run(project: Path, *argv: str) -> subprocess.CompletedProcess[str]:
    # Without the PYTEST_XDIST_* scrub, this test run on a worker of the
    # parallel lane hands its own worker id down to the inner serial lane.
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST_XDIST_")}
    return subprocess.run(
        [sys.executable, str(SCRIPT), *argv],
        cwd=project,
        env={**env, "COROLLARY_TEST_WORKERS": "2"},
        capture_output=True,
        text=True,
        timeout=120,
    )


def test_each_lane_runs_where_it_says_it_does(tmp_path: Path) -> None:
    # The parallel test asserts it ran on a worker, the serial one that it
    # did not: a lane wired to the wrong flags fails here, not in a gate.
    done = _run(_project(tmp_path, "pass"))
    assert done.returncode == 0, done.stdout + done.stderr
    assert done.stdout.count("1 passed") == 2, done.stdout
    assert "parallel lane exit 0, serial lane exit 0 -> exit 0" in done.stdout


def test_a_red_serial_lane_makes_the_run_red(tmp_path: Path) -> None:
    done = _run(_project(tmp_path, "assert False"))
    assert done.returncode == 1, done.stdout + done.stderr
    assert "serial lane exit 1" in done.stdout
