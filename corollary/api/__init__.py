"""FastAPI app: read endpoints, command endpoints, WebSocket fan-out.

The application itself lives in :mod:`corollary.api.app`. This module exists
to keep ``corollary.api:app`` working, which is not a convenience -- it is the
string ``uv run python -m uvicorn corollary.api:app`` is started with, and the
target a Vite dev proxy forwards ``/api`` to. Re-exporting rather than
re-building means there is exactly one app object; two would be two sets of
routes, one of which is never served and never noticed.

``dev_app`` is re-exported beside it: the same application with no vendor
sockets and Discord off, for ``--reload``.

``headless_app`` is the third: no vendor sockets and Discord on, launched by
``scripts/weekly_audit.py`` and ``scripts/weekday_session.py`` (never with
``--reload``). See :mod:`corollary.api.app`.
"""

from corollary.api.app import app, dev_app, headless_app

__all__ = ["app", "dev_app", "headless_app"]
