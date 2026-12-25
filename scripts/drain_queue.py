"""Drain the commit approval queue: the committer's whole procedure, as code.

From the repo root (or any directory inside the worktree)::

    uv run python scripts/drain_queue.py

``.claude/commit-queue/README.md`` is the contract between the orchestrator,
which writes one JSON entry per approved unit, and this script, which decides
only whether each approval is **still true** and then commits it. It never
decides *what* to commit. It used to be prose that an agent followed by hand;
it is code now so a small model can run it and relay the result, and so every
load-bearing detail of that prose is a tested line rather than a sentence.

**Per run.**

1. Take the drain lock, ``<git-dir>/corollary-drain.lock``, by ``mkdir``. A
   lock older than 30 minutes is taken as left by a drain that died. It is
   refreshed before each entry, and only while it is still a directory, so a
   lock taken from under us is never re-created as a file. It is released in
   a ``finally`` on every exit path.
2. List ``.claude/commit-queue/*.json`` in filename (timestamp) order,
   **skipping** ``*.rejected.json``: a rejected entry is evidence, never a
   retry.
3. Refuse to start on ``master`` or a detached HEAD.
4. Per entry, any failure stops that entry:

   - the fields are well formed, and the subject and body pass the message
     rules (checked first, because they cost nothing and the gate costs
     minutes);
   - ``branch`` is the current branch;
   - every path in ``files`` is pending per
     ``git status --porcelain -z -uall``. The ``-uall`` is load-bearing:
     without it an untracked directory collapses to one line;
   - stage **only** those paths, then the index must hold exactly them;
   - no staged ``.env*`` (``.env.example`` aside), ``*.pem`` or ``*.key``,
     and no credential-shaped text on an added line of the staged diff;
   - ``scripts/gate.py <files>`` exits 0 (a receipt answers in a second);
   - the index still holds exactly those paths; commit; ``gate.py
     --record-commit``; delete the entry.

5. If anything committed: push the feature branch to ``origin``, never
   forced, never ``master``; then open the PR an entry asked for, unless one
   is already open.

**Outcomes per entry.** A *rejection* renames the entry
``<name>.rejected.json`` beside a ``<name>.rejected.txt`` holding the exact
failing output, unstages its paths, and moves on to the next entry. A *stop*
(``TREE BUSY``, ``GATE BUSY``, ``NO VERDICT``) unstages the entry's paths, leaves the entry
exactly as it was for the next interval, and ends the drain. Paths staged by
someone else are never unstaged here.

**Final status lines**, one per event, fixed so they can be relayed verbatim::

    QUEUE EMPTY
    DRAIN BUSY
    TREE BUSY
    GATE BUSY -- <entry>: <the run that has the machine, and since when>
    COMMITTED <sha12> <subject>
    RECORDED <gate's record line>
    REJECTED <entry> -- <reason>
    PUSHED <branch>
    PUSH FAILED -- <reason>
    PR EXISTS: <url>
    PR OPENED: <url> -- needs pr-reviewer
    PR FAILED -- <reason>
    MORE QUEUED -- <n> entries left for the next run
    STRANDED <name>.json.tmp -- <reason>
    NO VERDICT -- <reason>

``MORE QUEUED`` is not a failure. The caller's shell call times out at ten
minutes, and a kill there skips the ``finally`` that releases the lock, so
a run stops starting entries once another gate without a receipt (~4 min)
might not fit. What it committed is still pushed.

``STRANDED`` is not a failure either: a writer died before renaming its
``.json.tmp``, and the approval in it waits for a human to finish or delete
it.

**Exit codes.** When several outcomes happen in one run, the highest in this
list wins: 7, 6, 8, 9, 5, 3, then 0.

    0  done: the queue was empty, or every entry committed and was pushed
    3  DRAIN BUSY or GATE BUSY: another drain holds the queue, or another full
       test run holds the machine (a success: try next interval)
    4  usage error
    5  REJECTED: at least one entry was rejected (others may have committed)
    6  TREE BUSY: the tree moved during the gate; the entry is left as it was
    7  NO VERDICT: the drain stopped without a verdict (see its line)
    8  PUSH FAILED: committed, but the push was refused
    9  PR FAILED: pushed, but opening the requested PR failed

**A hit in the secret scan always rejects.** Each hit prints its path, line
and the line's text with every match masked, plus the match's sha256, and no
secret is ever printed. There is no allow list: an agent that could mark a
hit "not a secret" is an agent that could commit one. A false positive is
fixed in the code instead, the way ``tests/fixtures/test_record_alpaca.py``
already requires for its own sweep: build a fake key from parts at runtime
(``"sk-" + "..."``), abbreviate a full SHA, or read the value from the
environment. An entry that still carries ``secret_scan_allow`` is refused.

Nothing here force-pushes, pushes ``master``, merges, closes or edits a PR,
resets, checks out, cleans, rebases, amends, or stashes.
"""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from corollary.secret_env import SECRET_ENV_VARS  # noqa: E402  -- the repo's one list, not a copy
from corollary.wire import CREDENTIAL_SHAPES  # noqa: E402

OK = 0
DRAIN_BUSY = 3
USAGE_ERROR = 4
REJECTED = 5
TREE_BUSY = 6
NO_VERDICT = 7
PUSH_FAILED = 8
PR_FAILED = 9

