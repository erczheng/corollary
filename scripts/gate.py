"""Run the gate's checks once per working tree, and leave a receipt.

From the repo root::

    uv run python scripts/gate.py                  # scope from the pending changes
    uv run python scripts/gate.py FILE ...         # scope from these paths
    uv run python scripts/gate.py --all            # backend and web, whatever is pending
    uv run python scripts/gate.py --check FILE ... # is the tree as it is now covered?
    uv run python scripts/gate.py --force ...      # run even when a receipt covers it
    uv run python scripts/gate.py --fingerprint    # print the tree fingerprint
    uv run python scripts/gate.py --record-commit ENTRY.json   # committer: log HEAD as gated
    uv run python scripts/gate.py --gated SHA ...  # which of these commits were reviewed, at what floor
    uv run python scripts/gate.py --pr N           # the same, for every commit on PR N, with ungated paths

**The gated-commits log.** ``<git-common-dir>/corollary-gate/gated-commits.jsonl``
records each commit the committer made from a queue entry. It records the
pr-reviewer floor only when the commit holds exactly the reviewed content.
A PR review uses it to give gated commits an interactions pass and every
other commit a full review. A commit it does not list is ungated.

``--pr N`` is the PR review's whole first step as one call, with output
sized to read: it lists the PR's commits from GitHub (not the local
branch), fetches ``pull/N/head``, and prints ``--gated``'s lines with each
ungated commit's subject and paths beneath it. A commit whose paths cannot
be read says so and says to take its floor as ``high``. Everything it
prints comes from ``gh``, ``git`` and the log; it judges nothing, and the
floor for an ungated commit's paths is still the reader's to set. It exits
1 when the commit list cannot be read, because an empty answer there would
read as "no ungated commits".

**What it runs.** Three parts, chosen from the paths in scope:

- *backend* (``corollary/``, ``tests/``, ``scripts/``, the Python config, any
  ``.py`` file, and any file the other two don't name, since nobody has said
  the backend can't read it: :func:`reaches_the_backend`):
  ``scripts/rules_lint.py --part backend`` over the whole tree, the full
  suite through ``run_tests.py``'s two lanes, and beside the parallel lane
  ``mypy corollary`` and a collect-only check that ``-m risk`` still selects
  tests.
- *web* (``web/``): ``scripts/rules_lint.py --part web`` over the whole tree,
  and ``npm run typecheck`` and ``npm run test``, from ``web/``. Those two
  start first and run beside whatever else is in scope, and their output is
  printed at the end. Beside the full suite, Vitest takes fewer workers and
  both end before the serial lane, whose tests time things.
  ``web/src/lib/types.ts``, ``web/src/lib/settings.ts``, ``web/scripts/``
  and ``web/package-lock.json`` also put the backend part in scope, because
  backend tests read or run them.
- *docs* (``docs/``, ``.claude/``, top-level Markdown, and the ``web/`` files
  the backend part doesn't read): the
  tests marked ``whole_tree``, the leaked-credential sweep among them, in
  20 to 40 seconds. The backend part runs those tests too, so it answers for
  this one: they are never both in scope, and a green backend run on this tree
  covers a docs-only change to it.

The rules lint is the mechanical half of ``corollary-rules-auditor``'s
checklist (see that script's docstring). It lints the whole tree rather than
the paths in scope, because a receipt describes the whole tree: a hit in a
file this unit did not touch is still a hit in the tree being signed off.

**The receipt.** A green run writes ``<git-dir>/corollary-gate/<tree>.json``,
keyed by a fingerprint of the *content* of the working tree: every tracked
and untracked file that git does not ignore, hashed with ``git write-tree``
against a throwaway index. Committing changes nothing it hashes, so a unit
gated before an earlier unit was committed still matches. Any edit to a
non-ignored file changes it. A later run against the same content finds the
receipt and returns at once instead of running ~4 min of checks again. That
is how the implementer's finishing run, the simplifier's baseline, the
test-runner's gate and the committer's check collapse into one run per tree.

Tests are not run again for a tree that already passed, so the receipt is
worth exactly what the run behind it was. That is why only this script
writes it, after the checks it names really ran. A receipt is per worktree,
and is ignored when the Python version differs from the one that wrote it.
Ignored files are not hashed: ``.venv`` and ``node_modules`` count only
through ``uv.lock`` and ``web/package-lock.json``.

A worktree with no mypy cache is given a copy of another's first
(``scripts/mypy_cache.py``), which takes its first mypy from 73 s to 2 s.

**Keeping a backend pass.** An edit to docs, agent files, top-level Markdown
or most of ``web/`` changes the tree, but no backend check that isn't about
those files reads them. So the receipt also records a fingerprint of the
files that can reach the backend part (:func:`reaches_the_backend`). When the
newest full backend run over exactly those files was green, that run still
stands, and only the checks that read the whole tree run again: the rules
lint, and the tests marked ``whole_tree``, the leaked-credential sweep among
them. The receipt then says ``carried_from`` and names the tree the full run
was on. ``--force`` runs everything, and ``--check`` accepts only a receipt
for the tree as it is.

What makes this safe is ``tests/scope_guard.py``, which fails any test that
opens or lists a file this rule leaves out without carrying the marker. Its
docstring lists what it can't see.

**When the tree moves mid-run.** The fingerprint is taken before and after.
If they differ, someone edited the tree while the checks ran, and the
results describe no single tree. No receipt is written, and the run exits 6
whether its checks were green or red: a red result over a moving tree says
nothing about the tree now on disk.

**One run at a time.** A run that has checks to do holds the lock in
``scripts/suite_lock.py``, which every worktree of this clone shares, so two
gates never load the machine for each other. One that finds it taken waits,
then looks for a receipt again, because the run it waited for may have
covered this tree. If the wait runs out it exits 7 having run nothing. That
is no verdict: run the same command again. A receipt still answers at once
while another run holds the lock. Keeping a backend pass takes one process
20 to 40 seconds, and so does the docs part, so on their own they don't take
the lock either. If a full run over the same backend files finishes while a
pass is being kept, the gate starts over from that run's answer.

**A run that hangs.** pytest prints as it goes, so when the tests print
nothing for five minutes the gate stops them, with their workers and whatever
runs beside them, and exits 8. That is no verdict. A test that is stuck for a
minute has its stack printed first (``faulthandler_timeout`` in
``pyproject.toml``), which names the file and line. Nothing else is watched.
mypy says nothing until it ends, and has taken 14 minutes on a busy machine,
and the risk collect's output is held back. ``run_tests.py`` on its own has no
such limit.

Exit codes: 0 green, or nothing in scope; 1 a check failed (``--check``:
not covered); 2 interrupted (Ctrl+C), no receipt; 3 the gate itself crashed;
4 usage error; 6 the tree changed during the run; 7 another run has the
machine, nothing ran; 8 pytest hung and was stopped. Neither 3 nor 8 is a
verdict on the tree.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import functools
import hashlib
import io
import json
import os
import platform
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from collections.abc import Iterable, Iterator, Sequence
from pathlib import Path
from typing import Any, cast

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mypy_cache  # noqa: E402  -- a sibling script, not a package
import run_tests  # noqa: E402
import suite_lock  # noqa: E402

BACKEND = "backend"
WEB = "web"
DOCS = "docs"
PARTS = (BACKEND, WEB, DOCS)

OK = 0
FAILED = 1
CRASHED = 3
USAGE_ERROR = 4
TREE_CHANGED = 6
BUSY = suite_lock.BUSY
HUNG = 8

#: How long pytest may print nothing before the gate stops it. The longest
#: silence in a healthy full run was 23 s (2026-12-25), and a loaded machine has
#: slowed other checks twelvefold.
QUIET_LIMIT_SECONDS = 300.0
_LOOK_SECONDS = 0.5

_WEB_PREFIX = "web/"

#: Files under ``web/`` that the backend suite reads, so an edit to one
#: needs both parts. ``tests/api/test_schema_contract.py`` checks the API's
#: response models field by field against ``types.ts`` and its settings
#: ranges against ``settings.ts``; ``tests/db/test_calendar_event.py`` pins
#: ``types.ts``'s ``CalendarEventType`` spellings. The lockfile pins the
#: TypeScript that the scripts below parse with.
_WEB_FILES_THE_BACKEND_READS = {
    "web/src/lib/types.ts",
    "web/src/lib/settings.ts",
    "web/package-lock.json",
}

#: Node helpers behind ``rules_lint.py`` and ``simplify_guard.py``, whose
#: tests run them.
_WEB_SCRIPTS = "web/scripts/"

#: The pytest marker of the backend tests that read files outside the
#: backend's own: docs, agent files, the rest of ``web/``.
WHOLE_TREE = "whole_tree"

#: Receipts older than this are deleted when a new one is written.
_KEEP_DAYS = 14

_PYTEST_SUMMARY = re.compile(r"^=+ .*\b(passed|failed|errors?|skipped|no tests ran)\b.* =+$")
_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


# ----------------------------------------------------------------- scope


def normalize(path: str) -> str:
    """A path as git prints it: forward slashes, no leading ``./``."""
    path = path.replace("\\", "/")
    while path.startswith("./"):
        path = path[2:]
    return path


def parts_for(paths: Iterable[str]) -> list[str]:
    """Which parts of the gate these paths put in scope, in ``PARTS`` order."""
    found: set[str] = set()
    for raw in paths:
        path = normalize(raw)
        if path.startswith(_WEB_PREFIX):
            found.add(WEB)
        # A folder's name can't say which of its files changed, so any the backend reads counts.
        holds_one = path.endswith("/") and any(
            read.startswith(path) for read in (*_WEB_FILES_THE_BACKEND_READS, _WEB_SCRIPTS)
        )
        found.add(BACKEND if holds_one or reaches_the_backend(path) else DOCS)
    if BACKEND in found:
        found.discard(DOCS)  # the full suite holds every test the docs part runs
    return [part for part in PARTS if part in found]


def reaches_the_backend(path: str) -> bool:
    """Whether an edit to ``path`` could change the backend part's result.

    ``tests/scope_guard.py`` holds the suite to it: a test that reads a file
    this says no to must be marked :data:`WHOLE_TREE`. It names what is out,
    so a file nobody thought about counts as in.
    """
    path = normalize(path)
    if path.endswith(".py"):
        return True  # pytest collects a test module wherever it is
    if path.startswith(_WEB_PREFIX):
        return path in _WEB_FILES_THE_BACKEND_READS or path.startswith(_WEB_SCRIPTS)
    top_level_markdown = "/" not in path and path.endswith(".md")
    return not (path.startswith(("docs/", ".claude/")) or top_level_markdown)


def parse_porcelain(raw: str) -> list[str]:
    """Paths from ``git status --porcelain -z``: both sides of a rename."""
    paths: list[str] = []
    fields = raw.split("\0")
    i = 0
    while i < len(fields):
        entry = fields[i]
        i += 1
        if len(entry) < 4:
            continue
        status, path = entry[:2], entry[3:]
        paths.append(path)
        if "R" in status or "C" in status:
            # The source path follows as its own field.
            if i < len(fields) and fields[i]:
                paths.append(fields[i])
            i += 1
    return paths


# ----------------------------------------------------------------- git


def _git(root: Path, *args: str, env: dict[str, str] | None = None) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout


def repo_root(start: Path) -> Path:
    return Path(_git(start, "rev-parse", "--show-toplevel").strip())


@functools.cache
def _git_path(root: Path, name: str) -> Path:
    """Where git keeps ``name`` for this worktree. It can't move while a gate runs."""
    path = Path(_git(root, "rev-parse", "--git-path", name).strip())
    return path if path.is_absolute() else root / path


