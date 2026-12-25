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

import ast
from pathlib import Path

import pytest

from corollary.engine.execution.interface import BrokerAccount

PACKAGE = Path(__file__).resolve().parents[3] / "corollary"


def _defined_names(path: Path) -> set[str]:
    """Every name the module *binds*. Parsed, so prose about it does not count.

    ``sim.py`` says in its docstring what will one day be in it, and a
    substring test would fail on that sentence -- which is the fastest way to
    get a rule deleted.

    ``ast.AnnAssign`` is walked alongside ``ast.Assign`` because an annotated
    binding is still a binding: ``SimBroker: TypeAlias = ...`` declares the
    name just as surely as ``SimBroker = ...`` does, and dropping the branch
    let that one spelling through.
    """
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            names.update(
                target.id for target in node.targets if isinstance(target, ast.Name)
            )
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            names.update(alias.asname or alias.name.split(".")[0] for alias in node.names)
    return names


@pytest.mark.risk
def test_broker_account_declares_exactly_the_read_surface() -> None:
    """Adding a method here is a deliberate act, and this is the record of it."""
    assert BrokerAccount.__abstractmethods__ == frozenset(
        {"account", "positions", "orders", "activities", "portfolio_history"}
    )


def test_no_sim_broker_exists_yet() -> None:
    """Out of scope: *"No ``SimBroker``, Parquet, DuckDB or backtest worker."*"""
    assert "SimBroker" not in _defined_names(PACKAGE / "engine" / "execution" / "sim.py")
