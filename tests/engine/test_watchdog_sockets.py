"""Rule 9 per socket: three feeds, three liveness clocks, one halt.

Three sockets, three clocks; any one silent for ninety seconds halts the
engine. See :class:`corollary.engine.runtime.Watchdog`.

Every test here is ``risk``-marked, on the line ``test_runtime.py`` states:
breaking one means the engine traded on through a feed it had lost.
"""

from datetime import timedelta

import pytest

from corollary.engine.runtime import (
    WATCHDOG_TIMEOUT_SECONDS,
    HaltRule,
    Watchdog,
)
from tests.engine.test_runtime import T0

pytestmark = pytest.mark.risk

#: The three real sockets, by the names their clients report themselves
#: under. Written out rather than imported so that renaming one of them
#: fails a test instead of quietly renaming what the halt reason says.
QUOTES = "option_quotes"
STOCKS = "equity_quotes"
TRADES = "trade_updates"


def seconds(count: float) -> timedelta:
    return timedelta(seconds=count)


# --------------------------------------------------------------------------
# One socket's evidence of life is not another's
# --------------------------------------------------------------------------


def test_a_chatty_socket_does_not_refresh_a_silent_one() -> None:
    """A silent socket halts even while another socket stays chatty."""
    watchdog = Watchdog(started_at=T0)
    watchdog.record_message(T0, socket=TRADES)
    for at in range(10, 401, 10):
        watchdog.record_message(T0 + seconds(at), socket=QUOTES)

    decision = watchdog.evaluate(T0 + seconds(400))
    assert decision is not None
    assert decision.rule is HaltRule.CONNECTION_STALE
    assert decision.inputs["socket"] == TRADES
    assert decision.inputs["elapsed_seconds"] == 400.0


def test_the_halt_reason_names_the_socket_that_went_silent() -> None:
    """A human reading the record has to know *which* feed they lost.

    Losing quotes and losing fills have very different consequences, and
    ``halted_reason`` is one sentence wide -- so the sentence has to carry the
    socket. Rule 8's standard: the rule, the inputs, the timestamp.
    """
    watchdog = Watchdog(started_at=T0)
    watchdog.record_message(T0, socket=TRADES)
    watchdog.record_message(T0 + seconds(120), socket=QUOTES)

    decision = watchdog.evaluate(T0 + seconds(120))
    assert decision is not None
    assert TRADES in decision.reason
    assert QUOTES not in decision.reason


def test_a_poll_does_not_refresh_a_socket_either() -> None:
    """A successful REST poll is weaker evidence than another socket's frames.

    It says the data host answers, which is not a claim about this socket at
    all. It still counts for the engine-wide condition below -- the spec says
    *message or poll* -- and it no longer rescues a feed that is gone.
    """
    watchdog = Watchdog(started_at=T0)
    watchdog.record_message(T0, socket=TRADES)
    for at in range(10, 401, 10):
        watchdog.record_poll(T0 + seconds(at))

    decision = watchdog.evaluate(T0 + seconds(400))
    assert decision is not None
    assert decision.rule is HaltRule.CONNECTION_STALE
    assert decision.inputs["socket"] == TRADES


def test_two_speaking_sockets_are_not_a_halt_at_the_boundary() -> None:
    """The permit, at the boundary, for every tracked socket.

    A false halt stops the book trading, so the per-socket condition has to
    hold at eighty-nine seconds exactly as the engine-wide one does.
    """
    watchdog = Watchdog(started_at=T0)
    watchdog.record_message(T0, socket=QUOTES)
    watchdog.record_message(T0, socket=TRADES)

    assert watchdog.evaluate(T0 + seconds(WATCHDOG_TIMEOUT_SECONDS - 1)) is None
    assert watchdog.evaluate(T0 + seconds(WATCHDOG_TIMEOUT_SECONDS)) is not None


def test_the_stalest_socket_is_the_one_reported() -> None:
    """Two dead feeds, one halt, and it names the one that died first.

    Deterministic on purpose: the decision is a record somebody reads, and a
    reason that varies by dict ordering is a record two people disagree about.
    """
    watchdog = Watchdog(started_at=T0)
    watchdog.record_message(T0, socket=TRADES)
    watchdog.record_message(T0 + seconds(30), socket=QUOTES)
    watchdog.record_message(T0 + seconds(60), socket=STOCKS)

    decision = watchdog.evaluate(T0 + seconds(200))
    assert decision is not None
    assert decision.inputs["socket"] == TRADES


def test_a_socket_that_comes_back_ends_its_own_staleness() -> None:
    """Nothing latches here, per socket as well as overall."""
    watchdog = Watchdog(started_at=T0)
    watchdog.record_message(T0, socket=TRADES)
    watchdog.record_message(T0 + seconds(400), socket=QUOTES)
    assert watchdog.evaluate(T0 + seconds(400)) is not None

    watchdog.record_message(T0 + seconds(401), socket=TRADES)
    assert watchdog.evaluate(T0 + seconds(401)) is None


# --------------------------------------------------------------------------
# A close belongs to the socket that closed
# --------------------------------------------------------------------------


def test_a_reopen_on_one_socket_does_not_mark_anothers_close_reconnected() -> None:
    """A reopen on one socket does not mark another socket's close reconnected."""
    watchdog = Watchdog(started_at=T0)
    watchdog.record_message(T0, socket=QUOTES)
    watchdog.record_message(T0, socket=TRADES)
    watchdog.record_stream_closed(T0 + seconds(1), socket=TRADES, detail="1006")
    watchdog.record_stream_open(T0 + seconds(1.2), socket=QUOTES)

    decision = watchdog.evaluate(T0 + seconds(5))
    assert decision is not None
    assert decision.rule is HaltRule.STREAM_CLOSED
    assert decision.inputs["socket"] == TRADES
    assert decision.inputs["reconnected"] is False
    assert TRADES in decision.reason
    assert "has since reconnected" not in decision.reason