def _has_head(root: Path) -> bool:
    """False in a repo with no commits yet."""
    probe = ["git", "rev-parse", "--verify", "-q", "HEAD"]
    return subprocess.run(probe, cwd=root, capture_output=True, check=False).returncode == 0


def pending_paths(root: Path) -> list[str]:
    # --no-optional-locks: a plain status refreshes the shared index and
    # takes index.lock to do it, which can fail a committer's `git add`
    # running at the same moment.
    return parse_porcelain(_git(root, "--no-optional-locks", "status", "--porcelain", "-z", "-uall"))


def resolve_paths(root: Path, cwd: Path, files: Sequence[str]) -> tuple[list[str], list[str]]:
    """``files`` as repo-relative paths, and the ones that name nothing here.

    A path is taken relative to ``cwd``, as a shell would, so an absolute
    path, or one given from inside ``web/``, scopes the same as the
    repo-relative spelling. One outside the repo, or one that is neither on
    disk nor known to git (a typo), is refused: scoped as given, it could
    pick the wrong part and be signed off on checks that never saw the change.
    """
    top = root.resolve()
    resolved: list[str] = []
    unknown: list[str] = []
    missing: list[tuple[str, str]] = []
    for raw in files:
        candidate = Path(raw)
        if not candidate.is_absolute():
            candidate = cwd / candidate
        candidate = Path(os.path.normpath(candidate))
        try:
            rel = candidate.resolve().relative_to(top).as_posix()
        except ValueError:
            unknown.append(raw)
            continue
        if rel in ("", "."):
            unknown.append(f"{raw} (the repo root: use --all)")
            continue
        if candidate.is_dir():
            resolved.append(rel + "/")
        elif candidate.exists():
            resolved.append(rel)
        else:
            missing.append((raw, rel))
    if missing:
        known = set(_git(root, "ls-files", "-z").split("\0"))
        if _has_head(root):
            known.update(_git(root, "ls-tree", "-r", "-z", "--name-only", "HEAD").split("\0"))
        for raw, rel in missing:
            # A deletion is a real change: the file is gone from disk but
            # still in the index or in HEAD.
            if rel in known:
                resolved.append(rel)
            else:
                unknown.append(raw)
    return resolved, unknown


