"""scripts/mypy_cache.py: a new worktree starts from another's mypy cache.

What could go wrong is a copy that breaks the next mypy or hides an error from
it, so these pin when it copies, what it leaves alone or out, and what it does
with a cache it can't read. One runs the real mypy, whose format this relies on.
"""

from __future__ import annotations

import contextlib
import importlib.util
import os
import sqlite3
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "mypy_cache.py"


@pytest.fixture()
def mc(monkeypatch: pytest.MonkeyPatch) -> Iterator[ModuleType]:
    spec = importlib.util.spec_from_file_location("mypy_cache", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "mypy_cache", module)
    spec.loader.exec_module(module)
    yield module


@pytest.fixture()
def trees(mc: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Path]:
    """Three worktrees of one clone. ``new`` is the one being given a cache."""
    roots = {name: tmp_path / name for name in ("new", "older", "newer")}
    for root in roots.values():
        root.mkdir()
    monkeypatch.setattr(mc, "other_worktrees", lambda root: [r for r in roots.values() if r != root])
    return roots


def _write_cache(root: Path, says: str, *, at: int) -> Path:
    folder = root / ".mypy_cache" / "3.12"
    folder.mkdir(parents=True, exist_ok=True)
    for shard in ("cache.0.db", "cache.1.db"):
        with contextlib.closing(sqlite3.connect(folder / shard)) as db:
            db.execute("CREATE TABLE IF NOT EXISTS files2 (path TEXT, mtime REAL, data TEXT)")
            db.execute("INSERT INTO files2 VALUES ('m.meta.json', ?, ?)", (at, says))
            db.commit()
        os.utime(folder / shard, (at, at))
    return folder


def _says(root: Path) -> list[str]:
    found = []
    for file in sorted((root / ".mypy_cache" / "3.12").glob("cache.*.db")):
        with contextlib.closing(sqlite3.connect(file)) as db:
            found += [row[0] for row in db.execute("SELECT data FROM files2")]
    return found


def test_a_worktree_with_no_cache_gets_the_newest_one(mc: ModuleType, trees: dict[str, Path]) -> None:
    _write_cache(trees["older"], "older", at=1_000)
    _write_cache(trees["newer"], "newer", at=2_000)
    assert mc.seed(trees["new"]) == trees["newer"]
    assert _says(trees["new"]) == ["newer", "newer"]
    assert [path.name for path in (trees["new"] / ".mypy_cache").iterdir()] == ["3.12"]


def test_a_worktree_with_a_cache_keeps_it(mc: ModuleType, trees: dict[str, Path]) -> None:
    _write_cache(trees["new"], "mine", at=1_000)
    _write_cache(trees["newer"], "newer", at=2_000)
    assert mc.seed(trees["new"]) is None
    assert _says(trees["new"]) == ["mine", "mine"]


def test_with_no_cache_anywhere_nothing_is_made(mc: ModuleType, trees: dict[str, Path]) -> None:
    assert mc.seed(trees["new"]) is None
    assert not (trees["new"] / ".mypy_cache").exists()


def test_a_cache_that_cannot_be_read_is_passed_over(mc: ModuleType, trees: dict[str, Path]) -> None:
    _write_cache(trees["older"], "older", at=1_000)
    broken = _write_cache(trees["newer"], "newer", at=2_000) / "cache.1.db"
    broken.write_bytes(b"not a database, " * 64)
    assert mc.seed(trees["new"]) == trees["older"]
    assert _says(trees["new"]) == ["older", "older"]

    broken = trees["older"] / ".mypy_cache" / "3.12" / "cache.0.db"
    broken.write_bytes(b"not a database, " * 64)
    fresh = trees["new"].parent / "fresh"
    fresh.mkdir()
    trees["new"].rename(trees["new"].parent / "gone")
    assert mc.seed(fresh) is None
    assert list((fresh / ".mypy_cache").iterdir()) == []


def test_a_cache_being_written_is_copied_as_last_committed(mc: ModuleType, trees: dict[str, Path]) -> None:
    folder = _write_cache(trees["newer"], "committed", at=2_000)
    with contextlib.closing(sqlite3.connect(folder / "cache.0.db")) as writer:
        writer.execute("INSERT INTO files2 VALUES ('half.meta.json', 2000, 'half written')")
        assert mc.seed(trees["new"]) == trees["newer"]
        writer.rollback()
    assert _says(trees["new"]) == ["committed", "committed"]


