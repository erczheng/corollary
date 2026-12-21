"""Phase 3 step 9, unit U0 -- the probes behind *Not verified* 1-4, 7 and 10.

Spec: ``docs/superpowers/specs/2026-12-20-phase-3-step-9-social-consensus.md``,
*Order of work* U0 items 1-6, *Constraints*, *Not verified*, S2, S4, S5, S15.
Run by hand, never by the test suite. GET only: every request is a
``httpx.Client.get``, so the rule 1 guard over ``scripts/*.py`` applies.

======================= ============================================ ==========
subcommand              when (ET; the calendar decides)              *Not ver.*
======================= ============================================ ==========
finnhub                 any time the app is stopped (keyed)          1
stocktwits-drain        snapshot: a session day, 18:05-18:35         4 (+3, 7)
  snapshot | weekday    weekday: 07:00-07:30, the next weekday
  | saturday | monday   saturday: 09:45-10:01, after a Friday snapshot
                        monday: 07:00-07:30, after a Friday snapshot
stocktwits-filter       any time; a session is best                  2
stocktwits-recount      the evening of the weekday drain, after it   3 (+ item 2)
                        has passed the close
stocktwits-empty        any time                                     10
stocktwits-old-cursor   any time                                     7
======================= ============================================ ==========

``--ignore-clock`` runs outside the window and marks every RESULT line it
prints, as step 8's probe does.

**Keys (rule 6).** Only ``finnhub`` is keyed, and it reads
``FINNHUB_API_KEY`` from the process environment, which the launcher fills::

    uv run --env-file .env python scripts/probe_phase3_step9.py finnhub

The key goes in the ``X-Finnhub-Token`` header, never the URL, and every
line printed or written passes ``probe_phase3.redact`` and a scan for the
key's value and for :data:`corollary.wire.CREDENTIAL_SHAPES`. The StockTwits
items are keyless and read no environment variable.

**The app (rule 9 note).** ``finnhub`` refuses (exit 5) while anything
answers ``GET /api/health`` on 127.0.0.1:8000, asked at launch and before
every request, because Finnhub's 60 a minute is per key. The StockTwits
items refuse the same way **only once U4 has merged** (U0 item 2: until then
the app makes no StockTwits call, so the probe may run beside the weekday
session). "U4 has merged" is :func:`u4_merged`, an explicit check, not a
guess: the string ``social_attention`` (U4's job, which lives in
``corollary/engine/scheduler.py``) in that file in this checkout, on
``master`` or on ``origin/master``. **It fails closed**: if git is missing,
times out, or either ref cannot be read, the check is incomplete and is read
as "merged" (one JSON line on stderr says so), so the refusal applies. It
cannot see a stale ref; ``git fetch`` first if ``origin/master`` may lag.
``--u4-merged`` forces the refusal on; nothing turns it off.

**What it writes.** Never the database: ``finnhub`` opens it read-only
(``mode=ro``) to load the accepted SPDR seed through the app's own
``DatabaseSeedLoader``. Fixtures go to ``tests/fixtures/{finnhub,stocktwits}/
p9_*.json``; summaries, the drain's snapshot and cursor files to
``.claude/scratch/phase3_step9_probe/`` (gitignored). A fixture that already
exists is refused before any request (exit 8) unless ``--overwrite``.

**S15.** A StockTwits recording keeps the vendor's shape under ``payload`` so
U1's fixture tests replay it, but each message is cut to ``id``,
``created_at``, ``entities.sentiment`` and ``symbols[].symbol``: no message
text, no user. Summaries keep ids, times, labels and cursor fields only.

**Why the StockTwits GETs are made here rather than through U1's
``StockTwitsProvider.stream``.** ``tests/test_hard_rules.py`` lists
``stream`` among the write verbs it refuses to see called on the vendor
surface, which includes ``scripts/*.py``, so a script cannot call the
provider's method. Each request is instead sent exactly as U1 sends it (no
header, no cookie, redirects not followed, ``since`` as the only parameter on
a walk) and read by U1's own ``_read_response``, so the typed page, the
error classes and the cursor reading are U1's, not a second parser.

Exit codes: 0 done; 3 outside the window; 4 key missing; 5 the app is
running; 6 no seed (``finnhub``) or no snapshot/drain to read (StockTwits);
7 vendor errors (the rest still ran and is reported); 8 a fixture exists;
9 a write was refused (a ``body``/``user`` key, a key's value or a credential
shape in what would be written, or a fixture name without ``p9_``). Every
refusal is one JSON line on stderr with its rule, inputs and time; 10 another
StockTwits item holds the lock (below).

**One StockTwits item at a time.** Each process paces itself at 180 an hour,
so two at once could pass StockTwits' roughly 200 an hour from one IP. Every
StockTwits item therefore takes ``.claude/scratch/phase3_step9_probe/
stocktwits.lock`` (created exclusively, holding the PID, the start time and
the item) before its first request and removes it at the end, however it
ends. A second item refuses (exit 10) while the lock is held. A lock whose
PID is no longer running -- a crashed or killed run -- is taken over and
logged (``stocktwits_lock_taken_over``); liveness is asked of the OS
(``OpenProcess`` and ``GetExitCodeProcess`` on Windows, where ``os.kill``
would terminate the process, signal 0 elsewhere). On Windows a running PID
whose process creation time (``GetProcessTimes``) differs from the one the
holder wrote into the lock is a reused PID, not the holder, and is taken over
too. A running PID whose creation time matches is the holder and is held at
any age. Where identity cannot be confirmed -- no creation time recorded, off
Windows, or the process query denied -- a running PID is held only until the
lock is :data:`LOCK_MAX_AGE` old. An empty or unreadable lock under a minute old is a run
still writing it, and is held. Every refusal names the lock, records what
the operating system said about the holder (running, creation time, and
whether that confirmed it), and gives both remedies: delete the lock if no
probe item is running, or end the holder's PID if it is a hung probe item, after
which the next run takes the lock over on its own.
``finnhub`` takes no lock: it calls no StockTwits endpoint.
"""

from __future__ import annotations

import argparse
import functools
import json
import os
import subprocess
import sys
import time as _time
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Final, Iterable, Mapping, NoReturn, Sequence
from zoneinfo import ZoneInfo

import httpx

from probe_phase3 import (
    FINNHUB,
    FIXTURES,
    MARKETS_UNIVERSE,
    REPO_ROOT,
    _SK_TOKEN,
    _WEBHOOK,
    leaked,
    redact,
    safe_url,
    say,
)

from corollary.calendars import (  # noqa: E402
    nyse_session_close,
    nyse_session_open,
    nyse_sessions_between,
)
from corollary.data.providers.stocktwits import (  # noqa: E402
    STOCKTWITS_STREAM_URL,
    Refused,
    StockTwitsError,
    StreamPage,
    TransportFailed,
    UnknownSymbol,
    _read_response,
)
from corollary.wire import CREDENTIAL_SHAPES  # noqa: E402

ET: Final = ZoneInfo("America/New_York")
SCRATCH: Final = REPO_ROOT / ".claude" / "scratch" / "phase3_step9_probe"

APP_HEALTH_URL: Final = "http://127.0.0.1:8000/api/health"
APP_HEALTH_TIMEOUT_SECONDS: Final = 2.0

EXIT_CLOCK: Final = 3
EXIT_KEYS: Final = 4
EXIT_APP_RUNNING: Final = 5
EXIT_NO_INPUT: Final = 6
EXIT_VENDOR: Final = 7
EXIT_FIXTURE_EXISTS: Final = 8
EXIT_UNSAFE_WRITE: Final = 9
EXIT_LOCKED: Final = 10

#: Item 1: one call every 5 seconds (S9's pace), 12 a minute of the key's 60.
FINNHUB_INTERVAL: Final = 5.0
FINNHUB_KEY: Final = "FINNHUB_API_KEY"
#: Item 1's symbols beyond the leaders, in the order the spec lists them.
FINNHUB_EXTRAS: Final = ("SPY", "TSM", "ZZZZQ", "BRK.B", "BRK-B", "BRK/B")
#: Symbols whose raw answer is kept as a fixture, when asked.
FINNHUB_RECORDED: Final = ("SPY", "TSM", "ZZZZQ", "BRK.B", "BRK-B", "BRK/B", "GOOG", "GOOGL", "LIN")

#: S5's two paces. The probe never draws on the app's limiter (it is its own
#: process); these intervals keep it at or under 180 an hour.
SOCIAL_REQUEST_INTERVAL: Final = 20.0
SOCIAL_IDLE_INTERVAL: Final = 60.0
#: S5: a refusal pauses every symbol 15 minutes; three within an hour pause
#: the rest of that hour plus one, two hours at most. Not a stop: the walk is
#: contiguous, so a refusal only delays (and the run still exits 7).
REFUSAL_PAUSE: Final = timedelta(minutes=15)
REFUSAL_WINDOW: Final = timedelta(hours=1)
REFUSAL_LONG_PAUSE_MAX: Final = timedelta(hours=2)
REFUSALS_TO_STOP: Final = 3
#: The fallback only, for a running holder whose identity cannot be confirmed
#: (no ``created`` in the lock, off Windows, or the process query denied):
#: such a lock is taken over once it is this old. A confirmed holder is held at
#: any age, but an unconfirmed one -- a long ``--ignore-clock`` drain included --
#: loses its lock after this long.
LOCK_MAX_AGE: Final = timedelta(hours=14)
LOCK_NAME: Final = "stocktwits.lock"
#: An empty or unparseable lock younger than this is a run still writing it.
LOCK_UNREADABLE_GRACE: Final = 60.0
#: S5: a stalled walk is polled at most once an hour.
STALLED_POLL_EVERY: Final = timedelta(hours=1)
#: S5: five consecutive no-progress polls stall a walk.
STALL_AFTER: Final = 5
#: S5's "provisional": a walk within 30 minutes of now. Item 2 (iv)'s
#: "kept up" uses the same bound (planner's reading, stated in the RESULT).
KEPT_UP_LAG: Final = timedelta(minutes=30)
#: The overnight window's 90% point starts the 20-second stretch (S5).
FAST_FRACTION: Final = 0.9
#: How long a weekday/monday drain may run past the close before it gives up.
DRAIN_OVERRUN: Final = timedelta(hours=2)
#: The drain's summary is rewritten every this many polls (and at the end).
SUMMARY_EVERY: Final = 10

DRAIN_PHASES: Final = ("snapshot", "weekday", "saturday", "monday")
SNAPSHOT_START: Final = time(18, 5)
SNAPSHOT_END: Final = time(18, 35)
MORNING_START: Final = time(7, 0)
MORNING_END: Final = time(7, 30)
SATURDAY_START: Final = time(9, 45)
#: The Saturday app's stop (*Constraints*): the drain stops here wherever it is.
SATURDAY_STOP: Final = time(10, 1)

FILTER_SYMBOLS: Final = ("HD", "SPY", "RBRK")
RECOUNT_DEFAULT: Final = "RDDT"
RECOUNT_MAX_PAGES: Final = 40
EMPTY_ATTEMPTS: Final = 3
OLD_CURSOR_SYMBOL: Final = "HD"
OLD_CURSOR_AGES_DAYS: Final = (1.0, 3.5, 4.0, 8.0, 30.0)
#: HD runs ~0.2 messages an hour, so 30 days is about 144 messages, 5 pages.
OLD_CURSOR_MAX_PAGES: Final = 8

#: U4's job name, in the file U4 changes (spec U4, *Files*).
U4_MARKER: Final = "social_attention"
U4_FILE: Final = "corollary/engine/scheduler.py"

#: A message keeps exactly these (S15), the set U1's fixture test allows.
MESSAGE_FIELDS: Final = ("id", "created_at", "entities", "symbols")
#: The stream's ``symbol`` object keeps these: vendor metadata, no user content.
SYMBOL_FIELDS: Final = ("id", "symbol", "symbol_display", "instrument_class")
#: Keys no StockTwits recording or summary may hold at any depth (S15).
FORBIDDEN_KEYS: Final = frozenset({"body", "user"})

