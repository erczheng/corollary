"""scripts/suite_lock.py: one full suite on the machine at a time.

A lock like this fails quietly in two directions. It lets two suites run at
once, which nobody sees except as flaky tests, or it stays taken after its
holder died and stops every gate on the machine. Each test pins one of those,
or a way of waiting forever for a lock this run already holds.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"

HOLD = """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import suite_lock
with suite_lock.held(Path.cwd(), "the other run", say=print):
    print("held", flush=True)
    sys.stdin.readline()
"""


@pytest.fixture()
def lock(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    spec = importlib.util.spec_from_file_location("suite_lock", SCRIPTS / "suite_lock.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    # This suite usually runs inside a gate, which holds the real lock.
    monkeypatch.delenv(module.HELD_ENV, raising=False)
    monkeypatch.setenv(module.WAIT_ENV, "0")
    return module


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    return root


@pytest.fixture()
def other(lock: ModuleType, repo: Path) -> Iterator[subprocess.Popen[str]]:
    """Another process, holding the lock until it is killed or sent a line."""
    proc = subprocess.Popen(
        [sys.executable, "-c", HOLD, str(SCRIPTS)],
        cwd=repo,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    assert proc.stdout is not None
    assert proc.stdout.readline().strip() == "held"
    yield proc
    proc.kill()
    proc.communicate()


def test_a_second_run_gives_up_and_names_the_holder(
    lock: ModuleType, repo: Path, other: subprocess.Popen[str]
) -> None:
    with pytest.raises(lock.SuiteBusy) as busy, lock.held(repo, "this run", say=print):
        pytest.fail("two runs held the lock at once")
    assert "the other run" in str(busy.value)
    assert repo.name in str(busy.value)


def test_a_killed_holder_leaves_nothing_behind(
    lock: ModuleType, repo: Path, other: subprocess.Popen[str]
) -> None:
    other.kill()
    other.wait()
    with lock.held(repo, "this run", say=print) as waited:
        assert not waited


def test_a_waiting_run_takes_over_when_the_holder_finishes(
    lock: ModuleType, repo: Path, other: subprocess.Popen[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(lock.WAIT_ENV, "60")
    said: list[str] = []

    def finish_the_other(_seconds: float) -> None:
        other.communicate("done\n")

    with lock.held(repo, "this run", say=said.append, sleep=finish_the_other) as waited:
        assert waited
    assert len(said) == 1 and "the other run" in said[0]


def test_the_wait_ends_at_its_limit(
    lock: ModuleType, repo: Path, other: subprocess.Popen[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(lock.WAIT_ENV, "10")
    slept: list[float] = []
    with pytest.raises(lock.SuiteBusy), lock.held(repo, "this run", say=print, sleep=slept.append):
        pytest.fail("two runs held the lock at once")
    assert sum(slept) == 10


def test_a_child_of_the_holder_passes_straight_through(lock: ModuleType, repo: Path) -> None:
    # The suite starts these scripts itself. Without this, a gate would wait
    # for its own test and the test for its gate.
    with lock.held(repo, "this run", say=print):
        child = subprocess.run(
            [sys.executable, "-c", HOLD, str(SCRIPTS)],
            cwd=repo,
            input="done\n",
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert child.returncode == 0, child.stderr
    assert lock.HELD_ENV not in os.environ


def test_a_run_that_fails_releases_the_lock(lock: ModuleType, repo: Path) -> None:
    with pytest.raises(RuntimeError), lock.held(repo, "this run", say=print):
        raise RuntimeError("the suite crashed")
    with lock.held(repo, "the next run", say=print) as waited:
        assert not waited


def test_the_holders_note_is_readable_while_the_lock_is_held(lock: ModuleType, repo: Path) -> None:
    with lock.held(repo, "a run with a much longer name", say=print):
        pass
    with lock.held(repo, "this run", say=print):
        # A shorter note over a longer one must leave no tail of the old.
        note = json.loads(lock.lock_path(repo).read_text(encoding="utf-8"))
    assert note["what"] == "this run" and note["pid"] == os.getpid()


def test_every_worktree_of_the_clone_shares_one_lock(lock: ModuleType, repo: Path, tmp_path: Path) -> None:
    git = ["git", "-c", "user.name=lock", "-c", "user.email=lock@example.invalid"]
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "init"], cwd=repo, check=True)
    subprocess.run([*git, "worktree", "add", "-q", str(tmp_path / "second")], cwd=repo, check=True)
    assert lock.lock_path(tmp_path / "second") == lock.lock_path(repo)


def test_a_lock_that_cannot_be_opened_is_said_and_run_without(lock: ModuleType, repo: Path) -> None:
    # A crash here would exit 1, which the commit drain reads as a red tree
    # and answers by rejecting an approved entry.
    lock.lock_path(repo).mkdir(parents=True)
    said: list[str] = []
    with lock.held(repo, "this run", say=said.append) as waited:
        assert not waited
    assert len(said) == 1 and "without the lock" in said[0]


def test_outside_a_repository_there_is_no_lock(lock: ModuleType, tmp_path: Path) -> None:
    assert lock.lock_path(tmp_path) is None
    with lock.held(tmp_path, "this run", say=print) as waited:
        assert not waited


def test_the_wait_leaves_room_for_a_gate_in_a_ten_minute_shell_call(
    lock: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(lock.WAIT_ENV)
    assert lock.wait_seconds() <= 120


@pytest.mark.parametrize("value", ["soon", "-1", "1.5"])
def test_a_wait_that_is_not_a_number_of_seconds_is_refused(
    lock: ModuleType, monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv(lock.WAIT_ENV, value)
    with pytest.raises(ValueError, match=lock.WAIT_ENV):
        lock.wait_seconds()