def fingerprint(root: Path) -> str:
    """The tree id of the working tree's non-ignored content.

    Built in a throwaway index so the real one is never written: other
    agents share it, and staging is the committer's alone.

    The throwaway index starts from HEAD's tree with no stat data, so
    ``add -A`` re-hashes every file (~1 s here). It is never seeded with a
    copy of the real index to reuse that index's stat cache. A copy carries
    a new mtime of its own, and git trusts a cached entry whose file
    timestamp is older than the index file. A file rewritten to the same
    size within one Windows clock tick then looked unchanged, and the
    fingerprint missed the edit (caught by
    ``test_ignored_files_and_staging_do_not_move_it`` under load).
    """
    with tempfile.TemporaryDirectory(prefix="corollary-gate-") as scratch:
        env = {**os.environ, "GIT_INDEX_FILE": str(Path(scratch) / "index")}
        # read-tree first, so a tracked file matching an ignore pattern is
        # still hashed; `add -A` alone would leave it out.
        _git(root, "read-tree", "HEAD" if _has_head(root) else "--empty", env=env)
        _git(root, "add", "-A", env=env)
        return _git(root, "write-tree", env=env).strip()


def backend_scope(root: Path, tree: str) -> str:
    """A fingerprint of ``tree``'s files that :func:`reaches_the_backend` lets in."""
    entries = _git(root, "ls-tree", "-r", "-z", tree).split("\0")
    # Each is "<mode> <type> <id>\t<path>".
    kept = [entry for entry in entries if entry and reaches_the_backend(entry.split("\t", 1)[1])]
    return hashlib.sha256("\0".join(kept).encode()).hexdigest()


# ----------------------------------------------------------------- receipts


def receipt_dir(root: Path) -> Path:
    return _git_path(root, "corollary-gate")


# ------------------------------------------------------- the gated-commits log

#: pr-reviewer's levels, lowest first.
REVIEW_LEVELS = ("low", "medium", "high", "xhigh")


def gated_log(root: Path) -> Path:
    """``<git-common-dir>/corollary-gate/gated-commits.jsonl``.

    The *common* dir, unlike the receipts' per-worktree one: a PR pass in
    one worktree must see commits another worktree's committer recorded.
    """
    common = Path(_git(root, "rev-parse", "--git-common-dir").strip())
    common = common if common.is_absolute() else root / common
    return common / "corollary-gate" / "gated-commits.jsonl"


def _unreviewed_reason(root: Path, entry: dict[str, Any]) -> str | None:
    """Why HEAD may not be recorded as reviewed, or None when it may.

    HEAD counts as reviewed only when the commit holds exactly the reviewed
    content: it touches only the entry's ``files``, and those files in HEAD
    equal the tree the last review round saw. A tree that moved after the
    review still passes the committer's re-run of the tests, so without this
    an edit nobody reviewed would be logged as reviewed.
    """
    review = entry.get("review")
    if not isinstance(review, dict):
        return "the entry carries no review block"
    if review.get("floor") not in REVIEW_LEVELS:
        return f"review floor {review.get('floor')!r} is not one of {', '.join(REVIEW_LEVELS)}"
    tree, files = review.get("tree"), entry.get("files")
    if not isinstance(tree, str) or not tree:
        return "the review block names no reviewed tree"
    if not isinstance(files, list) or not files or not all(isinstance(f, str) for f in files):
        return "the entry names no files"
    parents = _git(root, "rev-list", "--parents", "-n", "1", "HEAD").split()[1:]
    if len(parents) > 1:
        # diff-tree prints nothing for a merge, which would pass the
        # files check below having compared nothing.
        return "HEAD is a merge commit; a queue entry commits one unit, never a merge"
    raw = _git(root, "diff-tree", "--no-commit-id", "--name-only", "-r", "--root", "-z", "HEAD")
    touched = {path for path in raw.split("\0") if path}
    extra = sorted(touched - {normalize(f) for f in files})
    if extra:
        return f"the commit touches files outside the entry: {', '.join(extra)}"
    same = subprocess.run(
        ["git", "diff", "--quiet", tree, "HEAD", "--", *files], cwd=root, capture_output=True, check=False
    ).returncode
    if same == 1:
        return f"the committed files differ from the reviewed tree {tree[:12]}"
    if same != 0:
        return f"the reviewed tree {tree[:12]} is not in this repository"
    return None