APP_RULE: Final = (
    "U0: Finnhub's 60/min is per key and StockTwits' limit is per IP once U4 polls, so the "
    f"probe refuses while anything answers {APP_HEALTH_URL}; stop the app first"
)
KEYS_RULE: Final = (
    "rule 6: keys come only from the launcher's environment (uv run --env-file .env); "
    "this item needs every variable named in inputs.missing"
)
CLOCK_RULE: Final = (
    "U0: each item measures one moment of the session calendar; run outside it, it "
    "measures something else. Pass --ignore-clock to run anyway"
)
INPUT_RULE: Final = (
    "U0: this item reads what an earlier item wrote (the accepted seed, a snapshot or a "
    "drain summary); without it there is nothing to probe"
)
FIXTURE_RULE: Final = (
    "U0: a p9_ fixture is committed evidence; a run whose fixture names already exist is "
    "refused before any request (pass --overwrite to replace them)"
)
UNKNOWN_RULE: Final = (
    "S1: a symbol StockTwits does not know (a 404, Symbol not found) is left out until "
    "restart and logged once; it is not retried each cycle"
)
STALL_RULE: Final = (
    "S5: five consecutive no-progress polls stall a walk; a stalled walk is polled at most "
    "once an hour, leaves 'behind' and the close condition, and resumes on its first progress"
)
WRITE_RULE: Final = (
    "S15 and rule 6: nothing is written that holds a body or user key, a key's value or a "
    "credential shape, or that is a fixture without the p9_ prefix"
)
LOCK_RULE: Final = (
    "U0: two StockTwits items at once could pass StockTwits' ~200 an hour from one IP, so "
    "one runs at a time; a lock whose process has gone is taken over"
)
U4_CHECK_RULE: Final = (
    "U0 item 2: the StockTwits items may run beside the app only while U4 is unmerged; a "
    "check that cannot finish is read as merged, so the /api/health refusal applies"
)
VENDOR_RULE: Final = (
    "U0 rule 8: a vendor request that did not answer as expected is logged with its "
    "redacted request, status and content type; the item goes on with what it has"
)

ITEMS: Final = (
    "finnhub",
    "stocktwits-drain",
    "stocktwits-filter",
    "stocktwits-recount",
    "stocktwits-empty",
    "stocktwits-old-cursor",
)


# --------------------------------------------------------------------------
# Rule 8: one JSON line on stderr per refusal or vendor error
# --------------------------------------------------------------------------


def log_event(event: str, rule: str, inputs: Mapping[str, Any], *, at: datetime,
              exit_code: int | None = None) -> None:
    line = json.dumps(
        {"event": event, "rule": rule, "inputs": dict(inputs),
         "at": at.isoformat(timespec="seconds"), "exit_code": exit_code},
        default=str, sort_keys=True,
    )
    print(redact(line), file=sys.stderr, flush=True)


def refuse(rule: str, inputs: Mapping[str, Any], *, at: datetime, exit_code: int) -> NoReturn:
    log_event("refused", rule, inputs, at=at, exit_code=exit_code)
    raise SystemExit(exit_code)


# --------------------------------------------------------------------------
# The clock, the transport and the app check: the three things tests replace
# --------------------------------------------------------------------------


class Clock:
    """Wall time in UTC, and a sleep. Tests swap in a fake that advances on sleep."""

    def now(self) -> datetime:
        return datetime.now(timezone.utc)

    def sleep(self, seconds: float) -> None:
        if seconds > 0:
            _time.sleep(seconds)


def make_clock() -> Clock:
    return Clock()


def make_transport() -> httpx.BaseTransport | None:
    """``None`` is httpx's real transport. Tests return an ``httpx.MockTransport``."""
    return None


def app_answers_health() -> bool:
    """Whether anything holds 127.0.0.1:8000 (step 8's rule: only a refused connection is 'nothing')."""
    try:
        httpx.get(APP_HEALTH_URL, timeout=APP_HEALTH_TIMEOUT_SECONDS)
    except (httpx.ConnectError, httpx.ConnectTimeout):
        return False
    except httpx.HTTPError:
        return True
    return True


