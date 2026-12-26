"""Refuse a state change, or the live feed, to a web page that is not this app's.

The API has no sign-in: it binds to 127.0.0.1 and has one user (PRD 8.7). A
browser will still send it a request from any page the owner has open. A
``POST`` with no body needs no CORS preflight, so without this check another
site's page could call ``POST /api/engine/resume`` and end a halt no human
ended (rule 9). A websocket is not covered by CORS at all, so it could read
every fill off ``/api/ws``.

:func:`refuse_other_pages` is an app-wide dependency (``create_app``), so a
route added later is covered without asking. It reads the two headers a
browser sets and a page cannot forge:

* ``Sec-Fetch-Site`` -- the browser's own word on who is asking. A page on
  another site, or on another port of this machine, is not ``same-origin``.
  Chrome and Edge leave it off a websocket handshake, so a page that another
  program on this machine serves can still read ``/api/ws``.
* ``Origin`` -- must name this machine. That is what stops DNS rebinding,
  where the attacker's own name resolves to 127.0.0.1 and the browser calls
  the request same-origin.

**Neither header means no web page**, so the request is allowed: ``curl`` and
the project's scripts send none. This is a guard against web pages, not a
sign-in. Reads are allowed from anywhere: they change nothing, and the browser
keeps the answer from another site's page. Under DNS rebinding it does not, so
a rebound page can still read.
"""

import logging
import uuid
from datetime import datetime, timezone
from typing import Final
from urllib.parse import urlsplit

from fastapi import WebSocketException, status
from starlette.requests import HTTPConnection

from corollary.api.deps import ApiError
from corollary.wire import operator_text

__all__ = ["refuse_other_pages"]

logger = logging.getLogger(__name__)

_READS: Final = frozenset({"GET", "HEAD", "OPTIONS"})
#: ``none`` is the owner's own action, such as a typed address.
_OWN_FETCH_SITES: Final = frozenset({"same-origin", "none"})
_THIS_MACHINE: Final = frozenset({"127.0.0.1", "localhost", "::1"})
#: Both headers are client text, so the log bounds them.
_LOGGED_MAX: Final = 120


async def refuse_other_pages(connection: HTTPConnection) -> None:
    if connection.scope.get("method") in _READS:
        return
    origin = connection.headers.get("origin")
    fetch_site = connection.headers.get("sec-fetch-site")
    if _is_ours(origin, fetch_site):
        return

    logger.warning(
        "refused a request from a web page that is not this app's",
        extra={
            "event": "cross_site_refused",
            "rule": "only this app's own page may change its state or read its live feed",
            "route": getattr(connection.scope.get("route"), "path", None),
            "method": connection.scope.get("method", "websocket"),
            "origin": _logged(origin),
            "sec_fetch_site": _logged(fetch_site),
            "at": datetime.now(timezone.utc).isoformat(),
            "correlation_id": str(uuid.uuid4()),
        },
    )
    if connection.scope["type"] == "websocket":
        raise WebSocketException(code=status.WS_1008_POLICY_VIOLATION)
    raise ApiError(
        status_code=403,
        code="cross_site_refused",
        message=(
            "Refused: this request came from a web page that is not Corollary's. "
            "Open the terminal on this machine, at 127.0.0.1 or localhost."
        ),
    )


def _is_ours(origin: str | None, fetch_site: str | None) -> bool:
    if fetch_site is not None and fetch_site not in _OWN_FETCH_SITES:
        return False
    return origin is None or _host(origin) in _THIS_MACHINE


def _host(origin: str) -> str | None:
    try:
        return urlsplit(origin).hostname
    except ValueError:
        return None


def _logged(value: str | None) -> str | None:
    return None if value is None else operator_text(value, limit=_LOGGED_MAX)