def test_a_sockets_own_reopen_ends_its_close_once_somebody_was_told() -> None:
    """No close is ever forgotten without somebody having been told of it."""
    watchdog = Watchdog(started_at=T0)
    watchdog.record_message(T0, socket=TRADES)
    watchdog.record_stream_closed(T0 + seconds(1), socket=TRADES, detail="1006")
    watchdog.record_stream_open(T0 + seconds(2), socket=TRADES)

    decision = watchdog.evaluate(T0 + seconds(5))
    assert decision is not None
    assert decision.rule is HaltRule.STREAM_CLOSED
    assert decision.inputs["reconnected"] is True
    assert "has since reconnected" in decision.reason
    watchdog.record_announced(decision)
    assert watchdog.evaluate(T0 + seconds(10)) is None


def test_two_closed_sockets_are_both_reported_before_either_is_forgotten() -> None:
    """One decision per tick, and neither close is dropped.

    A shared close slot meant the second drop *replaced* the first, so a
    double outage was reported once and attributed to whichever socket
    happened to be last.
    """
    watchdog = Watchdog(started_at=T0)
    watchdog.record_message(T0, socket=QUOTES)
    watchdog.record_message(T0, socket=TRADES)
    watchdog.record_stream_closed(T0 + seconds(1), socket=TRADES, detail="1006 fills")
    watchdog.record_stream_closed(T0 + seconds(2), socket=QUOTES, detail="1006 quotes")
    watchdog.record_stream_open(T0 + seconds(3), socket=TRADES)
    watchdog.record_stream_open(T0 + seconds(3), socket=QUOTES)

    first = watchdog.evaluate(T0 + seconds(5))
    assert first is not None
    assert first.inputs["socket"] == TRADES
    watchdog.record_announced(first)
    second = watchdog.evaluate(T0 + seconds(6))
    assert second is not None
    assert second.inputs["socket"] == QUOTES
    watchdog.record_announced(second)
    assert watchdog.evaluate(T0 + seconds(7)) is None


def test_a_socket_that_stays_down_does_not_hide_a_later_close() -> None:
    watchdog = Watchdog(started_at=T0)
    watchdog.record_stream_closed(T0 + seconds(1), socket=QUOTES, detail="1006")
    first = watchdog.evaluate(T0 + seconds(5))
    assert first is not None
    watchdog.record_announced(first)
    watchdog.record_stream_closed(T0 + seconds(6), socket=TRADES, detail="1006 fills")

    second = watchdog.evaluate(T0 + seconds(10))
    assert second is not None
    assert second.inputs["socket"] == TRADES
    watchdog.record_announced(second)

    ongoing = watchdog.evaluate(T0 + seconds(15))
    assert ongoing is not None
    assert ongoing.inputs["socket"] == QUOTES


def test_a_failed_reconnect_does_not_move_the_time_of_the_drop() -> None:
    watchdog = Watchdog(started_at=T0)
    watchdog.record_stream_closed(T0 + seconds(1), socket=TRADES, detail="1006")
    watchdog.record_stream_closed(T0 + seconds(31), socket=TRADES, detail="refused")
    down = watchdog.evaluate(T0 + seconds(35))
    assert down is not None
    assert down.inputs["closed_at"] == (T0 + seconds(1)).isoformat()
    assert down.inputs["detail"] == "refused"

    watchdog.record_stream_open(T0 + seconds(40), socket=TRADES)
    watchdog.record_stream_closed(T0 + seconds(50), socket=TRADES, detail="1006")
    again = watchdog.evaluate(T0 + seconds(55))
    assert again is not None
    assert again.inputs["closed_at"] == (T0 + seconds(50)).isoformat()


def test_a_drop_after_the_bell_released_the_last_one_has_its_own_time() -> None:
    watchdog = Watchdog(started_at=T0)
    watchdog.record_stream_closed(T0 + seconds(1), socket=TRADES, detail="1006")
    watchdog.release_socket(socket=TRADES)
    watchdog.record_stream_closed(T0 + seconds(60_000), socket=TRADES, detail="refused")
    morning = watchdog.evaluate(T0 + seconds(60_005))
    assert morning is not None
    assert morning.inputs["elapsed_seconds"] == 5


def test_a_socket_still_shut_keeps_being_reported() -> None:
    """No latch, and no forgetting either. The fault is present until it is not."""
    watchdog = Watchdog(started_at=T0)
    watchdog.record_message(T0, socket=TRADES)
    watchdog.record_stream_closed(T0 + seconds(1), socket=TRADES, detail="1006")

    for at in (5, 10, 300):
        decision = watchdog.evaluate(T0 + seconds(at))
        assert decision is not None, at
        assert decision.rule is HaltRule.STREAM_CLOSED
        assert decision.inputs["socket"] == TRADES


def test_an_unnamed_close_is_still_reported_and_names_no_socket() -> None:
    """The unnamed source keeps exactly the behaviour it had.

    Every real socket names itself -- ``VendorStream`` requires it -- so this
    covers a hand-recorded close and the tests that predate the split.
    """
    watchdog = Watchdog(started_at=T0)
    watchdog.record_message(T0)
    watchdog.record_stream_closed(T0 + seconds(1), detail="1006")

    decision = watchdog.evaluate(T0 + seconds(2))
    assert decision is not None
    assert decision.rule is HaltRule.STREAM_CLOSED
    assert decision.inputs["socket"] is None
    assert "market data stream closed" in decision.reason
