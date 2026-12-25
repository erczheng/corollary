"""Fails a test that reads files the gate doesn't re-run it for.

``scripts/gate.py`` keeps a green backend pass when only files the backend
never reads have changed: docs, agent files, most of ``web/``. It then runs
just the tests marked ``whole_tree``. So a test that reads one of those files
without the marker would be skipped for the very edit that breaks it.

The guard is a Python audit hook, which sees every file Python code opens in
this process and every directory it lists, however deep in a library the call
is. What a fixture read counts for every test that uses it, directly or through
another fixture, and not only for the one that set it up.

It can't see:

- a bare existence check (``Path.is_file``);
- a listing of the repo root itself, which Python's import system also does;
- a listing made while a test module is imported, when pytest lists every
  directory too;
- what a child process reads, or a native library such as DuckDB;
- a value an earlier test left in a module global or a ``functools.cache``;
- a fixture that was already set up when another one, itself shared or
  overriding it, gets it with ``getfixturevalue``.

A test that depends on those files in one of these ways needs the marker too,
and only a reader will notice it is missing.
"""

from __future__ import annotations

import importlib.util
import os
import sys
from collections.abc import Callable, Generator, Iterable, Iterator, Sequence
from pathlib import Path
from typing import Any

import pytest

GATE = Path(__file__).resolve().parents[1] / "scripts" / "gate.py"

_LISTINGS = ("os.listdir", "os.scandir")
# ``shutil.copy2`` on Windows copies without opening the file in Python.
_READS = ("open", "_winapi.CopyFile2")
_EXTENDED = "\\\\?\\"  # Windows' long-path prefix, on the same file


def _reaches_the_backend() -> Callable[[str], bool]:
    """The gate's own rule, so the two can't disagree."""
    spec = importlib.util.spec_from_file_location("gate", GATE)
    assert spec is not None and spec.loader is not None
    gate = importlib.util.module_from_spec(spec)
    path = sys.path.copy()
    spec.loader.exec_module(gate)
    sys.path[:] = path  # which gate.py extends to import its siblings
    rule: Callable[[str], bool] = gate.reaches_the_backend
    return rule


class ScopeGuard:
    """A pytest plugin watching the files under ``root``."""

    def __init__(self, root: Path) -> None:
        self._prefix = os.path.normcase(root) + os.sep
        self._in_scope = _reaches_the_backend()
        self._read: set[str] = set()
        self._read_by: dict[pytest.FixtureDef[Any], set[str]] = {}  # in its latest setup
        sys.addaudithook(self._watch)

    def _watch(self, event: str, args: tuple[Any, ...]) -> None:
        if event not in _READS and event not in _LISTINGS:
            return
        target = args[0]
        if target is None:
            target = "."  # os.listdir() with no argument
        if not isinstance(target, (str, bytes, os.PathLike)):
            return  # an open file descriptor
        full = os.path.abspath(os.fsdecode(target)).removeprefix(_EXTENDED)
        if not os.path.normcase(full).startswith(self._prefix):
            return
        path = full[len(self._prefix) :].replace("\\", "/")
        if event in _LISTINGS:
            path += "/"
        # Windows opens docs/ under the name DOCS/ too.
        if not self._in_scope(os.path.normcase(path).replace("\\", "/")):
            self._read.add(path)

    def _charge(self, fixtures: Iterable[pytest.FixtureDef[Any] | None]) -> None:
        """Count what these read. Pytest's ``_fixture_defs`` is private, but the only exact list of them."""
        for fixture in fixtures:
            if fixture is not None:
                self._read |= self._read_by.get(fixture, set())

    def _take(self) -> list[str]:
        read, self._read = sorted(self._read), set()
        return read

    def pytest_collection_modifyitems(self) -> None:
        # Pytest lists every directory to find the test files.
        files = [path for path in self._take() if not path.endswith("/")]
        if files:
            raise pytest.UsageError(
                f"a test module reads {_some(files)} while it is imported. The gate keeps a backend pass when "
                "only such files change, so read them inside a test marked whole_tree (tests/scope_guard.py)."
            )

    @pytest.hookimpl(wrapper=True)
    def pytest_fixture_setup(
        self, fixturedef: pytest.FixtureDef[Any], request: pytest.FixtureRequest
    ) -> Generator[None, object, object]:
        before, self._read = self._read, set()
        try:
            return (yield)
        finally:
            # A fixture that overrides another hides it from the test, so what
            # a fixture is built on has to count here.
            self._charge(request._fixture_defs.get(name) for name in fixturedef.argnames)
            self._read_by[fixturedef] = self._read
            self._read = self._read | before

    @pytest.hookimpl(wrapper=True)
    def pytest_runtest_teardown(self, item: pytest.Item) -> Iterator[None]:
        try:
            yield
        finally:  # a teardown that fails must not leave its reads to the next test
            if isinstance(item, pytest.Function):
                self._charge(item._request._fixture_defs.values())
            read = self._take()
        if read and item.get_closest_marker("whole_tree") is None:
            pytest.fail(
                f"this test reads {_some(read)}. The gate keeps a backend pass when only such files change, "
                "so mark the test whole_tree and it will run again then (tests/scope_guard.py).",
                pytrace=False,
            )


def _some(paths: Sequence[str]) -> str:
    more = f" and {len(paths) - 3} more" if len(paths) > 3 else ""
    return ", ".join(paths[:3]) + more