#: Which exit code wins when a run has several outcomes, most urgent first.
_PRIORITY = (NO_VERDICT, TREE_BUSY, PUSH_FAILED, PR_FAILED, REJECTED, DRAIN_BUSY)

#: gate.py's own exit codes.
GATE_OK = 0
GATE_FAILED = 1
GATE_USAGE = 4
GATE_TREE_CHANGED = 6
GATE_BUSY = 7

LOCK_NAME = "corollary-drain.lock"
STALE_LOCK_SECONDS = 30 * 60
#: The committer runs this in one shell call with a 600 s timeout. A gate
#: with no receipt takes ~4 min, so a new entry is started only while one
#: more of those still fits.
BUDGET_SECONDS = 540.0
WORST_GATE_SECONDS = 300.0
QUEUE_DIR = Path(".claude") / "commit-queue"
REJECTED_SUFFIX = ".rejected.json"
#: An entry that is not valid JSON and changed this recently is read as one
#: still being written, and left for the next run rather than rejected.
ENTRY_SETTLE_SECONDS = 120.0

COMMIT_TYPES = ("feat", "fix", "refactor", "docs", "style", "test", "chore")
SUBJECT_LIMIT = 72  # at most this many characters; GitHub cuts a longer subject off with an ellipsis
_SUBJECT = re.compile(r"^(?P<type>[a-z]+)(\([a-z0-9][a-z0-9/_.-]*\))?: (?P<summary>\S.*)$")

#: An attribution line anywhere in the body. Matched per line, from its
#: start, so prose that *mentions* the trailer is not a trailer.
_ATTRIBUTION = re.compile(
    r"^\s*(co-authored-by\s*:|.*generated with \[claude code\]|.*noreply@anthropic\.com)",
    re.IGNORECASE,
)

#: A value assigned to any credential env var, in every form a line can take:
#: ``NAME=v``, ``NAME: v``, ``"NAME": "v"``, ``setenv("NAME", "v")``,
#: ``environ["NAME"] = "v"``. The names are
#: :data:`corollary.secret_env.SECRET_ENV_VARS`, so a key added there is
#: scanned here with no second list to update.
_ENV_VALUE = re.compile(
    r"(?<![A-Z0-9_])(?:" + "|".join(map(re.escape, SECRET_ENV_VARS)) + r")[\"']?\]?"
    r"\s*(?:[:=]|,)\s*[\"']?(?P<value>[^\s\"',)}\]]{12,})"
)
#: A named value counts when it looks like a key rather than a description or
#: an obvious fake (``"not-a-real-secret-fred"``, ``"News, sentiment"``): one
#: token of key characters with a digit in it, or one of the specific shapes.
_KEYLIKE_VALUE = re.compile(r"(?=.*[0-9])[A-Za-z0-9+/=]{12,}")
#: The vendor-specific shapes from :data:`corollary.wire.CREDENTIAL_SHAPES`
#: (Discord webhook, ``sk-ant-``, Alpaca ``PK``/``AK``/``CK`` key ids). Its
#: catch-all 32-character run is left out: it redacts log text, where
#: over-matching costs nothing, and here it would reject every long
#: snake_case test name.
_SHAPES = tuple(p for p in CREDENTIAL_SHAPES if not p.fullmatch("a_long_snake_case_test_name_of_forty_chars"))
#: **What a fake looks like.** A real key is random; the repo's test keys are
#: not, and they say so in one of four ways (``tests/fixtures/
#: test_record_alpaca.py``'s ``PLACEHOLDER_IDENTIFIERS`` lists many):
#:
#: 1. a word: ``PKTESTTESTTESTTEST``, ``sk-ant-api03-dummy-filler``;
#: 2. a repeated chunk: ``PKWIREWIREWIREWIRE``, ``98765432109876543210``;
#: 3. a counting run: ``aBcDeFgHiJ…0123456789abcd``;
#: 4. too short for its vendor: a Discord webhook token is 68 characters and
#:    an Anthropic key is over 90, so ``webhooks/1/short`` and
#:    ``sk-ant-api03-filler`` are not one.
#:
#: Each is a chance event in a random key. Measured over 200,000 random keys
#: per shape (PR #54's third review), a real key is read as invented about 1
#: in 7,000 to 1 in 70,000 times depending on its shape. The worst was a
#: 32-hex FRED key at 1 in 3,000, which is why hex repeats are counted at 6
#: characters rather than 5. Not an allow list: nothing in a queue entry
#: can widen it.
_PLACEHOLDER = re.compile(
    r"fake|test|dummy|example|placeholder|not-?a-?real|redacted|planted|sample|synthetic|filler|sentinel",
    re.IGNORECASE,
)
_DISCORD_TOKEN = re.compile(r"webhooks/\d+/([A-Za-z0-9_\-]*)")
#: Shortest real webhook token and ``sk-`` key; real ones are 68 and 48+.
_MIN_DISCORD_TOKEN = 60
_MIN_SK_KEY = 40
#: Longest URL segment still read as a possible key; see :func:`_key_runs`.
_MAX_URL_KEY = 150
#: A base64 run that is a known non-secret, by what sits just before it: a
#: subresource-integrity hash (``sha512-…`` in ``package-lock.json``), or a
#: vendor's pagination token (``next_page_token``, ``cursor=``), which
#: base64-encodes a position in a listing rather than a credential.
_NOT_A_KEY_BEFORE = re.compile(r"(?:sha(?:256|384|512)-|(?:page_?token|cursor)\W{0,8})$", re.IGNORECASE)
#: A query parameter whose value *is* a credential (Massive's ``apiKey=``,
#: 32 characters, under :data:`_BASE64ISH`'s 40), however the name is
#: spelled: ``apiKey``, ``api_key``, ``api-key``.
_QUERY_PARAM = re.compile(r"[?&;](?P<name>[A-Za-z_\-]+)=(?P<value>[^&;\s\"'#{}]{16,})")  # braces: an f-string's {NAME}
_SECRET_PARAM_NAME = re.compile(r"key|token|secret|sig|password|auth", re.IGNORECASE)
_NOT_SECRET_PARAM_NAME = re.compile(r"page|next|cursor", re.IGNORECASE)


