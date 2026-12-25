"""scripts/drain_queue.py: the commit queue drained by code, not by hand.

The drain commits and pushes, and force-push is forbidden, so a mistake
reaches origin and stays there. The failures that matter are the quiet
ones: a file swept into a commit it was not approved for, a rejection that
leaves its paths staged for the next entry to take along, a lock left
behind, a secret printed into a report. Each test pins one of those.

Git is real, in a temporary repo with a local bare ``origin``. The gate and
``gh`` are stubbed: what is under test is the drain's bookkeeping, not the
suites or GitHub.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
BRANCH = "feat/unit"
URL = "https://github.com/o/r/pull/7"
SECRET = "sk-" + "A1b2C3d4E5f6G7h8I9j0K1l2" + "M3n4P5q6R7s8T9u0"
# Built at runtime, like SECRET: written whole, each would trip the repo-wide
# credential sweep in tests/fixtures/test_record_alpaca.py.
FAKE_KEY_ID = "PK" + "7QX2M9RB4KTZ8W3NVH"
FAKE_TREE = "f8b1d81af3ac" + "0123456789abcdef0123456789ab"
# Built at runtime for the drain's own scan: written whole, each would be a
# hit in this file's diff, and the drain allows no hit through.
FAKE_ANTHROPIC = "Zq7Lm2Xv9R" + "t4Kp8Wd3Hn6Yj"
FAKE_BLOB = "aGVsbG8gd29ybGQgdGhpcyBp" + "cyBhIGxvbmcgYmFzZTY0IHN0cmluZw9"


@pytest.fixture()
def dq(monkeypatch: pytest.MonkeyPatch) -> Iterator[ModuleType]:
    spec = importlib.util.spec_from_file_location("drain_queue", SCRIPTS / "drain_queue.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "drain_queue", module)
    spec.loader.exec_module(module)
    yield module


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=repo, capture_output=True, text=True, encoding="utf-8", check=True
    ).stdout


def _identity(repo: Path) -> None:
    _git(repo, "config", "user.name", "drain")
    _git(repo, "config", "user.email", "drain@example.invalid")
    _git(repo, "config", "core.autocrlf", "false")


@pytest.fixture(scope="session")
def pushed_repo(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A folder holding ``repo`` and the ``origin.git`` it was pushed to.

    Built once: that takes ten git processes, and a copy takes none. The remote's
    URL is relative, so a copied ``repo`` pushes to the ``origin.git`` copied
    beside it. ``--template=`` leaves out the sample hooks."""
    base = tmp_path_factory.mktemp("drain")
    _git(base, "init", "-q", "--bare", "--template=", "origin.git")
    root = base / "repo"
    root.mkdir()
    _git(root, "init", "-q", "-b", "master", "--template=")
    _identity(root)
    (root / ".gitignore").write_text(".claude/commit-queue/*\n", encoding="utf-8")
    (root / "corollary").mkdir()
    (root / "corollary" / "a.py").write_text("a = 1\n", encoding="utf-8")
    (root / "corollary" / "b.py").write_text("b = 1\n", encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "init")
    _git(root, "remote", "add", "origin", "../origin.git")
    _git(root, "push", "-q", "origin", "master")
    _git(root, "checkout", "-q", "-b", BRANCH)
    (root / ".claude" / "commit-queue").mkdir(parents=True)
    return base