def u4_merged() -> tuple[bool, str]:
    """Whether U4's job exists in this checkout, on ``master`` or on ``origin/master``.

    Read from git rather than assumed, because this script may run from a
    worktree that predates U4 while the live app runs ``master``.

    Fails closed: a ref that cannot be read (git missing, a timeout, a
    missing ref) leaves the check incomplete, and an incomplete check answers
    "merged", logged on stderr, so the ``/api/health`` refusal applies.
    """
    local = REPO_ROOT / U4_FILE
    if local.exists() and U4_MARKER in local.read_text(encoding="utf-8"):
        return True, "this checkout"
    unread: dict[str, str] = {}
    for ref in ("master", "origin/master"):
        try:
            shown = subprocess.run(
                ["git", "-C", str(REPO_ROOT), "show", f"{ref}:{U4_FILE}"],
                capture_output=True, text=True, encoding="utf-8", timeout=30, check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            unread[ref] = type(exc).__name__
            continue
        if shown.returncode != 0:
            unread[ref] = f"git show exited {shown.returncode}"
            continue
        if U4_MARKER in shown.stdout:
            return True, ref
    if unread:
        log_event("u4_check_incomplete", U4_CHECK_RULE, {"unread": unread, "file": U4_FILE},
                  at=datetime.now(timezone.utc))
        return True, f"check incomplete ({sorted(unread)} unreadable), read as merged"
    return False, f"{U4_MARKER!r} not in {U4_FILE} here, on master or on origin/master"


# --------------------------------------------------------------------------
# One StockTwits item at a time
# --------------------------------------------------------------------------


def query_process(pid: int) -> tuple[bool, datetime | None]:
    """Whether process ``pid`` is running, and (on Windows) when it was created. Never signals it.

    On Windows ``os.kill(pid, 0)`` calls ``TerminateProcess``, so the process
    is opened for query only: its exit code says whether it runs, and
    ``GetProcessTimes`` on the same handle says when it started, which is how
    a PID reused by another program is told apart from the lock's holder.
    Elsewhere, signal 0 answers the first and the second is ``None``.
    """
    if pid <= 0:
        return False, None
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            # ERROR_ACCESS_DENIED: it exists but is not ours, and its start is unknown.
            return ctypes.get_last_error() == 5, None
        try:
            code = wintypes.DWORD()
            if kernel32.GetExitCodeProcess(handle, ctypes.byref(code)) and code.value != 259:
                return False, None  # it has exited (259 is STILL_ACTIVE)
            times = [wintypes.FILETIME() for _ in range(4)]
            if not kernel32.GetProcessTimes(handle, *(ctypes.byref(t) for t in times)):
                return True, None
            ticks = (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime  # 100 ns since 1601
            created = datetime(1601, 1, 1, tzinfo=timezone.utc) + timedelta(microseconds=ticks // 10)
            return True, created
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False, None
    except PermissionError:
        return True, None
    return True, None


def pid_alive(pid: int) -> bool:
    return query_process(pid)[0]


def _read_lock(path: Path) -> dict[str, Any] | None:
    try:
        held = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return held if isinstance(held, dict) else None


def _create_lock(path: Path) -> int:
    return os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)


def _remove_lock(path: Path) -> None:
    try:
        path.unlink()
    except FileNotFoundError:
        pass


def _lock_age_seconds(path: Path) -> float | None:
    """The lock file's age by the file system's clock, or ``None`` if it cannot be read."""
    try:
        return _time.time() - path.stat().st_mtime
    except OSError:
        return None


IDENTITY_NOT_RUNNING: Final = "not running"
IDENTITY_CONFIRMED: Final = "confirmed: matches the lock's created"
IDENTITY_MISMATCH: Final = "mismatch: a different process reusing the PID"
IDENTITY_NOT_RECORDED: Final = "unconfirmed: the lock records no created"
IDENTITY_NOT_ANSWERED: Final = ("unconfirmed: the operating system gave no creation time "
                                "(off Windows, or the query was denied)")


@dataclass(frozen=True)
class LockCheck:
    """``stale_because``'s verdict, with the operating system's answer behind it.

    ``why`` is the takeover reason, or ``None`` while the lock is (or may be)
    held. ``holder_process`` is what the OS said about the lock's PID --
    running, its creation time, and whether that confirmed the holder -- or
    ``None`` when there was no PID to ask about. Both refusal and takeover
    lines record it, so a confirmed live drain older than LOCK_MAX_AGE reads as
    a live drain rather than a stuck lock.
    """

    why: str | None
    holder_process: dict[str, Any] | None = None


def stale_because(held: Mapping[str, Any] | None, path: Path, now: datetime) -> LockCheck:
    """Whether the lock may be taken over, and the OS answer that decided it."""
    if held is None:
        # Empty or unparseable: a run that has just created it and not yet
        # written its PID looks exactly like this, so a fresh one is held.
        age = _lock_age_seconds(path)
        if age is None or age < LOCK_UNREADABLE_GRACE:
            return LockCheck(None)
        return LockCheck(f"unreadable and {int(age)} s old")
    pid, started = held.get("pid"), parse_iso(held.get("started"))
    if not isinstance(pid, int):
        return LockCheck("no PID in it")
    alive, created = query_process(pid)
    recorded = parse_iso(held.get("created"))
    # Liveness first: an exited PID gets no creation time from the OS, and
    # would otherwise be labelled as if the query had been denied.
    if not alive:
        identity = IDENTITY_NOT_RUNNING
    elif recorded is None:
        identity = IDENTITY_NOT_RECORDED
    elif created is None:
        identity = IDENTITY_NOT_ANSWERED
    elif created == recorded:
        identity = IDENTITY_CONFIRMED
    else:
        identity = IDENTITY_MISMATCH
    answer: dict[str, Any] = {"running": alive,
                              "created": None if created is None else created.isoformat(),
                              "identity": identity}
    if not alive:
        return LockCheck(f"PID {pid} is not running", answer)
    # Identity, not order: the holder wrote its own creation time at full
    # precision, so a PID whose process was created at any other instant is a
    # reuse. Comparing against ``started`` instead (whole seconds, recorded a
    # fraction of a second after creation) misjudged a live holder as reused.
    if created is not None and recorded is not None and identity == IDENTITY_MISMATCH:
        return LockCheck(f"PID {pid} belongs to a process created at {created.isoformat()}, "
                         f"not the lock's holder (created {recorded.isoformat()})", answer)
    if identity == IDENTITY_CONFIRMED:
        # This is the holder, still running. Held whatever its age -- an
        # --ignore-clock drain can legitimately run past LOCK_MAX_AGE.
        return LockCheck(None, answer)
    # Identity unconfirmed (no ``created`` recorded, off Windows, or the query
    # was denied): a running PID may be a reuse, so age is the backstop.
    if started is not None and now - started > LOCK_MAX_AGE:
        return LockCheck(f"older than {LOCK_MAX_AGE} and its holder cannot be confirmed", answer)
    return LockCheck(None, answer)


def acquire_lock(run: Run) -> Path:
    """Create the lock exclusively, taking over one whose holder is gone; else refuse (exit 10).

    Every way of not getting it -- held, a takeover that cannot remove or
    re-create the file, a lost race -- is the same exit-10 refusal line,
    never an exception.
    """
    SCRATCH.mkdir(parents=True, exist_ok=True)
    path = SCRATCH / LOCK_NAME
    record: dict[str, Any] = {"pid": os.getpid(), "started": iso(run.started), "item": run.item}
    _, created = query_process(os.getpid())
    if created is not None:
        # Full precision (isoformat keeps the microseconds), compared for
        # equality by the next run's stale_because.
        record["created"] = created.isoformat()
    mine = json.dumps(record)

    def locked(pid: object = None, **inputs: Any) -> NoReturn:
        # Two remedies, because a confirmed holder that has hung is still
        # running and the first one never applies to it. Ending the hung PID
        # is enough: the next run finds it not running and takes the lock over.
        # A refusal with no holder PID (a lock still being written, a failed
        # creation, a lost takeover race) names none, and points at the file.
        hung = (f"if PID {pid} is a hung probe item, end that process" if isinstance(pid, int)
                else (f"otherwise read the holder's PID from {path}, and if that is a hung "
                      "probe item, end that process"))
        stuck = (f"if no probe item is running, delete {path}; {hung} "
                 "and the next run takes the lock over on its own")
        refuse(LOCK_RULE, {"item": run.item, "lock": str(path), "if_stuck": stuck, **inputs},
               at=run.now(), exit_code=EXIT_LOCKED)

    for _ in range(2):
        try:
            fd = _create_lock(path)
        except FileExistsError:
            held = _read_lock(path)
            check = stale_because(held, path, run.now())
            held_pid = None if held is None else held.get("pid")
            if check.why is None:
                locked(held_pid,
                       holder=held if held is not None else "a lock being written (empty or unreadable)",
                       holder_process=check.holder_process)
            log_event("stocktwits_lock_taken_over", LOCK_RULE,
                      {"item": run.item, "lock": str(path), "previous": held, "why": check.why,
                       "holder_process": check.holder_process}, at=run.now())
            try:
                _remove_lock(path)
            except OSError as exc:
                locked(held_pid, error=f"{type(exc).__name__} removing the old lock")
            continue
        except OSError as exc:
            locked(error=f"{type(exc).__name__} creating the lock")
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(mine)
        return path
    locked(error="taken by another run during the takeover")


def release_lock(path: Path) -> None:
    """Remove the lock if it is still this process's."""
    held = _read_lock(path)
    if held is not None and held.get("pid") == os.getpid():
        try:
            path.unlink()
        except FileNotFoundError:
            pass


# --------------------------------------------------------------------------
# One run
# --------------------------------------------------------------------------


@dataclass
class Run:
    item: str
    clock: Clock
    started: datetime
    overwrite: bool = False
    clock_ignored: bool = False
    #: Asked before every request: always for finnhub, after U4 for StockTwits.
    health_gate: bool = False
    vendor_errors: int = 0
    results: dict[str, Any] = field(default_factory=dict)

    def now(self) -> datetime:
        return self.clock.now()

    def require_app_stopped(self) -> None:
        if self.health_gate and app_answers_health():
            refuse(APP_RULE, {"item": self.item, "health": APP_HEALTH_URL}, at=self.now(),
                   exit_code=EXIT_APP_RUNNING)

    def vendor_error(self, what: str, inputs: Mapping[str, Any]) -> None:
        self.vendor_errors += 1
        log_event("vendor_error", VENDOR_RULE, {"item": self.item, "what": what, **inputs},
                  at=self.now())

    def result(self, tag: str, text: str) -> None:
        """A line written to be struck into *Not verified*, marked when it was forced."""
        if self.clock_ignored:
            text = f"[--ignore-clock, run {self.started.astimezone(ET):%Y-%m-%d %H:%M} ET] {text}"
        self.results.setdefault("RESULT", {})[tag] = text
        say(f"RESULT item {tag}: {text}")


class Pacer:
    """At most one request per ``interval`` seconds, on the run's clock."""

    def __init__(self, clock: Clock) -> None:
        self._clock = clock
        self._last: datetime | None = None

    def due(self, interval: float) -> datetime:
        """When the next request may go: now, or ``interval`` after the last one."""
        now = self._clock.now()
        if self._last is None:
            return now
        return max(now, self._last + timedelta(seconds=interval))

    def wait(self, interval: float) -> None:
        if self._last is not None:
            due = self._last + timedelta(seconds=interval)
            gap = (due - self._clock.now()).total_seconds()
            if gap > 0:
                self._clock.sleep(gap)
        self._last = self._clock.now()


# --------------------------------------------------------------------------
# Writing: scrub, scan, then write
# --------------------------------------------------------------------------


def forbidden_keys(value: Any, path: str = "$") -> list[str]:
    """Every path at which a ``body`` or ``user`` key sits (S15)."""
    hits: list[str] = []
    if isinstance(value, dict):
        for key, item in value.items():
            if str(key).lower() in FORBIDDEN_KEYS:
                hits.append(f"{path}.{key}")
            hits.extend(forbidden_keys(item, f"{path}.{key}"))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            hits.extend(forbidden_keys(item, f"{path}[{index}]"))
    return hits


def credential_hits(text: str) -> list[str]:
    """Names of what a written text must not hold: a key's value, or a credential shape."""
    hits = [f"env:{name}" for name in leaked(text)]
    if _SK_TOKEN.search(text) or _WEBHOOK.search(text):
        hits.append("token-or-webhook")
    for pattern in CREDENTIAL_SHAPES:
        found = {m.group() for m in pattern.finditer(text)} - {"x-permitted-cross-domain-policies"}
        if found:
            hits.append(f"shape:{pattern.pattern[:40]}")
    return hits


def refuse_write(where: str, inputs: Mapping[str, Any]) -> NoReturn:
    """A write refused (rule 8's JSON line, exit 9). The time is the wall clock's:
    the writers below are called without a run, and a refusal states when it happened."""
    refuse(WRITE_RULE, {"write": where, **inputs}, at=datetime.now(timezone.utc),
           exit_code=EXIT_UNSAFE_WRITE)


def _checked_text(where: str, payload: Any, *, allow_body: bool) -> str:
    if not allow_body:
        bad = forbidden_keys(payload)
        if bad:
            refuse_write(where, {"body_or_user_keys": bad[:10], "count": len(bad)})
    text = redact(json.dumps(payload, indent=2, ensure_ascii=False, default=str)) + "\n"
    hits = credential_hits(text)
    if hits:
        refuse_write(where, {"still_holds": hits})
    return text


def fixture_path(vendor: str, name: str) -> Path:
    return FIXTURES / vendor / f"{name}.json"


def save_fixture(run: Run, vendor: str, name: str, envelope: Mapping[str, Any]) -> Path:
    """The ``probe_phase3`` order -- scrub, scan, refuse an existing file, write -- with ``p9_``.

    Finnhub keeps its directory's ``body`` convention (the analysts' counts,
    no user content); a StockTwits recording may hold no ``body`` or ``user``
    key anywhere.
    """
    if not name.startswith("p9_"):
        refuse_write(f"{vendor}/{name}", {"name": "does not start with p9_"})
    text = _checked_text(f"{vendor}/{name}", envelope, allow_body=vendor == "finnhub")
    out = fixture_path(vendor, name)
    if out.exists() and not run.overwrite:
        refuse(FIXTURE_RULE, {"fixture": f"{vendor}/{name}.json"}, at=run.now(),
               exit_code=EXIT_FIXTURE_EXISTS)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    say(f"  wrote tests/fixtures/{vendor}/{name}.json ({len(text):,} bytes)")
    return out


def save_scratch(name: str, payload: Any) -> Path:
    text = _checked_text(f"scratch {name}", payload, allow_body=False)
    SCRATCH.mkdir(parents=True, exist_ok=True)
    out = SCRATCH / name
    # Write beside the target, then replace: a run killed mid-write leaves the
    # previous complete file, which load_scratch would otherwise fail to parse.
    tmp = out.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(out)
    return out


def load_scratch(name: str) -> Any | None:
    path = SCRATCH / name
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def refuse_existing(run: Run, planned: Iterable[tuple[str, str]]) -> None:
    existing = [f"{vendor}/{name}.json" for vendor, name in planned
                if fixture_path(vendor, name).exists()]
    if existing and not run.overwrite:
        refuse(FIXTURE_RULE, {"item": run.item, "existing": existing}, at=run.now(),
               exit_code=EXIT_FIXTURE_EXISTS)


# --------------------------------------------------------------------------
# Time
# --------------------------------------------------------------------------


def et_date(instant: datetime) -> date:
    return instant.astimezone(ET).date()


def at_et(day: date, clock: time) -> datetime:
    return datetime.combine(day, clock, tzinfo=ET).astimezone(timezone.utc)


def is_session(day: date) -> bool:
    return nyse_session_open(day) is not None


def previous_session(day: date) -> date:
    return nyse_sessions_between(day - timedelta(days=14), day - timedelta(days=1))[-1]


def next_session(day: date) -> date:
    return nyse_sessions_between(day, day + timedelta(days=14))[0]


def hhmm(instant: datetime | None) -> str:
    return "never" if instant is None else f"{instant.astimezone(ET):%H:%M:%S} ET"


def iso(instant: datetime | None) -> str | None:
    return None if instant is None else instant.isoformat(timespec="seconds")


def parse_iso(text: Any) -> datetime | None:
    if not isinstance(text, str):
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def ymd(day: date) -> str:
    return f"{day:%Y%m%d}"


# --------------------------------------------------------------------------
# StockTwits: one GET, as U1 sends it, read by U1
# --------------------------------------------------------------------------


def redact_message(raw: Any) -> dict[str, Any]:
    """A message cut to S15's fields, in the vendor's shape so U1 can replay it."""
    if not isinstance(raw, dict):
        return {}
    out: dict[str, Any] = {}
    if isinstance(raw.get("id"), int) and not isinstance(raw.get("id"), bool):
        out["id"] = raw["id"]
    if isinstance(raw.get("created_at"), str):
        out["created_at"] = raw["created_at"][:40]
    entities = raw.get("entities")
    if isinstance(entities, dict) and "sentiment" in entities:
        sentiment = entities["sentiment"]
        if sentiment is None:
            out["entities"] = {"sentiment": None}
        elif isinstance(sentiment, dict):
            basic = sentiment.get("basic")
            out["entities"] = {"sentiment": {"basic": basic[:40] if isinstance(basic, str) else None}}
        elif isinstance(sentiment, str):
            out["entities"] = {"sentiment": sentiment[:40]}
    symbols = raw.get("symbols")
    if isinstance(symbols, list):
        out["symbols"] = [{"symbol": s["symbol"][:20]} for s in symbols
                          if isinstance(s, dict) and isinstance(s.get("symbol"), str)]
    return out


def _scalar(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, str):
        return value[:40]
    return f"<{type(value).__name__}>"


def redact_payload(payload: Any) -> Any:
    """The response body cut to S15's fields, keeping which keys were present."""
    if not isinstance(payload, dict):
        return f"<{type(payload).__name__}>"
    out: dict[str, Any] = {}
    symbol = payload.get("symbol")
    if isinstance(symbol, dict):
        out["symbol"] = {k: _scalar(symbol[k]) for k in SYMBOL_FIELDS if k in symbol}
    if "cursor" in payload:
        cursor = payload["cursor"]
        out["cursor"] = ({k: _scalar(v) for k, v in cursor.items()} if isinstance(cursor, dict)
                         else _scalar(cursor))
    if "messages" in payload:
        messages = payload["messages"]
        out["messages"] = ([redact_message(m) for m in messages] if isinstance(messages, list)
                           else _scalar(messages))
    response = payload.get("response")
    if isinstance(response, dict):
        out["response"] = {"status": _scalar(response.get("status"))}
    errors = payload.get("errors")
    if isinstance(errors, list):
        out["errors"] = [{"message": str(e.get("message"))[:120]} for e in errors if isinstance(e, dict)]
    return out


@dataclass
class Answer:
    """One StockTwits answer: U1's reading of it, and its redacted recording."""

    symbol: str
    params: dict[str, str]
    at: datetime
    page: StreamPage | None
    error: StockTwitsError | None
    recording: dict[str, Any]

    @property
    def ids(self) -> list[int]:
        return [] if self.page is None else [m.id for m in self.page.messages]

    def summary(self) -> dict[str, Any]:
        out: dict[str, Any] = {"at": iso(self.at), "params": dict(self.params),
                               "status": self.recording.get("status_code"),
                               "content_type": self.recording.get("content_type")}
        if self.error is not None:
            out["error"] = type(self.error).__name__
        if self.page is not None:
            c = self.page.cursor
            out.update(count=len(self.page.messages),
                       newest_id=max(self.ids, default=None), oldest_id=min(self.ids, default=None),
                       cursor={"more": c.more, "since": c.since, "max": c.max})
        return out


class StockTwits:
    """Keyless GETs, sent as U1 sends them: no header, no cookie, no redirect followed."""

    def __init__(self, run: Run, pacer: Pacer) -> None:
        self._run = run
        self._pacer = pacer
        self._client = httpx.Client(transport=make_transport(), timeout=15.0,
                                    follow_redirects=False)
        self.requests = 0
        self.by_hour: Counter[str] = Counter()

    def close(self) -> None:
        self._client.close()

    def due(self, interval: float) -> datetime:
        return self._pacer.due(interval)

    def get(self, symbol: str, params: Mapping[str, str] | None = None, *,
            interval: float = SOCIAL_REQUEST_INTERVAL) -> Answer:
        params = dict(params or {})
        self._pacer.wait(interval)
        self._run.require_app_stopped()
        at = self._run.now()
        self.requests += 1
        self.by_hour[f"{at.astimezone(ET):%Y-%m-%d %H}:00"] += 1
        url = f"{STOCKTWITS_STREAM_URL}/{symbol}.json"
        try:
            response = self._client.get(url, params=params)
        except httpx.HTTPError as exc:
            failed = TransportFailed(f"transport failure ({type(exc).__name__})", symbol=symbol,
                                     status=None, content_type=None)
            self._run.vendor_error("stocktwits", {"symbol": symbol, "params": params,
                                                 "error": type(exc).__name__})
            return Answer(symbol, params, at, None, failed,
                          {"request": safe_url(str(httpx.URL(url, params=params))),
                           "status_code": None, "content_type": None})
        content_type = response.headers.get("content-type")
        recording: dict[str, Any] = {
            "request": safe_url(str(response.url)),
            "status_code": response.status_code,
            "content_type": None if content_type is None else " ".join(content_type.split())[:100],
        }
        try:
            recording["payload"] = redact_payload(json.loads(response.text))
        except ValueError:
            recording["payload_note"] = f"not JSON ({len(response.text)} characters, not kept)"
        page: StreamPage | None = None
        error: StockTwitsError | None = None
        try:
            page = _read_response(symbol, response)
        except StockTwitsError as exc:
            error = exc
            if not isinstance(exc, UnknownSymbol):
                self._run.vendor_error("stocktwits", {
                    "symbol": symbol, "params": params, "error": type(exc).__name__,
                    "status": recording["status_code"], "content_type": recording["content_type"]})
        return Answer(symbol, params, at, page, error, recording)


def recording_envelope(answer: Answer, provenance: str, **extra: Any) -> dict[str, Any]:
    """A fixture U1's tests read: request, status, content type and ``payload``."""
    env: dict[str, Any] = {
        "provenance": provenance,
        "recorded_at": iso(answer.at),
        "request": answer.recording.get("request"),
        "status_code": answer.recording.get("status_code"),
        "content_type": answer.recording.get("content_type"),
    }
    env.update(extra)
    if "payload" in answer.recording:
        env["payload"] = answer.recording["payload"]
    else:
        env["payload_note"] = answer.recording.get("payload_note")
    return env


def order_check(pairs: Iterable[tuple[int, datetime]]) -> dict[str, Any]:
    """Sort by id and count where a larger id has an earlier time (S4's global order)."""
    ordered = sorted(set(pairs))
    inversions = [(a[0], b[0]) for a, b in zip(ordered, ordered[1:]) if b[1] < a[1]]
    return {"messages": len(ordered), "inversions": len(inversions), "examples": inversions[:5]}


# --------------------------------------------------------------------------
# Item 1: Finnhub /stock/recommendation
# --------------------------------------------------------------------------


def open_seed(database: Path) -> Any:
    """The accepted SPDR seed, through the app's loader, from a read-only connection.

    ``mode=ro``: SQLite refuses every write on this connection. The engine is
    built without ``create_db_engine``'s pragmas, whose ``journal_mode=WAL`` is
    a write request.
    """
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from corollary.data.seeds.nport import DatabaseSeedLoader

    url = f"sqlite+pysqlite:///file:{database.resolve().as_posix()}?mode=ro&uri=true"
    engine = create_engine(url)
    try:
        return DatabaseSeedLoader(functools.partial(Session, engine))()
    finally:
        engine.dispose()


def default_database() -> Path:
    configured = os.environ.get("COROLLARY_DATABASE_URL", "")
    prefix = "sqlite+pysqlite:///"
    if configured.startswith(prefix):
        return Path(configured[len(prefix):])
    return Path("corollary.db")


def finnhub_slug(symbol: str) -> str:
    return symbol.lower().replace(".", "_dot_").replace("-", "_dash_").replace("/", "_slash_")


def finnhub_symbols(leaders: Mapping[str, Sequence[str]]) -> tuple[list[str], list[str]]:
    """The leaders (fund order, first occurrence) then the spec's extras not already asked."""
    ordered: list[str] = []
    for held in leaders.values():
        for symbol in held:
            if symbol not in ordered:
                ordered.append(symbol)
    extras = [s for s in FINNHUB_EXTRAS if s not in ordered]
    return ordered, extras


def classify_recommendation(status: int, text: str, fetched_on: date) -> dict[str, Any]:
    """What one answer says: periods, an empty list, an error body, or something else."""
    out: dict[str, Any] = {"status": status}
    try:
        payload = json.loads(text)
    except ValueError:
        out["kind"] = "not_json"
        return out
    if isinstance(payload, list):
        periods = sorted({p["period"] for p in payload
                          if isinstance(p, dict) and isinstance(p.get("period"), str)})
        out["kind"] = "periods" if payload else "empty_list"
        out["periods"] = len(payload)
        if periods:
            out["newest_period"] = periods[-1]
            try:
                out["lag_days"] = (fetched_on - date.fromisoformat(periods[-1])).days
            except ValueError:
                out["lag_days"] = None
        if payload and isinstance(payload[0], dict):
            out["symbol_echo"] = str(payload[0].get("symbol"))[:20]
    elif isinstance(payload, dict) and "error" in payload:
        out["kind"] = "error_body"
        out["error"] = redact(str(payload["error"]))[:200]
    else:
        out["kind"] = f"other_{type(payload).__name__}"
    return out


def run_finnhub(run: Run, args: argparse.Namespace) -> None:
    missing = [] if os.environ.get(FINNHUB_KEY, "").strip() else [FINNHUB_KEY]
    if missing:
        refuse(KEYS_RULE, {"item": run.item, "missing": missing}, at=run.now(), exit_code=EXIT_KEYS)
    database = Path(args.database) if args.database else default_database()
    if not database.exists():
        refuse(INPUT_RULE, {"item": run.item, "database": str(database), "found": False},
               at=run.now(), exit_code=EXIT_NO_INPUT)
    seed = open_seed(database)
    if seed is None:
        refuse(INPUT_RULE, {"item": run.item, "database": str(database),
                            "seed": "no accepted SPDR snapshot"}, at=run.now(), exit_code=EXIT_NO_INPUT)
    leaders, extras = finnhub_symbols(seed.leaders())
    asked = leaders + extras
    recorded = [s for s in FINNHUB_RECORDED if s in asked]
    stamp = ymd(et_date(run.started))
    planned = [("finnhub", f"p9_stock_recommendation_{finnhub_slug(s)}_{stamp}") for s in recorded]
    planned.append(("finnhub", f"p9_stock_recommendation_summary_{stamp}"))
    planned.extend(("finnhub", name) for name in (U7_BRK_FIXTURE, U7_NO_COVERAGE_FIXTURE))
    refuse_existing(run, planned)
    say(f"finnhub: {len(leaders)} leaders (seed as of {seed.as_of}) + {len(extras)} extras, "
        f"one call every {FINNHUB_INTERVAL:.0f}s")

    key = os.environ[FINNHUB_KEY].strip()
    pacer = Pacer(run.clock)
    rows: dict[str, dict[str, Any]] = {}
    envelopes: dict[str, dict[str, Any]] = {}
    with httpx.Client(transport=make_transport(), timeout=30.0, follow_redirects=False) as client:
        for symbol in asked:
            pacer.wait(FINNHUB_INTERVAL)
            run.require_app_stopped()
            at = run.now()
            try:
                response = client.get(f"{FINNHUB}/stock/recommendation", params={"symbol": symbol},
                                      headers={"X-Finnhub-Token": key})
            except httpx.HTTPError as exc:
                run.vendor_error("finnhub", {"symbol": symbol, "error": type(exc).__name__})
                rows[symbol] = {"status": None, "kind": "transport_error", "at": iso(at)}
                continue
            row = classify_recommendation(response.status_code, response.text, et_date(at))
            row["at"] = iso(at)
            row["content_type"] = response.headers.get("content-type")
            rows[symbol] = row
            if response.status_code != 200:
                run.vendor_error("finnhub", {"symbol": symbol, "status": response.status_code,
                                             "request": safe_url(str(response.url))})
            if symbol in recorded:
                try:
                    body: Any = json.loads(response.text)
                except ValueError:
                    body = None
                envelope: dict[str, Any] = {
                    "recorded_at": iso(at),
                    "request": safe_url(str(response.url)),
                    "status_code": response.status_code,
                    "content_type": row["content_type"],
                    "truncated": {},
                }
                if body is not None:
                    envelope["body"] = body
                else:
                    envelope["body_text_head"] = redact(response.text)[:500]
                save_fixture(run, "finnhub", f"p9_stock_recommendation_{finnhub_slug(symbol)}_{stamp}",
                             envelope)
                envelopes[symbol] = envelope

    summary = {"recorded_at": iso(run.now()), "seed_as_of": str(seed.as_of),
               "leaders": leaders, "extras": extras, "rows": rows}
    save_fixture(run, "finnhub", f"p9_stock_recommendation_summary_{stamp}", summary)
    run.results["finnhub"] = summary
    report_finnhub(run, leaders, rows)
    write_u7_fixtures(run, rows, envelopes)


#: The two names U7's skipped tests read (PR #64), undated, served through
#: ``tests/data/providers/test_finnhub_provider.py``'s ``make_provider``,
#: which slices the file's ``"body":`` value and reads ``status_code``.
U7_PREFIX: Final = "p9_stock_recommendation_"
U7_BRK_FIXTURE: Final = "p9_stock_recommendation_brk_b"
U7_NO_COVERAGE_FIXTURE: Final = "p9_stock_recommendation_no_coverage"
BRK_SPELLINGS: Final = ("BRK.B", "BRK-B", "BRK/B")
UNKNOWN_SYMBOL: Final = "ZZZZQ"


def is_no_coverage_answer(row: Mapping[str, Any]) -> bool:
    """Whether ZZZZQ's answer reads as "no coverage" rather than as a fault.

    A JSON 200 without periods (``[]``, or an object), or a JSON 404. A 401,
    403 or 429 is about the key or the plan, a 5xx or a transport failure is
    a fault, and none of them says anything about coverage.
    """
    status, kind = row.get("status"), row.get("kind")
    if kind in ("not_json", "transport_error", "periods"):
        return False
    return status == 200 or status == 404


def _u7_envelope(envelope: Mapping[str, Any], **extra: Any) -> dict[str, Any]:
    """The dated recording's envelope with ``extra`` before ``body``, which stays last."""
    out = {k: v for k, v in envelope.items() if k != "body"}
    out.update(extra)
    out["body"] = envelope["body"]
    return out


def write_u7_fixtures(run: Run, rows: Mapping[str, Mapping[str, Any]],
                      envelopes: Mapping[str, Mapping[str, Any]]) -> None:
    """U7's ``brk_b`` and ``no_coverage`` fixtures, or neither of each and a RESULT saying why."""
    written: list[str] = []
    why: list[str] = []
    with_data = [s for s in BRK_SPELLINGS if rows.get(s, {}).get("kind") == "periods"]
    if len(with_data) == 1 and "body" in envelopes.get(with_data[0], {}):
        spelling = with_data[0]
        save_fixture(run, "finnhub", U7_BRK_FIXTURE, _u7_envelope(
            envelopes[spelling], spelling=spelling,
            provenance=f"Recorded by U0 item 1: the {spelling} answer, the one BRK spelling "
                       "that returned coverage."))
        written.append(f"brk_b ({spelling})")
    elif len(with_data) == 1:
        why.append(f"{with_data[0]} answered with data but its body was not JSON, so no brk_b")
    else:
        why.append(f"{len(with_data)} BRK spellings answered with data ({', '.join(with_data) or 'none'}), "
                   f"so no brk_b")
    unknown = rows.get(UNKNOWN_SYMBOL)
    if unknown is None:
        why.append(f"{UNKNOWN_SYMBOL} was not asked, so no no_coverage")
    elif is_no_coverage_answer(unknown) and "body" in envelopes.get(UNKNOWN_SYMBOL, {}):
        save_fixture(run, "finnhub", U7_NO_COVERAGE_FIXTURE, _u7_envelope(
            envelopes[UNKNOWN_SYMBOL], symbol_asked=UNKNOWN_SYMBOL,
            provenance=f"Recorded by U0 item 1: the {UNKNOWN_SYMBOL} (unknown symbol) answer, "
                       "read as the no-coverage shape."))
        written.append(f"no_coverage ({UNKNOWN_SYMBOL}: {unknown.get('status')} "
                       f"{unknown.get('kind')})")
    else:
        why.append(f"{UNKNOWN_SYMBOL} answered {unknown.get('status')} {unknown.get('kind')}, not a "
                   f"no-coverage shape, so no no_coverage")
    # Short names: the full ``..._no_coverage`` is 35 characters, which the
    # credential scan's generic 32-character shape would refuse to write.
    run.result("1 u7-fixtures", f"U7's fixtures ({U7_PREFIX}<name> under tests/fixtures/finnhub): "
               f"wrote {', '.join(written) or 'none'}" + (f"; {'; '.join(why)}" if why else ""))


def _kind(rows: Mapping[str, Mapping[str, Any]], symbol: str) -> str:
    row = rows.get(symbol)
    if row is None:
        return "not asked (not a current leader)"
    text = f"{row.get('status')} {row.get('kind')}"
    if row.get("kind") == "periods":
        text += f" ({row.get('periods')} periods, newest {row.get('newest_period')})"
    if row.get("error"):
        text += f" ({row['error']})"
    return text


def report_finnhub(run: Run, leaders: Sequence[str], rows: Mapping[str, Mapping[str, Any]]) -> None:
    spellings = {s: _kind(rows, s) for s in ("BRK.B", "BRK-B", "BRK/B")}
    with_data = [s for s in spellings if rows.get(s, {}).get("kind") == "periods"]
    run.result("1 brk.b", "; ".join(f"{s} -> {k}" for s, k in spellings.items())
               + f". Spellings with data: {with_data or 'none'}")
    run.result("1 goog", f"GOOG -> {_kind(rows, 'GOOG')}; GOOGL -> {_kind(rows, 'GOOGL')}")
    run.result("1 lin", f"LIN -> {_kind(rows, 'LIN')}")
    run.result("1 fund-adr", f"SPY -> {_kind(rows, 'SPY')}; TSM -> {_kind(rows, 'TSM')}")
    run.result("1 unknown", f"ZZZZQ -> {_kind(rows, 'ZZZZQ')}")
    empty = [s for s in leaders if rows.get(s, {}).get("kind") != "periods"]
    shapes = sorted({f"{rows[s].get('status')} {rows[s].get('kind')}"
                     for s in rows if rows[s].get("kind") != "periods"})
    run.result("1 no-coverage", f"shapes seen without data: {shapes or 'none'}")
    run.result("1 empty-leaders", f"{len(empty)} of {len(leaders)} leaders returned no periods: {empty}")
    lags = sorted(r["lag_days"] for r in rows.values() if isinstance(r.get("lag_days"), int))
    newest = Counter(str(r.get("newest_period")) for r in rows.values() if r.get("newest_period"))
    fetched = et_date(run.started)
    run.result("1 period-lag", f"fetched {fetched}; newest period histogram {dict(sorted(newest.items()))}; "
               f"lag days min {lags[0] if lags else None}, max {lags[-1] if lags else None}")


# --------------------------------------------------------------------------
# Item 2: the drain dry run
# --------------------------------------------------------------------------


@dataclass
class Walk:
    """One symbol's forward walk, as S2/S5 would run it, held in memory and in the cursor file."""

    symbol: str
    start_cursor: int
    cursor: int
    front: datetime
    #: The front the run started from (the snapshot's poll time, or a cursor file's front).
    start_front: datetime = field(default=datetime.min.replace(tzinfo=timezone.utc))
    behind: bool = True
    last_polled: datetime | None = None
    last_seq: int = -1
    benched_seq: int | None = None
    no_progress: int = 0
    #: S5's ``stalled_since``: the time of the fifth no-progress poll, cleared on recovery.
    stalled_at: datetime | None = None
    #: Every stall this run, as ``[start, end]`` (``end`` None while still stalled).
    stalls: list[list[datetime | None]] = field(default_factory=list)
    #: S1: a 404 *Symbol not found* drops the walk for the rest of the run, with
    #: this reason; it is never polled again and counts toward nothing.
    dropped: str | None = None
    requests: int = 0
    pages: int = 0
    empty_pages: int = 0
    refused_pages: int = 0
    messages: int = 0
    overnight: int = 0
    session: int = 0
    after_close: int = 0
    first_id_after_start: int | None = None
    errors: Counter[str] = field(default_factory=Counter)
    session_ids: list[int] = field(default_factory=list)
    seen: list[tuple[int, datetime]] = field(default_factory=list)

    def state(self) -> dict[str, Any]:
        # ``overnight`` rides in the cursor file so a later run reads this
        # run's count and its fronts from one file written at one moment.
        return {"overnight": self.overnight, "start_cursor": self.start_cursor, "cursor": self.cursor, "front": iso(self.front),
                "behind": self.behind, "stalled_at": iso(self.stalled_at),
                "first_id_after_start": self.first_id_after_start}

    def tally(self) -> dict[str, Any]:
        return {"requests": self.requests, "pages": self.pages, "empty_pages": self.empty_pages,
                "refused_pages": self.refused_pages, "messages": self.messages,
                "overnight": self.overnight, "session": self.session,
                "after_close": self.after_close, "errors": dict(self.errors),
                "front": iso(self.front), "cursor": self.cursor, "behind": self.behind,
                "stalled_at": iso(self.stalled_at),
                "stalls": [[iso(a), iso(b)] for a, b in self.stalls], "dropped": self.dropped}


def stall_due(walk: Walk, now: datetime) -> bool:
    """S5: a stalled walk is polled at most once an hour."""
    return (walk.stalled_at is not None and walk.dropped is None
            and (walk.last_polled is None or now - walk.last_polled >= STALLED_POLL_EVERY))


def select_walk(walks: Sequence[Walk], now: datetime) -> Walk | None:
    """S5's choice: behind first, oldest front; else least recently polled; ties by symbol.

    A walk whose last poll made no progress waits until every other active
    walk has been polled since (rotation). A stalled walk is polled once its
    hour is up, ahead of the others, so it gets its hourly chance to recover;
    otherwise it is not polled. ``None``: nothing may be polled now.
    """
    due = [w for w in walks if stall_due(w, now)]
    if due:
        return min(due, key=lambda w: (w.last_polled or now, w.symbol))
    active = [w for w in walks if w.stalled_at is None and w.dropped is None]
    if not active:
        return None

    def eligible(w: Walk) -> bool:
        if w.benched_seq is None:
            return True
        return all(o.last_seq > w.benched_seq for o in active if o is not w)

    candidates = [w for w in active if eligible(w)] or active
    behind = [w for w in candidates if w.behind]
    if behind:
        return min(behind, key=lambda w: (w.front, w.symbol))
    floor = datetime.min.replace(tzinfo=timezone.utc)
    return min(candidates, key=lambda w: (w.last_polled or floor, w.symbol))


@dataclass
class Drain:
    """One drain run's bounds and what it measured."""

    phase: str
    #: The session whose open and close the counts split on (None on Saturday).
    session_open: datetime | None
    session_close: datetime | None
    #: The overnight window's 90% point, from which S5 holds 20 seconds.
    fast_from: datetime | None
    stop_at: datetime
    until: str
    recount_symbol: str
    walks: list[Walk]
    refusals: int = 0
    #: When each vendor refusal arrived (S5's job-wide rule counts them per hour).
    refusal_times: list[datetime] = field(default_factory=list)
    #: The sequence number of the latest poll, of any symbol, that got a readable answer.
    last_success_seq: int = -1
    caught_up_at: datetime | None = None
    passed_open_at: datetime | None = None
    passed_close_at: datetime | None = None
    peak_behind: int = 0
    peak_behind_at: datetime | None = None
    peak_lag: timedelta = timedelta(0)
    peak_lag_at: datetime | None = None
    lag_after_open: timedelta = timedelta(0)
    lag_samples: list[list[Any]] = field(default_factory=list)
    unordered_pages: int = 0
    stopped_because: str = ""

    def active(self) -> list[Walk]:
        return [w for w in self.walks if w.stalled_at is None and w.dropped is None]

    def all_past(self, instant: datetime | None) -> bool:
        active = self.active()
        return instant is not None and bool(active) and all(w.front >= instant for w in active)

    def interval(self, now: datetime) -> float:
        """S5's pace: 20 s while any walk is behind or in the fast stretch, else 60 s."""
        if any(w.behind for w in self.active()):
            return SOCIAL_REQUEST_INTERVAL
        in_fast_stretch = (self.fast_from is not None and now >= self.fast_from
                           and not self.all_past(self.session_close))
        if in_fast_stretch:
            return SOCIAL_REQUEST_INTERVAL
        return SOCIAL_IDLE_INTERVAL

    def bucket(self, created: datetime) -> str:
        if self.session_open is None or created < self.session_open:
            return "overnight"
        if self.session_close is None or created < self.session_close:
            return "session"
        return "after_close"


def apply_answer(drain: Drain, walk: Walk, answer: Answer, seq: int) -> bool:
    """S2's reading of one answer, and S5's no-progress rule. Returns whether it made progress.

    Outcomes: an empty page (progress unless the vendor says there is
    more); a page whose newest id is past the cursor (progress, the cursor
    advances); a page whose newest id is not (refused, no progress); a shape
    error or unknown symbol (no progress). Two are not this symbol's alone:

    - a **vendor refusal** (429, 403, HTML) is S5's job-wide rule, handled by
      :func:`drive` for every symbol alike, so it neither counts toward this
      walk's five nor benches it;
    - a **transport error** is no progress, but counts toward the five only
      when another symbol's poll got a readable answer since this walk's
      previous poll, so a network-wide outage stalls nothing.
    """
    previous_seq = walk.last_seq
    walk.requests += 1
    walk.last_polled = answer.at
    walk.last_seq = seq
    progress = False
    counted = True
    if isinstance(answer.error, UnknownSymbol):
        walk.errors["UnknownSymbol"] += 1
        walk.dropped = f"404 Symbol not found at {hhmm(answer.at)}"
        walk.behind = False
        if walk.stalled_at is not None:
            # A stalled walk dropped on its hourly poll: the stall ends here,
            # so it is never reported as "still stalled" and dropped at once.
            walk.stalled_at = None
            walk.stalls[-1][1] = answer.at
        log_event("social_symbol_unknown", UNKNOWN_RULE,
                  {"symbol": walk.symbol, "cursor": walk.cursor}, at=answer.at)
        return False
    if isinstance(answer.error, Refused):
        walk.errors["Refused"] += 1
        drain.refusals += 1
        drain.refusal_times.append(answer.at)
        return False
    if answer.error is not None or answer.page is None:
        walk.errors[type(answer.error).__name__ if answer.error else "None"] += 1
        if isinstance(answer.error, TransportFailed) or answer.error is None:
            counted = drain.last_success_seq > previous_seq
    else:
        drain.last_success_seq = seq
        page = answer.page
        more = page.cursor.more
        if not page.messages:
            walk.empty_pages += 1
            if more is not True:
                walk.front = max(walk.front, answer.at)
                walk.behind = False
                progress = True
        else:
            newest = max(m.id for m in page.messages)
            if newest <= walk.cursor:
                walk.refused_pages += 1
            else:
                ids = [m.id for m in page.messages]
                if ids != sorted(ids, reverse=True):
                    drain.unordered_pages += 1
                walk.pages += 1
                fresh = [m for m in page.messages if m.id > walk.cursor]
                if walk.first_id_after_start is None:
                    walk.first_id_after_start = min(m.id for m in fresh)
                for message in fresh:
                    walk.messages += 1
                    walk.seen.append((message.id, message.created_at))
                    which = drain.bucket(message.created_at)
                    if which == "overnight":
                        walk.overnight += 1
                    elif which == "session":
                        walk.session += 1
                        if walk.symbol == drain.recount_symbol:
                            walk.session_ids.append(message.id)
                    else:
                        walk.after_close += 1
                walk.cursor = newest
                if more is False:
                    walk.front = max(walk.front, answer.at)
                    walk.behind = False
                else:
                    walk.front = max(walk.front, max(m.created_at for m in fresh))
                    walk.behind = True
                progress = True
    if progress:
        walk.no_progress = 0
        walk.benched_seq = None
        if walk.stalled_at is not None:
            walk.stalled_at = None
            walk.stalls[-1][1] = answer.at
            log_event("social_walk_resumed", STALL_RULE,
                      {"symbol": walk.symbol, "cursor": walk.cursor}, at=answer.at)
    else:
        # Benched at this poll's sequence number: select_walk skips the walk
        # until every other active walk has been polled after it.
        walk.benched_seq = seq
        if counted:
            walk.no_progress += 1
        if walk.no_progress >= STALL_AFTER and walk.stalled_at is None:
            walk.stalled_at = answer.at
            walk.behind = False
            walk.stalls.append([answer.at, None])
            log_event("social_walk_stalled", STALL_RULE,
                      {"symbol": walk.symbol, "cursor": walk.cursor, "count": walk.no_progress,
                       "answer": type(answer.error).__name__ if answer.error else "no progress page"},
                      at=answer.at)
    return progress


def observe(drain: Drain, now: datetime) -> None:
    """The milestones and the backlog after each poll."""
    active = drain.active()
    behind = sum(1 for w in active if w.behind)
    lag = now - min((w.front for w in active), default=now)
    if drain.caught_up_at is None and active and behind == 0:
        drain.caught_up_at = now
    if drain.passed_open_at is None and drain.all_past(drain.session_open):
        drain.passed_open_at = now
    if drain.passed_close_at is None and drain.all_past(drain.session_close):
        drain.passed_close_at = now
    in_session = (drain.session_open is not None and drain.session_close is not None
                  and drain.session_open <= now < drain.session_close)
    # Peaks are measured in the session only; a Saturday drain has no session
    # (session_open is None) and is measured throughout.
    if in_session or drain.session_open is None:
        if behind > drain.peak_behind:
            drain.peak_behind, drain.peak_behind_at = behind, now
        if lag > drain.peak_lag:
            drain.peak_lag, drain.peak_lag_at = lag, now
    if in_session and drain.passed_open_at is not None:
        drain.lag_after_open = max(drain.lag_after_open, lag)
    drain.lag_samples.append([iso(now), behind, int(lag.total_seconds())])


def drain_summary(run: Run, drain: Drain, client: StockTwits, extra: Mapping[str, Any]) -> dict[str, Any]:
    walks = drain.walks
    seen = [pair for w in walks for pair in w.seen]
    return {
        "phase": drain.phase,
        "started": iso(run.started),
        "now": iso(run.now()),
        "stopped_because": drain.stopped_because,
        "session_open": iso(drain.session_open),
        "session_close": iso(drain.session_close),
        "until": drain.until,
        "requests": client.requests,
        "requests_by_hour": dict(client.by_hour),
        "pages": sum(w.pages for w in walks),
        "empty_pages": sum(w.empty_pages for w in walks),
        "refused_pages": sum(w.refused_pages for w in walks),
        "refusals": drain.refusals,
        "caught_up_at": iso(drain.caught_up_at),
        "passed_open_at": iso(drain.passed_open_at),
        "passed_close_at": iso(drain.passed_close_at),
        "peak_behind": drain.peak_behind,
        "peak_behind_at": iso(drain.peak_behind_at),
        "peak_lag_seconds": int(drain.peak_lag.total_seconds()),
        "peak_lag_at": iso(drain.peak_lag_at),
        "lag_after_open_seconds": int(drain.lag_after_open.total_seconds()),
        "unordered_pages": drain.unordered_pages,
        "order": order_check(seen),
        "recount_symbol": drain.recount_symbol,
        "recount_session_ids": next((sorted(w.session_ids) for w in walks
                                     if w.symbol == drain.recount_symbol), []),
        "per_symbol": {w.symbol: w.tally() for w in walks},
        "lag_samples": drain.lag_samples,
        **extra,
    }


def snapshot_name(day: date) -> str:
    return f"drain_snapshot_{ymd(day)}.json"


def cursor_name(day: date, phase: str) -> str:
    return f"drain_cursor_{ymd(day)}_{phase}.json"


def summary_name(day: date, phase: str) -> str:
    return f"drain_summary_{ymd(day)}_{phase}.json"


def drain_window(phase: str, now: datetime) -> str | None:
    """Why ``now`` is the wrong moment for ``phase``, or ``None`` when it is right."""
    day = et_date(now)
    clock = now.astimezone(ET).time()
    if phase == "snapshot":
        if not is_session(day):
            return f"{day} is not an NYSE session"
        if not SNAPSHOT_START <= clock < SNAPSHOT_END:
            return "the snapshot is taken at the launcher's 18:05 ET stop (18:05-18:35)"
        return None
    if phase == "saturday":
        if day.weekday() != 5:
            return f"{day} is not a Saturday"
        if not is_session(day - timedelta(days=1)):
            return f"{day - timedelta(days=1)} (Friday) was not an NYSE session"
        if not SATURDAY_START <= clock < SATURDAY_STOP:
            return "the Saturday app runs 09:45-10:01 ET"
        return None
    if not is_session(day):
        return f"{day} is not an NYSE session"
    if not MORNING_START <= clock < MORNING_END:
        return "the drain starts at the launcher's 07:00 ET start (07:00-07:30)"
    gap = (day - previous_session(day)).days
    if phase == "weekday" and gap != 1:
        return f"the previous session is {gap} days back; that is the 'monday' phase's case"
    if phase == "monday" and (day.weekday() != 0 or gap != 3):
        return "the monday phase is a Monday after a Friday session"
    return None


def run_snapshot(run: Run, client: StockTwits) -> None:
    day = et_date(run.started)
    symbols: dict[str, Any] = {}
    for symbol in MARKETS_UNIVERSE:
        answer = client.get(symbol)
        if answer.page is None or not answer.page.messages:
            symbols[symbol] = {"error": answer.summary()}
            continue
        newest = max(answer.page.messages, key=lambda m: m.id)
        symbols[symbol] = {"newest_id": newest.id, "newest_created_at": iso(newest.created_at),
                           "polled_at": iso(answer.at)}
        save_scratch(snapshot_name(day), {"taken": iso(run.started), "symbols": symbols})
    path = save_scratch(snapshot_name(day), {"taken": iso(run.started), "finished": iso(run.now()),
                                             "symbols": symbols})
    ok = [s for s, v in symbols.items() if "newest_id" in v]
    times = [parse_iso(v["polled_at"]) for v in symbols.values() if "polled_at" in v]
    span = (f"{hhmm(min(t for t in times if t))}-{hhmm(max(t for t in times if t))}"
            if times else "none")
    run.result("2(i) snapshot", f"{len(ok)} of {len(MARKETS_UNIVERSE)} names' newest ids recorded "
               f"on {day}, {span}; failed: {sorted(set(symbols) - set(ok)) or 'none'}; file {path.name}")


def skip_reason(entry: Any) -> str:
    """Why a Markets name has no walk: the snapshot's recorded failure, or its absence."""
    if not isinstance(entry, dict):
        return "absent from the snapshot"
    error = entry.get("error")
    if isinstance(error, dict):
        return f"snapshot ask failed: {error.get('error') or 'status ' + str(error.get('status'))}"
    return "no usable id in the snapshot"


def stall_text(walks: Sequence[Walk], now: datetime) -> str:
    """Every stall this run and how long it lasted, so no figure silently covers a subset."""
    parts = []
    for w in walks:
        for start, end in w.stalls:
            assert start is not None
            until = end or now
            minutes = int((until - start).total_seconds() // 60)
            parts.append(f"{w.symbol} {hhmm(start)}-{hhmm(end) if end else 'end (still stalled)'} "
                         f"({minutes} min)")
    if not parts:
        return "stalled walks: none"
    return ("stalled walks: " + ", ".join(parts)
            + "; milestones and peaks cover only the walks not stalled at the time")


def walks_from(snapshot: Mapping[str, Any]) -> list[Walk]:
    """One walk per usable entry. Reads either file: a snapshot's ``newest_id`` and
    ``polled_at``, or a cursor file's ``cursor`` and ``front`` (which win when present).
    An entry without an integer cursor and a parseable time is skipped."""
    walks: list[Walk] = []
    for symbol, entry in sorted(snapshot.items()):
        cursor = entry.get("cursor", entry.get("newest_id"))
        front = parse_iso(entry.get("front", entry.get("polled_at")))
        if isinstance(cursor, int) and front is not None:
            start = entry.get("start_cursor", cursor)
            walk = Walk(symbol=symbol, start_cursor=start if isinstance(start, int) else cursor,
                        cursor=cursor, front=front, start_front=front)
            first = entry.get("first_id_after_start")
            walk.first_id_after_start = first if isinstance(first, int) else None
            walks.append(walk)
    return walks


def refusal_pause(drain: Drain, at: datetime) -> timedelta:
    """S5's job-wide refusal rule: 15 minutes; the third within an hour stops the
    job for the rest of that hour plus one, two hours at most.

    "That hour" is read as the hour that began at the first of the three, so a
    run refused from 14:05 resumes by 16:05 (the panel wording S5 quotes).
    """
    window = [t for t in drain.refusal_times if at - t < REFUSAL_WINDOW]
    if len(window) >= REFUSALS_TO_STOP:
        resume = min(window) + REFUSAL_WINDOW + REFUSAL_WINDOW
        return min(max(resume - at, REFUSAL_PAUSE), REFUSAL_LONG_PAUSE_MAX)
    return REFUSAL_PAUSE


def drive(run: Run, client: StockTwits, drain: Drain, write: Callable[..., None]) -> None:
    """Poll until the stop condition, writing the summary and cursor file after every poll."""
    seq = 0
    try:
        while True:
            now = run.now()
            if now >= drain.stop_at:
                drain.stopped_because = f"reached the stop time {hhmm(drain.stop_at)}"
                break
            # The Saturday drain has no session to pass; only its stop time ends it.
            target = drain.session_open if drain.until == "open" else drain.session_close
            if drain.phase != "saturday" and drain.all_past(target):
                drain.stopped_because = f"every walk passed the {drain.until}"
                break
            walk = select_walk(drain.walks, now)
            if walk is None:
                stalled = [w for w in drain.walks if w.stalled_at is not None and w.dropped is None]
                if not stalled:
                    drain.stopped_because = "every walk was dropped (404 Symbol not found)"
                    break
                # Every live walk is stalled and none is due its hourly poll yet.
                due = min(w.last_polled or now for w in stalled) + STALLED_POLL_EVERY
                run.clock.sleep((min(due, drain.stop_at) - now).total_seconds())
                continue
            interval = drain.interval(now)
            # A request whose turn falls after the stop is not sent: the
            # Saturday app is gone by then. Sleep to the stop and look again.
            if client.due(interval) >= drain.stop_at:
                run.clock.sleep((drain.stop_at - now).total_seconds())
                continue
            answer = client.get(walk.symbol, {"since": str(walk.cursor)}, interval=interval)
            seq += 1
            apply_answer(drain, walk, answer, seq)
            observe(drain, answer.at)
            write()
            if isinstance(answer.error, Refused):
                # Capped at the stop, like the stalled sleep above: the final
                # write and the RESULT lines are due then, not two hours later.
                pause_until = min(answer.at + refusal_pause(drain, answer.at), drain.stop_at)
                run.clock.sleep((pause_until - run.now()).total_seconds())
    except KeyboardInterrupt:
        drain.stopped_because = "interrupted by the operator"
    write(final=True)


def run_drain(run: Run, client: StockTwits, phase: str, args: argparse.Namespace) -> None:
    today = et_date(run.started)
    if phase == "snapshot":
        run_snapshot(run, client)
        return

    snap_day = date.fromisoformat(args.snapshot) if args.snapshot else (
        today - timedelta(days=1) if phase == "saturday" else previous_session(today))
    snapshot = load_scratch(snapshot_name(snap_day))
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get("symbols"), dict):
        refuse(INPUT_RULE, {"item": run.item, "phase": phase,
                            "snapshot": str(SCRATCH / snapshot_name(snap_day))},
               at=run.now(), exit_code=EXIT_NO_INPUT)
    snap_symbols: dict[str, Any] = snapshot["symbols"]

    saturday_state: dict[str, Any] | None = None
    if phase == "monday":
        saturday = load_scratch(cursor_name(today - timedelta(days=2), "saturday"))
        if isinstance(saturday, dict) and isinstance(saturday.get("symbols"), dict):
            saturday_state = saturday
    source = saturday_state["symbols"] if saturday_state is not None else snap_symbols
    walks = walks_from(source)
    if not walks:
        refuse(INPUT_RULE, {"item": run.item, "phase": phase, "walks": 0},
               at=run.now(), exit_code=EXIT_NO_INPUT)
    walked = {w.symbol for w in walks}
    skipped = {s: skip_reason(snap_symbols.get(s)) for s in MARKETS_UNIVERSE if s not in walked}

    if phase == "saturday":
        session_day = next_session(today)
        stop_at = at_et(today, SATURDAY_STOP)
        if run.clock_ignored:
            stop_at = run.started + (at_et(today, SATURDAY_STOP) - at_et(today, SATURDAY_START))
        s_open = s_close = None
    else:
        session_day = today if is_session(today) else next_session(today)
        s_open, s_close = nyse_session_open(session_day), nyse_session_close(session_day)
        assert s_open is not None and s_close is not None
        stop_at = (s_open if args.until == "open" else s_close) + DRAIN_OVERRUN
    prev_close = nyse_session_close(previous_session(session_day))
    open_for_fast = nyse_session_open(session_day)
    assert prev_close is not None and open_for_fast is not None
    fast_from = prev_close + (open_for_fast - prev_close) * FAST_FRACTION
    drain = Drain(phase=phase, session_open=s_open, session_close=s_close, fast_from=fast_from,
                  stop_at=stop_at, until="stop" if phase == "saturday" else args.until,
                  recount_symbol=args.recount_symbol, walks=walks)

    extra: dict[str, Any] = {"snapshot_day": str(snap_day), "session_day": str(session_day),
                             "fast_from": iso(fast_from),
                             # A snapshot that never wrote ``finished`` was cut off
                             # mid-way: its later names are absent, not quiet.
                             "snapshot_finished": isinstance(snapshot.get("finished"), str),
                             "walked": sorted(walked), "skipped": skipped}
    if phase == "monday":
        extra["saturday_ran"] = saturday_state is not None
        if saturday_state is not None:
            # From Saturday's cursor file, the file the walk's fronts came from,
            # so the two cannot disagree (the summary is written less often).
            counts = [v.get("overnight") for v in saturday_state["symbols"].values()
                      if isinstance(v, dict)]
            if counts and all(isinstance(c, int) for c in counts):
                extra["saturday_overnight"] = sum(counts)
        extra["old_id_ask"] = ask_old_id(run, client, args.old_id_symbol, snap_symbols,
                                          saturday_state)

    writes = Counter[str]()

    def write(final: bool = False) -> None:
        # The cursor file after every poll, so a killed run resumes nothing
        # wrongly and loses at most one page; the summary, which carries
        # every lag sample, every SUMMARY_EVERY polls and at the end.
        save_scratch(cursor_name(today, phase), {"phase": phase, "now": iso(run.now()),
                                                 "symbols": {w.symbol: w.state() for w in walks}})
        writes["polls"] += 1
        if final or writes["polls"] % SUMMARY_EVERY == 0:
            save_scratch(summary_name(today, phase), drain_summary(run, drain, client, extra))

    say(f"stocktwits-drain {phase}: {len(walks)} walks from {snap_day}'s snapshot"
        + (" via Saturday's cursors" if saturday_state is not None else "")
        + f"; stops at {hhmm(stop_at)} or when every walk passes the {drain.until}")
    drive(run, client, drain, write)
    report_drain(run, drain, client, extra)


def ask_old_id(run: Run, client: StockTwits, symbol: str, snapshot: Mapping[str, Any],
               saturday: Mapping[str, Any] | None) -> dict[str, Any]:
    """Item 2 (iii)'s one ask: Friday 18:05's id, sent on Monday morning (*Not verified* 7)."""
    entry = snapshot.get(symbol, {})
    old_id = entry.get("newest_id")
    if not isinstance(old_id, int):
        return {"symbol": symbol, "skipped": "no Friday id for this symbol"}
    answer = client.get(symbol, {"since": str(old_id)})
    out = {"symbol": symbol, "since": old_id, **answer.summary()}
    polled = parse_iso(entry.get("polled_at"))
    out["age_hours"] = None if polled is None else round((answer.at - polled).total_seconds() / 3600, 1)
    expected = None
    if saturday is not None:
        expected = saturday["symbols"].get(symbol, {}).get("first_id_after_start")
    first = min(answer.ids, default=None)
    out["first_id"] = first
    out["expected_first_id"] = expected
    out["follows"] = (None if expected is None or first is None else first == expected)
    out["ascending_ok"] = answer.ids == sorted(answer.ids, reverse=True)
    return out


def report_drain(run: Run, drain: Drain, client: StockTwits, extra: Mapping[str, Any]) -> None:
    walks = drain.walks
    pages = sum(w.pages for w in walks)
    empty = sum(w.empty_pages for w in walks)
    now = run.now()
    stalls = stall_text(walks, now)
    skipped = extra.get("skipped") or {}
    dropped = {w.symbol: w.dropped for w in walks if w.dropped}
    coverage = (f"walked {len(walks)} of {len(MARKETS_UNIVERSE)}"
                + (f" (skipped: {skipped})" if skipped else "")
                + (f"; dropped: {dropped}" if dropped else ""))
    if not extra.get("snapshot_finished"):
        coverage = f"[SNAPSHOT UNFINISHED: it never wrote 'finished'] {coverage}"
    base = (f"{coverage}; {client.requests} requests, {pages} pages, {empty} empty, "
            f"{sum(w.refused_pages for w in walks)} refused, {drain.refusals} vendor refusals; "
            f"stopped: {drain.stopped_because}; {stalls}")
    overnight = {w.symbol: w.overnight for w in walks}
    if drain.phase == "saturday":
        fronts = {w.symbol: hhmm(w.front) for w in walks}
        behind = [w.symbol for w in walks if w.behind]
        run.result("2(iii) saturday [NV4, S5 Saturday drain]",
                   f"start {hhmm(run.started)}: {base}; still behind {len(behind)} {behind}; "
                   f"messages {sum(overnight.values())}; fronts {fronts}")
        return
    label = "2(ii) weekday [NV4, S5 weekday row]"
    if drain.phase == "monday":
        row = "ordinary week" if extra.get("saturday_ran") else "no Saturday run"
        label = f"2(iii) monday [NV4, S5 Monday row: {row}]"
    counted = sum(overnight.values())
    since = f"{extra.get('snapshot_day')} 18:05"
    if extra.get("saturday_ran"):
        # The walk resumed from Saturday's cursors, so this run counts only
        # what came after Saturday's fronts; Friday night is Saturday's count.
        starts = [w.start_front for w in walks]
        # Dated ends: a range can run from Friday evening into Saturday morning.
        start = (f"from Saturday's cursors (fronts {min(starts).astimezone(ET):%a %m-%d %H:%M:%S} "
                 f"to {max(starts).astimezone(ET):%a %m-%d %H:%M:%S} ET)")
        sat = extra.get("saturday_overnight")
        span = (f"overnight messages {counted} after Saturday's fronts; Saturday's drain counted "
                + (f"{sat} (from its cursor file, as the fronts are), so {counted + sat} since {since}"
                   if isinstance(sat, int)
                   else "an unknown number (its cursor file carries no counts)"))
    else:
        start = f"from {extra.get('snapshot_day')}'s 18:05 ids"
        span = f"overnight messages {counted} since {since}"
    run.result(label, f"start {hhmm(run.started)} {start}: {base}; "
               f"caught up {hhmm(drain.caught_up_at)}; passed the open {hhmm(drain.passed_open_at)}; "
               f"{span}, per name {overnight}")
    if drain.until == "close":
        kept = drain.passed_open_at is not None and drain.lag_after_open <= KEPT_UP_LAG
        run.result("2(iv) session [NV4]",
                   f"peak backlog in session {drain.peak_behind} walks behind at {hhmm(drain.peak_behind_at)}; "
                   f"peak lag {int(drain.peak_lag.total_seconds() // 60)} min at {hhmm(drain.peak_lag_at)}; "
                   f"largest lag after passing the open {int(drain.lag_after_open.total_seconds() // 60)} min; "
                   f"kept up (<= {int(KEPT_UP_LAG.total_seconds() // 60)} min): {'yes' if kept else 'no'}; "
                   f"passed the close {hhmm(drain.passed_close_at)}; session messages "
                   f"{ {w.symbol: w.session for w in walks} }; {coverage}; {stalls}")
    order = order_check([pair for w in walks for pair in w.seen])
    run.result("2 order [NV3]", f"{order['messages']} messages walked, {order['inversions']} id/time "
               f"inversions, {drain.unordered_pages} pages not newest-first; {coverage}; {stalls}")
    ask = extra.get("old_id_ask")
    if isinstance(ask, dict):
        run.result("2(iii) old id [NV7]",
                   f"{ask.get('symbol')} since={ask.get('since')} (age {ask.get('age_hours')} h): "
                   f"status {ask.get('status')} {ask.get('error', '')} count {ask.get('count')} "
                   f"cursor {ask.get('cursor')}; first id {ask.get('first_id')} follows Saturday's "
                   f"first {ask.get('expected_first_id')}: {ask.get('follows')}")


# --------------------------------------------------------------------------
# Item 3: the plain stream against filter=all
# --------------------------------------------------------------------------


def compare_pair(plain: Answer, everything: Answer) -> dict[str, Any]:
    """Within the id range both pages cover, which ids each one lacks."""
    a, b = set(plain.ids), set(everything.ids)
    out: dict[str, Any] = {"plain": plain.summary(), "filter_all": everything.summary()}
    if a and b:
        low, high = max(min(a), min(b)), min(max(a), max(b))
        in_a = {i for i in a if low <= i <= high}
        in_b = {i for i in b if low <= i <= high}
        out.update(common_range=[low, high], plain_only=sorted(in_a - in_b),
                   all_only=sorted(in_b - in_a), identical=in_a == in_b)
    else:
        out["identical"] = None
    return out


def run_filter(run: Run, client: StockTwits) -> None:
    stamp = ymd(et_date(run.started))
    refuse_existing(run, [("stocktwits", f"p9_filter_{s.lower()}_{p}_{stamp}")
                          for s in FILTER_SYMBOLS for p in ("plain", "all")])
    pairs: dict[str, Any] = {}
    for symbol in FILTER_SYMBOLS:
        plain = client.get(symbol)
        everything = client.get(symbol, {"filter": "all"})
        for answer, tag in ((plain, "plain"), (everything, "all")):
            save_fixture(run, "stocktwits", f"p9_filter_{symbol.lower()}_{tag}_{stamp}",
                         recording_envelope(answer, "Recorded by scripts/probe_phase3_step9.py "
                                            "stocktwits-filter (U0 item 3), redacted per S15."))
        pairs[symbol] = compare_pair(plain, everything)
        p = pairs[symbol]
        run.result(f"3 {symbol} [NV2]",
                   f"plain {p['plain'].get('count')} ids, filter=all {p['filter_all'].get('count')}; "
                   f"in the common range plain-only {len(p.get('plain_only', []))}, "
                   f"all-only {len(p.get('all_only', []))}; identical: {p['identical']}")
    save_scratch(f"filter_{stamp}.json", pairs)
    verdicts = {s: pairs[s]["identical"] for s in FILTER_SYMBOLS}
    run.result("3 verdict [NV2]", f"plain == filter=all in each pair's common range: {verdicts}")


# --------------------------------------------------------------------------
# Item 4: the backward recount
# --------------------------------------------------------------------------


def forward_cut_short(tally: Mapping[str, Any], close: datetime) -> str:
    """Why the drain's forward count for one name may be short of its session, or ''."""
    reasons = []
    stalls = tally.get("stalls") or []
    if stalls:
        reasons.append("stalled " + ", ".join(
            f"{hhmm(parse_iso(a))}-{hhmm(parse_iso(b)) if b else 'end'}" for a, b in stalls))
    front = parse_iso(tally.get("front"))
    if front is None or front < close:
        reasons.append(f"its walk ended at {hhmm(front)}, before the close")
    return "; ".join(reasons)


def run_recount(run: Run, client: StockTwits, args: argparse.Namespace) -> None:
    day = date.fromisoformat(args.date) if args.date else et_date(run.started)
    summary = load_scratch(summary_name(day, "weekday")) or load_scratch(summary_name(day, "monday"))
    if not isinstance(summary, dict) or not summary.get("passed_close_at"):
        refuse(INPUT_RULE, {"item": run.item, "day": str(day),
                            "needs": "a weekday or monday drain summary that passed the close"},
               at=run.now(), exit_code=EXIT_NO_INPUT)
    symbol = str(summary.get("recount_symbol") or RECOUNT_DEFAULT)
    tally = summary["per_symbol"].get(symbol, {})
    forward = tally.get("session")
    forward_ids = set(summary.get("recount_session_ids") or [])
    s_open, s_close = nyse_session_open(day), nyse_session_close(day)
    assert s_open is not None and s_close is not None

    seen: dict[int, datetime] = {}
    overlaps = 0
    pages = 0
    previous_oldest: int | None = None
    params: dict[str, str] = {}
    reached = False
    for _ in range(RECOUNT_MAX_PAGES):
        answer = client.get(symbol, params)
        if answer.page is None:
            break
        pages += 1
        messages = answer.page.messages
        if not messages:
            reached = True
            break
        if previous_oldest is not None and max(m.id for m in messages) >= previous_oldest:
            overlaps += 1
        for m in messages:
            seen[m.id] = m.created_at
        previous_oldest = min(m.id for m in messages)
        if min(m.created_at for m in messages) < s_open:
            reached = True
            break
        params = {"max": str(previous_oldest)}
    backward = {i for i, t in seen.items() if s_open <= t < s_close}
    order = order_check(seen.items())
    cut_short = forward_cut_short(tally, s_close)
    result = {"day": str(day), "symbol": symbol, "pages": pages, "reached_open": reached,
              "backward_count": len(backward), "forward_count": forward,
              "missing_backward": sorted(forward_ids - backward)[:50],
              "missing_forward": sorted(backward - forward_ids)[:50],
              "page_overlaps": overlaps, "order": order, "forward_cut_short": cut_short}
    save_scratch(f"recount_{ymd(day)}_{symbol}.json", result)
    run.result(f"4 recount {symbol} [item 2 count]",
               f"{day}: backward max walk {len(backward)} session messages over {pages} pages "
               f"(reached the open: {reached}); forward walk {forward}"
               f"{' [CUT SHORT: ' + cut_short + ']' if cut_short else ''}; "
               f"equal: {len(backward) == forward}; "
               f"ids only forward {len(forward_ids - backward)}, only backward {len(backward - forward_ids)}")
    run.result("4 order [NV3]", f"{order['messages']} messages, {order['inversions']} id/time inversions, "
               f"{overlaps} pages overlapping the previous one")


# --------------------------------------------------------------------------
# Item 5: the empty page
# --------------------------------------------------------------------------


def empty_shape(answer: Answer) -> dict[str, Any]:
    """The full response shape: status, content type, messages, every cursor field present or absent."""
    payload = answer.recording.get("payload")
    shape: dict[str, Any] = {"status": answer.recording.get("status_code"),
                             "content_type": answer.recording.get("content_type")}
    if isinstance(payload, dict):
        messages = payload.get("messages", "<absent>")
        shape["messages"] = (f"list of {len(messages)}" if isinstance(messages, list) else messages)
        cursor = payload.get("cursor", "<absent>")
        if isinstance(cursor, dict):
            shape["cursor"] = {k: (cursor[k] if k in cursor else "<absent>") for k in ("more", "since", "max")}
            shape["cursor_extra_keys"] = sorted(set(cursor) - {"more", "since", "max"})
        else:
            shape["cursor"] = cursor
    else:
        shape["payload"] = payload if payload is not None else answer.recording.get("payload_note")
    shape["u1_reads_it_as"] = (type(answer.error).__name__ if answer.error is not None
                               else "StreamPage")
    return shape


#: Item 5 records a decode-rejected answer only below this status: a 2xx or
#: 3xx is a steady shape (NV10 names a non-200 status as one it may find),
#: while a 4xx or 5xx is likelier a transient fault than the empty page's shape.
SHAPE_STATUS_BELOW: Final = 400


def is_decode_rejected_shape(answer: Answer) -> bool:
    """A 2xx or 3xx answer U1's decode rejects (not a refusal): item 5 records it."""
    status = answer.recording.get("status_code")
    return (answer.error is not None and not isinstance(answer.error, (Refused, TransportFailed))
            and isinstance(status, int) and status < SHAPE_STATUS_BELOW)


def run_empty(run: Run, client: StockTwits) -> None:
    names = {"own": "p9_empty_page_hd_own_id", "spy": "p9_empty_page_hd_spy_id"}
    #: A 2xx or 3xx answer U1's decode rejects (a malformed 200, a 204, a 304)
    #: is NV10's most useful case: it is recorded, under a name that says it
    #: failed the decode. A 4xx or 5xx that is not a refusal is asked again
    #: and recorded nowhere (see :func:`is_decode_rejected_shape`).
    shape_names = {"own": "p9_empty_page_hd_shape_own_id", "spy": "p9_empty_page_hd_shape_spy_id"}
    refuse_existing(run, [("stocktwits", n) for n in (*names.values(), *shape_names.values())])
    attempts: dict[str, list[dict[str, Any]]] = {"own": [], "spy": []}
    for case in ("own", "spy"):
        donor = "HD" if case == "own" else "SPY"
        final: Answer | None = None
        for _ in range(EMPTY_ATTEMPTS):
            head = client.get(donor)
            if head.page is None or not head.page.messages:
                attempts[case].append({"donor": head.summary()})
                continue
            since = max(head.ids)
            answer = client.get("HD", {"since": str(since)})
            attempts[case].append({"donor_newest_id": since, **answer.summary()})
            final = answer
            # The finding is an empty page, or a 2xx/3xx that U1's decode
            # rejects (the spec's U0 status); stop on those, and on a refusal
            # rather than ask again. Anything else -- a message arrived in
            # between, the network failed, a 4xx/5xx that is not a refusal (a
            # 503, a non-JSON 404, a 404 for HD) -- is asked again, and
            # recorded nowhere: a transient 503 must not become committed evidence.
            if (answer.page is not None and not answer.page.messages) \
                    or is_decode_rejected_shape(answer) or isinstance(answer.error, Refused):
                break
        if final is None:
            run.result(f"5 {case} [NV10]", f"FAILED: no donor id from {donor} in "
                       f"{len(attempts[case])} attempt(s); nothing recorded")
            continue
        shape = empty_shape(final)
        provenance = (f"Recorded by scripts/probe_phase3_step9.py stocktwits-empty (U0 item 5): "
                      f"HD with since = the newest id on {donor}'s stream a moment earlier. "
                      "Redacted per S15.")
        if is_decode_rejected_shape(final):
            assert final.error is not None
            reason = str(final.error)
            save_fixture(run, "stocktwits", shape_names[case], recording_envelope(
                final, provenance + " U1's decode REJECTED this answer; see u1_error.",
                shape=shape, u1_error=reason, attempts=len(attempts[case])))
            run.result(f"5 {case} [NV10]", f"HD since {donor}'s newest: the answer is not one U1 "
                       f"reads; U1 REJECTED it ({type(final.error).__name__}: {reason}); shape "
                       f"{shape}; recorded as {shape_names[case]}.json")
            continue
        # Only an actually empty page goes under the empty-page name: a page
        # with messages, a refusal or no answer would be a false recording.
        if final.page is None or final.page.messages:
            u1 = ("" if final.error is None
                  else f" (U1: {type(final.error).__name__}: {final.error})")
            run.result(f"5 {case} [NV10]", f"FAILED to get an empty page: HD since {donor}'s "
                       f"newest, {len(attempts[case])} attempt(s); the last answer was {shape}{u1}; "
                       f"nothing written to {names[case]}.json")
            continue
        save_fixture(run, "stocktwits", names[case], recording_envelope(
            final, provenance, shape=shape, attempts=len(attempts[case])))
        run.result(f"5 {case} [NV10]", f"HD since {donor}'s newest ({len(attempts[case])} attempt(s)): "
                   f"empty page; shape {shape}")
    save_scratch(f"empty_{ymd(et_date(run.started))}.json", attempts)


# --------------------------------------------------------------------------
# Item 6: old cursors
# --------------------------------------------------------------------------


def pick_aged(walked: Sequence[tuple[int, datetime]], now: datetime) -> dict[float, tuple[int, datetime] | None]:
    """For each age, the newest walked message created at or before ``now - age``."""
    picks: dict[float, tuple[int, datetime] | None] = {}
    for days in OLD_CURSOR_AGES_DAYS:
        limit = now - timedelta(days=days)
        older = [pair for pair in walked if pair[1] <= limit]
        picks[days] = max(older) if older else None
    return picks


def run_old_cursor(run: Run, client: StockTwits) -> None:
    stamp = ymd(et_date(run.started))
    name = f"p9_old_cursor_hd_{stamp}"
    refuse_existing(run, [("stocktwits", name)])
    symbol = OLD_CURSOR_SYMBOL
    walked: dict[int, datetime] = {}
    params: dict[str, str] = {}
    oldest_needed = run.now() - timedelta(days=max(OLD_CURSOR_AGES_DAYS))
    pages = 0
    for _ in range(OLD_CURSOR_MAX_PAGES):
        answer = client.get(symbol, params)
        if answer.page is None or not answer.page.messages:
            break
        pages += 1
        for m in answer.page.messages:
            walked[m.id] = m.created_at
        oldest = min(answer.page.messages, key=lambda m: m.id)
        if oldest.created_at <= oldest_needed:
            break
        params = {"max": str(oldest.id)}
    walk_time = run.now()
    ordered = sorted(walked.items())
    picks = pick_aged(ordered, walk_time)
    ages: dict[str, Any] = {}
    for days, pick in picks.items():
        if pick is None:
            ages[str(days)] = {"reached": False}
            run.result(f"6 {days}d [NV7]", f"the {pages}-page walk did not reach an id {days} days old")
            continue
        cursor_id, created = pick
        newer = [i for i, _ in ordered if i > cursor_id]
        answer = client.get(symbol, {"since": str(cursor_id)})
        first = min(answer.ids, default=None)
        expected_first = newer[0] if newer else None
        more = None if answer.page is None else answer.page.cursor.more
        # A page holds 30 messages: more than 30 newer ones should leave
        # ``more`` true, 30 or fewer should not.
        sensible = None
        if answer.page is not None:
            sensible = (more is True) if len(newer) > 30 else (more is not True)
        row = {"cursor_id": cursor_id, "cursor_created_at": iso(created),
               "age_hours": round((answer.at - created).total_seconds() / 3600, 1),
               "newer_in_walk": len(newer), **answer.summary(), "first_id": first,
               "expected_first_id": expected_first,
               "follows": None if first is None else first == expected_first,
               "newest_first": answer.ids == sorted(answer.ids, reverse=True),
               "sensible_more": sensible}
        ages[str(days)] = row
        run.result(f"6 {days}d [NV7]",
                   f"since={cursor_id} ({row['age_hours']} h old): status {row['status']} "
                   f"{row.get('error', '')} count {row.get('count')} cursor {row.get('cursor')}; "
                   f"first id follows the cursor: {row['follows']}; more sensible: {sensible}")
    record = {"provenance": "Recorded by scripts/probe_phase3_step9.py stocktwits-old-cursor "
                            "(U0 item 6): ids, times and cursor fields only (S15).",
              "recorded_at": iso(walk_time), "symbol": symbol, "walk_pages": pages,
              "walked_messages": len(ordered),
              "walked_oldest": iso(ordered[0][1]) if ordered else None, "ages": ages}
    save_fixture(run, "stocktwits", name, record)


# --------------------------------------------------------------------------
# Entry point
# --------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("item", choices=ITEMS)
    parser.add_argument("phase", nargs="?", choices=DRAIN_PHASES,
                        help="stocktwits-drain only: snapshot | weekday | saturday | monday")
    parser.add_argument("--overwrite", action="store_true",
                        help="replace existing tests/fixtures/*/p9_*.json (refused by default)")
    parser.add_argument("--ignore-clock", action="store_true",
                        help="run outside the item's window; every RESULT line says so")
    parser.add_argument("--u4-merged", action="store_true",
                        help="treat U4 as merged: StockTwits items refuse while the app answers")
    parser.add_argument("--database", help="finnhub: the SQLite file to read the seed from (read-only)")
    parser.add_argument("--snapshot", help="drain: the snapshot's ET date (YYYY-MM-DD), if not the default")
    parser.add_argument("--until", choices=("open", "close"), default="close",
                        help="weekday/monday drain: stop once every walk passes the open or the close")
    parser.add_argument("--recount-symbol", default=RECOUNT_DEFAULT,
                        help="drain: the name whose session ids item 4 recounts (RDDT or AAPL)")
    parser.add_argument("--old-id-symbol", default=OLD_CURSOR_SYMBOL,
                        help="monday drain: the name asked once from Friday's id")
    parser.add_argument("--date", help="recount: the drain's ET date (YYYY-MM-DD), default today")
    args = parser.parse_args(argv)
    if args.item == "stocktwits-drain" and args.phase is None:
        parser.error("stocktwits-drain needs a phase: " + " | ".join(DRAIN_PHASES))
    if args.item != "stocktwits-drain" and args.phase is not None:
        parser.error("only stocktwits-drain takes a phase")

    clock = make_clock()
    run = Run(item=args.item if args.phase is None else f"{args.item} {args.phase}",
              clock=clock, started=clock.now(), overwrite=args.overwrite)
    if args.item == "finnhub":
        run.health_gate = True
    else:
        merged, where = (True, "--u4-merged") if args.u4_merged else u4_merged()
        run.health_gate = merged
        say(f"U4 merged: {merged} ({where}); "
            + ("refusing while the app answers" if merged else "may run beside the app"))
    run.require_app_stopped()

    if args.item == "stocktwits-drain":
        reason = drain_window(args.phase, run.started)
        if reason is not None:
            if not args.ignore_clock:
                refuse(CLOCK_RULE, {"item": run.item, "now_et": run.started.astimezone(ET)
                                    .isoformat(timespec="minutes"), "reason": reason},
                       at=run.started, exit_code=EXIT_CLOCK)
            run.clock_ignored = True
            say(f"--ignore-clock: {reason}")

    if args.item == "finnhub":
        run_finnhub(run, args)
    else:
        lock = acquire_lock(run)
        client = StockTwits(run, Pacer(clock))
        try:
            if args.item == "stocktwits-drain":
                run_drain(run, client, args.phase, args)
            elif args.item == "stocktwits-filter":
                run_filter(run, client)
            elif args.item == "stocktwits-recount":
                run_recount(run, client, args)
            elif args.item == "stocktwits-empty":
                run_empty(run, client)
            else:
                run_old_cursor(run, client)
        finally:
            client.close()
            release_lock(lock)
            run.results["requests"] = client.requests
    run.results["vendor_errors"] = run.vendor_errors
    stamp = run.started.astimezone(ET).strftime("%Y%m%dT%H%M")
    save_scratch(f"{args.item.replace('stocktwits-', 'st_')}"
                 f"{'_' + args.phase if args.phase else ''}_{stamp}.json", run.results)
    say(f"vendor errors: {run.vendor_errors}")
    return EXIT_VENDOR if run.vendor_errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