def _counting_run(value: str, length: int = 6) -> bool:
    """Whether ``length`` alphanumerics climb or fall by one in a row (``abcdef``, ``3210``)."""
    chars = [c for c in value.lower() if c.isalnum()]
    run, step = 1, 0
    for a, b in zip(chars, chars[1:]):
        delta = ord(b) - ord(a)
        if delta in (1, -1) and (run == 1 or delta == step):
            run, step = run + 1, delta
        elif delta in (1, -1):
            run, step = 2, delta
        else:
            run, step = 1, 0
        if run >= length:
            return True
    return False


def _repeats(value: str, length: int = 5) -> bool:
    """Whether some ``length``-character chunk occurs twice without overlapping."""
    first: dict[str, int] = {}
    for i in range(len(value) - length + 1):
        chunk = value[i : i + length]
        if chunk in first and i - first[chunk] >= length:
            return True
        first.setdefault(chunk, i)
    return False


def _made_up(value: str) -> bool:
    token = _DISCORD_TOKEN.search(value)
    if token is None and "webhooks/" in value.lower():
        return True  # no numeric id: a template, ``webhooks/{id}/{token}``
    if token is not None:
        if len(token[1]) < _MIN_DISCORD_TOKEN:
            return True
        value = token[1]  # the id before it is a public snowflake, not the secret
    elif value.startswith("sk-") and len(value) < _MIN_SK_KEY:
        return True
    # Hex has 16 symbols, so a 5-chunk recurs by chance about 1 in 3,000
    # 32-hex FRED keys; at 6 it is about 1 in 50,000.
    chunk = 6 if _HEX.match(value) else 5
    return bool(_PLACEHOLDER.search(value)) or _repeats(value, chunk) or _counting_run(value)


def _key_runs(line: str) -> list[str]:
    """The :data:`_BASE64ISH` runs on ``line`` that could be a key.

    **Inside a URL a run is split on ``/``**, so a recorded article URL
    (``org/files/<30-character name>``) is read as its segments rather than as
    one 40-character run, while a key that *is* a segment (``/v1/<key>/send``)
    is still a 40-character run. Nothing else in a URL is skipped: a password
    before ``@`` and a value after ``;`` are already runs of their own, since
    ``:``, ``@`` and ``;`` are outside the class. URLs percent-encode a ``/``
    inside a value, so the split cuts no real base64 key.

    **A URL segment over** :data:`_MAX_URL_KEY` **characters is an id.** A
    Google News article id is 230+ characters of base64; the longest
    credential this project holds is an Anthropic key (~108, and caught by its
    own ``sk-ant-`` shape). Outside a URL there is no ceiling.
    """
    runs: list[str] = []
    for match in _BASE64ISH.finditer(line):
        before = line[: match.start()]
        if _NOT_A_KEY_BEFORE.search(before):
            continue
        # The run itself may open with the scheme's ``//`` (``https:`` is before it).
        in_url = "://" in re.split(r"[\s\"'`<>(){}\[\],]", before)[-1] + match.group(0)[:2]
        if in_url:
            pieces = [p for p in match.group(0).split("/") if len(p.rstrip("=")) <= _MAX_URL_KEY]
        else:
            pieces = [match.group(0)]
        runs.extend(piece for piece in pieces if _BASE64ISH.fullmatch(piece))
    return runs
#: A value that is itself an env-var name (``X = "ALPACA_PAPER_API_KEY"``)
#: is a name, not a key. Real keys carry no underscore.
_ENV_NAME = re.compile(r"^[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+$")
_BASE64ISH = re.compile(r"[A-Za-z0-9+/]{40,}={0,2}")
_HEX = re.compile(r"^[0-9a-fA-F]+$")
#: Anchored: a bare ``sk-`` matches inside "risk-free".
_SK_KEY = re.compile(r"(?<![A-Za-z0-9])sk-[A-Za-z0-9_-]{20,}")


# ----------------------------------------------------------------- the world


@dataclasses.dataclass
class Result:
    code: int
    out: str
    err: str = ""

    @property
    def text(self) -> str:
        return (self.out + ("\n" + self.err if self.err else "")).strip()