def test_a_mypy_that_makes_its_own_cache_meanwhile_wins(
    mc: ModuleType, trees: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_cache(trees["newer"], "newer", at=2_000)
    copy = mc._copy

    def beside_a_mypy(source: Path, target: Path) -> None:
        if not mc.databases(trees["new"]):
            _write_cache(trees["new"], "its own", at=3_000)
        copy(source, target)

    monkeypatch.setattr(mc, "_copy", beside_a_mypy)
    assert mc.seed(trees["new"]) is None
    assert _says(trees["new"]) == ["its own", "its own"]


@pytest.mark.parametrize(
    ("ours", "theirs", "edited", "kept"),
    [
        ("x: int = 1", "x: int = 1", 1_000, True),
        ("x: str = 1", "x: int = 1", 1_000, False),  # other code
        ("x: int = 1", "x: int = 1", 3_000, False),  # edited since, so the entry may be for other code
        ("x: int = 1", None, 1_000, False),  # gone since
        (None, "x: int = 1", 1_000, True),  # not one of our modules
    ],
)
def test_only_entries_that_are_true_here_are_copied(
    mc: ModuleType, trees: dict[str, Path], ours: str | None, theirs: str | None, edited: int, kept: bool
) -> None:
    _write_cache(trees["newer"], "checked", at=2_000)
    for root, code in (("new", ours), ("newer", theirs)):
        if code is not None:
            (trees[root] / "m.py").write_text(code, encoding="utf-8")
            os.utime(trees[root] / "m.py", (edited, edited))
    assert mc.seed(trees["new"]) == trees["newer"]
    assert _says(trees["new"]) == (["checked", "checked"] if kept else [])


def test_mypy_still_sees_an_error_a_copied_cache_could_hide(mc: ModuleType, trees: dict[str, Path]) -> None:
    # Same path, same size, same second: enough for mypy to believe the copied entry.
    for root, code in (("newer", "x: int = 1\n"), ("new", "x: str = 1\n")):
        for name, text in (("changed.py", code), ("same.py", "y: int = 2\n")):
            (trees[root] / name).write_text(text, encoding="utf-8")
            os.utime(trees[root] / name, (1_000, 1_000))

    def mypy(root: Path) -> subprocess.CompletedProcess[str]:
        argv = [sys.executable, "-m", "mypy", "--sqlite-cache", "changed.py", "same.py"]
        return subprocess.run(argv, cwd=root, capture_output=True, text=True, check=False)

    assert mypy(trees["newer"]).returncode == 0
    assert mc.seed(trees["new"]) == trees["newer"]
    (cache,) = {file.parent for file in mc.databases(trees["new"])}
    entries: list[str] = []
    for file in cache.glob("cache*.db"):
        with contextlib.closing(sqlite3.connect(file)) as db:
            entries += [row[0] for row in db.execute("SELECT path FROM files2")]
    assert "same.meta.ff" in entries and "changed.meta.ff" not in entries
    result = mypy(trees["new"])
    assert result.returncode == 1 and "changed.py:1: error" in result.stdout


def test_the_other_worktrees_come_from_git(mc: ModuleType, tmp_path: Path) -> None:
    def git(*args: str) -> None:
        identity = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
        subprocess.run(["git", *identity, *args], cwd=tmp_path / "main", capture_output=True, check=True)

    (tmp_path / "main").mkdir()
    git("init", "-q", "--template=")
    git("commit", "-q", "--allow-empty", "-m", "init")
    git("worktree", "add", "-q", "--detach", str(tmp_path / "side"))
    assert [p.resolve() for p in mc.other_worktrees(tmp_path / "side")] == [(tmp_path / "main").resolve()]
    assert [p.resolve() for p in mc.other_worktrees(tmp_path / "main")] == [(tmp_path / "side").resolve()]
    assert mc.other_worktrees(tmp_path) == [], "outside a repo there is nothing to copy"