def record_commit(root: Path, entry: dict[str, Any]) -> dict[str, Any]:
    """Append HEAD to the gated-commits log, and return the line written.

    Built here rather than in the committer's shell: a subject carrying a
    backtick, ``$`` or backslash broke the JSON, or ran as a command.
    """
    reason = _unreviewed_reason(root, entry)
    line = {
        "commit": _git(root, "rev-parse", "HEAD").strip(),
        "subject": _git(root, "log", "-1", "--format=%s", "HEAD").rstrip("\n"),
        "review": entry["review"] if reason is None else None,
        "unreviewed_because": reason,
        "at": _now(),
    }
    log = gated_log(root)
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(line) + "\n")
    return line


def gated_commits(root: Path, shas: Iterable[str]) -> dict[str, str]:
    """``{sha: floor}`` for those of ``shas`` the log records as reviewed.

    Anything else, including a SHA the log never saw, an unreadable line, or
    a ``"review": null`` line, is ungated. Missing is never "probably fine".
    """
    wanted = set(shas)
    found: dict[str, str] = {}
    log = gated_log(root)
    if not log.exists():
        return found
    for raw in log.read_text(encoding="utf-8").splitlines():
        try:
            line = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(line, dict) or line.get("commit") not in wanted:
            continue
        review = line.get("review")
        if isinstance(review, dict) and review.get("floor") in REVIEW_LEVELS:
            found[line["commit"]] = review["floor"]
    return found