@pytest.fixture()
def repo(pushed_repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    shutil.copytree(pushed_repo, tmp_path, dirs_exist_ok=True)
    root = tmp_path / "repo"
    monkeypatch.chdir(root)
    return root


class Stub:
    """Records calls; answers from a table, or from a function."""

    def __init__(self, dq: ModuleType, answer: Callable[[tuple[str, ...]], Any]) -> None:
        self.dq = dq
        self.answer = answer
        self.calls: list[tuple[str, ...]] = []

    def __call__(self, root: Path, *args: str) -> Any:
        self.calls.append(args)
        return self.answer(args)


def gate_stub(dq: ModuleType, code: int = 0) -> Stub:
    def answer(args: tuple[str, ...]) -> Any:
        if args and args[0] == "--record-commit":
            return dq.Result(0, "== gate: recorded abcdef123456 as reviewed at floor medium ==\n")
        return dq.Result(code, f"== gate: backend for tree f00: receipt f00.json -> exit {code} ==\n")

    return Stub(dq, answer)


def gh_stub(dq: ModuleType, existing: list[dict[str, str]] | None = None) -> Stub:
    def answer(args: tuple[str, ...]) -> Any:
        if args[:2] == ("pr", "list"):
            return dq.Result(0, json.dumps(existing or []))
        if args[:2] == ("pr", "create"):
            return dq.Result(0, f"{URL}\n")
        return dq.Result(1, "", "unexpected gh call")

    return Stub(dq, answer)


def world(dq: ModuleType, gate: Stub | None = None, gh: Stub | None = None) -> Any:
    return dq.World(git=dq.run_git, gate=gate or gate_stub(dq), gh=gh or gh_stub(dq))


def queue(repo: Path, name: str = "2026-12-08T10-00-00Z-unit", **fields: Any) -> Path:
    entry: dict[str, Any] = {
        "subject": "feat(engine): change a",
        "body": "Why the change exists.",
        "files": ["corollary/a.py"],
        "branch": BRANCH,
        "review": {"floor": "medium", "tree": "f00", "passes": ["unit"]},
        "approved_by": "corollary-orchestrator",
    }
    entry.update(fields)
    path = repo / ".claude" / "commit-queue" / f"{name}.json"
    path.write_text(json.dumps(entry), encoding="utf-8")
    return path


def lock(repo: Path) -> Path:
    return repo / ".git" / "corollary-drain.lock"


def staged(repo: Path) -> list[str]:
    return [p for p in _git(repo, "diff", "--cached", "--name-only").splitlines() if p]


def run(dq: ModuleType, w: Any, capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    code = dq.main([], w)
    return code, capsys.readouterr().out


def edit_a(repo: Path, text: str = "a = 2\n") -> None:
    (repo / "corollary" / "a.py").write_text(text, encoding="utf-8")


# ------------------------------------------------------------------ the queue


def test_an_empty_queue_is_a_success_and_releases_the_lock(dq: ModuleType, repo: Path, capsys: Any) -> None:
    code, out = run(dq, world(dq), capsys)
    assert code == dq.OK
    assert "QUEUE EMPTY" in out.splitlines()
    assert not lock(repo).exists()


def test_a_rejected_entry_is_evidence_never_a_retry(dq: ModuleType, repo: Path, capsys: Any) -> None:
    edit_a(repo)
    rejected = repo / ".claude" / "commit-queue" / "2026-12-08T09-00-00Z-old.rejected.json"
    rejected.write_text(json.dumps({"subject": "feat(x): y"}), encoding="utf-8")
    gate = gate_stub(dq)
    code, out = run(dq, world(dq, gate=gate), capsys)
    assert code == dq.OK and "QUEUE EMPTY" in out
    assert gate.calls == [] and rejected.exists()


# ------------------------------------------------------------------ the lock


def test_a_held_lock_is_drain_busy_and_is_left_alone(dq: ModuleType, repo: Path, capsys: Any) -> None:
    lock(repo).mkdir()
    edit_a(repo)
    entry = queue(repo)
    code, out = run(dq, world(dq), capsys)
    assert code == dq.DRAIN_BUSY and "DRAIN BUSY" in out
    assert lock(repo).is_dir() and entry.exists()


def test_a_stale_lock_is_taken_and_released(dq: ModuleType, repo: Path, capsys: Any) -> None:
    lock(repo).mkdir()
    os.utime(lock(repo), (1_000_000, 1_000_000))
    code, out = run(dq, world(dq), capsys)
    assert code == dq.OK and "QUEUE EMPTY" in out
    assert not lock(repo).exists()


def test_a_lock_that_is_a_file_is_named_not_reported_busy(dq: ModuleType, repo: Path, capsys: Any) -> None:
    lock(repo).write_text("", encoding="utf-8")
    code, out = run(dq, world(dq), capsys)
    assert code == dq.NO_VERDICT and "regular file" in out
    assert lock(repo).is_file()


def test_a_crash_releases_the_lock_and_unstages(dq: ModuleType, repo: Path, capsys: Any) -> None:
    edit_a(repo)
    entry = queue(repo)

    def boom(args: tuple[str, ...]) -> Any:
        raise RuntimeError("gate exploded")

    code, out = run(dq, world(dq, gate=Stub(dq, boom)), capsys)
    assert code == dq.NO_VERDICT and "crashed: RuntimeError: gate exploded" in out
    assert not lock(repo).exists()
    assert staged(repo) == [] and entry.exists()


def test_the_refresh_never_creates_a_lock(dq: ModuleType, repo: Path) -> None:
    dq.refresh_lock(lock(repo))
    assert not lock(repo).exists()


# ------------------------------------------------------------------ the checks


def test_a_listed_file_with_nothing_pending_is_a_stale_approval(dq: ModuleType, repo: Path, capsys: Any) -> None:
    entry = queue(repo)
    gate = gate_stub(dq)
    code, out = run(dq, world(dq, gate=gate), capsys)
    assert code == dq.REJECTED and "stale" in out
    assert not entry.exists()
    assert entry.with_name(entry.stem + ".rejected.json").exists()
    assert "stale" in entry.with_name(entry.stem + ".rejected.txt").read_text(encoding="utf-8")
    assert gate.calls == []


def test_an_untracked_file_inside_a_new_directory_counts_as_pending(
    dq: ModuleType, repo: Path, capsys: Any
) -> None:
    """``-uall``: plain porcelain shows only ``?? corollary/new/``."""
    (repo / "corollary" / "new").mkdir()
    (repo / "corollary" / "new" / "c.py").write_text("c = 1\n", encoding="utf-8")
    queue(repo, files=["corollary/new/c.py"])
    code, out = run(dq, world(dq), capsys)
    assert code == dq.OK, out
    assert "COMMITTED" in out


def test_a_path_someone_else_staged_stops_the_drain_and_stays_staged(
    dq: ModuleType, repo: Path, capsys: Any
) -> None:
    edit_a(repo)
    (repo / "corollary" / "b.py").write_text("b = 2\n", encoding="utf-8")
    _git(repo, "add", "corollary/b.py")
    entry = queue(repo)
    code, out = run(dq, world(dq), capsys)
    assert code == dq.NO_VERDICT and "corollary/b.py" in out
    assert entry.exists()
    assert staged(repo) == ["corollary/b.py"]


def test_only_the_listed_paths_are_committed(dq: ModuleType, repo: Path, capsys: Any) -> None:
    edit_a(repo)
    (repo / "corollary" / "b.py").write_text("b = 2\n", encoding="utf-8")
    entry = queue(repo)
    code, out = run(dq, world(dq), capsys)
    assert code == dq.OK, out
    assert _git(repo, "show", "--name-only", "--format=", "HEAD").split() == ["corollary/a.py"]
    assert " M corollary/b.py" in _git(repo, "status", "--porcelain")
    assert not entry.exists()


def test_a_deletion_can_be_committed(dq: ModuleType, repo: Path, capsys: Any) -> None:
    (repo / "corollary" / "b.py").unlink()
    queue(repo, subject="chore(engine): drop b", files=["corollary/b.py"])
    code, out = run(dq, world(dq), capsys)
    assert code == dq.OK, out
    assert "corollary/b.py" not in _git(repo, "ls-tree", "-r", "--name-only", "HEAD")


# ------------------------------------------------------------------ secrets


def test_a_secret_rejects_unstages_and_is_never_printed(dq: ModuleType, repo: Path, capsys: Any) -> None:
    edit_a(repo, f'token = "{SECRET}"\n')
    entry = queue(repo)
    gate = gate_stub(dq)
    code, out = run(dq, world(dq, gate=gate), capsys)
    assert code == dq.REJECTED and "credential-shaped" in out
    assert staged(repo) == []
    assert gate.calls == []
    txt = entry.with_name(entry.stem + ".rejected.txt").read_text(encoding="utf-8")
    assert SECRET not in out and SECRET not in txt
    assert hashlib.sha256(SECRET.encode()).hexdigest() in txt


def test_no_entry_field_lets_a_hit_through(dq: ModuleType, repo: Path, capsys: Any) -> None:
    """The old allow list is refused outright, even holding the hit's exact hash."""
    edit_a(repo, f'token = "{SECRET}"\n')
    queue(repo, secret_scan_allow=[hashlib.sha256(SECRET.encode()).hexdigest()])
    gate = gate_stub(dq)
    code, out = run(dq, world(dq, gate=gate), capsys)
    assert code == dq.REJECTED and "no longer honoured" in out
    assert gate.calls == [] and staged(repo) == []


def test_a_fake_key_built_from_parts_passes(dq: ModuleType, repo: Path, capsys: Any) -> None:
    """The remedy the rejection names: the added line no longer holds the whole shape."""
    edit_a(repo, 'token = "sk-" + "A1b2C3d4E5f6G7h8I9j0K1l2"\n')
    queue(repo)
    code, out = run(dq, world(dq), capsys)
    assert code == dq.OK, out


@pytest.mark.parametrize("name", [".env", ".env.local", ".env.production", "server.pem", "id.key"])
def test_secret_bearing_paths_are_refused(dq: ModuleType, name: str) -> None:
    assert dq.forbidden_path(f"config/{name}")


def test_the_example_env_file_is_expected(dq: ModuleType) -> None:
    assert not dq.forbidden_path(".env.example")


@pytest.mark.parametrize(
    "line",
    [
        "a risk-free rate of 4.25% and a risk-free-rate-sourced-from-fred-dgs3mo-ok",
        f'"tree": "{FAKE_TREE}"',  # a 40-hex fingerprint
        "ALPACA_PAPER_API_KEY=",  # .env.example: a name, no value
        'KEY_VAR = "ALPACA_PAPER_API_KEY"',
        'ALPACA_PAPER_API_KEY = "ALPACA_PAPER_API_KEY"',
        "corollary/engine/execution/alpaca/interface/really/long/path/name.py",
    ],
)
def test_ordinary_text_is_not_a_credential(dq: ModuleType, line: str) -> None:
    assert dq.scan_diff(f"+++ b/x.py\n@@ -0,0 +1 @@\n+{line}\n") == []


@pytest.mark.parametrize(
    "line",
    [
        f'key = "{SECRET}"',
        f"ALPACA_PAPER_API_KEY={FAKE_KEY_ID}",
        f"ANTHROPIC_API_KEY: {FAKE_ANTHROPIC}",
        f"blob = '{FAKE_BLOB}'",
    ],
)
def test_credential_shapes_are_found(dq: ModuleType, line: str) -> None:
    hits = dq.scan_diff(f"+++ b/x.py\n@@ -0,0 +1 @@\n+{line}\n")
    assert hits and hits[0].path == "x.py" and hits[0].line == 1


def test_a_removed_secret_is_not_a_hit(dq: ModuleType) -> None:
    assert dq.scan_diff(f"+++ b/x.py\n@@ -1 +0,0 @@\n-key = '{SECRET}'\n") == []


# ------------------------------------------------------------------ the gate


@pytest.mark.parametrize("gate_code", [1, 4])
def test_a_red_or_refused_gate_rejects_and_unstages(
    dq: ModuleType, repo: Path, capsys: Any, gate_code: int
) -> None:
    edit_a(repo)
    entry = queue(repo)
    code, out = run(dq, world(dq, gate=gate_stub(dq, gate_code)), capsys)
    assert code == dq.REJECTED
    assert entry.with_name(entry.stem + ".rejected.json").exists()
    assert staged(repo) == []


def test_a_tree_that_moved_is_tree_busy_and_keeps_the_entry(dq: ModuleType, repo: Path, capsys: Any) -> None:
    edit_a(repo)
    entry = queue(repo)
    second = queue(repo, name="2026-12-08T11-00-00Z-next")
    gate = gate_stub(dq, 6)
    code, out = run(dq, world(dq, gate=gate), capsys)
    assert code == dq.TREE_BUSY and "TREE BUSY" in out.splitlines()
    assert entry.exists() and second.exists()
    assert staged(repo) == []
    assert len(gate.calls) == 1  # the drain stopped; the next entry was not tried


def test_a_busy_machine_keeps_the_entry_for_the_next_interval(dq: ModuleType, repo: Path, capsys: Any) -> None:
    edit_a(repo)
    entry = queue(repo)
    second = queue(repo, name="2026-12-08T11-00-00Z-next")
    holder = "gate.py in C:/work/other (pid 41, since 2026-12-08T09:00:00Z)"
    busy = f"== gate: BUSY: {holder} still has the machine after 0 s. Nothing ran; run it again -> exit 7 ==\n"
    gate = Stub(dq, lambda args: dq.Result(7, busy))
    code, out = run(dq, world(dq, gate=gate), capsys)
    assert code == dq.DRAIN_BUSY
    (line,) = [line for line in out.splitlines() if line.startswith("GATE BUSY")]
    # Named with its start time: a hung run blocks every drain until someone
    # stops it, and this line is all the committer reports.
    assert line == f"GATE BUSY -- {entry.name}: {holder} still has the machine after 0 s"
    assert entry.exists() and second.exists()
    assert staged(repo) == []
    assert len(gate.calls) == 1


def test_the_drains_gate_never_waits_for_the_machine(dq: ModuleType, tmp_path: Path) -> None:
    # Its budget is one shell call, and the wait would be spent out of it.
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "gate.py").write_text(
        "import os\nprint(os.environ['COROLLARY_SUITE_WAIT'])\n", encoding="utf-8"
    )
    assert dq.run_gate(tmp_path).out.strip() == "0"


def test_any_other_gate_exit_is_no_verdict(dq: ModuleType, repo: Path, capsys: Any) -> None:
    edit_a(repo)
    entry = queue(repo)
    code, out = run(dq, world(dq, gate=gate_stub(dq, 2)), capsys)
    assert code == dq.NO_VERDICT and "the gate exited 2" in out
    assert entry.exists() and staged(repo) == []


# ------------------------------------------------------------------ branch


def test_an_entry_for_another_branch_stops_and_is_kept(dq: ModuleType, repo: Path, capsys: Any) -> None:
    edit_a(repo)
    entry = queue(repo, branch="feat/other")
    code, out = run(dq, world(dq), capsys)
    assert code == dq.NO_VERDICT and "feat/other" in out
    assert entry.exists() and staged(repo) == []


def test_nothing_is_committed_on_master(dq: ModuleType, repo: Path, capsys: Any) -> None:
    _git(repo, "checkout", "-q", "master")
    edit_a(repo)
    entry = queue(repo, branch="master")
    gate = gate_stub(dq)
    code, out = run(dq, world(dq, gate=gate), capsys)
    assert code == dq.NO_VERDICT and "master" in out
    assert entry.exists() and gate.calls == []
    assert _git(repo, "rev-list", "--count", "HEAD").strip() == "1"


# ------------------------------------------------------------------ the message


@pytest.mark.parametrize(
    "subject",
    [
        "update a",
        "feature(engine): change a",
        "feat(engine) change a",
        "feat(engine): " + "x" * 59,
    ],
)
def test_a_malformed_subject_is_rejected_before_the_gate(
    dq: ModuleType, repo: Path, capsys: Any, subject: str
) -> None:
    edit_a(repo)
    queue(repo, subject=subject)
    gate = gate_stub(dq)
    code, out = run(dq, world(dq, gate=gate), capsys)
    assert code == dq.REJECTED
    assert gate.calls == []


@pytest.mark.parametrize("subject", ["docs: point runs at run_tests.py", "fix(data): Alpaca's bucket"])
def test_history_shaped_subjects_pass(dq: ModuleType, subject: str) -> None:
    assert dq.message_problem(subject, "why") is None


@pytest.mark.parametrize(
    "trailer",
    [
        "Co-Authored-By: Claude <noreply@anthropic.com>",
        "co-authored-by: someone <a@b.c>",
        "🤖 Generated with [Claude Code](https://claude.com/claude-code)",
    ],
)
def test_an_attribution_line_rejects_the_entry(dq: ModuleType, repo: Path, capsys: Any, trailer: str) -> None:
    edit_a(repo)
    queue(repo, body=f"Why.\n\n{trailer}")
    code, out = run(dq, world(dq), capsys)
    assert code == dq.REJECTED and "attribution" in out


def test_prose_about_the_trailer_is_not_a_trailer(dq: ModuleType) -> None:
    assert dq.message_problem("docs: x", "Commits carry no `Co-Authored-By:` trailer.") is None


# ------------------------------------------------------------------ success


def test_a_valid_entry_commits_records_deletes_and_pushes(dq: ModuleType, repo: Path, capsys: Any) -> None:
    edit_a(repo)
    entry = queue(repo, body="Why the change exists.\n\nSecond paragraph.")
    gate = gate_stub(dq)
    code, out = run(dq, world(dq, gate=gate), capsys)
    assert code == dq.OK, out
    lines = out.splitlines()
    sha = _git(repo, "rev-parse", "HEAD").strip()
    assert f"COMMITTED {sha[:12]} feat(engine): change a" in lines
    assert any(line.startswith("RECORDED == gate: recorded") for line in lines)
    assert f"PUSHED {BRANCH}" in lines
    assert not entry.exists()
    assert gate.calls == [("corollary/a.py",), ("--record-commit", str(entry))]
    message = _git(repo, "log", "-1", "--format=%B")
    assert message == "feat(engine): change a\n\nWhy the change exists.\n\nSecond paragraph.\n\n"
    assert "\r" not in message
    assert _git(repo, "rev-parse", f"origin/{BRANCH}").strip() == sha
    assert _git(repo, "rev-parse", "--abbrev-ref", f"{BRANCH}@{{u}}").strip() == f"origin/{BRANCH}"
    assert not lock(repo).exists()


def test_a_rejection_does_not_stop_the_next_entry(dq: ModuleType, repo: Path, capsys: Any) -> None:
    edit_a(repo)
    queue(repo, name="2026-12-08T09-00-00Z-bad", subject="nope")
    good = queue(repo, name="2026-12-08T10-00-00Z-good")
    code, out = run(dq, world(dq), capsys)
    assert code == dq.REJECTED
    assert "COMMITTED" in out and f"PUSHED {BRANCH}" in out
    assert not good.exists()


def test_a_refused_push_is_reported_never_forced(
    dq: ModuleType, repo: Path, tmp_path: Path, capsys: Any
) -> None:
    other = tmp_path / "other"
    _git(tmp_path, "clone", "-q", str(tmp_path / "origin.git"), str(other))
    _identity(other)
    _git(other, "checkout", "-q", "-b", BRANCH)
    (other / "corollary" / "b.py").write_text("b = 9\n", encoding="utf-8")
    _git(other, "commit", "-q", "-am", "someone else")
    _git(other, "push", "-q", "origin", BRANCH)
    theirs = _git(other, "rev-parse", "HEAD").strip()

    edit_a(repo)
    queue(repo, open_pr={"title": "t", "body": "b"})
    gh = gh_stub(dq)
    code, out = run(dq, world(dq, gh=gh), capsys)
    assert code == dq.PUSH_FAILED and "PUSH FAILED" in out
    assert _git(tmp_path / "origin.git", "rev-parse", BRANCH).strip() == theirs
    assert gh.calls == []  # no PR for an unpushed branch


def test_a_requested_pr_is_opened_once(dq: ModuleType, repo: Path, capsys: Any) -> None:
    edit_a(repo)
    queue(repo, open_pr={"title": "Unit", "body": "What landed and why."})
    gh = gh_stub(dq)
    code, out = run(dq, world(dq, gh=gh), capsys)
    assert code == dq.OK, out
    assert f"PR OPENED: {URL} -- needs pr-reviewer" in out.splitlines()
    creates = [c for c in gh.calls if c[:2] == ("pr", "create")]
    assert len(creates) == 1
    assert creates[0][:6] == ("pr", "create", "--base", "master", "--head", BRANCH)
    assert creates[0][6:8] == ("--title", "Unit")


def test_an_open_pr_is_reported_not_duplicated(dq: ModuleType, repo: Path, capsys: Any) -> None:
    edit_a(repo)
    queue(repo, open_pr={"title": "Unit", "body": "b"})
    gh = gh_stub(dq, existing=[{"url": URL}])
    code, out = run(dq, world(dq, gh=gh), capsys)
    assert code == dq.OK
    assert f"PR EXISTS: {URL}" in out.splitlines()
    assert not [c for c in gh.calls if c[:2] == ("pr", "create")]


def test_no_pr_is_opened_unless_an_entry_asks(dq: ModuleType, repo: Path, capsys: Any) -> None:
    edit_a(repo)
    queue(repo)
    gh = gh_stub(dq)
    code, _ = run(dq, world(dq, gh=gh), capsys)
    assert code == dq.OK and gh.calls == []


# ------------------------------------------------------------------ the budget


def test_the_drain_stops_starting_entries_before_its_shell_call_times_out(
    dq: ModuleType, repo: Path, capsys: Any
) -> None:
    edit_a(repo)
    (repo / "corollary" / "b.py").write_text("b = 2\n", encoding="utf-8")
    queue(repo, name="2026-12-08T09-00-00Z-a")
    second = queue(repo, name="2026-12-08T10-00-00Z-b", files=["corollary/b.py"], subject="feat(engine): b")
    ticks = iter([0.0, 400.0, 400.0])
    report = dq.Report()
    dq.drain(world(dq), repo, report, now=lambda: next(ticks))
    out = capsys.readouterr().out
    assert "MORE QUEUED -- 1 entries left for the next run" in out
    assert second.exists()
    assert f"PUSHED {BRANCH}" in out
    assert report.exit_code() == dq.OK


def test_a_subject_of_exactly_the_limit_commits(dq: ModuleType, repo: Path, capsys: Any) -> None:
    """72 is GitHub's own cut-off, and the limit is inclusive: 72 shows whole, 73 does not."""
    subject = "feat(engine): " + "x" * (dq.SUBJECT_LIMIT - len("feat(engine): "))
    assert len(subject) == 72
    edit_a(repo)
    queue(repo, subject=subject)
    code, out = run(dq, world(dq), capsys)
    assert code == dq.OK, out


# ------------------------------------------------------------------ review of PR #54
#
# Each test below is a way a credential, a half-move or a landed commit got
# past the drain before that review. Fake values are built from parts, as
# everywhere in this file, so the drain's own scan of this file stays clean.

FAKE_PK = "PK" + "N4TR8XQ2LZ7MW9KB3VDH"
FAKE_FINNHUB = "c0ab12cd" + "34ef56gh78ij"
FAKE_FRED = "7f3a9c2e81d4b6f0" + "5e2c8a1f9d73b4e6"


@pytest.mark.parametrize(
    "line",
    [
        f'monkeypatch.setenv("ALPACA_PAPER_API_KEY", "{FAKE_PK}")',
        f'env = {{"ALPACA_PAPER_API_KEY": "{FAKE_PK}"}}',
        f'key_id = "{FAKE_PK}"',
        f"FINNHUB_API_KEY={FAKE_FINNHUB}",
        f'os.environ["FRED_API_KEY"] = "{FAKE_FRED}"',
        f"OPENFIGI_API_KEY: {FAKE_FINNHUB}",
        f"MASSIVE_API_KEY={FAKE_FINNHUB}",
    ],
)
def test_every_credential_env_var_and_vendor_shape_is_found(dq: ModuleType, line: str) -> None:
    hits = dq.scan_diff(f"+++ b/x.py\n@@ -0,0 +1 @@\n+{line}\n")
    assert hits, line


@pytest.mark.parametrize(
    "line",
    [
        'monkeypatch.setenv("FRED_API_KEY", "not-a-real-secret-fred")',
        '("FINNHUB_API_KEY", "News, sentiment, earnings calendar")',
        '("FINNHUB_API_KEY", "MASSIVE_API_KEY")',
        "def test_the_web_files_the_backend_reads_are_listed_in_the_gate() -> None:",
    ],
)
def test_descriptions_obvious_fakes_and_long_names_are_not_credentials(dq: ModuleType, line: str) -> None:
    assert dq.scan_diff(f"+++ b/x.py\n@@ -0,0 +1 @@\n+{line}\n") == []


# The second review's lines: fakes already in this repo, each of which the
# drain used to refuse the moment its line was touched. Real keys are
# random; these are not, and the scan now reads that.
@pytest.mark.parametrize(
    "line",
    [
        'key_id="PKTESTTESTTESTTEST",',
        'monkeypatch.setenv("ALPACA_PAPER_API_KEY", "PKFAKEFAKEFAKEFAKE")',
        'FAKE_WEBHOOK = "https://discord.com/api/webhooks/1234/not-a-real-webhook-token"',
        'WEBHOOK_URL = f"https://discord.com/api/webhooks/123456789012345678/{TOKEN}"',
        '"https://discord.com/api/webhooks/1/short",',
        '"sk-ant-api03-dummy-filler",',
        '"sk-ant-api03-filler",',
        '"AKFAKEKEYFORTESTSONLY000",',
        'key_id = "PKWIREWIREWIREWIRE"',
        'monkeypatch.setenv("MASSIVE_API_KEY", "98765432109876543210")',
        'secret = "aBcDeFgHiJkLmNoPqRsTuVwXyZ0123456789abcd"',
        'sentinel = "sk-live-SENTINEL-0123456789"',
        '"integrity": "sha512-' + "6OzddxPio9UiWTCemp4N8cYLV2ZN1ncRnV1cV" + "Gtve7dhPOtRkleRyx32GQCYSwDYgaHU3US" + "Mm84tNsvKzRCa1Q==" + '",',
        '"url": "https://cdn.example.org/files/' + "9Kq2Lm7Xv4Rt8Wp3Hn6Yj5Zb1Cd0Fg" + '-photo.jpg?width=250",',
        'PAGE_TOKEN = "' + "QUJFVnwyMDI3LTAxLTExfDhkMGVhNzFkLT" + "UyZTktNGE1Yi05NTM2LTY0OGFhZWViMTQ5MQ==" + '"',
        '"next_url": "https://api.example.org/v2/news?cursor=' + "YXA9MjAyNi0xMS0xOVQx" + "NDo1MDowMFomYXM9MTIz" + '"',
    ],
)
def test_the_repos_own_fakes_are_not_credentials(dq: ModuleType, line: str) -> None:
    assert dq.scan_diff(f"+++ b/x.py\n@@ -0,0 +1 @@\n+{line}\n") == []


# Random-looking, so they must still hit: the fake filters read how a value
# is written, never where it is.
FAKE_DISCORD_TOKEN = "Xq7Lm2Zv9Rt4Kp8Wd3Hn6Yj5Bc1Fg0Ns" + "Ta3Ue8Iw2Oy7Pk9Mz4Qr6Sv1Jx5Ld0Hb3G"
FAKE_SK_ANT = "sk-ant-api03-" + "Zq7Lm2Xv9Rt4Kp8Wd3Hn6Yj5" + "Bc1Fg0NsTa3Ue8Iw2Oy7"
FAKE_MASSIVE = "Vb3Nm8Qw2Er7Ty4Ui9Op1As6Df0Gh5Jk" + "L2"


@pytest.mark.parametrize(
    "line",
    [
        f'WEBHOOK = "https://discord.com/api/webhooks/123456789012345678/{FAKE_DISCORD_TOKEN}"',
        f'token = "{FAKE_SK_ANT}"',
        f'"next_url": "https://api.example.org/v2/news?cursor=abc&apiKey={FAKE_MASSIVE}"',
        f'secret = "{FAKE_DISCORD_TOKEN}"',
    ],
)
def test_a_random_key_is_still_found_beside_the_fake_filters(dq: ModuleType, line: str) -> None:
    assert dq.scan_diff(f"+++ b/x.py\n@@ -0,0 +1 @@\n+{line}\n"), line


# Third review: skipping every base64 run inside a URL let a key through
# when the URL carried one. A run inside a URL is now split on ``/`` and
# nothing else, so each of these still hits.
@pytest.mark.parametrize(
    "line",
    [
        f'URL = "https://bot:{FAKE_DISCORD_TOKEN[:40]}@hooks.example.org/x"',
        f'URL = "https://h.example.org/v1/{FAKE_DISCORD_TOKEN[:40]}/send"',
        f'URL = "https://h.example.org/x?api-key={FAKE_MASSIVE}"',
        f'URL = "https://h.example.org/x?q=1;{FAKE_DISCORD_TOKEN[:40]}"',
        f'URL = "https://h.example.org/x?q=1;token={FAKE_MASSIVE}"',
    ],
)
def test_a_key_carried_in_a_url_is_found(dq: ModuleType, line: str) -> None:
    assert dq.scan_diff(f"+++ b/x.py\n@@ -0,0 +1 @@\n+{line}\n"), line


# The reviewer's suggested check, so the next filter is measured rather than
# patched: seeded random keys of every vendor shape, in every line form that
# shape is expected to hit in, must all be found. Seeded, so it never flakes.
_KEY_SHAPES: dict[str, tuple[str, str, int]] = {
    # name: (prefix, alphabet, length of the random part)
    "ALPACA_PAPER_API_KEY": ("PK", "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789", 18),
    "ALPACA_PAPER_SECRET_KEY": ("", "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789", 40),
    "MASSIVE_API_KEY": ("", "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789", 32),
    "FRED_API_KEY": ("", "0123456789abcdef", 32),
    "FINNHUB_API_KEY": ("", "abcdefghijklmnopqrstuvwxyz0123456789", 20),
    "ANTHROPIC_API_KEY": ("sk-ant-api03-", "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-", 95),
}


def _random_keys(name: str, count: int = 40) -> list[str]:
    import random

    prefix, alphabet, length = _KEY_SHAPES[name]
    rng = random.Random(f"pr54-{name}")
    keys = []
    while len(keys) < count:
        key = prefix + "".join(rng.choice(alphabet) for _ in range(length))
        # A key with no digit is not key-like to the named-value rule; that
        # limit predates this test and is not what it measures.
        if any(c.isdigit() for c in key):
            keys.append(key)
    return keys


def _forms(name: str, key: str) -> list[str]:
    forms = [f"{name}={key}", f'monkeypatch.setenv("{name}", "{key}")', f'env = {{"{name}": "{key}"}}']
    if name in ("ALPACA_PAPER_API_KEY", "ALPACA_PAPER_SECRET_KEY", "ANTHROPIC_API_KEY"):
        forms.append(f'value = "{key}"')  # a shape the scan knows without a name
    if name == "ALPACA_PAPER_SECRET_KEY":
        forms += [f'"https://h.example.org/v1/{key}/send"', f'"https://bot:{key}@h.example.org/"']
    if name == "MASSIVE_API_KEY":
        forms += [f'"https://api.example.org/v2/x?apiKey={key}"', f'"https://api.example.org/v2/x?a=1&api-key={key}"']
    return forms


@pytest.mark.parametrize("name", sorted(_KEY_SHAPES))
def test_random_keys_of_every_shape_hit_in_every_form(dq: ModuleType, name: str) -> None:
    missed = [
        line
        for key in _random_keys(name)
        for line in _forms(name, key)
        if not dq.scan_diff(f"+++ b/x.py\n@@ -0,0 +1 @@\n+{line}\n")
    ]
    assert missed == [], missed[:3]


def test_a_long_url_id_and_a_webhook_template_are_not_credentials(dq: ModuleType) -> None:
    """A recorded Google News URL carries a 230+ character base64 article id."""
    import random

    rng = random.Random("pr54-article-id")
    article = "CBMi" + "".join(rng.choice(_KEY_SHAPES["MASSIVE_API_KEY"][1]) for _ in range(236))
    lines = [
        f'"url": "https://news.google.com/rss/articles/{article}?oc=5",',
        "line = f'WEBHOOK = \"https://discord.com/api/webhooks/{snowflake}/{token}\"'",
    ]
    for line in lines:
        assert dq.scan_diff(f"+++ b/x.py\n@@ -0,0 +1 @@\n+{line}\n") == [], line
    # Outside a URL the same run has no ceiling.
    assert dq.scan_diff(f'+++ b/x.py\n@@ -0,0 +1 @@\n+blob = "{article}"\n')


def test_random_discord_webhooks_hit(dq: ModuleType) -> None:
    import random

    rng = random.Random("pr54-discord")
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-"
    for _ in range(40):
        snowflake = "".join(rng.choice("0123456789") for _ in range(18))
        token = "".join(rng.choice(alphabet) for _ in range(68))
        line = f'WEBHOOK = "https://discord.com/api/webhooks/{snowflake}/{token}"'
        assert dq.scan_diff(f"+++ b/x.py\n@@ -0,0 +1 @@\n+{line}\n"), line


def test_an_added_line_that_looks_like_a_file_header_is_still_scanned(dq: ModuleType) -> None:
    """``++ token`` added shows as ``+++ token``; a prefix-only walk read it as a header."""
    diff = f'+++ b/x.py\n@@ -0,0 +1,2 @@\n+ok = 1\n+++ key = "{SECRET}"\n'
    hits = dq.scan_diff(diff)
    assert [(h.path, h.line) for h in hits] == [("x.py", 2)]


def test_a_second_files_header_after_a_hunk_still_names_that_file(dq: ModuleType) -> None:
    diff = (
        "diff --git a/x.py b/x.py\n--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-a = 1\n+a = 2\n"
        f'diff --git a/y.py b/y.py\n--- a/y.py\n+++ b/y.py\n@@ -3,0 +4 @@\n+key = "{SECRET}"\n'
    )
    assert [(h.path, h.line) for h in dq.scan_diff(diff)] == [("y.py", 4)]


def test_a_move_listing_both_paths_commits_both_halves(dq: ModuleType, repo: Path, capsys: Any) -> None:
    (repo / "corollary" / "c.py").write_text((repo / "corollary" / "a.py").read_text(encoding="utf-8"), encoding="utf-8")
    (repo / "corollary" / "a.py").unlink()
    queue(repo, subject="refactor(engine): move a to c", files=["corollary/a.py", "corollary/c.py"])
    code, out = run(dq, world(dq), capsys)
    assert code == dq.OK, out
    assert _git(repo, "ls-files", "corollary").split() == ["corollary/b.py", "corollary/c.py"]


def test_a_move_listing_only_the_new_path_is_refused(dq: ModuleType, repo: Path, capsys: Any) -> None:
    """Committed, it would leave a.py tracked beside its copy and log the half-move as gated."""
    (repo / "corollary" / "c.py").write_text((repo / "corollary" / "a.py").read_text(encoding="utf-8"), encoding="utf-8")
    (repo / "corollary" / "a.py").unlink()
    _git(repo, "add", "-A", "corollary")
    _git(repo, "restore", "--staged", "corollary")
    queue(repo, subject="refactor(engine): move a to c", files=["corollary/c.py"])
    code, out = run(dq, world(dq), capsys)
    assert code == dq.OK, out
    assert "corollary/a.py" in _git(repo, "ls-files", "corollary").split()
    assert _git(repo, "status", "--porcelain", "corollary/a.py").startswith(" D")


def test_a_crash_after_the_commit_still_pushes_it(dq: ModuleType, repo: Path, capsys: Any) -> None:
    def answer(args: tuple[str, ...]) -> Any:
        if args and args[0] == "--record-commit":
            raise OSError("disk full")
        return dq.Result(0, "== gate: backend for tree f00: receipt f00.json -> exit 0 ==\n")

    edit_a(repo)
    queue(repo)
    code, out = run(dq, world(dq, gate=Stub(dq, answer)), capsys)
    assert code == dq.NO_VERDICT, out
    assert "COMMITTED" in out and "OSError: disk full" in out and f"PUSHED {BRANCH}" in out
    assert _git(repo, "rev-parse", "HEAD") == _git(repo, "rev-parse", f"origin/{BRANCH}")


def test_a_locked_index_leaves_the_entry_for_the_next_drain(dq: ModuleType, repo: Path, capsys: Any) -> None:
    edit_a(repo)
    entry = queue(repo)
    (repo / ".git" / "index.lock").write_text("", encoding="utf-8")
    try:
        code, out = run(dq, world(dq), capsys)
    finally:
        (repo / ".git" / "index.lock").unlink()
    assert code == dq.NO_VERDICT and "index locked" in out
    assert entry.exists() and not entry.with_name(entry.stem + ".rejected.json").exists()


# PR #54 review nit: an entry the drain read while it was still being
# written was renamed *.rejected.json, losing a valid approval.


def test_a_half_written_entry_is_left_for_the_next_run(dq: ModuleType, repo: Path, capsys: Any) -> None:
    edit_a(repo)
    partial = queue(repo)
    whole = partial.read_text(encoding="utf-8")
    partial.write_text(whole[: len(whole) // 2], encoding="utf-8")
    later = queue(repo, name="2026-12-08T10-05-00Z-later")
    head = _git(repo, "rev-parse", "HEAD")

    code, out = run(dq, world(dq), capsys)
    assert code == dq.NO_VERDICT and "not complete JSON yet" in out, out
    assert partial.exists() and not partial.with_name(partial.stem + ".rejected.json").exists()
    # It stops rather than skips: the later entry does not commit ahead of it.
    assert later.exists() and _git(repo, "rev-parse", "HEAD") == head and staged(repo) == []

    later.unlink()
    partial.write_text(whole, encoding="utf-8")  # the writer finishes
    code, out = run(dq, world(dq), capsys)
    assert code == dq.OK and not partial.exists(), out


def test_a_broken_entry_that_has_settled_is_still_rejected(dq: ModuleType, repo: Path, capsys: Any) -> None:
    broken = queue(repo)
    broken.write_text('{"subject": "feat(engine): ch', encoding="utf-8")
    os.utime(broken, (1_000_000, 1_000_000))  # 1970: settled on any clock, without reading one
    code, out = run(dq, world(dq), capsys)
    assert code == dq.REJECTED and "not readable JSON" in out, out
    assert broken.with_name(broken.stem + ".rejected.json").exists()


@pytest.mark.parametrize("fresh", [True, False])
def test_an_entry_that_is_not_utf8_is_busy_while_fresh_and_rejected_once_settled(
    dq: ModuleType, repo: Path, capsys: Any, fresh: bool
) -> None:
    """PR #55 review: a cp1252 byte raised UnicodeDecodeError, a crash on every run."""
    entry = queue(repo)
    entry.write_bytes(b'{"subject": "feat(engine): a \x97 b"}')
    if not fresh:
        os.utime(entry, (1_000_000, 1_000_000))
    code, out = run(dq, world(dq), capsys)
    assert "crashed" not in out, out
    if fresh:
        assert code == dq.NO_VERDICT and "not complete JSON yet" in out and entry.exists(), out
    else:
        assert code == dq.REJECTED and entry.with_name(entry.stem + ".rejected.json").exists(), out


def test_an_mtime_far_ahead_of_the_clock_is_broken_not_busy(dq: ModuleType, repo: Path, capsys: Any) -> None:
    """A copy that keeps a skewed mtime must not hold the queue as 'busy' forever."""
    entry = queue(repo)
    entry.write_text('{"subject": ', encoding="utf-8")
    os.utime(entry, (4_000_000_000, 4_000_000_000))  # 2096
    code, out = run(dq, world(dq), capsys)
    assert code == dq.REJECTED, out


def test_an_entry_that_cannot_be_opened_stops_and_says_it_needs_a_hand(
    dq: ModuleType, repo: Path, capsys: Any
) -> None:
    blocker = repo / ".claude" / "commit-queue" / "2026-12-08T10-00-00Z-unit.json"
    blocker.mkdir()  # globbed as an entry, and unreadable as a file
    code, out = run(dq, world(dq), capsys)
    assert code == dq.NO_VERDICT and "could not be read" in out and "needs a hand" in out, out
    assert blocker.is_dir()


def test_a_stranded_temporary_entry_is_reported(dq: ModuleType, repo: Path, capsys: Any) -> None:
    tmp = repo / ".claude" / "commit-queue" / "2026-12-08T10-00-00Z-unit.json.tmp"
    tmp.write_text('{"subject": ', encoding="utf-8")
    os.utime(tmp, (1_000_000, 1_000_000))
    code, out = run(dq, world(dq), capsys)
    assert code == dq.OK and "STRANDED 2026-12-08T10-00-00Z-unit.json.tmp" in out and "QUEUE EMPTY" in out, out
    assert tmp.exists()


def test_an_entry_being_written_under_a_temporary_name_is_not_read(dq: ModuleType, repo: Path, capsys: Any) -> None:
    """The writer's side: ``<name>.json.tmp`` then a rename, which the queue never sees half done."""
    tmp = repo / ".claude" / "commit-queue" / "2026-12-08T10-00-00Z-unit.json.tmp"
    tmp.write_text('{"subject": ', encoding="utf-8")
    code, out = run(dq, world(dq), capsys)
    assert code == dq.OK and "QUEUE EMPTY" in out and tmp.exists(), out
    assert "STRANDED" not in out, out  # a writer still at work is not stranded
