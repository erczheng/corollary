"""The broker refuses a quantity with a huge exponent where it is parsed.

Four ``int()`` calls downstream read a quantity that arrived from this broker
and had already passed a positive-and-whole check, which ``1e99999999``
passes:

* ``api/routes/positions.py`` ``_working_model`` -- ``Order.quantity``;
* ``engine/ingest.py`` ``_fill_values`` -- ``TradeActivity.quantity``;
* ``engine/ledger.py`` ``_whole`` -- an activity's ``quantity``;
* ``engine/grouping.py`` ``_evaluate`` -- a leg's ``ratio_qty``, and the held
  ``BrokerPosition.quantity`` divided by it.

``int(Decimal("1e99999999"))`` runs for many seconds, on the event loop the
API, the engine and rule 9's watchdog share. Each of those fields is read
through ``_as_decimal`` (``wire.as_decimal``) and every body through
``_decode`` (``wire.decode_json``), both now held to
``wire.MAX_ADJUSTED_EXPONENT``, so the value never becomes an ``Order``, an
activity or a position at all: the read fails as a ``BrokerError``, which is
what rule 9's watchdog catches.

None of these tests can hang. They stop at the parse, which builds a Decimal
and never converts it; the ``int()`` sites are not called.
"""

from __future__ import annotations

import pytest

from corollary.engine.execution.interface import BrokerError
from corollary.wire import MAX_ADJUSTED_EXPONENT

from .conftest import fixture_body_bytes

#: Past the bound, each spelled as a vendor would send it.
HUGE: list[str] = ["1e99999999", "1e-99999999", "1e4300", "0E-99999999"]


def _with(fixture: str, field: str, replacement: str) -> str:
    """The recorded body with its first ``"field": "1"`` replaced."""
    body = fixture_body_bytes(fixture).decode("utf-8")
    original = f'"{field}": "1"'
    assert original in body, f"{fixture} has no {original}"
    return body.replace(original, f'"{field}": {replacement}', 1)


def _refusal_quotes_nothing(caught: pytest.ExceptionInfo[BrokerError], literal: str) -> None:
    message = str(caught.value)
    assert f"{MAX_ADJUSTED_EXPONENT:,}" in message
    runs = {literal[i : i + 4] for i in range(len(literal) - 3)}
    assert not any(run in message for run in runs), message


@pytest.mark.risk
@pytest.mark.asyncio
@pytest.mark.parametrize("literal", HUGE)
@pytest.mark.parametrize("spelling", ["string", "number"])
async def test_an_activity_quantity_past_the_bound_never_becomes_an_activity(
    make_broker, literal: str, spelling: str
) -> None:
    """Feeds ``IngestService._fill_values`` and ``ledger._whole``."""
    value = f'"{literal}"' if spelling == "string" else literal
    broker, _ = make_broker(lambda _r: (200, _with("activities_fill", "qty", value)))
    with pytest.raises(BrokerError) as caught:
        await broker.activities()
    _refusal_quotes_nothing(caught, literal)


@pytest.mark.risk
@pytest.mark.asyncio
@pytest.mark.parametrize("literal", HUGE)
@pytest.mark.parametrize("field", ["qty", "filled_qty", "ratio_qty"])
async def test_an_order_quantity_past_the_bound_never_becomes_an_order(
    make_broker, literal: str, field: str
) -> None:
    """``qty`` feeds ``positions._working_model``; ``ratio_qty`` and
    ``filled_qty`` feed ``grouping._evaluate``."""
    broker, _ = make_broker(lambda _r: (200, _with("orders_nested", field, f'"{literal}"')))
    with pytest.raises(BrokerError) as caught:
        await broker.orders()
    _refusal_quotes_nothing(caught, literal)


@pytest.mark.risk
@pytest.mark.asyncio
@pytest.mark.parametrize("literal", HUGE)
async def test_a_position_quantity_past_the_bound_never_becomes_a_position(
    make_broker, literal: str
) -> None:
    """The held quantity ``grouping._evaluate`` divides by a leg ratio."""
    broker, _ = make_broker(lambda _r: (200, _with("positions", "qty", f'"{literal}"')))
    with pytest.raises(BrokerError) as caught:
        await broker.positions()
    _refusal_quotes_nothing(caught, literal)


@pytest.mark.asyncio
async def test_a_quantity_at_the_bound_is_still_read(make_broker) -> None:
    """The permit side: the bound refuses nothing a parse could hold before."""
    broker, _ = make_broker(lambda _r: (200, _with("positions", "qty", '"1e4299"')))
    positions = await broker.positions()
    assert positions[0].quantity.adjusted() == MAX_ADJUSTED_EXPONENT