def _run(argv: Sequence[str], cwd: Path, env: dict[str, str] | None = None) -> Result:
    done = subprocess.run(
        list(argv), cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False
    )
    return Result(done.returncode, done.stdout, done.stderr)


def run_git(root: Path, *args: str) -> Result:
    # --no-optional-locks: a plain status refreshes the shared index.
    return _run(["git", "--no-optional-locks", *args], root)


def run_gate(root: Path, *args: str) -> Result:
    # The drain runs again at the next interval anyway, and time spent waiting
    # for another run's lock would come out of BUDGET_SECONDS.
    env = {**os.environ, "COROLLARY_SUITE_WAIT": "0"}
    return _run([sys.executable, str(root / "scripts" / "gate.py"), *args], root, env)


def holder_of_the_machine(gate_output: str) -> str:
    """From the gate's own ``BUSY`` line, which names the other run and when it started.

    A run that hung holds the machine until someone stops it, and the drain's
    line is the only place an unattended drain would show that.
    """
    said = re.search(r"BUSY: (.+?)\. Nothing ran", gate_output)
    return said[1] if said else "another full test run has the machine"


def run_gh(root: Path, *args: str) -> Result:
    return _run(["gh", *args], root)


@dataclasses.dataclass
class World:
    """The three things a drain calls out to, injectable for tests."""

    git: Callable[..., Result] = run_git
    gate: Callable[..., Result] = run_gate
    gh: Callable[..., Result] = run_gh


# ----------------------------------------------------------------- output


class Report:
    def __init__(self) -> None:
        self.codes: set[int] = set()

    def say(self, line: str) -> None:
        print(line, flush=True)

    def status(self, line: str, code: int = OK) -> None:
        print(line, flush=True)
        if code != OK:
            self.codes.add(code)

    def exit_code(self) -> int:
        for code in _PRIORITY:
            if code in self.codes:
                return code
        return OK


class Stop(Exception):
    """End the drain, leaving the current entry where it is."""

    def __init__(self, line: str, code: int) -> None:
        super().__init__(line)
        self.line = line
        self.code = code


class Reject(Exception):
    """Reject the current entry, keeping the exact failing output."""

    def __init__(self, reason: str, output: str = "") -> None:
        super().__init__(reason)
        self.reason = reason
        self.output = output or reason


# ----------------------------------------------------------------- the lock


def lock_path(world: World, root: Path) -> Path:
    raw = world.git(root, "rev-parse", "--git-dir")
    if raw.code != 0:
        raise RuntimeError(f"git rev-parse --git-dir failed: {raw.text}")
    git_dir = Path(raw.out.strip())
    return (git_dir if git_dir.is_absolute() else root / git_dir) / LOCK_NAME


def take_lock(lock: Path, now: float) -> bool:
    try:
        lock.mkdir()
        return True
    except FileExistsError:
        pass
    if not lock.is_dir():
        # A regular file by that name: mkdir and rmdir both fail on it, so no
        # drain could ever take or clear it. Say so rather than "busy".
        raise Stop(f"NO VERDICT -- {lock} is a regular file, not a lock directory; delete it by hand", NO_VERDICT)
    try:
        age = now - lock.stat().st_mtime
    except FileNotFoundError:
        age = STALE_LOCK_SECONDS + 1
    if age <= STALE_LOCK_SECONDS:
        return False
    try:
        lock.rmdir()
    except FileNotFoundError:
        pass
    except OSError:
        return False
    try:
        lock.mkdir()
        return True
    except FileExistsError:
        return False


def refresh_lock(lock: Path) -> None:
    """``touch -c``: refresh the mtime, and never create the lock as a file."""
    if lock.is_dir():
        os.utime(lock)


def release_lock(lock: Path) -> None:
    try:
        lock.rmdir()
    except FileNotFoundError:
        pass


# ----------------------------------------------------------------- git helpers


def normalize(path: str) -> str:
    path = path.replace("\\", "/")
    while path.startswith("./"):
        path = path[2:]
    return path


def parse_porcelain(raw: str) -> set[str]:
    """Paths from ``git status --porcelain -z``: both sides of a rename."""
    paths: set[str] = set()
    fields = raw.split("\0")
    i = 0
    while i < len(fields):
        entry = fields[i]
        i += 1
        if len(entry) < 4:
            continue
        status, path = entry[:2], entry[3:]
        paths.add(path)
        if "R" in status or "C" in status:
            if i < len(fields) and fields[i]:
                paths.add(fields[i])
            i += 1
    return paths


def _git_ok(world: World, root: Path, *args: str) -> str:
    result = world.git(root, *args)
    if result.code != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {result.text}")
    return result.out


def current_branch(world: World, root: Path) -> str:
    return _git_ok(world, root, "branch", "--show-current").strip()


def staged_names(world: World, root: Path) -> set[str]:
    # --no-renames: a rename would list only the new path, so an entry naming
    # both halves of a move could never match, and one naming only the new
    # path would commit the move with the old file still tracked.
    raw = _git_ok(world, root, "diff", "--cached", "--no-renames", "--name-only", "-z")
    return {path for path in raw.split("\0") if path}


