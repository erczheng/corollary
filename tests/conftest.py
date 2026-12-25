"""Session-wide setup for every test under ``tests/``."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.fast_databases import fast_databases
from tests.scope_guard import ScopeGuard


def pytest_configure(config: pytest.Config) -> None:
    config.pluginmanager.register(ScopeGuard(Path(__file__).resolve().parents[1]))


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """``run_first`` tests ahead of the rest, which keep their order."""
    items.sort(key=lambda item: item.get_closest_marker("run_first") is None)


@pytest.fixture(scope="session", autouse=True)
def _fast_databases(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """Under xdist each worker is its own session, so each keeps its own template."""
    with fast_databases(tmp_path_factory.mktemp("schema-template")):
        yield
