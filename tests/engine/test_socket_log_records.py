"""What ``engine/sockets.py`` writes to the log, over the scripted sockets."""

import logging
from collections.abc import Callable

import pytest

from corollary.engine.runtime import EngineRuntime
from corollary.engine.sockets import (
    EQUITY_SOCKET,
    OPTION_SOCKET,
    TRADE_SOCKET,
    SocketSupervisor,
)
from corollary.engine.stream import EQUITY_STREAM_SYMBOL_CAP
from corollary.sockets import JSON_CODEC, MSGPACK_CODEC
from tests.api.conftest import db_engine, paper_broker  # noqa: F401  -- fixtures, reused
from tests.api.test_socket_composition import (  # noqa: F401  -- fixtures, reused
    QUOTE_FRAMES,
    TRADE_FRAMES,
    ScriptedConnect,
    ScriptedSocket,
    _subscribed,
    clock,
    make_supervisor,
    pump,
    runtime,
    scripted,
    settle,
)


def _records(caplog: pytest.LogCaptureFixture, event: str) -> list[logging.LogRecord]:
    return [r for r in caplog.records if getattr(r, "event", "") == event]


@pytest.mark.asyncio
async def test_a_replan_after_a_lowered_cap_counts_what_reached_the_wire(
    make_supervisor: Callable[..., SocketSupervisor],  # noqa: F811
    runtime: EngineRuntime,  # noqa: F811
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A 405 narrows the socket's own plan, and the counts start from that one."""
    equity = ScriptedSocket(
        (*QUOTE_FRAMES, [{"T": "error", "code": 405, "msg": "over the limit"}]),
        codec=JSON_CODEC,
    )
    supervisor = make_supervisor(
        connect=ScriptedConnect(
            {
                OPTION_SOCKET: ScriptedSocket(QUOTE_FRAMES, codec=MSGPACK_CODEC),
                EQUITY_SOCKET: equity,
                TRADE_SOCKET: ScriptedSocket(TRADE_FRAMES, codec=JSON_CODEC),
            }
        )
    )
    # Enough rows that the correction has some to drop.
    runtime.set_markets_visible([f"YY{n:02d}" for n in range(EQUITY_STREAM_SYMBOL_CAP)])
    try:
        await _subscribed(supervisor, equity)
        await settle(
            lambda: sum(f.get("action") == "subscribe" for f in equity.sent) == 2,
            what="the re-subscribe at the corrected cap",
        )
        frames = len(equity.sent)

        runtime.set_markets_visible([f"ZZ{n:02d}" for n in range(EQUITY_STREAM_SYMBOL_CAP)])
        with caplog.at_level(logging.INFO):
            await supervisor.tick()
            await pump()

        sent = {
            action: sum(
                len(frame.get("quotes", ()))
                for frame in equity.sent[frames:]
                if frame.get("action") == action
            )
            for action in ("subscribe", "unsubscribe")
        }
        (record,) = _records(caplog, "socket_replan")
        assert sent["unsubscribe"] > 0
        assert getattr(record, "added") == sent["subscribe"]
        assert getattr(record, "removed") == sent["unsubscribe"]
    finally:
        await supervisor.aclose()


@pytest.mark.asyncio
async def test_a_shutdown_in_session_does_not_say_the_exchange_is_closed(
    make_supervisor: Callable[..., SocketSupervisor],  # noqa: F811
    caplog: pytest.LogCaptureFixture,
) -> None:
    supervisor = make_supervisor()
    with caplog.at_level(logging.INFO):
        await supervisor.tick()
        await supervisor.aclose()

    (released,) = _records(caplog, "sockets_released")
    assert getattr(released, "reason") == "shutdown"
    assert _records(caplog, "sockets_idle") == []