def unstage(world: World, root: Path, paths: Sequence[str]) -> bool:
    """Take ``paths`` out of the index; False when git refused. Never touches the files on disk."""
    if not paths:
        return True
    return world.git(root, "restore", "--staged", "--", *paths).code == 0


def _stop_if_locked(path: Path, what: str, result: Result) -> None:
    """A held ``index.lock`` is another git process mid-write, not a verdict on the entry."""
    if "index.lock" in result.text:
        raise Stop(
            f"NO VERDICT -- {path.name}: {what} found the index locked by another git process; "
            "nothing committed, the entry is left as it was",
            NO_VERDICT,
        )


# ----------------------------------------------------------------- entry checks


def entries(queue: Path) -> list[Path]:
    if not queue.is_dir():
        return []
    return sorted(p for p in queue.glob("*.json") if not p.name.endswith(REJECTED_SUFFIX))


def _age(path: Path) -> float | None:
    """Seconds since ``path`` changed, negative if its mtime is ahead of the clock; None if unreadable."""
    try:
        return time.time() - path.stat().st_mtime
    except OSError:
        return None


def load_entry(path: Path) -> dict[str, Any]:
    """The entry at ``path``, or :class:`Stop` while it may still be being written.

    **A half-written approval is not a rejected one.** The orchestrator writes
    ``<name>.json.tmp`` and renames it, which :func:`entries` never sees half
    done; but a writer that skips the rename, or a read that meets a Windows
    sharing lock, would otherwise turn a valid approval into
    ``*.rejected.json``. So a file that cannot be opened, or that is not valid
    JSON and changed within :data:`ENTRY_SETTLE_SECONDS` either side of now,
    stops the drain with the entry left in place. It *stops* rather than
    skipping it, so a later entry never commits ahead of it. Invalid JSON
    further out than that is broken, not busy, and is rejected. Invalid
    covers bytes that are not UTF-8 too: a write cut mid-character, or a
    file saved as cp1252.

    A file that cannot be opened at all stops the drain on every run until a
    human fixes it, because a sharing lock looks the same as a permanent
    fault, and renaming it would fail the same way. The line says so.
    """
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise Stop(
            f"NO VERDICT -- {path.name} could not be read ({exc}); left in place. A lock clears by "
            "itself; if this repeats, the file needs a hand (fix or delete it)",
            NO_VERDICT,
        ) from exc
    try:
        data = json.loads(raw.decode("utf-8"))
    except ValueError as exc:  # UnicodeDecodeError is one
        age = _age(path)
        if age is None or abs(age) < ENTRY_SETTLE_SECONDS:  # gone or locked mid-read: busy, not broken
            raise Stop(
                f"NO VERDICT -- {path.name} is not complete JSON yet (changed {abs(age or 0):.0f}s ago); "
                "it is left for the next run",
                NO_VERDICT,
            ) from exc
        raise Reject(f"the entry is not readable JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise Reject("the entry is not a JSON object")
    for key in ("subject", "body", "branch"):
        if not isinstance(data.get(key), str) or not data[key].strip():
            raise Reject(f"the entry has no {key!r} string")
    files = data.get("files")
    if not isinstance(files, list) or not files or not all(isinstance(f, str) and f.strip() for f in files):
        raise Reject("the entry's 'files' is not a non-empty list of paths")
    if "secret_scan_allow" in data:
        raise Reject(
            "the entry carries 'secret_scan_allow', which is no longer honoured: a secret-scan hit is "
            "fixed in the code (build the value from parts, abbreviate the SHA), never allowed"
        )
    open_pr = data.get("open_pr")
    if open_pr is not None and not (
        isinstance(open_pr, dict)
        and isinstance(open_pr.get("title"), str)
        and open_pr["title"].strip()
        and isinstance(open_pr.get("body"), str)
    ):
        raise Reject("the entry's 'open_pr' needs a 'title' and a 'body' string")
    return data


def message_problem(subject: str, body: str) -> str | None:
    """Why this subject and body may not be committed, or None."""
    if "\n" in subject:
        return "the subject spans more than one line"
    match = _SUBJECT.match(subject)
    if match is None:
        return f"the subject {subject!r} is not 'type(scope): summary'"
    if match["type"] not in COMMIT_TYPES:
        return f"the subject's type {match['type']!r} is not one of {', '.join(COMMIT_TYPES)}"
    # No lowercase check on the summary: it routinely starts with a proper
    # noun (``U5's``, ``GET /api``, ``Alpaca's``), and refusing those would
    # bounce good units.
    if len(subject) > SUBJECT_LIMIT:
        return f"the subject is {len(subject)} characters; it must be at most {SUBJECT_LIMIT}"
    for line in body.splitlines():
        if _ATTRIBUTION.match(line):
            return f"the body carries an attribution line ({line.strip()!r}); this repo's commits carry none"
    return None


def forbidden_path(path: str) -> bool:
    name = normalize(path).rsplit("/", 1)[-1]
    if name == ".env.example":
        return False
    return name == ".env" or name.startswith(".env.") or name.endswith((".pem", ".key"))


@dataclasses.dataclass
class Hit:
    path: str
    line: int
    text: str
    digest: str


def _matches(line: str) -> list[str]:
    found: list[str] = []
    for match in _ENV_VALUE.finditer(line):
        value = match["value"]
        if not _ENV_NAME.match(value) and (_KEYLIKE_VALUE.fullmatch(value) or any(p.search(value) for p in _SHAPES)):
            found.append(value)
    for shape in _SHAPES:
        found.extend(match.group(0) for match in shape.finditer(line))
    for run in _key_runs(line):
        stripped = run.rstrip("=")
        if _HEX.match(stripped):
            continue  # a commit SHA or a digest, not a key
        if any(c.isupper() for c in run) and any(c.islower() for c in run) and any(c.isdigit() for c in run):
            found.append(run)
    found.extend(match.group(0) for match in _SK_KEY.finditer(line))
    for match in _QUERY_PARAM.finditer(line):
        if _SECRET_PARAM_NAME.search(match["name"]) and not _NOT_SECRET_PARAM_NAME.search(match["name"]):
            found.append(match["value"])
    real = [value for value in dict.fromkeys(found) if not _made_up(value)]
    # One credential, one hit: a run that two rules both matched is reported once.
    return [value for value in real if not any(value != other and value in other for other in real)]


def _mask(text: str, secrets: Sequence[str]) -> str:
    for secret in sorted(set(secrets), key=len, reverse=True):
        text = text.replace(secret, f"{secret[:4]}…({len(secret)} chars)")
    return text


_HUNK = re.compile(r"^@@ -\d+(?:,(?P<old>\d+))? \+(?P<start>\d+)(?:,(?P<new>\d+))? @@")


def scan_diff(diff: str) -> list[Hit]:
    """Credential-shaped text on the *added* lines of a unified diff.

    Removed lines are already in history, and rejecting the removal of a
    secret would keep it there.

    **Walked by hunk counts, not by prefixes.** An added line whose text
    begins ``++ `` shows in the diff as ``+++ ...``, exactly like a file
    header, so a prefix-only walk would skip it as one. Inside a hunk every
    line is content until the hunk's own line counts run out. Split on
    ``\\n`` only: ``splitlines`` also splits on form feeds and other
    separators a source line may hold, which would throw the counts off.
    """
    hits: list[Hit] = []
    path = ""
    number = 0
    old_left = new_left = 0
    for raw in diff.split("\n"):
        if old_left <= 0 and new_left <= 0:
            if raw.startswith("+++ "):
                target = raw[4:]
                path = target[2:] if target.startswith("b/") else target
                continue
            header = _HUNK.match(raw)
            if header:
                old_left = int(header["old"]) if header["old"] is not None else 1
                new_left = int(header["new"]) if header["new"] is not None else 1
                number = int(header["start"]) - 1
            continue
        if raw.startswith("\\"):
            continue  # "\ No newline at end of file"
        if raw.startswith("+"):
            number += 1
            new_left -= 1
            line = raw[1:]
            matches = _matches(line)
            for secret in matches:
                digest = hashlib.sha256(secret.encode("utf-8")).hexdigest()
                hits.append(Hit(path, number, _mask(line.strip(), matches)[:240], digest))
        elif raw.startswith("-"):
            old_left -= 1
        else:
            number += 1
            old_left -= 1
            new_left -= 1
    return hits


# ----------------------------------------------------------------- one entry


@dataclasses.dataclass
class Committed:
    sha: str
    subject: str
    branch: str
    open_pr: dict[str, str] | None


def _gate_lines(text: str) -> str:
    lines = [line for line in text.splitlines() if line.startswith("== gate:") or line.startswith("   ")]
    return "\n".join(lines[-12:])


def process(world: World, root: Path, path: Path, report: Report) -> Committed:
    """Commit one entry, or raise :class:`Reject` or :class:`Stop`.

    Any exit before the commit lands unstages the paths this call staged,
    and only those.
    """
    entry = load_entry(path)
    files = [normalize(f) for f in entry["files"]]
    subject, body = entry["subject"].strip(), entry["body"].strip("\n")

    problem = message_problem(subject, body)
    if problem:
        raise Reject(problem)

    branch = current_branch(world, root)
    if branch != entry["branch"]:
        raise Stop(
            f"NO VERDICT -- {path.name}: HEAD is on {branch or 'a detached HEAD'!r}, the entry names "
            f"{entry['branch']!r}; nothing committed, the entry is left as it was",
            NO_VERDICT,
        )

    pending = parse_porcelain(_git_ok(world, root, "status", "--porcelain", "-z", "-uall"))
    stale = [f for f in files if f not in pending]
    if stale:
        raise Reject("the approval is stale: no pending change in " + ", ".join(stale))

    bad = [f for f in files if forbidden_path(f)]
    if bad:
        raise Reject("refusing to commit a secret-bearing path: " + ", ".join(bad))

    staged_before = staged_names(world, root)
    extra_before = sorted(staged_before - set(files))
    if extra_before:
        raise Stop(
            f"NO VERDICT -- {path.name}: the index already holds paths outside the entry: "
            f"{', '.join(extra_before)}; they are not this entry's to unstage",
            NO_VERDICT,
        )

    ours: list[str] = []
    try:
        added = world.git(root, "add", "--", *files)
        ours = files
        if added.code != 0:
            _stop_if_locked(path, "git add", added)
            raise Reject("git add failed", added.text)
        names = staged_names(world, root)
        if names != set(files):
            missing = sorted(set(files) - names)
            raise Reject("after git add the index does not hold exactly the entry's files; missing: " + ", ".join(missing))

        # --text: a binary file's content is scanned too, not reported as
        # "Binary files differ" and waved through.
        diff = _git_ok(world, root, "diff", "--cached", "--no-renames", "--text", "--no-color", "--no-ext-diff", "-U0")
        hits = scan_diff(diff)
        if hits:
            detail = "\n".join(f"{h.path}:{h.line}: sha256 {h.digest}: {h.text}" for h in hits)
            for line in detail.splitlines():
                report.say(f"   secret scan: {line}")
            raise Reject(
                f"credential-shaped text in the staged diff ({len(hits)} hit(s)); if it is not a "
                "credential, change the code so it does not look like one (build it from parts at "
                "runtime, abbreviate a SHA) and queue the unit again",
                detail,
            )

        report.say(f"-- gate for {path.name}: {' '.join(files)}")
        gated = world.gate(root, *files)
        summary = _gate_lines(gated.text)
        if summary:
            report.say(summary)
        if gated.code == GATE_FAILED:
            raise Reject("the gate failed on this tree", gated.text)
        if gated.code == GATE_USAGE:
            raise Reject("the gate refused a path in 'files' (not in this repo)", gated.text)
        if gated.code == GATE_TREE_CHANGED:
            raise Stop("TREE BUSY", TREE_BUSY)
        if gated.code == GATE_BUSY:
            raise Stop(f"GATE BUSY -- {path.name}: {holder_of_the_machine(gated.text)}", DRAIN_BUSY)
        if gated.code != GATE_OK:
            raise Stop(f"NO VERDICT -- {path.name}: the gate exited {gated.code}: {gated.text[-400:]}", NO_VERDICT)

        names = staged_names(world, root)
        if names != set(files):
            extra = sorted(names - set(files))
            ours = sorted(set(files) & names)
            raise Stop(
                f"NO VERDICT -- {path.name}: the index holds paths outside the entry: {', '.join(extra)}; "
                "they are not this entry's to unstage",
                NO_VERDICT,
            )

        with tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="\n", suffix=".txt", delete=False) as handle:
            handle.write(f"{subject}\n\n{body}\n" if body.strip() else f"{subject}\n")
            message = handle.name
        try:
            commit = world.git(root, "commit", "-q", "-F", message)
        finally:
            os.unlink(message)
        if commit.code != 0:
            _stop_if_locked(path, "git commit", commit)
            raise Reject("git commit failed", commit.text)
        ours = []
    except BaseException:
        if not unstage(world, root, ours):
            report.status(
                f"NO VERDICT -- {path.name}: could not unstage {', '.join(ours)}; unstage them by hand "
                "before the next drain",
                NO_VERDICT,
            )
        raise

    # The commit has landed. Nothing below may raise out of here: the caller
    # pushes only what this returns, and a commit that never reaches origin
    # with its entry gone is a unit nobody knows is missing.
    sha = "HEAD"
    try:
        sha = _git_ok(world, root, "rev-parse", "HEAD").strip()
        report.status(f"COMMITTED {sha[:12]} {subject}")
        recorded = world.gate(root, "--record-commit", str(path))
        record_line = next(
            (line for line in reversed(recorded.text.splitlines()) if line.startswith("== gate: recorded")), ""
        )
        if recorded.code == 0 and record_line:
            report.status(f"RECORDED {record_line}")
        else:
            report.status(
                f"NO VERDICT -- {sha[:12]} is committed but --record-commit failed (exit {recorded.code}): "
                f"{recorded.text[-300:]}; a PR review will treat it as ungated",
                NO_VERDICT,
            )
        path.unlink()
    except Exception as exc:  # noqa: BLE001 - reported, and the push still runs
        report.status(
            f"NO VERDICT -- {path.name}: committed, then {type(exc).__name__}: {exc}; "
            "the commit is still pushed, but check the entry and the gated log by hand",
            NO_VERDICT,
        )
    return Committed(sha, subject, branch, entry.get("open_pr"))


