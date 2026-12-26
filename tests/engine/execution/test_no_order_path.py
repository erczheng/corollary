"""Rule 1, for the broker's own shape.

The Phase 2 design splits ``BrokerInterface`` in two:

* ``BrokerAccount`` -- account, positions, orders, activities. Implemented
  here, in this phase.
* ``BrokerExecution`` -- submit, cancel, replace. *"Does not exist until Phase
  6."*

The reason the second half is **absent** rather than stubbed is quoted in the
design: *"API routes depend on ``BrokerAccount`` only, so ``submit_order`` is
not in a type they can reach. That keeps rule 1 structural rather than
disciplinary."* An empty ``Protocol`` is a type a route can reach. A stub
raising ``NotImplementedError`` is a method a route can call. Both would turn
the guarantee back into a convention, and rule 1 exists instead of a
convention.

The tree-wide rule 1 guards are in ``tests/test_hard_rules.py``. This pins
which methods ``BrokerAccount`` declares; a sixth would be how rule 1's
structure ends.
"""

import pytest

from corollary.engine.execution.interface import BrokerAccount


@pytest.mark.risk
def test_broker_account_declares_exactly_the_read_surface() -> None:
    """Adding a method here is a deliberate act, and this is the record of it."""
    assert BrokerAccount.__abstractmethods__ == frozenset(
        {"account", "positions", "orders", "activities", "portfolio_history"}
    )
