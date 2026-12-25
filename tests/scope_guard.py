"""Fails a test that reads files the gate doesn't re-run it for.

``scripts/gate.py`` keeps a green backend pass when only files the backend
never reads have changed: docs, agent files, most of ``web/``. It then runs
just the tests marked ``whole_tree``. So a test that reads one of those files
without the marker would be skipped for the very edit that breaks it.

The guard is a Python audit hook, which sees every file this process opens and
every directory it lists, however deep in a library the call is. It sees
neither a bare existence check (``Path.is_file``) nor what a child process
reads. A test that depends on those files that way needs the marker too, and
only a reader will notice it is missing.
"""

from __future__ import annotations

import importlib.util
import os
import sys
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import Any

import pytest

GATE = Path(__file__).resolve().parents[1] / "scripts" / "gate.py"

_LISTINGS = ("os.listdir", "os.scandir")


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
        sys.addaudithook(self._watch)

    def _watch(self, event: str, args: tuple[Any, ...]) -> None:
        if event != "open" and event not in _LISTINGS:
            return
        target = args[0]
        if not isinstance(target, (str, bytes, os.PathLike)):
            return  # an open file descriptor
        full = os.path.abspath(os.fsdecode(target))
        if not os.path.normcase(full).startswith(self._prefix):
            return
        path = full[len(self._prefix) :].replace("\\", "/")
        if event in _LISTINGS:
            path += "/"
        if not self._in_scope(path):
            self._read.add(path)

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
    def pytest_runtest_teardown(self, item: pytest.Item) -> Iterator[None]:
        yield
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