def reject(path: Path, reason: str, output: str) -> Path:
    stem = path.name[: -len(".json")]
    target = path.with_name(stem + REJECTED_SUFFIX)
    path.with_name(stem + ".rejected.txt").write_text(f"{reason}\n\n{output}\n", encoding="utf-8")
    os.replace(path, target)
    return target


# ----------------------------------------------------------------- push and PR


def push(world: World, root: Path, branch: str, report: Report) -> bool:
    if branch in ("", "master"):
        report.status(f"PUSH FAILED -- refusing to push {branch or 'a detached HEAD'!r}", PUSH_FAILED)
        return False
    upstream = world.git(root, "rev-parse", "--abbrev-ref", "--symbolic-full-name", f"{branch}@{{u}}")
    args = ["push", "origin", branch] if upstream.code == 0 else ["push", "-u", "origin", branch]
    pushed = world.git(root, *args)
    if pushed.code != 0:
        report.status(f"PUSH FAILED -- {pushed.text[-400:]}", PUSH_FAILED)
        return False
    report.status(f"PUSHED {branch}")
    return True


def open_pr(world: World, root: Path, branch: str, request: dict[str, str], report: Report) -> None:
    listed = world.gh(root, "pr", "list", "--head", branch, "--state", "open", "--json", "url")
    if listed.code != 0:
        report.status(f"PR FAILED -- gh pr list failed: {listed.text[-300:]}", PR_FAILED)
        return
    try:
        open_now = json.loads(listed.out or "[]")
    except ValueError:
        report.status(f"PR FAILED -- gh pr list printed no JSON: {listed.text[-300:]}", PR_FAILED)
        return
    if isinstance(open_now, list) and open_now:
        report.status(f"PR EXISTS: {open_now[0].get('url', '?')}")
        return
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="\n", suffix=".md", delete=False) as handle:
        handle.write(request["body"])
        body_file = handle.name
    try:
        created = world.gh(
            root, "pr", "create", "--base", "master", "--head", branch,
            "--title", request["title"], "--body-file", body_file,
        )  # fmt: skip
    finally:
        os.unlink(body_file)
    url = re.search(r"https://github\.com/\S+/pull/\d+", created.out)
    if created.code != 0 or url is None:
        report.status(f"PR FAILED -- gh pr create: {created.text[-300:]}", PR_FAILED)
        return
    report.status(f"PR OPENED: {url.group(0)} -- needs pr-reviewer")


