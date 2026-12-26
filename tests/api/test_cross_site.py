"""Only this app's own page may change its state or read its live feed.

The API has no sign-in: it binds to 127.0.0.1 and has one user. A browser will
still send it a request from any page the owner has open, and a ``POST`` with
no body needs no CORS preflight. Without a check here, a page on another site
ends a halt that rule 9 says only a human may end.
"""

import logging
import re

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session
from starlette.websockets import WebSocketDisconnect

from corollary.db.models import ENGINE_STATE_ID, EngineState

RESUME = "/api/engine/resume"
WS = "/api/ws"

#: What a browser sends for a page that is not this app's.
OTHER_PAGES = [
    pytest.param(
        {"Origin": "https://evil.example", "Sec-Fetch-Site": "cross-site"}, id="another-site"
    ),
    pytest.param({"Origin": "https://evil.example"}, id="no-fetch-metadata"),
    # A sandboxed frame, or a page that sets ``Referrer-Policy: no-referrer``.
    pytest.param({"Origin": "null", "Sec-Fetch-Site": "cross-site"}, id="opaque-origin"),
    # Another program's page on this machine. Chrome and Edge leave
    # ``Sec-Fetch-Site`` off a websocket handshake, so for the live feed this
    # covers only a browser that sends it.
    pytest.param(
        {"Origin": "http://localhost:3000", "Sec-Fetch-Site": "same-site"}, id="another-local-port"
    ),
    # DNS rebinding: the attacker's own name now resolves to 127.0.0.1, so the
    # browser calls the request same-origin and only the name gives it away.
    pytest.param(
        {
            "Host": "evil.example:8000",
            "Origin": "http://evil.example:8000",
            "Sec-Fetch-Site": "same-origin",
        },
        id="dns-rebinding",
    ),
    pytest.param({"Origin": "http://127.0.0.1.evil.example"}, id="lookalike-name"),
]

#: What reaches the API from the app's own page, or from no page at all.
OWN_CALLERS = [
    # The dev server proxies ``/api`` and forwards both headers unchanged.
    pytest.param(
        {"Origin": "http://127.0.0.1:5173", "Sec-Fetch-Site": "same-origin"}, id="dev-server"
    ),
    pytest.param({"Origin": "http://localhost:5173"}, id="localhost"),
    pytest.param({"Origin": "http://[::1]:8000", "Sec-Fetch-Site": "same-origin"}, id="ipv6"),
    pytest.param({}, id="curl"),
]


def is_halted(engine: Engine) -> bool:
    with Session(engine) as session:
        row = session.get(EngineState, ENGINE_STATE_ID)
        assert row is not None
        return row.halted


@pytest.mark.risk
@pytest.mark.parametrize("headers", OTHER_PAGES)
def test_another_page_cannot_end_a_halt(
    client: TestClient, db_engine: Engine, headers: dict[str, str]
) -> None:
    client.post("/api/engine/halt", json={"reason": "watchdog: 90s silent"})

    response = client.post(RESUME, headers=headers)

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "cross_site_refused"
    assert is_halted(db_engine) is True


@pytest.mark.risk
@pytest.mark.parametrize("headers", OWN_CALLERS)
def test_the_owner_can_still_end_a_halt(
    client: TestClient, db_engine: Engine, headers: dict[str, str]
) -> None:
    client.post("/api/engine/halt", json={"reason": "watchdog: 90s silent"})

    assert client.post(RESUME, headers=headers).status_code == 200
    assert is_halted(db_engine) is False


@pytest.mark.risk
def test_every_route_that_changes_state_refuses_another_page(
    app: FastAPI, client: TestClient
) -> None:
    """Asked of every route the app serves, so a new one is covered unasked."""
    changing = [
        (method, re.sub(r"\{[^}]+\}", "x", path))
        for path, operations in app.openapi()["paths"].items()
        for method in operations
        if method not in ("get", "head", "options")
    ]
    assert ("post", RESUME) in changing

    answers = {
        (method, path): client.request(
            method, path, headers={"Origin": "https://evil.example"}
        ).status_code
        for method, path in changing
    }

    assert {route: status for route, status in answers.items() if status != 403} == {}


@pytest.mark.risk
@pytest.mark.parametrize("headers", OTHER_PAGES)
def test_another_page_cannot_read_the_live_feed(
    client: TestClient, headers: dict[str, str]
) -> None:
    """A browser applies no same-origin rule to a websocket: the server must."""
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(WS, headers=headers):
            pass


@pytest.mark.parametrize("headers", OWN_CALLERS)
def test_the_apps_own_page_can_read_the_live_feed(
    client: TestClient, headers: dict[str, str]
) -> None:
    with client.websocket_connect(WS, headers=headers):
        pass


def test_a_link_from_another_site_can_still_open_a_read(client: TestClient) -> None:
    """A read changes nothing, and a browser hides its answer from the other page."""
    response = client.get("/api/engine/state", headers={"Sec-Fetch-Site": "cross-site"})

    assert response.status_code == 200


def test_a_refusal_logs_the_rule_the_inputs_and_the_timestamp(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    """Rule 8's standard. The origin is client text, so the log bounds it."""
    with caplog.at_level(logging.WARNING):
        client.post(RESUME, headers={"Origin": "https://" + "evil." * 1_000 + "example"})

    [record] = [r for r in caplog.records if getattr(r, "event", "") == "cross_site_refused"]
    fields = record.__dict__
    assert fields["rule"]
    assert fields["route"] == RESUME
    assert fields["origin"].startswith("https://evil.evil.")
    assert len(fields["origin"]) <= 120
    assert fields["at"]
    assert fields["correlation_id"]
