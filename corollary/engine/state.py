"""The ``engine_state`` singleton: the create-if-missing rule and the ``t0`` rule.

These two helpers are persistence, not routing. ``corollary.api`` imports
``app``, which imports the runtime, so they must sit below both:
``api/routes/engine.py`` and the runtime each import them at module level,
giving one copy of the ``t0`` rule and of the missing-row rule.

**Nothing here clears a halt, and nothing may.** ``POST /api/engine/resume``
is the only thing in the codebase that does (rule 9), through the private
helper in ``api/routes/engine.py``, and ``tests/api/test_engine_routes.py`` greps
the package to hold that line. The only value this module ever writes to
``halted`` is ``True``.
"""

import logging
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from corollary.db.models import ENGINE_STATE_ID, EngineState

__all__ = ["engine_state", "mark_started"]

logger = logging.getLogger(__name__)


def engine_state(session: Session) -> EngineState:
    """The one ``engine_state`` row, created **halted** if it is not there.

    Creating on read is a write in a GET, which is normally a smell. It is the
    right call here for one reason: the alternative is answering "is the
    engine halted?" with a 404 or a made-up default, and the only safe default
    is the one that also has to be persisted. **Absence of state is not
    evidence of a healthy engine.**

    The row is seeded on startup, so reaching this branch means somebody has
    been in the database. Coming up halted is what the design spec asks for on
    a cold start anyway: halted until the opening snapshot succeeds.
    """
    state = session.get(EngineState, ENGINE_STATE_ID)
    if state is None:
        state = EngineState(id=ENGINE_STATE_ID, halted=True)
        session.add(state)
        session.commit()
        logger.warning(
            "engine_state was missing and was recreated halted",
            extra={
                "event": "engine_state_recreated",
                "rule": "absence of state is not evidence of a healthy engine",
                "at": datetime.now(timezone.utc).isoformat(),
            },
        )
    return state


def mark_started(session: Session, *, at: datetime) -> EngineState:
    """Write ``t0`` if it has never been written. Never rewrite it.

    Decision 6: the Dashboard draws Alpaca's own equity curve and marks where
    Corollary started running, so the chart does not claim credit for manual
    trading that predates it. A ``t0`` that moved on every restart would walk
    the marker forward until it claimed credit for none of the trading it
    covers -- and ``uvicorn --reload`` restarts this process on every edit.

    Called from ``EngineRuntime.start``. It does **not** touch ``halted``: a
    restart is not a resume.
    """
    state = engine_state(session)
    if state.t0 is None:
        state.t0 = at
        session.commit()
        logger.info(
            "corollary t0 recorded",
            extra={
                "event": "engine_t0_recorded",
                "rule": "t0 is written on the first ever start and never rewritten",
                "at": at.isoformat(),
            },
        )
    return state
