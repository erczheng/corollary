"""Session-wide setup for every test under ``tests/``."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from scripts.run_tests import serial_files
from tests.fast_databases import fast_databases
from tests.scope_guard import ScopeGuard

ROOT = Path(__file__).resolve().parents[1]


def pytest_configure(config: pytest.Config) -> None:
    config.pluginmanager.register(ScopeGuard(ROOT))


@pytest.hookimpl(tryfirst=True)  # before -m leaves the serial tests out
def pytest_collection_modifyitems(session: pytest.Session, items: list[pytest.Item]) -> None:
    """Fail the run if a ``serial`` test is in a file the serial lane won't load.

    The parallel lane leaves tests out by marker and the serial lane finds
    files by their text. A marker imported or inherited from another test file
    would satisfy the first and escape the second, and the test would never run.
    (Don't write the marker out in this file: serial_files would then load
    every test in the serial lane.)
    """
    marked = {item.path.resolve() for item in items if item.get_closest_marker("serial")}
    loads = serial_files(ROOT) if marked else []
    missed = marked - {ROOT / name for name in loads}
    if loads and missed:
        problem = (
            "these hold a serial test but don't mark it in their own text, so both lanes of "
            f"scripts/run_tests.py would skip it: {sorted(map(str, missed))}"
        )
        if hasattr(session.config, "workerinput"):
            session.shouldfail = problem  # xdist loses the text of anything a worker raises here
        else:
            raise pytest.UsageError(problem)


@pytest.fixture(scope="session", autouse=True)
def _fast_databases(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """Under xdist each worker is its own session, so each keeps its own template."""
    with fast_databases(tmp_path_factory.mktemp("schema-template")):
        yield
