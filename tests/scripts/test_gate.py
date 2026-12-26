"""scripts/gate.py: one run of the gate per tree, and a receipt that proves it.

The receipt lets later agents skip a run, so the failures that matter are the
quiet ones: a fingerprint that misses an edit, a receipt that outlives the
tree it describes, or a run over a moving tree that still leaves a receipt
behind. Each test below pins one of those. The suites themselves are stubbed:
what is under test is the bookkeeping, not pytest.
"""

from __future__ import annotations

import ast
import contextlib
import functools
import importlib.util
import json
import os
import queue
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import warnings
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


@pytest.fixture()
def gate(monkeypatch: pytest.MonkeyPatch) -> Iterator[ModuleType]:
    monkeypatch.syspath_prepend(str(SCRIPTS))
    spec = importlib.util.spec_from_file_location("gate", SCRIPTS / "gate.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "gate", module)
    spec.loader.exec_module(module)
    yield module


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=gate", "-c", "user.email=gate@example.invalid", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    ).stdout


@pytest.fixture(scope="session")
def committed_repo(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The repo every test starts from. Built once: that takes four git
    processes, and a copy takes none. ``--template=`` leaves out the sample hooks."""
    root = tmp_path_factory.mktemp("gate") / "repo"
    root.mkdir()
    _git(root, "init", "-q", "--template=")
    # The caches as in the real repo: a pytest run here must not move the tree.
    (root / ".gitignore").write_text("ignored/\n__pycache__/\n.pytest_cache/\n", encoding="utf-8")
    (root / "corollary").mkdir()
    (root / "corollary" / "engine.py").write_text("x = 1\n", encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "init")
    return root


@pytest.fixture()
def repo(committed_repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "repo"
    shutil.copytree(committed_repo, root)
    monkeypatch.chdir(root)
    return root


# ------------------------------------------------------------------ scope


@pytest.mark.parametrize(
    ("paths", "parts"),
    [
        (["corollary/engine/ledger.py"], ["backend"]),
        (["tests/test_x.py", "scripts/run_tests.py"], ["backend"]),
        (["pyproject.toml"], ["backend"]),
        (["uv.lock"], ["backend"]),
        ([".env.example"], ["backend"]),
        # The credential sweep reads the web app, so an edit to it runs the docs part too.
        (["web/src/lib/orders.ts"], ["web", "docs"]),
        (["web/src/App.tsx", "corollary/api/app.py"], ["backend", "web"]),
        ([".\\corollary\\x.py"], ["backend"]),
        (["docs/spec.md", ".claude/agents/x.md", "CLAUDE.md"], ["docs"]),
        # What reaches_the_backend() lets in, however unlikely the place.
        (["conftest.py"], ["backend"]),
        ([".gitignore"], ["backend"]),
        (["docs/test_example.py"], ["backend"]),
        (["web/tool.py"], ["backend", "web"]),
        (["docs/spec.md", "web/src/App.tsx"], ["web", "docs"]),
        (["docs/spec.md", "corollary/api/app.py"], ["backend"]),  # its suite sweeps the docs too
        ([], []),
    ],
)
def test_paths_choose_the_parts(gate: ModuleType, paths: list[str], parts: list[str]) -> None:
    assert gate.parts_for(paths) == parts


def test_porcelain_parsing_keeps_both_sides_of_a_rename(gate: ModuleType) -> None:
    raw = " M corollary/a.py\0R  web/new.ts\0corollary/old.py\0?? docs/n.md\0"
    assert gate.parse_porcelain(raw) == ["corollary/a.py", "web/new.ts", "corollary/old.py", "docs/n.md"]


# ------------------------------------------------------------- fingerprint


def test_the_fingerprint_is_stable_and_leaves_the_real_index_alone(gate: ModuleType, repo: Path) -> None:
    (repo / "corollary" / "engine.py").write_text("x = 2\n", encoding="utf-8")
    index = repo / ".git" / "index"
    before = index.read_bytes()
    first = gate.fingerprint(repo)
    assert gate.fingerprint(repo) == first
    assert index.read_bytes() == before
    assert _git(repo, "diff", "--cached", "--name-only") == ""


def test_any_non_ignored_edit_moves_the_fingerprint(gate: ModuleType, repo: Path) -> None:
    clean = gate.fingerprint(repo)
    (repo / "corollary" / "engine.py").write_text("x = 2\n", encoding="utf-8")
    edited = gate.fingerprint(repo)
    (repo / "corollary" / "new.py").write_text("y = 1\n", encoding="utf-8")
    untracked = gate.fingerprint(repo)
    assert len({clean, edited, untracked}) == 3


def test_a_same_size_edit_with_an_unchanged_mtime_still_moves_it(gate: ModuleType, repo: Path) -> None:
    # What a rewrite inside one Windows clock tick looks like to git's stat cache.
    engine = repo / "corollary" / "engine.py"
    stat = engine.stat()
    clean = gate.fingerprint(repo)
    engine.write_bytes(engine.read_bytes().replace(b"1", b"2"))
    os.utime(engine, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    assert engine.stat().st_size == stat.st_size
    assert gate.fingerprint(repo) != clean


def test_ignored_files_and_staging_do_not_move_it(gate: ModuleType, repo: Path) -> None:
    (repo / "corollary" / "engine.py").write_text("x = 2\n", encoding="utf-8")
    edited = gate.fingerprint(repo)
    (repo / "ignored").mkdir()
    (repo / "ignored" / "noise.txt").write_text("n\n", encoding="utf-8")
    assert gate.fingerprint(repo) == edited
    _git(repo, "add", "corollary/engine.py")
    assert gate.fingerprint(repo) == edited


def test_committing_a_unit_keeps_the_fingerprint_of_the_tree(gate: ModuleType, repo: Path) -> None:
    # Two units gated together, then committed one at a time: the second
    # unit's receipt must still describe the tree after the first commit.
    (repo / "corollary" / "engine.py").write_text("x = 2\n", encoding="utf-8")
    (repo / "corollary" / "other.py").write_text("z = 1\n", encoding="utf-8")
    gated = gate.fingerprint(repo)
    _git(repo, "add", "corollary/engine.py")
    _git(repo, "commit", "-q", "-m", "first unit")
    assert gate.fingerprint(repo) == gated


# ---------------------------------------------------------------- receipts


def _green(name: str = "suite") -> dict[str, Any]:
    return {"ok": True, "finished_at": "2026-12-07T00:00:00Z", "checks": [
        {"name": name, "command": name, "exit": 0, "summary": "1 passed"}
    ]}


def _red() -> dict[str, Any]:
    return {"ok": False, "finished_at": "2026-12-07T00:00:00Z", "checks": [
        {"name": "suite", "command": "suite", "exit": 1, "summary": "1 failed"}
    ]}


def test_a_receipt_covers_only_the_parts_it_proves_green(gate: ModuleType, repo: Path) -> None:
    tree = gate.fingerprint(repo)
    assert gate.uncovered(gate.load_receipt(repo, tree), ["backend"]) == {
        "backend": "no receipt for this tree"
    }
    gate.write_receipt(repo, tree, {"backend": _green()})
    receipt = gate.load_receipt(repo, tree)
    assert gate.uncovered(receipt, ["backend"]) == {}
    assert gate.uncovered(receipt, ["backend", "web"]) == {"web": "not run against this tree"}
    gate.write_receipt(repo, tree, {"web": _red()})
    receipt = gate.load_receipt(repo, tree)
    assert gate.uncovered(receipt, ["backend", "web"]) == {"web": "last run against this tree was red"}


def test_a_receipt_from_another_python_covers_nothing(gate: ModuleType, repo: Path) -> None:
    tree = gate.fingerprint(repo)
    path = gate.write_receipt(repo, tree, {"backend": _green()})
    data = json.loads(path.read_text(encoding="utf-8"))
    data["python"] = "3.12.0"
    path.write_text(json.dumps(data), encoding="utf-8")
    assert "Python 3.12.0" in gate.uncovered(gate.load_receipt(repo, tree), ["backend"])["backend"]


# -------------------------------------------------------------------- main


@pytest.fixture()
def runs(gate: ModuleType, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    calls: list[str] = []

    def fake(part: str) -> Any:
        def run(root: Path, *_beside: Any) -> dict[str, Any]:
            calls.append(part)
            return _green(part)

        return run

    def recheck(root: Path, earlier: str) -> dict[str, Any]:
        calls.append("recheck")
        return {**_green("recheck"), "carried_from": earlier}

    for part in gate.PARTS:
        monkeypatch.setattr(gate, f"run_{part}", fake(part))
    monkeypatch.setattr(gate, "recheck_backend", recheck)
    monkeypatch.setattr(gate, "web_commands", lambda root, *, sharing: [])
    return calls


def test_a_green_run_leaves_a_receipt_and_the_next_run_is_skipped(
    gate: ModuleType, repo: Path, runs: list[str]
) -> None:
    (repo / "corollary" / "engine.py").write_text("x = 2\n", encoding="utf-8")
    assert gate.main([]) == gate.OK
    assert runs == ["backend"]
    assert gate.main(["corollary/engine.py"]) == gate.OK
    assert runs == ["backend"]
    assert gate.main(["--check", "corollary/engine.py"]) == gate.OK


def test_force_runs_again_and_an_edit_means_a_new_run(
    gate: ModuleType, repo: Path, runs: list[str]
) -> None:
    assert gate.main(["--all"]) == gate.OK
    assert gate.main(["--all", "--force"]) == gate.OK
    assert runs == ["backend", "web", "backend", "web"]
    (repo / "web").mkdir()
    (repo / "web" / "a.ts").write_text("export {}\n", encoding="utf-8")
    assert gate.main(["--check", "web/a.ts"]) == gate.FAILED
    assert gate.main(["web/a.ts"]) == gate.OK
    assert sorted(runs[4:]) == ["docs", "web"]


def test_only_the_parts_a_receipt_lacks_are_run(
    gate: ModuleType, repo: Path, runs: list[str]
) -> None:
    (repo / "web").mkdir()
    (repo / "web" / "a.ts").write_text("export {}\n", encoding="utf-8")
    assert gate.main(["corollary/engine.py"]) == gate.OK
    assert gate.main(["corollary/engine.py", "web/a.ts"]) == gate.OK
    assert runs == ["backend", "web"]


def test_a_red_run_is_recorded_red_and_not_skipped(
    gate: ModuleType, repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []

    def red(root: Path, *_beside: Any) -> dict[str, Any]:
        calls.append("backend")
        return _red()

    monkeypatch.setattr(gate, "run_backend", red)
    assert gate.main(["corollary/engine.py"]) == gate.FAILED
    assert gate.main(["--check", "corollary/engine.py"]) == gate.FAILED
    assert gate.main(["corollary/engine.py"]) == gate.FAILED
    assert calls == ["backend", "backend"]


def test_a_tree_that_moves_during_the_run_gets_no_receipt(
    gate: ModuleType, repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def edits_mid_run(root: Path, *_beside: Any) -> dict[str, Any]:
        (root / "corollary" / "engine.py").write_text("x = 3\n", encoding="utf-8")
        return _green()

    tree = gate.fingerprint(repo)
    monkeypatch.setattr(gate, "run_backend", edits_mid_run)
    assert gate.main(["corollary/engine.py"]) == gate.TREE_CHANGED
    assert gate.load_receipt(repo, tree) is None
    assert gate.load_receipt(repo, gate.fingerprint(repo)) is None


def test_a_red_run_over_a_moving_tree_is_tree_changed_not_failed(
    gate: ModuleType, repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def edits_and_fails(root: Path, *_beside: Any) -> dict[str, Any]:
        (root / "corollary" / "engine.py").write_text("x = 4\n", encoding="utf-8")
        return _red()

    monkeypatch.setattr(gate, "run_backend", edits_and_fails)
    assert gate.main(["corollary/engine.py"]) == gate.TREE_CHANGED


@pytest.fixture()
def another_run(gate: ModuleType, repo: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """The machine's suite lock, held by someone else for the whole test."""
    lock = gate.suite_lock
    monkeypatch.setenv(lock.WAIT_ENV, "0")
    monkeypatch.delenv(lock.HELD_ENV, raising=False)
    with lock.held(repo, "the other run", say=print):
        monkeypatch.delenv(lock.HELD_ENV)
        yield


def test_a_busy_machine_is_exit_7_with_nothing_run_and_no_receipt(
    gate: ModuleType, repo: Path, runs: list[str], another_run: None, capsys: pytest.CaptureFixture[str]
) -> None:
    # Not 1: the committer rejects an entry on a red gate, and nothing here
    # says anything about the tree.
    assert gate.main(["corollary/engine.py"]) == gate.BUSY == 7
    assert runs == []
    assert gate.load_receipt(repo, gate.fingerprint(repo)) is None
    assert "the other run" in capsys.readouterr().out


def test_a_receipt_answers_while_another_run_has_the_machine(
    gate: ModuleType, repo: Path, runs: list[str], another_run: None
) -> None:
    gate.write_receipt(repo, gate.fingerprint(repo), {"backend": _green()})
    assert gate.main(["corollary/engine.py"]) == gate.OK
    assert gate.main(["--check", "corollary/engine.py"]) == gate.OK
    assert runs == []


def test_a_run_that_waited_looks_at_the_tree_again(
    gate: ModuleType, repo: Path, runs: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # Two agents gate one tree. The second waits for the first, whose receipt
    # then covers it, so the checks run once and not twice.
    lock = gate.suite_lock
    monkeypatch.setenv(lock.WAIT_ENV, "60")
    monkeypatch.delenv(lock.HELD_ENV, raising=False)
    first = lock.held(repo, "the first gate", say=print)
    first.__enter__()
    monkeypatch.delenv(lock.HELD_ENV)

    def the_first_gate_finishes(_seconds: float) -> None:
        gate.write_receipt(repo, gate.fingerprint(repo), {"backend": _green()})
        first.__exit__(None, None, None)

    monkeypatch.setattr(lock, "held", functools.partial(lock.held, sleep=the_first_gate_finishes))
    assert gate.main(["corollary/engine.py"]) == gate.OK
    assert runs == []


# ------------------------------------------------- carrying a backend pass
#
# The failure that matters is a pass carried across an edit that could have
# broken it: it signs off a tree on checks that never saw it.


def _edit(repo: Path, path: str, text: str = "new\n") -> None:
    target = repo / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")


@pytest.mark.parametrize("path", ["docs/spec.md", ".claude/agents/x.md", "CLAUDE.md", "web/src/App.tsx"])
def test_an_edit_the_backend_never_reads_keeps_its_pass(
    gate: ModuleType, repo: Path, runs: list[str], path: str
) -> None:
    assert gate.main(["corollary/engine.py"]) == gate.OK
    ran_for = gate.fingerprint(repo)
    _edit(repo, path)
    assert gate.main(["corollary/engine.py"]) == gate.OK
    assert runs == ["backend", "recheck"]
    receipt = gate.load_receipt(repo, gate.fingerprint(repo))
    assert receipt["parts"]["backend"]["carried_from"] == ran_for
    # And that receipt answers like any other.
    assert gate.main(["--check", "corollary/engine.py"]) == gate.OK
    assert gate.main(["corollary/engine.py"]) == gate.OK
    assert runs == ["backend", "recheck"]


@pytest.mark.parametrize(
    "path",
    [
        "corollary/engine.py",
        "corollary/README.md",
        "tests/fixtures/vendor.json",
        "pyproject.toml",
        "web/src/lib/types.ts",
        "web/scripts/lint-blank.mjs",
        "web/package-lock.json",
        "docs/test_example.py",  # pytest collects it wherever it is
        "conftest.py",
        "a-file-nobody-has-thought-about",
    ],
)
def test_any_other_edit_runs_the_backend_again(
    gate: ModuleType, repo: Path, runs: list[str], path: str
) -> None:
    assert gate.main(["corollary/engine.py"]) == gate.OK
    _edit(repo, path)
    assert gate.main(["corollary/engine.py"]) == gate.OK
    assert runs == ["backend", "backend"]


def test_deleting_or_renaming_a_backend_file_runs_it_again(gate: ModuleType, repo: Path, runs: list[str]) -> None:
    _edit(repo, "corollary/old.py")
    assert gate.main(["corollary/engine.py"]) == gate.OK
    (repo / "corollary" / "old.py").rename(repo / "corollary" / "new.py")
    assert gate.main(["corollary/engine.py"]) == gate.OK
    (repo / "corollary" / "new.py").unlink()
    assert gate.main(["corollary/engine.py"]) == gate.OK
    assert runs == ["backend", "backend", "backend"]


def test_a_pass_carried_twice_still_names_the_run_behind_it(gate: ModuleType, repo: Path, runs: list[str]) -> None:
    assert gate.main(["corollary/engine.py"]) == gate.OK
    ran_for = gate.fingerprint(repo)
    for text in ("one\n", "two\n"):
        _edit(repo, "docs/spec.md", text)
        assert gate.main(["corollary/engine.py"]) == gate.OK
    assert runs == ["backend", "recheck", "recheck"]
    receipt = gate.load_receipt(repo, gate.fingerprint(repo))
    assert receipt["parts"]["backend"]["carried_from"] == ran_for


def test_a_red_run_is_never_carried_and_outranks_an_older_green_one(
    gate: ModuleType, repo: Path, runs: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def record(ok: bool, when: str) -> None:
        tree = gate.fingerprint(repo)
        entry = {**(_green() if ok else _red()), "finished_at": when, "scope": gate.backend_scope(repo, tree)}
        gate.write_receipt(repo, tree, {"backend": entry})

    record(ok=True, when="2026-12-07T00:00:00Z")
    _edit(repo, "docs/spec.md", "one\n")
    record(ok=False, when="2026-12-08T00:00:00Z")
    _edit(repo, "docs/spec.md", "two\n")
    assert gate.main(["corollary/engine.py"]) == gate.OK
    assert runs == ["backend"]


def test_a_receipt_without_a_scope_or_from_another_python_is_not_carried(
    gate: ModuleType, repo: Path, runs: list[str]
) -> None:
    path = gate.write_receipt(repo, gate.fingerprint(repo), {"backend": _green()})  # as older gates wrote them
    _edit(repo, "docs/spec.md", "one\n")
    assert gate.main(["corollary/engine.py"]) == gate.OK
    assert runs == ["backend"]
    path = gate.receipt_dir(repo) / f"{gate.fingerprint(repo)}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["python"] = "3.12.0"
    path.write_text(json.dumps(data), encoding="utf-8")
    _edit(repo, "docs/spec.md", "two\n")
    assert gate.main(["corollary/engine.py"]) == gate.OK
    assert runs == ["backend", "backend"]


def test_force_runs_everything_and_check_reports_only_this_tree(
    gate: ModuleType, repo: Path, runs: list[str]
) -> None:
    assert gate.main(["corollary/engine.py"]) == gate.OK
    _edit(repo, "docs/spec.md")
    assert gate.main(["--check", "corollary/engine.py"]) == gate.FAILED
    assert gate.main(["--force", "corollary/engine.py"]) == gate.OK
    assert runs == ["backend", "backend"]


def test_a_red_recheck_is_a_red_gate(
    gate: ModuleType, repo: Path, runs: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    assert gate.main(["corollary/engine.py"]) == gate.OK
    monkeypatch.setattr(gate, "recheck_backend", lambda root, earlier: {**_red(), "carried_from": earlier})
    _edit(repo, "docs/spec.md")  # a leaked account number, say
    assert gate.main(["corollary/engine.py"]) == gate.FAILED
    assert gate.main(["--check", "corollary/engine.py"]) == gate.FAILED
    assert gate.main(["corollary/engine.py"]) == gate.FAILED


@pytest.mark.parametrize("lands", ["during the recheck", "while the tree is hashed after it"])
def test_a_red_full_run_that_lands_beside_a_recheck_is_not_overwritten(
    gate: ModuleType, repo: Path, runs: list[str], monkeypatch: pytest.MonkeyPatch, lands: str
) -> None:
    # The recheck takes no lock, so a --force run in another shell can finish
    # while it is going.
    assert gate.main(["corollary/engine.py"]) == gate.OK
    _edit(repo, "docs/spec.md")
    tree = gate.fingerprint(repo)

    scope = gate.backend_scope(repo, tree)
    fingerprint = gate.fingerprint

    def forced_run_ends() -> None:
        red = {**_red(), "finished_at": "2027-01-01T00:00:00Z", "scope": scope}
        gate.write_receipt(repo, tree, {"backend": red})

    def hash_beside_a_forced_run(root: Path) -> str:
        monkeypatch.setattr(gate, "fingerprint", fingerprint)
        forced_run_ends()
        return tree

    def recheck_beside_a_forced_run(root: Path, earlier: str) -> dict[str, Any]:
        if lands == "during the recheck":
            forced_run_ends()
        else:
            monkeypatch.setattr(gate, "fingerprint", hash_beside_a_forced_run)
        return {**_green("recheck"), "carried_from": earlier}

    monkeypatch.setattr(gate, "recheck_backend", recheck_beside_a_forced_run)
    assert gate.main(["corollary/engine.py"]) == gate.OK
    assert runs == ["backend", "backend"], "the red run stands, so only a new full run can answer"
    assert "carried_from" not in gate.load_receipt(repo, tree)["parts"]["backend"]


def test_a_carried_pass_waits_for_nobody_but_the_web_part_still_does(
    gate: ModuleType, repo: Path, runs: list[str], another_run: None
) -> None:
    tree = gate.fingerprint(repo)
    gate.write_receipt(repo, tree, {"backend": {**_green(), "scope": gate.backend_scope(repo, tree)}})
    _edit(repo, "web/src/App.tsx")
    assert gate.main(["corollary/engine.py", "web/src/App.tsx"]) == gate.BUSY
    assert runs == []
    assert gate.main(["corollary/engine.py"]) == gate.OK
    assert runs == ["recheck"]


@pytest.mark.parametrize(("leaked", "ok"), [(False, True), (True, False)])
def test_the_recheck_really_runs_the_whole_tree_tests_and_only_those(
    gate: ModuleType, repo: Path, leaked: bool, ok: bool
) -> None:
    _edit(repo, "pyproject.toml", '[tool.pytest.ini_options]\nmarkers = ["whole_tree: reads it all"]\n')
    _edit(
        repo,
        "tests/test_tree.py",
        "from pathlib import Path\nimport pytest\n\n"
        "@pytest.mark.whole_tree\n"
        "def test_no_leak():\n    assert 'leak' not in Path('docs/spec.md').read_text()\n\n"
        "def test_the_slow_rest():\n    assert False, 'carried, so not run'\n",
    )
    _edit(repo, "docs/spec.md", "leak\n" if leaked else "clean\n")
    entry = gate.recheck_backend(repo, "f00")
    assert entry["ok"] is ok
    assert entry["carried_from"] == "f00"
    assert [check["name"] for check in entry["checks"]] == ["rules lint (backend)", "pytest -m whole_tree"]
    assert "1 deselected" in entry["checks"][1]["summary"]


def test_a_recheck_that_finds_no_whole_tree_test_is_red(gate: ModuleType, repo: Path) -> None:
    # The marker was renamed or dropped, so nothing looked at the edited files.
    _edit(repo, "pyproject.toml", '[tool.pytest.ini_options]\nmarkers = ["whole_tree: reads it all"]\n')
    _edit(repo, "tests/test_tree.py", "def test_unmarked():\n    pass\n")
    assert gate.recheck_backend(repo, "f00")["ok"] is False


def test_a_bad_wait_is_a_usage_error_before_anything_runs(
    gate: ModuleType, repo: Path, runs: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(gate.suite_lock.WAIT_ENV, "soon")
    assert gate.main(["corollary/engine.py"]) == gate.USAGE_ERROR
    assert runs == []


def test_nothing_in_scope_runs_nothing(gate: ModuleType, repo: Path, runs: list[str]) -> None:
    assert gate.main([]) == gate.OK
    assert runs == []


# ---------------------------------------------------------- the docs part


def test_a_docs_only_change_is_swept_once_and_leaves_a_receipt(
    gate: ModuleType, repo: Path, runs: list[str]
) -> None:
    _edit(repo, "docs/spec.md")
    assert gate.main(["--check", "docs/spec.md"]) == gate.FAILED
    assert gate.main([]) == gate.OK
    assert gate.main(["docs/spec.md"]) == gate.OK
    assert gate.main(["--check", "docs/spec.md"]) == gate.OK
    assert runs == ["docs"]
    _edit(repo, "docs/spec.md", "newer\n")
    assert gate.main(["docs/spec.md"]) == gate.OK
    assert runs == ["docs", "docs"]


def test_a_green_backend_run_on_this_tree_answers_for_its_docs(
    gate: ModuleType, repo: Path, runs: list[str]
) -> None:
    # A step is gated whole, then its docs are committed as a unit of their own.
    _edit(repo, "docs/spec.md")
    assert gate.main(["corollary/engine.py", "docs/spec.md"]) == gate.OK
    assert gate.main(["docs/spec.md"]) == gate.OK
    assert gate.main(["--check", "docs/spec.md"]) == gate.OK
    assert runs == ["backend"]


def test_a_docs_pass_or_a_red_backend_run_answers_for_nothing_else(
    gate: ModuleType, repo: Path, runs: list[str]
) -> None:
    _edit(repo, "docs/spec.md")
    gate.write_receipt(repo, gate.fingerprint(repo), {"backend": _red()})
    assert gate.main(["docs/spec.md"]) == gate.OK
    assert runs == ["docs"]
    assert gate.main(["--check", "corollary/engine.py"]) == gate.FAILED
    assert gate.main(["corollary/engine.py"]) == gate.OK
    assert runs == ["docs", "backend"]


@pytest.mark.parametrize(
    ("ran", "docs_covered", "backend_covered"),
    [
        # Each run on this tree, oldest first. The backend suite holds the docs
        # part's tests, so the newer run has the last word on those for both.
        (["docs green"], True, False),
        (["docs red"], False, False),
        (["backend green"], True, True),
        (["backend red"], False, False),
        (["backend green", "docs green"], True, True),
        (["backend green", "docs red"], False, False),
        (["backend red", "docs green"], True, False),
        (["backend red", "docs red"], False, False),
        (["docs green", "backend green"], True, True),
        (["docs green", "backend red"], True, False),
        (["docs red", "backend green"], True, True),
        (["docs red", "backend red"], False, False),
    ],
)
def test_the_newer_of_a_docs_run_and_a_backend_run_has_the_last_word(
    gate: ModuleType, repo: Path, ran: list[str], docs_covered: bool, backend_covered: bool
) -> None:
    _edit(repo, "docs/spec.md")
    for day, run in enumerate(ran, start=1):
        part, colour = run.split()
        entry = {**(_green() if colour == "green" else _red()), "finished_at": f"2026-12-0{day}T00:00:00Z"}
        gate.write_receipt(repo, gate.fingerprint(repo), {part: entry})
    covered = {True: gate.OK, False: gate.FAILED}
    assert gate.main(["--check", "docs/spec.md"]) == covered[docs_covered]
    assert gate.main(["--check", "corollary/engine.py"]) == covered[backend_covered]
    assert gate.main(["--check", "docs/spec.md", "corollary/engine.py"]) == covered[backend_covered]


def test_a_red_docs_run_after_a_full_run_on_one_tree_keeps_the_full_run(
    gate: ModuleType, repo: Path, runs: list[str]
) -> None:
    # Only the whole-tree tests are in doubt, so only they run again. Recorded as a
    # kept backend pass, that answer replaced the full run it was keeping, and the
    # next docs edit paid for a whole new one.
    _edit(repo, "docs/spec.md")
    tree = gate.fingerprint(repo)
    assert gate.main(["corollary/engine.py"]) == gate.OK
    gate.write_receipt(repo, tree, {"docs": {**_red(), "finished_at": "2027-01-01T00:00:00Z"}})
    assert gate.main(["corollary/engine.py"]) == gate.OK
    assert runs == ["backend", "docs"]
    assert "carried_from" not in gate.load_receipt(repo, tree)["parts"]["backend"]
    _edit(repo, "docs/spec.md", "two\n")
    assert gate.main(["corollary/engine.py"]) == gate.OK
    assert runs == ["backend", "docs", "recheck"]


def test_a_red_full_run_that_lands_beside_that_docs_run_is_not_overwritten(
    gate: ModuleType, repo: Path, runs: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # The docs part takes no lock either, so a --force run can finish beside it.
    tree = gate.fingerprint(repo)
    assert gate.main(["corollary/engine.py"]) == gate.OK
    gate.write_receipt(repo, tree, {"docs": {**_red(), "finished_at": "2027-01-01T00:00:00Z"}})

    def docs_beside_a_forced_run(root: Path) -> dict[str, Any]:
        runs.append("docs")
        red = {**_red(), "finished_at": "2027-01-02T00:00:00Z", "scope": gate.backend_scope(repo, tree)}
        gate.write_receipt(repo, tree, {"backend": red})
        return _green("docs")

    monkeypatch.setattr(gate, "run_docs", docs_beside_a_forced_run)
    assert gate.main(["corollary/engine.py"]) == gate.OK
    assert runs == ["backend", "docs", "backend"], "the red run stands, so only a new full run can answer"


def test_a_red_docs_run_in_the_same_second_as_a_green_backend_run_counts(gate: ModuleType, repo: Path) -> None:
    tree = gate.fingerprint(repo)
    when = "2026-12-07T00:00:00Z"
    results = {"backend": {**_green(), "finished_at": when}, "docs": {**_red(), "finished_at": when}}
    gate.write_receipt(repo, tree, results)
    assert set(gate.uncovered(gate.load_receipt(repo, tree), ["backend", "docs"])) == {"backend", "docs"}


def test_two_runs_that_finish_together_both_reach_the_receipt(
    gate: ModuleType, repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The docs part takes no suite lock, so a full run on the same tree can be
    # writing its result at that moment.
    tree = gate.fingerprint(repo)
    try_lock = gate.suite_lock._try_lock

    def the_other_run_is_writing(_fd: int) -> bool:
        monkeypatch.setattr(gate.suite_lock, "_try_lock", try_lock)
        gate.write_receipt(repo, tree, {"backend": _red()})
        return False

    monkeypatch.setattr(gate.suite_lock, "_try_lock", the_other_run_is_writing)
    gate.write_receipt(repo, tree, {"docs": _green("docs")})
    parts = gate.load_receipt(repo, tree)["parts"]
    assert (parts["backend"]["ok"], parts["docs"]["ok"]) == (False, True)


def test_the_docs_part_waits_for_nobody_but_the_web_part_still_does(
    gate: ModuleType, repo: Path, runs: list[str], another_run: None
) -> None:
    _edit(repo, "docs/spec.md")
    _edit(repo, "web/src/App.tsx")
    assert gate.main(["docs/spec.md", "web/src/App.tsx"]) == gate.BUSY
    assert runs == []
    assert gate.main(["docs/spec.md"]) == gate.OK
    assert runs == ["docs"]


@pytest.mark.parametrize(("text", "code"), [("clean\n", 0), ("leak\n", 1)])
def test_a_leak_in_a_docs_only_change_is_red(gate: ModuleType, repo: Path, text: str, code: int) -> None:
    _edit(repo, "pyproject.toml", '[tool.pytest.ini_options]\nmarkers = ["whole_tree: reads it all"]\n')
    _edit(
        repo,
        "tests/test_tree.py",
        "from pathlib import Path\nimport pytest\n\n"
        "@pytest.mark.whole_tree\n"
        "def test_no_leak():\n    assert 'leak' not in Path('docs/spec.md').read_text()\n\n"
        "def test_the_slow_rest():\n    assert False, 'not about docs, so not run'\n",
    )
    _edit(repo, "docs/spec.md", text)
    assert gate.main(["docs/spec.md"]) == code


def test_a_docs_part_that_finds_no_whole_tree_test_is_red(gate: ModuleType, repo: Path) -> None:
    _edit(repo, "pyproject.toml", '[tool.pytest.ini_options]\nmarkers = ["whole_tree: reads it all"]\n')
    _edit(repo, "tests/test_tree.py", "def test_unmarked():\n    pass\n")
    _edit(repo, "CLAUDE.md")
    assert gate.main(["CLAUDE.md"]) == gate.FAILED


def test_an_absolute_path_or_one_from_a_subdirectory_scopes_like_the_relative_one(
    gate: ModuleType, repo: Path, runs: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    (repo / "web").mkdir()
    (repo / "web" / "a.ts").write_text("export {}\n", encoding="utf-8")
    assert gate.main(["--check", str(repo / "corollary" / "engine.py")]) == gate.FAILED
    assert gate.main([str(repo / "corollary" / "engine.py")]) == gate.OK
    assert runs == ["backend"]
    monkeypatch.chdir(repo / "web")
    assert gate.main(["a.ts"]) == gate.OK
    assert runs == ["backend", "web"]  # the backend's suite answered for the credential sweep
    assert gate.main(["../corollary"]) == gate.OK  # a directory, covered already
    assert runs == ["backend", "web"]


def test_a_typo_a_path_outside_the_repo_or_the_root_is_a_usage_error(
    gate: ModuleType, repo: Path, tmp_path: Path, runs: list[str]
) -> None:
    assert gate.main(["corollary/engin.py"]) == gate.USAGE_ERROR
    assert gate.main(["--check", "corollary/engin.py"]) == gate.USAGE_ERROR
    assert gate.main([str(tmp_path / "elsewhere.py")]) == gate.USAGE_ERROR
    assert gate.main(["."]) == gate.USAGE_ERROR
    assert runs == []


def test_a_deleted_tracked_file_is_still_in_scope(
    gate: ModuleType, repo: Path, runs: list[str]
) -> None:
    (repo / "corollary" / "engine.py").unlink()
    assert gate.main(["corollary/engine.py"]) == gate.OK
    assert runs == ["backend"]


@pytest.mark.parametrize(
    "path",
    ["web/src/lib/types.ts", "web/src/lib/settings.ts", "web/scripts/lint-blank.mjs", "web/package-lock.json"],
)
def test_a_web_file_the_backend_suite_reads_scopes_both_parts(gate: ModuleType, path: str) -> None:
    assert gate.parts_for([path]) == ["backend", "web"]


@pytest.mark.parametrize(
    ("folder", "parts"),
    [
        ("web/", ["backend", "web"]),
        ("web/src/lib/", ["backend", "web"]),
        ("web/scripts/", ["backend", "web"]),
        ("web/src/pages/", ["web", "docs"]),
    ],
)
def test_a_folder_that_holds_a_file_the_backend_reads_scopes_both_parts(
    gate: ModuleType, folder: str, parts: list[str]
) -> None:
    assert gate.parts_for([folder]) == parts


@pytest.mark.whole_tree
def test_the_web_files_the_backend_reads_are_listed(gate: ModuleType) -> None:
    """Every ``web/`` file a backend test opens must put the backend in
    scope, or a web-only change to it is signed off without the backend
    test that checks it. A new one fails here until it is listed."""
    tests = Path(__file__).resolve().parents[1]
    repo_root = tests.parent
    by_name: dict[str, list[str]] = {}
    for source in (repo_root / "web" / "src").rglob("*.ts*"):
        by_name.setdefault(source.name, []).append(source.relative_to(repo_root).as_posix())
    read: set[str] = set()
    # These write synthetic web files into a throwaway repo to lint or guard
    # them; they never open the real one, so they need no backend scope.
    synthetic = {tests / "scripts" / "test_rules_lint.py", tests / "scripts" / "test_simplify_guard.py"}
    for path in tests.rglob("*.py"):
        if path == Path(__file__).resolve() or path in synthetic:
            continue  # this file's scope fixtures name web files it never opens
        with warnings.catch_warnings():
            # A test file's own invalid escapes are pytest's to report.
            warnings.simplefilter("ignore", SyntaxWarning)
            tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Constant) and isinstance(node.value, str)):
                continue
            literal = node.value
            if not re.fullmatch(r"[\w./-]+\.tsx?", literal):
                continue  # docstrings and prose never match the whole literal
            if literal.startswith("web/"):
                read.add(literal)
            else:
                read.update(by_name.get(literal.rsplit("/", 1)[-1], []))
    assert read, "the scan found no web file at all; it is looking in the wrong place"
    assert read <= gate._WEB_FILES_THE_BACKEND_READS, read - gate._WEB_FILES_THE_BACKEND_READS


def test_a_crash_in_the_gate_is_not_the_code_for_a_failed_check(tmp_path: Path) -> None:
    """Outside a repo git itself fails. Exit 1 there would tell the drain to reject the entry."""
    done = subprocess.run(
        [sys.executable, str(SCRIPTS / "gate.py"), "--check"], cwd=tmp_path, capture_output=True, text=True, check=False
    )
    assert "RuntimeError: git rev-parse" in done.stderr
    assert done.returncode == 3


def test_check_and_force_together_is_a_usage_error(gate: ModuleType, repo: Path) -> None:
    assert gate.main(["--check", "--force"]) == gate.USAGE_ERROR
    assert gate.main(["--no-such-flag"]) == gate.USAGE_ERROR


def test_the_web_summaries_are_counts_not_npms_echo(gate: ModuleType) -> None:
    vitest = (
        "> corollary-web@0.1.0 test\n> vitest run\n\n"
        " Test Files  61 passed (61)\n      Tests  1204 passed (1204)\n"
        "   Duration  29.02s (transform 24.81s)\n"
    )
    assert gate.web_summary(vitest, 0) == "Test Files  61 passed (61); Tests  1204 passed (1204)"
    assert gate.web_summary("> corollary-web@0.1.0 typecheck\n> tsc -b --noEmit\n\n", 0) == "no output (clean)"
    tsc_red = "> tsc -b --noEmit\n\nsrc/a.ts(1,7): error TS2322: nope\n"
    assert gate.web_summary(tsc_red, 2) == "src/a.ts(1,7): error TS2322: nope"


def test_the_pytest_summary_line_is_found_under_trailing_output(gate: ModuleType) -> None:
    text = "....\n===== 7598 passed, 3 skipped in 170.2s (0:02:50) =====\n\n"
    assert gate.pytest_summary(text) == "===== 7598 passed, 3 skipped in 170.2s (0:02:50) ====="


# ------------------------------------------------------------- the rules lint
#
# The real script, run against the throwaway repo: what is under test is that
# a hit anywhere in the tree turns the part red and is named in the receipt.


def test_the_rules_lint_is_green_on_a_clean_tree_and_red_on_a_hit(gate: ModuleType, repo: Path) -> None:
    clean = gate.run_rules_lint(repo, "backend")
    assert clean["exit"] == gate.OK and clean["name"] == "rules lint (backend)"
    assert clean["summary"].startswith("rules_lint: clean")
    (repo / "corollary" / "boot.py").write_text("from dotenv import load_dotenv\n", encoding="utf-8")
    red = gate.run_rules_lint(repo, "backend")
    assert red["exit"] == 1 and "hit" in red["summary"]
    assert gate.run_rules_lint(repo, "web")["exit"] == gate.OK, "a Python hit is not a web-part failure"


class _FakePopen:
    """A command that started and ended well, saying nothing."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        pass

    def poll(self) -> int:
        return 0

    def wait(self, timeout: float | None = None) -> int:
        return 0

    def kill(self) -> None:
        pass


def _stub_backend_suites(gate: ModuleType, monkeypatch: pytest.MonkeyPatch, *, popen: bool = True) -> None:
    """Every backend check green except whatever ``run_rules_lint`` says."""
    if popen:
        monkeypatch.setattr(
            gate.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, b"1 test collected", b"")
        )
        monkeypatch.setattr(gate.subprocess, "Popen", _FakePopen)
    else:
        # git and the commands beside the lanes stay real; what the collect runs is not.
        monkeypatch.setattr(gate, "COLLECT_RISK", ["-c", "print('1 test collected')"])
        monkeypatch.setattr(
            gate, "run_rules_lint", lambda root, part: gate._check(f"rules lint ({part})", ["lint"], 0, "clean")
        )
    monkeypatch.setattr(gate, "_stream", lambda argv, cwd: (0, "===== 1 passed in 0.1s ====="))


@pytest.mark.parametrize("lint_exit", [0, 1])
def test_a_lint_hit_turns_each_part_red(
    gate: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, lint_exit: int
) -> None:
    def lint(root: Path, part: str) -> dict[str, Any]:
        return {"name": f"rules lint ({part})", "command": "lint", "exit": lint_exit, "summary": "s"}

    monkeypatch.setattr(gate, "run_rules_lint", lint)
    _stub_backend_suites(gate, monkeypatch)
    for runner in (gate.run_backend, gate.run_web):
        result = runner(tmp_path, [])
        assert result["checks"][0]["name"].startswith("rules lint"), "the lint is recorded in the receipt"
        assert result["ok"] is (lint_exit == 0)


# ---------------------------------------------------- the web checks, beside the rest


def _python(code: str) -> list[str]:
    return [sys.executable, "-c", code]


@pytest.fixture()
def lanes(gate: ModuleType, repo: Path, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The backend part with its lanes stubbed. Each notes that it ran, and what it found done."""
    seen: list[str] = []
    _stub_backend_suites(gate, monkeypatch, popen=False)

    def stream(argv: list[str], cwd: Path) -> tuple[int, str]:
        lane = "serial" if "serial" in argv else "parallel" if "not serial" in argv else "other"
        if lane != "other":
            (repo / "ignored").mkdir(exist_ok=True)
            seen.append(f"{lane}, web {'done' if (repo / 'ignored' / 'web').exists() else 'going'}")
            (repo / "ignored" / lane).touch()
        return 0, "===== 1 passed in 0.1s ====="

    monkeypatch.setattr(gate, "_stream", stream)
    monkeypatch.setattr(gate, "MYPY", ["-c", "print('Success: no issues found')"])
    return seen


#: Ends only once the parallel lane has started, so run before it, this fails.
_WAITS_FOR_THE_PARALLEL_LANE = """
import pathlib, sys, time
for _ in range(1000):
    if pathlib.Path("ignored/parallel").exists():
        time.sleep(0.3)
        pathlib.Path("ignored/web").touch()
        print("Test Files  1 passed (1)")
        sys.exit(0)
    time.sleep(0.01)
sys.exit("the parallel lane never started")
"""


def test_the_web_checks_run_beside_the_parallel_lane_and_end_before_the_serial_one(
    gate: ModuleType, repo: Path, lanes: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    command = ("npm run test", _python(_WAITS_FOR_THE_PARALLEL_LANE), repo)
    monkeypatch.setattr(gate, "web_commands", lambda root, *, sharing: [command])
    assert gate.main(["--all"]) == gate.OK
    # The serial lane holds the tests that time things, so it shares the machine with nothing.
    assert lanes == ["parallel, web going", "serial, web done"]
    parts = gate.load_receipt(repo, gate.fingerprint(repo))["parts"]
    assert list(parts) == ["backend", "web"]
    assert parts["web"]["checks"][-1]["summary"] == "Test Files  1 passed (1)"
    assert [check["name"] for check in parts["backend"]["checks"]][-1] == "mypy corollary"


def test_the_risk_collect_runs_beside_the_parallel_lane_and_ends_before_the_serial_one(
    gate: ModuleType, repo: Path, lanes: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(gate, "COLLECT_RISK", ["-c", _WAITS_FOR_THE_PARALLEL_LANE])
    result = gate.run_backend(repo)
    assert result["ok"], result
    assert lanes == ["parallel, web going", "serial, web done"]  # "web" is the file the script leaves


@pytest.mark.parametrize(("code", "printed"), [(0, False), (1, True)])
def test_the_risk_collects_names_are_printed_only_when_it_is_red(
    gate: ModuleType,
    repo: Path,
    lanes: list[str],
    monkeypatch: pytest.MonkeyPatch,
    capsysbinary: pytest.CaptureFixture[bytes],
    code: int,
    printed: bool,
) -> None:
    says = f"print('tests/test_a.py::test_one'); print('1/9 tests collected'); raise SystemExit({code})"
    monkeypatch.setattr(gate, "COLLECT_RISK", ["-c", says])
    (risk,) = [check for check in gate.run_backend(repo)["checks"] if "risk" in check["name"]]
    assert risk["summary"] == "1/9 tests collected"
    assert (b"test_a.py::test_one" in capsysbinary.readouterr().out) is printed


def test_a_risk_marker_that_selects_nothing_is_a_red_gate(
    gate: ModuleType, repo: Path, lanes: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    says = "print('no tests collected (9 deselected) in 0.1s'); raise SystemExit(5)"
    monkeypatch.setattr(gate, "COLLECT_RISK", ["-c", says])
    result = gate.run_backend(repo)
    assert not result["ok"]
    (risk,) = [check for check in result["checks"] if "risk" in check["name"]]
    assert (risk["exit"], risk["summary"]) == (5, "no tests collected (9 deselected) in 0.1s")


def test_mypy_starts_after_its_cache_is_copied(
    gate: ModuleType, repo: Path, lanes: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def seed(root: Path) -> Path:
        (root / "ignored").mkdir()
        (root / "ignored" / "cache").touch()
        return root

    monkeypatch.setattr(gate.mypy_cache, "seed", seed)
    found = "import pathlib; print('Success' if pathlib.Path('ignored/cache').exists() else 'cold')"
    monkeypatch.setattr(gate, "MYPY", ["-c", found])
    assert gate.run_backend(repo)["checks"][-1]["summary"] == "Success"


@pytest.mark.parametrize(
    ("argv", "code", "says"),
    [
        (_python("print('error TS2322'); raise SystemExit(2)"), 2, "error TS2322"),
        (["no-such-program-anywhere"], 127, "could not start no-such-program-anywhere"),
    ],
)
def test_a_red_web_check_is_a_red_gate_beside_a_green_backend(
    gate: ModuleType,
    repo: Path,
    lanes: list[str],
    monkeypatch: pytest.MonkeyPatch,
    capsysbinary: pytest.CaptureFixture[bytes],
    argv: list[str],
    code: int,
    says: str,
) -> None:
    monkeypatch.setattr(gate, "web_commands", lambda root, *, sharing: [("npm run typecheck", argv, repo)])
    assert gate.main(["--all"]) == gate.FAILED
    assert says in capsysbinary.readouterr().out.decode("utf-8")
    parts = gate.load_receipt(repo, gate.fingerprint(repo))["parts"]
    assert (parts["backend"]["ok"], parts["web"]["ok"]) == (True, False)
    assert parts["web"]["checks"][-1]["exit"] == code


def test_vitest_takes_fewer_workers_only_beside_the_whole_suite(
    gate: ModuleType, repo: Path, runs: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    shared: list[bool] = []

    def commands(root: Path, *, sharing: bool) -> list[Any]:
        shared.append(sharing)
        return []

    monkeypatch.setattr(gate, "web_commands", commands)
    assert gate.main(["--all"]) == gate.OK
    _edit(repo, "web/src/App.tsx")
    assert gate.main(["corollary/engine.py", "web/src/App.tsx"]) == gate.OK  # keeps the backend pass
    _edit(repo, "web/src/App.tsx", "two\n")
    assert gate.main(["web/src/App.tsx"]) == gate.OK
    assert runs == ["backend", "web", "recheck", "web", "docs", "web"]
    assert shared == [True, False, False]


def test_the_shared_worker_count_reaches_vitest(gate: ModuleType, repo: Path) -> None:
    def vitest(sharing: bool) -> list[str]:
        (argv,) = [argv for name, argv, _ in gate.web_commands(repo, sharing=sharing) if name == "npm run test"]
        return argv[1:]

    assert vitest(False) == ["run", "test"]
    assert vitest(True) == ["run", "test", "--", f"--maxWorkers={gate.WEB_WORKERS_BESIDE_PYTEST}"]


#: Says one thing, then hangs.
_HANGS = """
import pathlib, time
print("RUN  hangs.test.ts", flush=True)
pathlib.Path("ignored").mkdir(exist_ok=True)
pathlib.Path("ignored/said").touch()
time.sleep(60)
"""


def _until(path: Path) -> None:
    for _ in range(3000):
        if path.exists():
            return
        time.sleep(0.01)
    raise AssertionError(f"{path.name} never appeared")


def test_an_interrupted_gate_stops_the_web_checks_and_prints_what_they_said(
    gate: ModuleType,
    repo: Path,
    runs: list[str],
    monkeypatch: pytest.MonkeyPatch,
    capsysbinary: pytest.CaptureFixture[bytes],
) -> None:
    started: list[Any] = []
    running = gate._Running

    def start(*args: Any) -> Any:
        started.append(running(*args))
        return started[-1]

    def interrupted(root: Path, *_beside: Any) -> dict[str, Any]:
        _until(repo / "ignored" / "said")
        raise KeyboardInterrupt

    monkeypatch.setattr(gate, "_Running", start)
    command = ("npm run test", _python(_HANGS), repo)
    monkeypatch.setattr(gate, "web_commands", lambda root, *, sharing: [command])
    monkeypatch.setattr(gate, "run_backend", interrupted)
    assert gate.main(["--all"]) == gate.run_tests.INTERRUPTED
    assert started[0].wait() != 0, "still running, or ran to its end"
    assert "RUN  hangs.test.ts" in capsysbinary.readouterr().out.decode("utf-8")


@pytest.mark.skipif(sys.platform != "win32", reason="npm is a wrapper only on Windows")
def test_stopping_a_wrapper_stops_what_it_started(gate: ModuleType, tmp_path: Path) -> None:
    connects = "import socket, sys; socket.create_connection(('127.0.0.1', int(sys.argv[1]))).recv(1)"
    (tmp_path / "child.py").write_text(connects, encoding="utf-8")
    with socket.create_server(("127.0.0.1", 0)) as server:
        server.settimeout(60)
        wrapper = tmp_path / "npm.cmd"
        wrapper.write_text(f'@"{sys.executable}" child.py {server.getsockname()[1]}\n', encoding="utf-8")
        running = gate._Running("npm run test", [str(wrapper)], tmp_path)
        line, _ = server.accept()
        with line:
            line.settimeout(30)
            running.kill()
            # The child never hangs up, so the line drops only when it dies.
            try:
                assert line.recv(1) == b""
            except ConnectionResetError:
                pass
    running.finish()


#: Waits for a hung ``npm`` the way the gate does, and presses Ctrl+C on itself.
_PRESSES_CTRL_C = """
import ctypes, msvcrt, sys, threading, time
sys.path.insert(0, sys.argv[1])
import gate

# npm's question goes to a real keyboard, as in a terminal. pytest's stdin would answer it.
keyboard = open("CONIN$", "r+b", buffering=0)
ctypes.windll.kernel32.SetStdHandle(-10, ctypes.c_void_p(msvcrt.get_osfhandle(keyboard.fileno())))

def press() -> None:
    while not gate.Path("ignored/said").exists():
        time.sleep(0.01)
    time.sleep(0.5)  # until the wait below has begun
    ctypes.windll.kernel32.GenerateConsoleCtrlEvent(0, 0)

ctypes.windll.kernel32.SetConsoleCtrlHandler(None, False)  # a parent may have turned Ctrl+C off
threading.Thread(target=press, daemon=True).start()
try:
    with gate._beside([("npm run test", [sys.argv[2]], gate.Path.cwd())]) as (npm,):
        npm.wait()
except KeyboardInterrupt:
    print("stopped", flush=True)
"""


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows waits through Ctrl+C")
def test_ctrl_c_stops_a_gate_that_is_waiting_for_npm(gate: ModuleType, tmp_path: Path) -> None:
    (tmp_path / "hangs.py").write_text(_HANGS, encoding="utf-8")
    (tmp_path / "press.py").write_text(_PRESSES_CTRL_C, encoding="utf-8")
    wrapper = tmp_path / "npm.cmd"
    wrapper.write_text(f'@"{sys.executable}" hangs.py\n', encoding="utf-8")
    waiting = subprocess.Popen(
        [sys.executable, "press.py", str(SCRIPTS), str(wrapper)],
        cwd=tmp_path,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        creationflags=subprocess.CREATE_NO_WINDOW,  # a console of its own, so only it hears Ctrl+C
    )
    try:
        said = waiting.communicate(timeout=45)[0].decode("utf-8")
    finally:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(waiting.pid)], capture_output=True, check=False)
    assert "RUN  hangs.test.ts" in said and "stopped" in said


_WAITS_TO_BE_NAMED = """
import pathlib, sys, time
for _ in range(1000):
    if pathlib.Path("ignored/go").exists():
        sys.exit(0)
    time.sleep(0.01)
sys.exit("nobody said they were waiting")
"""


def test_the_gate_says_what_it_is_waiting_for(
    gate: ModuleType, repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    said: list[str] = []

    def banner(text: str) -> None:
        said.append(text)
        (repo / "ignored").mkdir()
        (repo / "ignored" / "go").touch()  # what the command below is waiting for

    monkeypatch.setattr(gate, "_banner", banner)
    assert gate._Running("npm run test", _python(_WAITS_TO_BE_NAMED), repo).wait() == 0
    assert said == ["waiting for npm run test"]


# ------------------------------------------------------- the gated-commits log
#
# A PR review gives a commit this log calls reviewed only an interactions
# pass, so the failure that matters is a commit logged as reviewed when what
# it holds was never reviewed. Each test below is one way that could happen.


def _commit_unit(repo: Path, gate: ModuleType, *, floor: str = "medium") -> dict[str, Any]:
    """Edit engine.py, fingerprint it as the reviewed tree, commit it, and
    return the queue entry the committer would have held."""
    (repo / "corollary" / "engine.py").write_text("x = 10\n", encoding="utf-8")
    reviewed = gate.fingerprint(repo)
    _git(repo, "add", "corollary/engine.py")
    _git(repo, "commit", "-q", "-m", "feat(engine): ten")
    return {"files": ["corollary/engine.py"], "review": {"floor": floor, "tree": reviewed}}


def test_a_commit_holding_exactly_the_reviewed_content_is_logged_reviewed(
    gate: ModuleType, repo: Path
) -> None:
    entry = _commit_unit(repo, gate, floor="high")
    line = gate.record_commit(repo, entry)
    head = _git(repo, "rev-parse", "HEAD").strip()
    assert line["commit"] == head and line["review"]["floor"] == "high"
    assert gate.gated_commits(repo, [head]) == {head: "high"}


def test_an_edit_after_the_review_is_logged_unreviewed(gate: ModuleType, repo: Path) -> None:
    (repo / "corollary" / "engine.py").write_text("x = 10\n", encoding="utf-8")
    reviewed = gate.fingerprint(repo)
    (repo / "corollary" / "engine.py").write_text("x = 11  # nobody reviewed this\n", encoding="utf-8")
    _git(repo, "add", "corollary/engine.py")
    _git(repo, "commit", "-q", "-m", "feat(engine): eleven")
    line = gate.record_commit(repo, {"files": ["corollary/engine.py"], "review": {"floor": "high", "tree": reviewed}})
    assert line["review"] is None and "differ from the reviewed tree" in line["unreviewed_because"]
    assert gate.gated_commits(repo, [line["commit"]]) == {}


def test_a_commit_touching_a_file_outside_the_entry_is_logged_unreviewed(
    gate: ModuleType, repo: Path
) -> None:
    (repo / "corollary" / "engine.py").write_text("x = 10\n", encoding="utf-8")
    reviewed = gate.fingerprint(repo)
    (repo / "corollary" / "other.py").write_text("y = 1\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "feat(engine): rider")
    line = gate.record_commit(repo, {"files": ["corollary/engine.py"], "review": {"floor": "medium", "tree": reviewed}})
    assert line["review"] is None and "corollary/other.py" in line["unreviewed_because"]


def test_a_path_with_a_space_is_matched_whole(gate: ModuleType, repo: Path) -> None:
    """Split on whitespace, ``a b.py`` became ``a`` and ``b.py``, neither in
    the entry, so a correctly reviewed commit was logged unreviewed."""
    (repo / "corollary" / "a b.py").write_text("z = 1\n", encoding="utf-8")
    reviewed = gate.fingerprint(repo)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "feat(engine): spaced")
    line = gate.record_commit(repo, {"files": ["corollary/a b.py"], "review": {"floor": "low", "tree": reviewed}})
    assert line["review"] is not None, line["unreviewed_because"]


def test_a_merge_commit_is_logged_unreviewed(gate: ModuleType, repo: Path) -> None:
    base = _git(repo, "rev-parse", "HEAD").strip()
    entry = _commit_unit(repo, gate)
    _git(repo, "checkout", "-q", "-b", "side", base)
    (repo / "corollary" / "side.py").write_text("s = 1\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "feat(engine): side")
    _git(repo, "merge", "-q", "--no-ff", "--no-edit", "-")
    line = gate.record_commit(repo, entry)
    assert line["review"] is None and "merge commit" in line["unreviewed_because"]


@pytest.mark.parametrize(
    ("review", "why"),
    [
        (None, "no review block"),
        ({"floor": "extreme", "tree": "abc"}, "not one of"),
        ({"floor": "medium"}, "no reviewed tree"),
        ({"floor": "medium", "tree": "0" * 40}, "not in this repository"),
    ],
)
def test_a_missing_or_unusable_review_block_is_logged_unreviewed(
    gate: ModuleType, repo: Path, review: Any, why: str
) -> None:
    entry = _commit_unit(repo, gate)
    entry["review"] = review
    line = gate.record_commit(repo, entry)
    assert line["review"] is None and why in line["unreviewed_because"]
    assert gate.gated_commits(repo, [line["commit"]]) == {}


def test_a_subject_with_shell_and_json_metacharacters_round_trips(gate: ModuleType, repo: Path) -> None:
    (repo / "corollary" / "engine.py").write_text("x = 12\n", encoding="utf-8")
    reviewed = gate.fingerprint(repo)
    subject = 'docs: `--reload` costs $HOME a "\\" each'
    _git(repo, "add", "corollary/engine.py")
    _git(repo, "commit", "-q", "-m", subject)
    gate.record_commit(repo, {"files": ["corollary/engine.py"], "review": {"floor": "low", "tree": reviewed}})
    lines = gate.gated_log(repo).read_text(encoding="utf-8").splitlines()
    assert json.loads(lines[-1])["subject"] == subject


def test_unknown_unreadable_and_null_lines_are_ungated(gate: ModuleType, repo: Path) -> None:
    entry = _commit_unit(repo, gate)
    gated = gate.record_commit(repo, entry)["commit"]
    log = gate.gated_log(repo)
    with log.open("a", encoding="utf-8") as handle:
        handle.write("{not json\n")
        handle.write(json.dumps({"commit": "b" * 40, "review": None}) + "\n")
    assert gate.gated_commits(repo, [gated, "b" * 40, "c" * 40]) == {gated: "medium"}


def test_the_log_is_shared_by_every_worktree_of_the_clone(gate: ModuleType, repo: Path, tmp_path: Path) -> None:
    other = tmp_path / "other-worktree"
    _git(repo, "worktree", "add", "-q", "-b", "side", str(other))
    assert gate.gated_log(other) == gate.gated_log(repo)
    assert gate.receipt_dir(other) != gate.receipt_dir(repo)


def test_the_log_commands_through_main(
    gate: ModuleType, repo: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    entry = _commit_unit(repo, gate, floor="high")
    path = tmp_path / "entry.json"
    path.write_text(json.dumps(entry), encoding="utf-8")
    assert gate.main(["--record-commit", str(path)]) == gate.OK
    head = _git(repo, "rev-parse", "HEAD").strip()
    capsys.readouterr()
    assert gate.main(["--gated", head, "d" * 40]) == gate.OK
    out = capsys.readouterr().out.splitlines()
    assert out == [f"gated {head} high", f"ungated {'d' * 40}", "highest gated floor: high"]
    assert gate.main(["--record-commit", str(tmp_path / "missing.json")]) == gate.USAGE_ERROR
    assert gate.main(["--gated", head, "--check"]) == gate.USAGE_ERROR


# ----------------------------------------------------------------- --pr


def _fake_tools(
    shas: list[str],
    *,
    listing: tuple[int, str] | None = None,
    fetch: tuple[int, str] = (0, ""),
    commits: dict[str, tuple[str, str]] | None = None,
) -> Any:
    """A stand-in for ``gate._tool``: ``commits`` maps a SHA to (parents, subject) and its paths."""
    known = commits or {}

    def tool(root: Path, *argv: str) -> tuple[int, str]:
        if argv[:2] == ("gh", "api"):
            assert argv[2].endswith("/commits") and "--paginate" in argv
            return listing if listing is not None else (0, "\n".join(shas))
        if argv[:2] == ("git", "fetch"):
            return fetch
        sha = argv[-1]
        if sha not in known:
            return 128, f"fatal: bad object {sha}"
        header, paths = known[sha]
        return (0, header) if "-s" in argv else (0, paths)

    return tool


def test_pr_prints_gated_lines_and_each_ungated_commits_subject_and_paths(
    gate: ModuleType, repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    entry = _commit_unit(repo, gate, floor="medium")
    gated = gate.record_commit(repo, entry)["commit"]
    plain, merge, missing = "a" * 40, "b" * 40, "c" * 40
    commits = {
        plain: (f"{gated}\tfix(api): by hand", "corollary/api/routes/engine.py\ntests/api/test_engine.py"),
        merge: (f"{plain} {'e' * 40}\tMerge branch 'master'", "corollary/wire.py"),
    }
    monkeypatch.setattr(gate, "_tool", _fake_tools([gated, plain, merge, missing], commits=commits))
    assert gate.main(["--pr", "7"]) == gate.OK
    assert capsys.readouterr().out.splitlines() == [
        "pr #7: 4 commits, 1 gated, 3 ungated",
        f"gated {gated} medium",
        f"ungated {plain}",
        "    fix(api): by hand",
        "    corollary/api/routes/engine.py",
        "    tests/api/test_engine.py",
        f"ungated {merge}",
        "    merge: Merge branch 'master'",
        "    (a merge lists only the paths its conflict resolution changed)",
        "    corollary/wire.py",
        f"ungated {missing}",
        "    paths unreadable (commit not in this clone): take its floor as high",
        "highest gated floor: medium",
        f"gated shas: {gated}",
    ]


def test_pr_reports_a_failed_fetch_and_carries_on(
    gate: ModuleType, repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    sha = "a" * 40
    tools = _fake_tools([sha], fetch=(1, "fatal: couldn't find remote ref"), commits={sha: ("p\tdocs: x", "README.md")})
    monkeypatch.setattr(gate, "_tool", tools)
    assert gate.main(["--pr", "3"]) == gate.OK
    out = capsys.readouterr().out
    assert "(git fetch of pull/3/head failed: fatal: couldn't find remote ref)" in out
    assert out.rstrip().endswith("gated shas: none")


@pytest.mark.parametrize("listing", [(1, "HTTP 404: Not Found"), (0, ""), (0, "not-a-sha")])
def test_pr_fails_when_the_commit_list_cannot_be_read(
    gate: ModuleType,
    repo: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    listing: tuple[int, str],
) -> None:
    """An empty or garbled list is not "no ungated commits": it is no answer."""
    monkeypatch.setattr(gate, "_tool", _fake_tools([], listing=listing))
    assert gate.main(["--pr", "9"]) == gate.FAILED
    captured = capsys.readouterr()
    assert captured.out == "" and "cannot list the commits of PR #9" in captured.err


@pytest.mark.parametrize(
    "argv", [["--pr", "0"], ["--pr", "x"], ["--pr", "4", "--gated", "a"], ["--pr", "4", "--check"], ["--pr", "4", "x.py"]]
)
def test_pr_is_a_call_of_its_own(gate: ModuleType, repo: Path, argv: list[str]) -> None:
    assert gate.main(argv) == gate.USAGE_ERROR


# ------------------------------------------------------------- a run that has hung

#: Hangs like a pytest run: quiet, with a worker that holds the output open.
_HANGS_WITH_A_WORKER = """
import subprocess, sys, time
worker = "import socket, sys; socket.create_connection(('127.0.0.1', int(sys.argv[1]))).recv(1)"
print("98%", flush=True)
subprocess.Popen([sys.executable, "-c", worker, sys.argv[1]])
time.sleep(60)
"""


@pytest.mark.skipif(sys.platform != "win32", reason="elsewhere only pytest itself is stopped")
def test_a_pytest_that_goes_quiet_is_stopped_with_its_workers(
    gate: ModuleType, repo: Path, monkeypatch: pytest.MonkeyPatch, capsysbinary: pytest.CaptureFixture[bytes]
) -> None:
    monkeypatch.setattr(gate, "_LOOK_SECONDS", 0.05)
    with socket.create_server(("127.0.0.1", 0)) as server:
        server.settimeout(30)
        lines: list[socket.socket] = []

        def cut_the_limit_once_the_worker_is_up() -> None:
            lines.append(server.accept()[0])
            monkeypatch.setattr(gate, "QUIET_LIMIT_SECONDS", 0.2)

        threading.Thread(target=cut_the_limit_once_the_worker_is_up, daemon=True).start()
        with pytest.raises(gate.Hung, match="pytest printed nothing for"):
            gate._stream([*_python(_HANGS_WITH_A_WORKER), str(server.getsockname()[1])], repo)
        with lines[0] as line:
            line.settimeout(30)
            # The worker never hangs up, so the line drops only when it dies.
            with contextlib.suppress(ConnectionResetError):
                assert line.recv(1) == b""
    assert b"98%" in capsysbinary.readouterr().out


@pytest.mark.parametrize("extra", [0, 1])
def test_only_unbroken_silence_counts_and_no_clock_is_read(
    gate: ModuleType, repo: Path, monkeypatch: pytest.MonkeyPatch, extra: int
) -> None:
    """One look short of the limit, twice over, is a slow run. One look more is a hang.

    No time passes between these looks, so a limit read from a clock fails this.
    """
    almost = [None] * (int(gate.QUIET_LIMIT_SECONDS / gate._LOOK_SECONDS) - 1)
    heard = iter([*almost, b".", *almost, *[None] * extra, b""])

    class Scripted:
        def put_nowait(self, chunk: bytes) -> None: ...

        def get(self, timeout: float) -> bytes:
            if (chunk := next(heard)) is None:
                raise queue.Empty
            return chunk

    monkeypatch.setattr(gate, "queue", SimpleNamespace(SimpleQueue=Scripted, Empty=queue.Empty))
    if extra:
        with pytest.raises(gate.Hung, match="pytest printed nothing for 5 minutes"):
            gate._stream(_python("pass"), repo)
    else:
        assert gate._stream(_python("pass"), repo) == (0, ".")


def test_a_leftover_that_holds_the_output_open_is_not_called_pytest(
    gate: ModuleType, repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(gate, "_LOOK_SECONDS", 0.05)
    popen = subprocess.Popen

    def ended(*args: Any, **kwargs: Any) -> subprocess.Popen[bytes]:
        proc = popen(*args, **kwargs)
        proc.wait()
        monkeypatch.setattr(gate, "QUIET_LIMIT_SECONDS", 0.2)
        return proc

    monkeypatch.setattr(gate.subprocess, "Popen", ended)
    leaves = "import subprocess, sys; subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(5)'])"
    with pytest.raises(gate.Hung, match="pytest ended, but something it started held its output open"):
        gate._stream(_python(leaves), repo)


def test_a_hung_gate_leaves_no_receipt_and_is_no_verdict(
    gate: ModuleType, repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def hangs(*_: Any) -> dict[str, Any]:
        raise gate.Hung("pytest printed nothing for 5 minutes")

    monkeypatch.setattr(gate, "run_parts", hangs)
    assert gate.main(["--all"]) == gate.HUNG == 8
    assert gate.load_receipt(repo, gate.fingerprint(repo)) is None
    assert "HUNG: pytest printed nothing for 5 minutes" in capsys.readouterr().out
    # Not one of the codes the commit queue acts on, so it leaves the entry where it is.
    assert gate.HUNG not in (gate.OK, gate.FAILED, gate.TREE_CHANGED, gate.BUSY)
