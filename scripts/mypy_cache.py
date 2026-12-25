"""Give a worktree with no mypy cache a copy of the newest one another worktree has.

From the repo root::

    uv run python scripts/mypy_cache.py

A new worktree's first ``mypy corollary`` builds its cache from nothing: 73 s
on the dev machine, against 2 s with a copied one (2026-12-25). The gate calls
:func:`seed` before it starts mypy; run the script before a first mypy by hand.

**A copied entry must not hide an error.** mypy believes an entry without
reading the file when its path, size and time (in whole seconds) all match, and
the paths of our modules are relative, so they match in every worktree. Two
worktrees made in the same second could then share an entry for different code.
So an entry for one of our modules is dropped unless the file is the same in
both worktrees and hasn't changed since mypy wrote the entry. A library's path
is absolute, so it differs here and mypy compares the content itself.

The copy goes through SQLite's own backup, because a mypy may be writing the
cache being read and a plain file copy could catch it halfway. A cache that
can't be read is passed over for the next newest. Nothing here can fail a gate:
the worst case is a first run that takes as long as it does now.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

CACHE = ".mypy_cache"


def other_worktrees(root: Path) -> list[Path]:
    """Every other checkout of this clone, the main one included."""
    result = subprocess.run(
        ["git", "worktree", "list", "--porcelain"], cwd=root, capture_output=True, check=False
    )
    lines = result.stdout.decode("utf-8", errors="replace").splitlines()
    paths = [Path(line.removeprefix("worktree ")) for line in lines if line.startswith("worktree ")]
    return [path for path in paths if path.resolve() != root.resolve()]


def databases(root: Path) -> list[Path]:
    """``root``'s cache files: ``.mypy_cache/<python version>/cache.<n>.db``."""
    return sorted((root / CACHE).glob("*/cache*.db"))


def newest_first(roots: list[Path]) -> list[Path]:
    """The ``roots`` that have a cache, the most recently written first."""
    written: dict[Path, float] = {}
    for root in roots:
        with contextlib.suppress(OSError):  # deleted since git listed it
            written[root] = max((file.stat().st_mtime for file in databases(root)), default=0.0)
    return sorted((root for root in written if written[root]), key=lambda root: -written[root])


def _copy(source: Path, target: Path) -> None:
    with (
        contextlib.closing(sqlite3.connect(f"{source.resolve().as_uri()}?mode=ro", uri=True)) as old,
        contextlib.closing(sqlite3.connect(target)) as new,
    ):
        old.backup(new)


def _is_proven(entry: str, written: float, source: Path, root: Path) -> bool:
    """Whether ``entry`` (``corollary/wire.meta.ff``), from ``source``, is true of ``root``'s file."""
    module = entry.split(".meta.")[0] + ".py"
    ours, theirs = root / module, source / module
    if not ours.is_file():
        return True  # a library's
    return (
        theirs.is_file()
        and theirs.stat().st_mtime < written
        and theirs.read_bytes() == ours.read_bytes()
    )


def _drop_unproven(copy: Path, source: Path, root: Path) -> None:
    with contextlib.closing(sqlite3.connect(copy)) as db:
        entries = db.execute("SELECT path, mtime FROM files2 WHERE path LIKE '%.meta.%'").fetchall()
        unproven = [(entry,) for entry, written in entries if not _is_proven(entry, written, source, root)]
        db.executemany("DELETE FROM files2 WHERE path = ?", unproven)
        db.commit()


def seed(root: Path) -> Path | None:
    """Copy a cache into ``root``. The worktree it came from, or None if nothing was copied."""
    if databases(root):
        return None
    for source in newest_first(other_worktrees(root)):
        # Built inside the ignored cache folder and moved into place whole, so
        # a mypy starting now sees either no cache or all of it.
        partial = root / CACHE / f"copying-{os.getpid()}"
        try:
            for file in databases(source):
                copy = partial / file.parent.name / file.name
                copy.parent.mkdir(parents=True, exist_ok=True)
                _copy(file, copy)
                _drop_unproven(copy, source, root)
            for version in sorted(partial.iterdir()):
                version.rename(root / CACHE / version.name)
            return source
        except (OSError, sqlite3.Error):
            continue
        finally:
            shutil.rmtree(partial, ignore_errors=True)
    return None


def main() -> int:
    source = seed(Path.cwd())
    print(f"mypy_cache: copied from {source}" if source else "mypy_cache: nothing copied")
    return 0


if __name__ == "__main__":
    sys.exit(main())
