"""A halt and a resume that overlap: neither may undo the other unseen.

Each reads ``engine_state`` and then writes it. SQLAlchemy writes only the
columns that changed, so a halt that read ``halted`` as true writes no
``halted`` at all; a resume that lands in between leaves the engine running
with the halt's own reason on the row. The other way round, a resume clears a
halt recorded after it looked. Both take the write lock before they read, so
nothing can land in between.
"""

import sqlite3
from collections.abc import Callable
from datetime import datetime, timezone
from types import ModuleType
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from corollary.api.routes import engine as engine_routes
from corollary.db.models import ENGINE_STATE_ID, EngineState
from corollary.engine import runtime as engine_runtime
from corollary.engine.runtime import EngineRuntime, HaltDecision, HaltRule

pytestmark = pytest.mark.risk

RESUMED = "UPDATE engine_state SET halted = 0, halted_reason = NULL, halted_at = NULL"
WATCHDOG_HALTED = "UPDATE engine_state SET halted = 1, halted_reason = 'watchdog: 90s silent'"


def after_the_read(
    monkeypatch: pytest.MonkeyPatch, module: ModuleType, engine: Engine, statement: str
) -> list[bool]:
    """Try ``statement`` from another connection once ``module`` has read the row.

    Returns whether it landed. It does not wait for the lock: a real writer
    would, and would then land after the request under test.
    """
    landed: list[bool] = []
    read: Callable[..., Any] = module.engine_state  # type: ignore[attr-defined]

    def read_then_write(session: Session) -> Any:
        state = read(session)
        with sqlite3.connect(str(engine.url.database), timeout=0) as other:
            try:
                other.execute(statement)
                landed.append(True)
            except sqlite3.OperationalError:
                landed.append(False)
        other.close()
        return state

    monkeypatch.setattr(module, "engine_state", read_then_write)
    return landed


def row(engine: Engine) -> EngineState:
    with Session(engine) as session:
        state = session.get(EngineState, ENGINE_STATE_ID)
        assert state is not None
        session.expunge(state)
        return state


def test_a_resume_cannot_undo_a_halt_that_is_being_recorded(
    client: TestClient, db_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    client.post("/api/engine/halt", json={"reason": "first"})
    after_the_read(monkeypatch, engine_routes, db_engine, RESUMED)

    body = client.post("/api/engine/halt", json={"reason": "second"}).json()

    assert body["halted"] is True
    assert row(db_engine).halted is True
    assert row(db_engine).halted_reason == "second"


def test_a_resume_cannot_clear_a_halt_it_never_saw(
    client: TestClient, db_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    client.post("/api/engine/halt", json={"reason": "first"})
    landed = after_the_read(monkeypatch, engine_routes, db_engine, WATCHDOG_HALTED)

    assert client.post("/api/engine/resume").status_code == 200

    # Had it landed, the resume would have cleared it without naming it.
    assert landed == [False]


def test_a_resume_cannot_undo_the_dead_mans_switch(
    db_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """From a cold start, where the row is already halted with no reason."""
    at = datetime(2026, 9, 14, 14, 0, tzinfo=timezone.utc)
    runtime = EngineRuntime(
        session_factory=lambda: Session(db_engine), now=lambda: at, env={}
    )
    runtime.start()
    assert row(db_engine).halted is True
    after_the_read(monkeypatch, engine_runtime, db_engine, RESUMED)

    runtime.halt(
        HaltDecision(
            rule=HaltRule.STREAM_CLOSED, reason="the order stream closed", inputs={}, at=at
        )
    )

    assert row(db_engine).halted is True
    assert row(db_engine).halted_reason == "the order stream closed"