# ----------------------------------------------------------------- main


def drain(
    world: World,
    root: Path,
    report: Report,
    now: Callable[[], float] = time.time,
    budget: float = BUDGET_SECONDS,
) -> None:
    started = now()
    lock = lock_path(world, root)
    if not take_lock(lock, started):
        report.status("DRAIN BUSY", DRAIN_BUSY)
        return
    try:
        _drain_locked(world, root, lock, report, lambda: now() - started, budget)
    finally:
        release_lock(lock)


def _drain_locked(
    world: World, root: Path, lock: Path, report: Report, elapsed: Callable[[], float], budget: float
) -> None:
    for tmp in sorted((root / QUEUE_DIR).glob("*.json.tmp")):
        # A writer that died before its rename leaves an approval no run reads.
        age = _age(tmp)
        if age is not None and age >= ENTRY_SETTLE_SECONDS:
            report.status(
                f"STRANDED {tmp.name} -- written {age:.0f}s ago and never renamed; nothing reads it. "
                f"Finish it as {tmp.name[: -len('.tmp')]} or delete it"
            )
    queue = entries(root / QUEUE_DIR)
    if not queue:
        report.status("QUEUE EMPTY")
        return
    branch = current_branch(world, root)
    if branch in ("", "master"):
        report.status(
            f"NO VERDICT -- HEAD is on {branch or 'a detached HEAD'!r}; units land on feature branches, "
            "nothing was committed",
            NO_VERDICT,
        )
        return

    committed: list[Committed] = []
    head_before = world.git(root, "rev-parse", "HEAD").out.strip()
    try:
        for index, path in enumerate(queue):
            if index and elapsed() + WORST_GATE_SECONDS > budget:
                # The caller's shell call times out at 10 minutes, and a kill
                # skips the finally that releases the lock. Stop while there
                # is still room for one more gate, and let the next run go on.
                report.status(f"MORE QUEUED -- {len(queue) - index} entries left for the next run")
                break
            refresh_lock(lock)
            report.say(f"-- entry {path.name}")
            try:
                done = process(world, root, path, report)
            except Reject as exc:
                target = reject(path, exc.reason, exc.output)
                report.status(f"REJECTED {path.name} -- {exc.reason} (kept as {target.name})", REJECTED)
                continue
            committed.append(done)
    except Stop as exc:
        report.status(exc.line, exc.code)
    except Exception as exc:  # noqa: BLE001 - every crash is a stop, and what landed is still pushed
        report.status(f"NO VERDICT -- the drain crashed: {type(exc).__name__}: {exc}", NO_VERDICT)

    head_now = world.git(root, "rev-parse", "HEAD").out.strip()
    if not committed and head_now == head_before:
        return
    pushed_branch = committed[-1].branch if committed else branch
    if not push(world, root, pushed_branch, report):
        return
    requests = [c.open_pr for c in committed if c.open_pr]
    if requests:
        open_pr(world, root, pushed_branch, requests[-1], report)


def main(argv: Sequence[str], world: World | None = None) -> int:
    parser = argparse.ArgumentParser(prog="drain_queue.py", description="Drain the commit approval queue.")
    try:
        parser.parse_args(argv)
    except SystemExit as exc:
        return OK if exc.code == 0 else USAGE_ERROR
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    world = world or World()
    report = Report()
    try:
        top = world.git(Path.cwd(), "rev-parse", "--show-toplevel")
        if top.code != 0:
            report.status(f"NO VERDICT -- not inside a git worktree: {top.text}", NO_VERDICT)
            return report.exit_code()
        drain(world, Path(top.out.strip()), report)
    except Stop as exc:
        report.status(exc.line, exc.code)
    except Exception as exc:  # noqa: BLE001 - every crash is a stop, said plainly
        report.status(f"NO VERDICT -- the drain crashed: {type(exc).__name__}: {exc}", NO_VERDICT)
    return report.exit_code()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