def load_receipt(root: Path, tree: str) -> dict[str, Any] | None:
    try:
        data = json.loads((receipt_dir(root) / f"{tree}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def answer_for(receipt: dict[str, Any], part: str) -> dict[str, Any] | None:
    """The receipt's entry that speaks for ``part``.

    The backend suite holds every test the docs part runs, so on those the
    newer of the two has the last word: a green backend run answers for docs,
    and a red docs run since then means the backend's green no longer stands.
    """
    recorded: dict[str, dict[str, Any]] = receipt.get("parts", {})
    docs, backend = recorded.get(DOCS), recorded.get(BACKEND)
    if part == WEB or backend is None or backend["ok"] is not True:
        return recorded.get(part)
    if docs is None or docs["finished_at"] < backend["finished_at"]:
        return backend
    return backend if part == BACKEND and docs["ok"] is True else docs


def uncovered(receipt: dict[str, Any] | None, parts: Sequence[str]) -> dict[str, str]:
    """Each part the receipt does not prove green, with the reason."""
    if receipt is None:
        return {part: "no receipt for this tree" for part in parts}
    if receipt.get("python") != platform.python_version():
        return {part: f"receipt written under Python {receipt.get('python')}" for part in parts}
    missing: dict[str, str] = {}
    for part in parts:
        entry = answer_for(receipt, part)
        if entry is None:
            missing[part] = "not run against this tree"
        elif entry.get("ok") is not True:
            missing[part] = "last run against this tree was red"
    return missing


def standing_backend_run(root: Path, scope: str) -> str | None:
    """The tree whose full backend run still answers for ``scope``, or None.

    Only the newest full run over this content counts. A red one after a
    green one means the green one no longer stands.
    """
    runs: list[tuple[str, bool, str]] = []
    for path in receipt_dir(root).glob("*.json"):
        receipt = load_receipt(root, path.stem)
        if receipt is None or receipt.get("python") != platform.python_version():
            continue
        entry = receipt.get("parts", {}).get(BACKEND, {})
        if entry.get("scope") == scope and "carried_from" not in entry:
            runs.append((entry["finished_at"], entry["ok"] is True, path.stem))
    if not runs:
        return None
    _, green, tree = max(runs)
    return tree if green else None


def write_receipt(root: Path, tree: str, results: dict[str, dict[str, Any]]) -> Path:
    directory = receipt_dir(root)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{tree}.json"
    # A run that takes no suite lock can finish beside one that does. Without
    # this, the later write would drop the result the other had just added.
    with (directory / "write.lock").open("ab") as lock:
        while not suite_lock._try_lock(lock.fileno()):
            time.sleep(0.05)
        receipt = load_receipt(root, tree) or {}
        if receipt.get("python") != platform.python_version():
            receipt = {}
        receipt["tree"] = tree
        receipt["python"] = platform.python_version()
        receipt.setdefault("parts", {}).update(results)
        staging = path.with_suffix(".tmp")
        staging.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
        os.replace(staging, path)
    _prune(directory, keep=path)
    return path


def _prune(directory: Path, *, keep: Path) -> None:
    cutoff = time.time() - _KEEP_DAYS * 86400
    for old in directory.glob("*.json"):
        try:
            if old != keep and old.stat().st_mtime < cutoff:
                old.unlink()
        except OSError:
            pass


# ----------------------------------------------------------------- running


def _now() -> str:
    return dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _banner(text: str) -> None:
    print(f"== gate: {text} ==", flush=True)


class Hung(Exception):
    """pytest printed nothing for :data:`QUIET_LIMIT_SECONDS`."""


def _kill_tree(proc: subprocess.Popen[bytes]) -> None:
    """End a command and everything it started: pytest has workers, and ``npm`` is a wrapper on Windows."""
    if proc.poll() is not None:
        return
    if sys.platform == "win32":
        with contextlib.suppress(OSError):
            tree = ["taskkill", "/T", "/F", "/PID", str(proc.pid)]
            subprocess.run(tree, capture_output=True, check=False)
    proc.kill()
    proc.wait()


def _stream(argv: Sequence[str], cwd: Path) -> tuple[int, str]:
    """Run pytest with its output passed straight through; keep the tail.

    The bytes go to our stdout unchanged rather than being decoded and
    re-encoded, so a child's encoding never becomes this script's error.

    Raises :class:`Hung` when it goes quiet for too long. A thread does the
    reading, because a read that never returns can't be timed. The wait is
    counted in looks, not by a clock: nothing looks while the laptop sleeps,
    so a night with the lid closed adds one look, not eight hours.
    """
    tail = bytearray()
    try:
        proc = subprocess.Popen(argv, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    except OSError as exc:
        message = f"could not start {argv[0]}: {exc}"
        print(message, flush=True)
        return 127, message
    out = cast(io.BufferedReader, proc.stdout)
    chunks: queue.SimpleQueue[bytes] = queue.SimpleQueue()

    def read() -> None:
        while chunk := out.read1(65536):
            chunks.put_nowait(chunk)
        chunks.put_nowait(b"")

    threading.Thread(target=read, daemon=True).start()
    quiet_looks = 0
    try:
        while True:
            try:
                chunk = chunks.get(timeout=_LOOK_SECONDS)
            except queue.Empty:
                quiet_looks += 1
                if quiet_looks * _LOOK_SECONDS < QUIET_LIMIT_SECONDS:
                    continue
                quiet = f"for {QUIET_LIMIT_SECONDS / 60:g} minutes"
                if proc.poll() is None:
                    raise Hung(f"pytest printed nothing {quiet}, so it was stopped") from None
                raise Hung(f"pytest ended, but something it started held its output open {quiet}") from None
            if not chunk:
                return proc.wait(), _text(bytes(tail))
            quiet_looks = 0
            _echo(chunk)
            tail += chunk
            del tail[:-65536]
    except (KeyboardInterrupt, Hung):
        _kill_tree(proc)
        raise


def _text(raw: bytes) -> str:
    return _ANSI.sub("", raw.decode("utf-8", errors="replace"))


def _echo(raw: bytes) -> None:
    sys.stdout.buffer.write(raw)
    sys.stdout.buffer.flush()


def _last_line(text: str) -> str:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return lines[-1] if lines else ""


def pytest_summary(text: str) -> str:
    """The last pytest summary line (``==== 12 passed in 3.1s ====``)."""
    for line in reversed(text.splitlines()):
        if _PYTEST_SUMMARY.match(line.strip()):
            return line.strip()
    return _last_line(text)


def _check(name: str, argv: Sequence[str], code: int, summary: str) -> dict[str, Any]:
    return {"name": name, "command": " ".join(argv), "exit": code, "summary": summary}


#: The lint lives beside this script, not in the tree being gated, so a
#: test can gate a throwaway repo with the real rules.
RULES_LINT = Path(__file__).resolve().parent / "rules_lint.py"


def run_rules_lint(root: Path, part: str) -> dict[str, Any]:
    """``rules_lint.py --part <part>`` over the whole of ``root``, as one check."""
    argv = [sys.executable, str(RULES_LINT), "--part", part, "--root", str(root)]
    _banner(f"rules lint: {part} rules")
    result = subprocess.run(argv, cwd=root, capture_output=True, check=False)
    raw = result.stdout + result.stderr
    _echo(raw)
    return _check(f"rules lint ({part})", argv, result.returncode, _last_line(_text(raw)))


class _Running:
    """A command running beside others, its output kept until :meth:`finish` prints it."""

    def __init__(self, name: str, argv: Sequence[str], cwd: Path) -> None:
        self.name = name
        self.argv = list(argv)
        self._out = tempfile.TemporaryFile()  # not a pipe, which would stall it once full
        self._proc: subprocess.Popen[bytes] | None = None
        try:
            self._proc = subprocess.Popen(
                self.argv,
                cwd=cwd,
                stdin=subprocess.DEVNULL,  # or npm answers Ctrl+C with a question nobody sees
                stdout=self._out,
                stderr=subprocess.STDOUT,
            )
        except OSError as exc:
            self._out.write(f"could not start {self.argv[0]}: {exc}\n".encode())

    def wait(self) -> int:
        if self._proc is None:
            return 127
        if self._proc.poll() is None:
            _banner(f"waiting for {self.name}")
        while True:
            try:
                return self._proc.wait(timeout=0.5)  # with no timeout, Windows ignores Ctrl+C
            except subprocess.TimeoutExpired:
                continue

    def kill(self) -> None:
        """End it and everything it started."""
        if self._proc is not None:
            _kill_tree(self._proc)

    @property
    def printed(self) -> bool:
        return self._out.closed

    def finish(self, *, show_green: bool = True) -> tuple[int, str]:
        """Its exit code and output, once it has ended. ``show_green=False`` prints only a failure's."""
        code = self.wait()
        self._out.seek(0)
        raw = self._out.read()
        self._out.close()
        if show_green or code != OK:
            _banner(f"{self.name} output")
            _echo(raw)
        return code, _text(raw)


#: A command to run beside others: its name, its arguments and where it runs.
_Command = tuple[str, Sequence[str], Path]


@contextlib.contextmanager
def _beside(commands: Iterable[_Command]) -> Iterator[list[_Running]]:
    """Start every command at once. If the body doesn't finish, they are stopped and
    what they had said is printed, since one of them may be what never ended."""
    running: list[_Running] = []
    try:
        for command in commands:
            running.append(_Running(*command))
        yield running
    except BaseException:
        for each in running:
            each.kill()
        with contextlib.suppress(OSError):  # the terminal may be what failed
            for each in running:
                if not each.printed:
                    each.finish()
        raise


#: That ``-m risk`` still selects tests.
COLLECT_RISK = ["-m", "pytest", "-p", "no:xdist", "--collect-only", "-q", "-m", "risk"]


def _risk_check(collect: _Running) -> dict[str, Any]:
    """What :data:`COLLECT_RISK` found.

    5 is "no tests collected": a renamed or dropped marker. That is a
    finding, not a pass, and the full run cannot show it. A green one lists
    900 test names, so only its count is kept.
    """
    code, text = collect.finish(show_green=False)
    collected = [line.strip() for line in text.splitlines() if "collected" in line]
    return _check(collect.name, collect.argv, code, collected[-1] if collected else _last_line(text))


MYPY = ["-m", "mypy", "corollary"]


def run_backend(root: Path, beside: Sequence[_Running] = ()) -> dict[str, Any]:
    """The rules lint, the full suite in two lanes, and mypy and the risk collect beside the first.

    ``beside`` is what the web part already has running. The parallel lane
    asserts nothing about time, so mypy, the collect and those share the
    machine with it. The serial lane does, so all of them are waited for
    before it starts.
    """
    parallel_cmd, serial_cmd = run_tests.commands([], marker=None, workers=run_tests.workers(), root=root)
    copied_from = mypy_cache.seed(root)
    if copied_from is not None:
        _banner(f"mypy: no cache here yet, so it starts from the one in {copied_from}")
    commands = [
        ("mypy corollary", [sys.executable, *MYPY], root),
        ("pytest -m risk (collect only)", [sys.executable, *COLLECT_RISK], root),
    ]
    with _beside(commands) as (mypy, collect):
        _banner(f"{mypy.name} and {collect.name}: beside the parallel lane, output after it")
        checks = [run_rules_lint(root, BACKEND)]
        _banner("pytest parallel lane")
        parallel, parallel_text = _stream(parallel_cmd, root)
        for other in (mypy, collect, *beside):
            other.wait()
    checks.append(_check("pytest parallel lane", parallel_cmd, parallel, pytest_summary(parallel_text)))

    if parallel in run_tests._STOP:
        serial, serial_line = parallel, "not run: the parallel lane was stopped"
    else:
        _banner("pytest serial lane: one process")
        serial, serial_text = _stream(serial_cmd, root)
        serial_line = pytest_summary(serial_text)
    checks.append(_check("pytest serial lane", serial_cmd, serial, serial_line))

    checks.append(_risk_check(collect))
    mypy_code, mypy_text = mypy.finish()
    checks.append(_check(mypy.name, mypy.argv, mypy_code, _last_line(mypy_text)))

    # One lane may hold no tests (5), which is no failure, so the lanes are judged together.
    lanes = ("pytest parallel lane", "pytest serial lane")
    others = [check["exit"] for check in checks if check["name"] not in lanes]
    ok = run_tests.combine(parallel, serial) == OK and all(code == OK for code in others)
    return {"ok": ok, "finished_at": _now(), "checks": checks}


def run_whole_tree_tests(root: Path) -> dict[str, Any]:
    """The tests that read docs, agent files and the rest of ``web/``, as one check."""
    argv = [sys.executable, "-m", "pytest", "-p", "no:xdist", "-m", WHOLE_TREE]
    _banner(f"pytest -m {WHOLE_TREE}: one process")
    # Exit 5, "no tests collected", is red here too: the marker was dropped,
    # so nothing looked at the files that did change.
    code, text = _stream(argv, root)
    return _check(f"pytest -m {WHOLE_TREE}", argv, code, pytest_summary(text))


def run_docs(root: Path) -> dict[str, Any]:
    """The leaked-credential sweep and the other tests that read the whole tree."""
    check = run_whole_tree_tests(root)
    return {"ok": check["exit"] == OK, "finished_at": _now(), "checks": [check]}


def recheck_backend(root: Path, earlier: str) -> dict[str, Any]:
    """The backend checks that read the whole tree, over ``earlier``'s full run."""
    checks = [run_rules_lint(root, BACKEND), run_whole_tree_tests(root)]
    return {
        "ok": all(check["exit"] == OK for check in checks),
        "finished_at": _now(),
        "carried_from": earlier,
        "checks": checks,
    }


#: Vitest's workers while pytest's have the machine. Its own default is one per
#: logical core less one, for 35 s alone. Four take 84 s, well inside the
#: parallel lane's three minutes (2026-12-25).
WEB_WORKERS_BESIDE_PYTEST = 4


def web_commands(root: Path, *, sharing: bool) -> list[_Command]:
    """The web part's type check and tests. ``sharing``: the whole Python suite is running too."""
    npm = shutil.which("npm") or "npm"
    fewer = ["--", f"--maxWorkers={WEB_WORKERS_BESIDE_PYTEST}"] if sharing else []
    return [
        ("npm run typecheck", [npm, "run", "typecheck"], root / "web"),
        ("npm run test", [npm, "run", "test", *fewer], root / "web"),
    ]


def run_web(root: Path, running: Sequence[_Running]) -> dict[str, Any]:
    """The rules lint, and the results of :func:`web_commands`, already ``running``."""
    checks = [run_rules_lint(root, WEB)]
    for each in running:
        code, text = each.finish()
        checks.append(_check(each.name, each.argv, code, web_summary(text, code)))
    return {"ok": all(c["exit"] == OK for c in checks), "finished_at": _now(), "checks": checks}


def web_summary(text: str, code: int) -> str:
    """Vitest's ``Test Files`` / ``Tests`` counts, or tsc's last word.

    npm echoes the script (``> tsc -b --noEmit``) before running it, and a
    clean tsc prints nothing after that, so the echo is not a summary.
    """
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    counts = [line for line in lines if line.startswith(("Test Files", "Tests "))]
    if counts:
        return "; ".join(counts[-2:])
    output = [line for line in lines if not line.startswith(">")]
    if output:
        return output[-1]
    return "no output (clean)" if code == OK else "no output"


def run_parts(root: Path, parts: Sequence[str], earlier: str | None) -> dict[str, dict[str, Any]]:
    """Every part's result. ``earlier``: the tree whose full backend run still stands, if one does.

    The web part's commands start first and run beside the others, so a change
    to both halves takes about as long as the backend alone.
    """
    results: dict[str, dict[str, Any]] = {}
    commands = web_commands(root, sharing=BACKEND in parts and earlier is None) if WEB in parts else []
    with _beside(commands) as web:
        if web:
            _banner(f"{' and '.join(each.name for each in web)}: beside the rest, output after it")
        if BACKEND in parts:
            results[BACKEND] = run_backend(root, web) if earlier is None else recheck_backend(root, earlier)
        if DOCS in parts:
            results[DOCS] = run_docs(root)
        if WEB in parts:
            results[WEB] = run_web(root, web)
    return results


def _describe(part: str, entry: dict[str, Any]) -> None:
    if "carried_from" in entry:
        print(
            f"   {part}: the full run on tree {entry['carried_from'][:12]} still stands: only files "
            "the backend doesn't read have changed since. Run again on this tree:",
            flush=True,
        )
    for check in entry.get("checks", []):
        print(f"   {part}: {check['name']}: exit {check['exit']}: {check['summary']}", flush=True)


# ----------------------------------------------------------------- main


def _parse(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="gate.py",
        description="Run the gate's checks once per working tree, and leave a receipt.",
    )
    parser.add_argument("files", nargs="*", help="scope from these paths, not the pending changes")
    parser.add_argument("--all", action="store_true", help="backend and web, whatever the paths")
    parser.add_argument("--check", action="store_true", help="report coverage; run nothing")
    parser.add_argument("--force", action="store_true", help="run even when a receipt covers the tree")
    parser.add_argument("--fingerprint", action="store_true", help="print the tree fingerprint")
    parser.add_argument(
        "--record-commit", metavar="ENTRY", help="append HEAD to the gated-commits log, from this queue entry"
    )
    parser.add_argument(
        "--gated", nargs="+", metavar="SHA", help="report which of these commits the log records as reviewed"
    )
    parser.add_argument(
        "--pr", type=int, metavar="N", help="--gated for every commit on PR N, with each ungated commit's paths"
    )
    return parser.parse_args(argv)


def _tool(root: Path, *argv: str) -> tuple[int, str]:
    """Run ``gh`` or ``git``; ``(exit code, stdout or stderr)``. Never raises on a non-zero exit."""
    try:
        result = subprocess.run(
            list(argv), cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False
        )
    except OSError as exc:
        return 127, str(exc)
    return result.returncode, (result.stdout if result.returncode == 0 else result.stderr).strip()


def pr_report(root: Path, number: int) -> tuple[int, list[str]]:
    """``--pr``: which of PR ``number``'s commits are gated, and the paths of the rest."""
    code, listed = _tool(
        root, "gh", "api", f"repos/{{owner}}/{{repo}}/pulls/{number}/commits", "--paginate", "--jq", ".[].sha"
    )
    shas = listed.split()
    if code != 0 or not shas or not all(re.fullmatch(r"[0-9a-f]{40}", sha) for sha in shas):
        return FAILED, [f"gate: cannot list the commits of PR #{number}: {listed or 'no commits'}"]
    fetched, why = _tool(root, "git", "fetch", "-q", "origin", f"pull/{number}/head")
    found = gated_commits(root, shas)
    lines = [f"pr #{number}: {len(shas)} commits, {len(found)} gated, {len(shas) - len(found)} ungated"]
    if fetched != 0:
        lines.append(f"   (git fetch of pull/{number}/head failed: {why.splitlines()[0] if why else 'no output'})")
    for sha in shas:
        if sha in found:
            lines.append(f"gated {sha} {found[sha]}")
            continue
        lines.append(f"ungated {sha}")
        shown, header = _tool(root, "git", "show", "-s", "--format=%P%x09%s", sha)
        listed_code, paths = _tool(root, "git", "show", "--no-renames", "--name-only", "--format=", sha)
        if shown != 0 or listed_code != 0:
            lines.append("    paths unreadable (commit not in this clone): take its floor as high")
            continue
        parents, _, subject = header.partition("\t")
        merge = len(parents.split()) > 1
        lines.append(f"    {'merge: ' if merge else ''}{subject}")
        if merge:
            lines.append("    (a merge lists only the paths its conflict resolution changed)")
        lines += [f"    {path}" for path in paths.splitlines() if path.strip()] or ["    (no paths)"]
    highest = max(found.values(), key=REVIEW_LEVELS.index) if found else "none"
    lines.append(f"highest gated floor: {highest}")
    lines.append("gated shas: " + (" ".join(sha for sha in shas if sha in found) or "none"))
    return OK, lines


def _log_command(root: Path, args: argparse.Namespace) -> int:
    """``--record-commit``, ``--gated`` and ``--pr``: the log, with no checks run."""
    chosen = [a for a in (args.record_commit, args.gated, args.pr) if a is not None]
    if len(chosen) > 1:
        print("gate: --record-commit, --gated and --pr are separate calls", file=sys.stderr)
        return USAGE_ERROR
    if args.files or args.all or args.check or args.force or args.fingerprint:
        print("gate: --record-commit, --gated and --pr take no other options", file=sys.stderr)
        return USAGE_ERROR
    if args.pr is not None:
        if args.pr < 1:
            print("gate: --pr takes a PR number", file=sys.stderr)
            return USAGE_ERROR
        code, lines = pr_report(root, args.pr)
        print("\n".join(lines), file=sys.stdout if code == OK else sys.stderr)
        return code
    if args.record_commit is not None:
        try:
            entry = json.loads(Path(args.record_commit).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            print(f"gate: cannot read queue entry {args.record_commit}: {exc}", file=sys.stderr)
            return USAGE_ERROR
        if not isinstance(entry, dict):
            print(f"gate: queue entry {args.record_commit} is not a JSON object", file=sys.stderr)
            return USAGE_ERROR
        line = record_commit(root, entry)
        if line["review"] is None:
            _banner(f"recorded {line['commit'][:12]} as UNREVIEWED: {line['unreviewed_because']}")
        else:
            _banner(f"recorded {line['commit'][:12]} as reviewed at floor {line['review']['floor']}")
        return OK
    found = gated_commits(root, args.gated)
    for sha in args.gated:
        print(f"gated {sha} {found[sha]}" if sha in found else f"ungated {sha}")
    highest = max(found.values(), key=REVIEW_LEVELS.index) if found else "none"
    print(f"highest gated floor: {highest}")
    return OK


def main(argv: Sequence[str]) -> int:
    try:
        args = _parse(argv)
    except SystemExit as exc:
        return OK if exc.code == 0 else USAGE_ERROR
    if args.check and args.force:
        print("gate: --check runs nothing, so --force means nothing with it", file=sys.stderr)
        return USAGE_ERROR
    try:
        suite_lock.wait_seconds()  # refuse a bad value now, not after the wait
    except ValueError as exc:
        print(f"gate: {exc}", file=sys.stderr)
        return USAGE_ERROR

    root = repo_root(Path.cwd())
    if args.record_commit is not None or args.gated is not None or args.pr is not None:
        return _log_command(root, args)
    tree = fingerprint(root)
    if args.fingerprint:
        print(tree)
        return OK

    if args.all:
        parts = [BACKEND, WEB]  # which is everything: the backend's suite covers the docs
    elif args.files:
        paths, unknown = resolve_paths(root, Path.cwd(), args.files)
        if unknown:
            print(
                "gate: not a path in this repo, on disk or in git: " + ", ".join(unknown),
                file=sys.stderr,
            )
            return USAGE_ERROR
        parts = parts_for(paths)
    else:
        parts = parts_for(pending_paths(root))
    source = "--all" if args.all else ("the paths given" if args.files else "the pending changes")
    if not parts:
        _banner(f"nothing in scope from {source}; tree {tree[:12]} -> exit 0")
        return OK

    receipt = load_receipt(root, tree)
    missing = uncovered(receipt, parts)
    covered = [part for part in parts if part not in missing]
    for part in covered:
        assert receipt is not None
        entry = answer_for(receipt, part)
        assert entry is not None
        _banner(f"{part}: already verified for tree {tree[:12]} at {entry.get('finished_at')}")
        _describe(part, entry)

    if args.check:
        for part, reason in missing.items():
            _banner(f"{part}: not covered: {reason}")
        code = OK if not missing else FAILED
        _banner(f"check: {', '.join(parts)} for tree {tree[:12]} -> exit {code}")
        return code

    to_run = parts if args.force else list(missing)
    if not to_run:
        _banner(f"{', '.join(parts)} covered by receipt {tree[:12]}; nothing run -> exit 0")
        return OK

    scope = backend_scope(root, tree)
    standing = None if args.force or BACKEND not in to_run else standing_backend_run(root, scope)
    earlier = standing
    if standing == tree:
        # The full run on this very tree is green, so only a docs run since can have
        # left the backend uncovered. Settle that, and leave the full run on record.
        to_run = [part for part in to_run if part != BACKEND]
        to_run += [] if DOCS in to_run else [DOCS]
        earlier = None
    # A recheck or the docs part is one process for 20 to 40 s, so alone it waits for nobody.
    light = WEB not in to_run and (BACKEND not in to_run or earlier is not None)
    try:
        with (
            contextlib.nullcontext(False) if light else suite_lock.held(root, "gate.py", say=_banner)
        ) as waited:
            if waited:
                # Start over, now holding the lock: the tree may have been
                # edited since, or covered by the run this one waited for.
                return main(argv)
            results = run_parts(root, to_run, earlier)
            after = fingerprint(root)  # before the look below, because hashing takes a while
            if standing is not None and standing_backend_run(root, scope) != standing:
                # A recheck or the docs part may run beside a full run. That one has
                # finished since, and its answer replaces the pass this one relied on.
                return main(argv)
            if BACKEND in results:
                results[BACKEND]["scope"] = scope
            return _report(root, tree, after, parts, results)
    except suite_lock.SuiteBusy as exc:
        _banner(f"BUSY: {exc}. Nothing ran; run the same command again -> exit {BUSY}")
        return BUSY
    except Hung as exc:
        _banner(f"HUNG: {exc}. No verdict; run the same command once more -> exit {HUNG}")
        return HUNG
    except KeyboardInterrupt:
        _banner("interrupted; no receipt written -> exit 2")
        return run_tests.INTERRUPTED


def _report(
    root: Path, tree: str, after: str, parts: Sequence[str], results: dict[str, dict[str, Any]]
) -> int:
    """Print these results, write ``tree``'s receipt if it is the tree ``after`` them too, return the exit code."""
    green = all(entry["ok"] for entry in results.values())
    for part, entry in results.items():
        _banner(f"{part}: {'green' if entry['ok'] else 'RED'}")
        _describe(part, entry)

    if after != tree:
        _banner(
            f"the tree changed during the run ({tree[:12]} -> {after[:12]}): "
            f"these results describe no single tree, no receipt written -> exit {TREE_CHANGED}"
        )
        return TREE_CHANGED

    path = write_receipt(root, tree, results)
    code = OK if green else FAILED
    _banner(f"{', '.join(parts)} for tree {tree[:12]}: receipt {path.name} -> exit {code}")
    return code


def run(argv: Sequence[str]) -> int:
    """:func:`main`, with a crash reported as one. Python's own exit for it is 1, a failed check."""
    try:
        return main(argv)
    except Exception:  # noqa: BLE001 - every crash is no verdict
        traceback.print_exc()
        return CRASHED


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
