"""HTTP routes, one module per surface, each mounted in ``api/app.py``.

``ws`` is the websocket; see its docstring for what it carries.

Each router carries its own ``prefix``, so mounting is one line and the path
lives next to the handlers rather than in the wiring.

Routers are re-exported under explicit names rather than as bare ``router``.
"""

from corollary.api.routes.account import router as account_router
from corollary.api.routes.activity import router as activity_router
from corollary.api.routes.calendar import router as calendar_router
from corollary.api.routes.engine import router as engine_router
from corollary.api.routes.markets import router as markets_router
from corollary.api.routes.news import router as news_router
from corollary.api.routes.notifications import router as notifications_router
from corollary.api.routes.positions import router as positions_router
from corollary.api.routes.sentiment import router as sentiment_router
from corollary.api.routes.settings import router as settings_router
from corollary.api.routes.ws import router as ws_router

__all__ = [
    "account_router",
    "activity_router",
    "calendar_router",
    "engine_router",
    "markets_router",
    "news_router",
    "notifications_router",
    "positions_router",
    "sentiment_router",
    "settings_router",
    "ws_router",
]
