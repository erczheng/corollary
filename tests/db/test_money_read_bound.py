"""``Money``'s read path holds a stored value to the exponent bound.

``Money.process_result_value`` builds a ``Decimal`` from the column's text.
Not every ``Money`` column carries the ``_money_shape`` CHECK that refuses an
exponent on the way in, and a raw-SQL write or an edited file can put
``'1E-99999999'`` in one -- after which every ``format(d, "f")`` (the API's
``DecimalString``, the next write back through ``Money``) builds a
hundred-megabyte string, on the event loop rule 9's watchdog shares. So the
read applies ``wire.bounded_decimal``, the same check every number entering
from a vendor or a client passes.

Nothing here can hang: the refusal is asserted on the read, which builds a
Decimal and never formats or converts it.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy.dialects import sqlite

from corollary.db.types import Money
from corollary.wire import MAX_ADJUSTED_EXPONENT, WireFormatError

DIALECT = sqlite.dialect()


@pytest.mark.risk
@pytest.mark.parametrize(
    "stored",
    [
        "99728.08",
        "-7.00",
        "0",
        "0.00",
        "0.0000000001",
        "1786492800000000000",
        "1E+4299",
        "1E-4299",
        "0E-4299",
    ],
)
def test_a_stored_value_inside_the_bound_reads_back_exactly(stored: str) -> None:
    read = Money().process_result_value(stored, DIALECT)
    assert isinstance(read, Decimal)
    assert str(read) == str(Decimal(stored))


@pytest.mark.risk
@pytest.mark.parametrize(
    "stored", ["1E+99999999", "1E-99999999", "0E-99999999", "1E+4300", "-1E-4300"]
)
def test_a_stored_value_past_the_bound_is_refused_typed_quoting_none_of_it(
    stored: str,
) -> None:
    with pytest.raises(WireFormatError) as caught:
        Money().process_result_value(stored, DIALECT)
    message = str(caught.value)
    assert f"{MAX_ADJUSTED_EXPONENT:,}" in message
    assert not any(stored[i : i + 4] in message for i in range(len(stored) - 3)), message


def test_a_stored_non_finite_value_still_reads_back_for_its_reader_to_refuse() -> None:
    """Unchanged by the bound, on purpose: the econ store meets a stored NaN
    and marks the release unavailable with its own recorded reason
    (``tests/data/test_econ_store.py``), which a refusal here would replace."""
    read = Money().process_result_value("NaN", DIALECT)
    assert isinstance(read, Decimal) and read.is_nan()
