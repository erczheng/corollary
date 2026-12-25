"""One full suite on this machine at a time.

``gate.py`` and a whole-suite ``run_tests.py`` hold this lock while they run.
Each fills every core and several GB of memory. Two at once slow each other
down (a median 252 s against 205 s alone) and have run the machine out of
memory: workers died with ``MemoryError``, and the red gates that followed
read as regressions (2026-12-20). 41 of the 106 gates recorded in the two
weeks to 2026-12-24 overlapped another.

**Where.** ``<git-common-dir>/corollary-gate/suite.lock``, the one directory
every worktree of this clone shares.

**A dead holder leaves nothing to clean up.** The lock is the operating
system's, on the open file, and is released when the holder exits, however it
exits. The file stays behind and means nothing by itself.

**Waiting.** A run that finds the lock taken waits up to
:data:`DEFAULT_WAIT_SECONDS`, or ``COROLLARY_SUITE_WAIT`` seconds, then gives
up with :class:`SuiteBusy`. Agents run these scripts in a shell call that ends
at ten minutes and a loaded gate takes about seven, so a much longer wait
would leave no time for the run itself. The scripts exit :data:`BUSY`: nothing ran,
so it is no verdict on the tree, and the answer is to run the command again.

**Inside a run that holds it.** Some tests start these scripts themselves. The
holder sets ``COROLLARY_SUITE_LOCK_HELD`` for its children, which then pass
straight through instead of waiting for their own parent.
"""

from __future__ import annotations

import datetime as dt
import errno
import json
import os
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

#: The scripts' exit code for "another run has the machine". Above pytest's
#: own codes (0 to 5) and gate.py's 6.
BUSY = 7

WAIT_ENV = "COROLLARY_SUITE_WAIT"
HELD_ENV = "COROLLARY_SUITE_LOCK_HELD"
DEFAULT_WAIT_SECONDS = 120.0
_POLL_SECONDS = 2.0

#: The locked byte sits far past the holder's note. Windows locks are
#: mandatory, so locking the note itself would stop a waiter reading it.
_LOCK_OFFSET = 1 << 20


class SuiteBusy(Exception):
    """Another run still held the lock when the wait ran out."""


def wait_seconds() -> float:
    """How long to wait for the lock, from ``COROLLARY_SUITE_WAIT``."""
    value = os.environ.get(WAIT_ENV, "")
    if not value:
        return DEFAULT_WAIT_SECONDS
    if value.isdigit():
        return float(value)
    raise ValueError(f"{WAIT_ENV}={value!r}: expected a whole number of seconds")


def lock_path(cwd: Path) -> Path | None:
    """The lock shared by every worktree of ``cwd``'s clone; None outside a repo."""
    found = subprocess.run(
        ["git", "rev-parse", "--git-common-dir"],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if found.returncode != 0:
        return None
    return (cwd / found.stdout.strip()).resolve() / "corollary-gate" / "suite.lock"


def _try_lock(fd: int) -> bool:
    """Take the operating system's lock on ``fd`` without waiting for it."""
    try:
        if sys.platform == "win32":
            import msvcrt

            os.lseek(fd, _LOCK_OFFSET, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        if exc.errno in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
            return False
        raise
    return True


def _write_holder(fd: int, what: str, cwd: Path) -> None:
    note = {
        "what": what,
        "where": str(cwd),
        "pid": os.getpid(),
        "since": dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    os.ftruncate(fd, 0)
    os.lseek(fd, 0, os.SEEK_SET)
    os.write(fd, json.dumps(note).encode())


def _describe_holder(path: Path) -> str:
    try:
        note = json.loads(path.read_text(encoding="utf-8"))
        return f"{note['what']} in {note['where']} (pid {note['pid']}, since {note['since']})"
    except (OSError, ValueError, KeyError, TypeError):
        # Read in the instant before the holder wrote its note.
        return "another run"


@contextmanager
def held(
    cwd: Path,
    what: str,
    *,
    say: Callable[[str], None],
    sleep: Callable[[float], None] = time.sleep,
) -> Iterator[bool]:
    """Hold the machine's suite lock; yields whether it had to wait.

    Raises :class:`SuiteBusy`, naming the holder, when the wait runs out.
    """
    limit = wait_seconds()
    path = None if os.environ.get(HELD_ENV) else lock_path(cwd)
    if path is None:
        yield False
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_RDWR | os.O_CREAT)
    except OSError as exc:
        # The lock saves time and memory; it proves nothing about the tree. A
        # crash here would exit 1, which reads as a red one.
        say(f"running without the lock, which could not be opened: {exc}")
        yield False
        return
    try:
        waited = 0.0
        while not _try_lock(fd):
            holder = _describe_holder(path)
            if waited >= limit:
                raise SuiteBusy(f"{holder} still has the machine after {waited:.0f} s")
            if waited == 0:
                say(f"waiting up to {limit:.0f} s for {holder}")
            sleep(_POLL_SECONDS)
            waited += _POLL_SECONDS
        _write_holder(fd, what, cwd)
        os.environ[HELD_ENV] = str(os.getpid())
        try:
            yield waited > 0
        finally:
            os.environ.pop(HELD_ENV, None)
    finally:
        os.close(fd)  # which releases the lock
