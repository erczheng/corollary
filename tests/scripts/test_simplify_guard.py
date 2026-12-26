"""scripts/simplify_guard.py: a legibility edit passes, a behavior edit never does.

The simplifier may only make code easier to read. This
guard is what makes that structural: it compares each file's behavior surface
before and after the cleanup. The failures that matter are the quiet ones --
a behavior edit the surface does not see, or a file the guard calls ``OK``
when it could not read it -- so each forbidden class of change has a test
that it is caught, each allowed refactor has a test that it passes, and each
way the guard can fail to read a file has a test that it says so.
"""

from __future__ import annotations

import datetime as dt
import re
import importlib.util
import shutil
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
HOME = SCRIPTS.parent


@pytest.fixture()
def guard(monkeypatch: pytest.MonkeyPatch) -> Iterator[ModuleType]:
    spec = importlib.util.spec_from_file_location("simplify_guard", SCRIPTS / "simplify_guard.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "simplify_guard", module)
    spec.loader.exec_module(module)
    yield module


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    return tmp_path.resolve()


def _ts_unavailable() -> str | None:
    if shutil.which("node") is None:
        return "no `node` on PATH"
    if not (HOME / "web" / "node_modules" / "typescript" / "package.json").is_file():
        return "web/node_modules has no typescript (run `npm ci` in web/)"
    return None


needs_ts = pytest.mark.skipif(_ts_unavailable() is not None, reason=str(_ts_unavailable()))


def _run(guard: ModuleType, repo: Path, name: str, before: str, after: str) -> tuple[int, list[str]]:
    """Write ``before``, snapshot it, write ``after``, and check."""
    path = repo / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(before, encoding="utf-8")
    snap, refused = guard.snapshot(repo, repo, [name])
    assert snap is not None, refused
    path.write_text(after, encoding="utf-8")
    verdicts = guard.check(repo, repo, snap, [name])
    return guard.overall(verdicts), [line for v in verdicts for line in v.lines]


# ----------------------------------------------------------------- python

PY_BASE = '''\
"""Size a trade."""

import logging
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal

log = logging.getLogger(__name__)


class LimitError(ValueError):
    pass


def size(risk: Decimal, ceiling: Decimal, multiplier: int = 100) -> Decimal:
    """How many contracts fit."""
    if risk <= 0 and ceiling > 0:
        raise LimitError("risk must be positive")
    contracts = (ceiling / (risk * multiplier)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    log.info("sized", extra={"event": "trade_sized", "rule": "max_risk_per_trade_pct"})
    return contracts


async def fetch(client) -> int:
    try:
        value = await client.get()
    except TimeoutError:
        return 0
    assert value is not None
    return round(value, 2) + 1
'''

PY_FORBIDDEN = {
    "a changed string literal": ('"risk must be positive"', '"risk must be nonzero"'),
    "a changed log extra key": ('"rule": "max_risk_per_trade_pct"', '"reason": "max_risk_per_trade_pct"'),
    "< became <=": ("risk <= 0", "risk < 0"),
    "a changed number": ("round(value, 2)", "round(value, 3)"),
    "and became or": ("risk <= 0 and ceiling > 0", "risk <= 0 or ceiling > 0"),
    "a changed public default": ("multiplier: int = 100", "multiplier: int = 10"),
    "a renamed public parameter": ("ceiling: Decimal, multiplier", "cap: Decimal, multiplier"),
    "a changed exception type": ('raise LimitError("risk', 'raise ValueError("risk'),
    "a changed caught exception": ("except TimeoutError:", "except OSError:"),
    "a swapped rounding constant": ("rounding=ROUND_HALF_UP", "rounding=ROUND_HALF_EVEN"),
    "round replaced by quantize": ("round(value, 2)", "Decimal(value).quantize(Decimal('0.01'))"),
    "a dropped log call": ('    log.info("sized", extra={"event": "trade_sized", "rule": "max_risk_per_trade_pct"})\n', ""),
    "a dropped assert": ("    assert value is not None\n", ""),
    "a dropped await": ("await client.get()", "client.get()"),
    "a changed keyword name": ("rounding=ROUND_HALF_UP", "mode=ROUND_HALF_UP"),
    "a renamed public function": ("def size(", "def size_trade("),
    "a raise turned into a return": ('raise LimitError("risk must be positive")', 'return LimitError("risk must be positive")'),
}


def test_yield_turned_into_yield_from_is_reported(guard: ModuleType, repo: Path) -> None:
    code, lines = _run(guard, repo, "x.py", "def f(x):\n    yield x\n", "def f(x):\n    yield from x\n")
    assert code == guard.CHANGED
    assert "x.py: removed yield" in lines and "x.py: added yield from" in lines


@pytest.mark.parametrize("word", ["except", "except*"])
def test_a_public_name_bound_in_an_except_handler_is_compared(guard: ModuleType, repo: Path, word: str) -> None:
    before = f"try:\n    from fast import Y\n{word} ImportError:\n    Y = None\n"
    code, lines = _run(guard, repo, "x.py", before, before.replace("Y = None", "Z = None"))
    assert code == guard.CHANGED, lines
    assert "x.py: removed public name Y: Y (assigned)" in lines


@pytest.mark.parametrize("change", list(PY_FORBIDDEN), ids=list(PY_FORBIDDEN))
def test_python_behavior_edit_is_caught(guard: ModuleType, repo: Path, change: str) -> None:
    old, new = PY_FORBIDDEN[change]
    assert old in PY_BASE
    code, lines = _run(guard, repo, "corollary/sizing.py", PY_BASE, PY_BASE.replace(old, new, 1))
    assert code == guard.CHANGED, lines
    assert any("CHANGED" in line for line in lines)


def test_a_changed_comparison_is_named_in_the_report(guard: ModuleType, repo: Path) -> None:
    code, lines = _run(guard, repo, "a.py", PY_BASE, PY_BASE.replace("risk <= 0", "risk < 0"))
    assert code == guard.CHANGED
    assert "a.py: operator '<=' became '<'" in lines


PY_ALLOWED = {
    "renaming a local": PY_BASE.replace("contracts", "whole_contracts"),
    "extracting a named intermediate": PY_BASE.replace(
        "    contracts = (ceiling / (risk * multiplier)).quantize(",
        "    risk_per_lot = risk * multiplier\n    contracts = (ceiling / risk_per_lot).quantize(",
    ),
    "extracting a private helper": PY_BASE.replace(
        "    contracts = (ceiling / (risk * multiplier)).quantize(Decimal(\"1\"), rounding=ROUND_HALF_UP)\n",
        "    contracts = _whole(ceiling / (risk * multiplier))\n",
    )
    + '\n\ndef _whole(amount: Decimal) -> Decimal:\n    return amount.quantize(Decimal("1"), rounding=ROUND_HALF_UP)\n',
    "editing docstrings and comments": PY_BASE.replace('"""How many contracts fit."""', '"""How many whole contracts fit under the ceiling."""\n    # Decimal throughout.')
    .replace('"""Size a trade."""', '"""Size a trade against the per-trade risk ceiling."""'),
    "splitting a long expression across named parts": PY_BASE.replace(
        "    return round(value, 2) + 1\n", "    rounded = round(value, 2)\n    return rounded + 1\n"
    ),
}


@pytest.mark.parametrize("change", list(PY_ALLOWED), ids=list(PY_ALLOWED))
def test_python_legibility_edit_passes(guard: ModuleType, repo: Path, change: str) -> None:
    after = PY_ALLOWED[change]
    assert after != PY_BASE
    code, lines = _run(guard, repo, "corollary/sizing.py", PY_BASE, after)
    assert code == guard.OK, lines


def test_renaming_a_private_helper_passes(guard: ModuleType, repo: Path) -> None:
    before = "def _h(x: int) -> int:\n    return x + 1\n\n\ndef f(y: int) -> int:\n    return _h(y)\n"
    after = before.replace("_h", "_plus_one")
    code, lines = _run(guard, repo, "m.py", before, after)
    assert code == guard.OK, lines


#: The file's own names and its control flow.
PY_FLOW_BASE = '''\
import threading

MAX_TRADE = 7
MAX_DAILY_LOSS = 20
_lock = threading.Lock()


def halt(reason: str) -> None:
    print("halt", reason)


def flatten(reason: str) -> None:
    print("flatten", reason)


def watch(values: list[int]) -> None:
    for x in values:
        if x < 0:
            continue
        with _lock:
            if x > MAX_TRADE:
                halt("trade")
    if MAX_DAILY_LOSS < 0:
        flatten("loss")
'''

PY_FLOW_FORBIDDEN = {
    "one of the file's constants swapped for another": ("x > MAX_TRADE", "x > MAX_DAILY_LOSS"),
    "halt swapped for flatten": ('halt("trade")', 'flatten("trade")'),
    "a lock removed": (
        '        with _lock:\n            if x > MAX_TRADE:\n                halt("trade")\n',
        '        if x > MAX_TRADE:\n            halt("trade")\n',
    ),
    "continue became break": ("            continue\n", "            break\n"),
    "if became while": ("    if MAX_DAILY_LOSS < 0:", "    while MAX_DAILY_LOSS < 0:"),
}


@pytest.mark.parametrize("change", list(PY_FLOW_FORBIDDEN), ids=list(PY_FLOW_FORBIDDEN))
def test_python_name_and_flow_edits_are_caught(guard: ModuleType, repo: Path, change: str) -> None:
    old, new = PY_FLOW_FORBIDDEN[change]
    assert old in PY_FLOW_BASE
    code, lines = _run(guard, repo, "corollary/watch.py", PY_FLOW_BASE, PY_FLOW_BASE.replace(old, new, 1))
    assert code == guard.CHANGED, lines


def test_a_deleted_binding_that_lets_a_builtin_through_is_caught(guard: ModuleType, repo: Path) -> None:
    before = "def total(xs: list[int]) -> int:\n    sum = len\n    return sum(xs)\n"
    after = "def total(xs: list[int]) -> int:\n    return sum(xs)\n"
    code, lines = _run(guard, repo, "m.py", before, after)
    assert code == guard.CHANGED, lines


def test_renaming_names_the_other_version_never_mentions_still_passes(guard: ModuleType, repo: Path) -> None:
    after = PY_FLOW_BASE.replace("for x in values", "for value in values").replace("x < 0", "value < 0")
    after = after.replace("x > MAX_TRADE", "value > MAX_TRADE")
    code, lines = _run(guard, repo, "corollary/watch.py", PY_FLOW_BASE, after)
    assert code == guard.OK, lines


def test_a_python_parse_error_cannot_be_verified(guard: ModuleType, repo: Path) -> None:
    code, lines = _run(guard, repo, "m.py", PY_BASE, PY_BASE + "\ndef broken(:\n")
    assert code == guard.CANNOT_VERIFY
    assert any("does not parse" in line for line in lines)


# ----------------------------------------------------------------- typescript

TSX_BASE = """\
import { formatMoney, formatPercent } from '../lib/format';

function signOf(value: number): string {
  return value < 0 ? '−' : '+';
}

export function PnlCell({ value, digits = 2 }: { value: number; digits?: number }) {
  if (value === 0 && digits > 0) throw new RangeError('zero');
  const row = { side: 'buy', qty: 1 };
  return (
    <td className="font-mono tabular-nums" data-side={row.side}>
      {signOf(value)}{formatMoney(Math.abs(value) * 100)} loss
    </td>
  );
}
"""

TSX_FORBIDDEN = {
    "a changed string literal": ("'buy'", "'sell'"),
    "a minus sign swapped for a hyphen": ("'−'", "'-'"),
    "changed JSX text": (" loss\n", " gain\n"),
    "< became <=": ("value < 0", "value <= 0"),
    "a changed number": ("* 100", "* 1000"),
    "&& became ||": ("value === 0 && digits > 0", "value === 0 || digits > 0"),
    "a changed exported default": ("digits = 2", "digits = 3"),
    "a changed thrown error": ("new RangeError('zero')", "new TypeError('zero')"),
    "a swapped format helper": ("formatMoney(Math.abs", "formatPercent(Math.abs"),
    "a changed object key": ("side: 'buy'", "direction: 'buy'"),
    "a changed JSX attribute": ("data-side=", "data-dir="),
}


@needs_ts
@pytest.mark.parametrize("change", list(TSX_FORBIDDEN), ids=list(TSX_FORBIDDEN))
def test_tsx_behavior_edit_is_caught(guard: ModuleType, repo: Path, change: str) -> None:
    old, new = TSX_FORBIDDEN[change]
    assert old in TSX_BASE
    code, lines = _run(guard, repo, "web/src/components/PnlCell.tsx", TSX_BASE, TSX_BASE.replace(old, new, 1))
    assert code == guard.CHANGED, lines


TS_FLOW_BASE = """\
const MAX_TRADE = 7;
const MAX_DAILY_LOSS = 20;

function halt(reason: string): void {
  console.log('halt', reason);
}

function flatten(reason: string): void {
  console.log('flatten', reason);
}

export function watch(values: number[]): void {
  for (const x of values) {
    if (x < 0) continue;
    if (x > MAX_TRADE) halt('trade');
  }
  if (MAX_DAILY_LOSS < 0) flatten('loss');
}
"""

TS_FLOW_FORBIDDEN = {
    "one of the file's constants swapped for another": ("x > MAX_TRADE", "x > MAX_DAILY_LOSS"),
    "halt swapped for flatten": ("halt('trade')", "flatten('trade')"),
    "continue became break": ("continue;", "break;"),
    "if became while": ("  if (MAX_DAILY_LOSS < 0)", "  while (MAX_DAILY_LOSS < 0)"),
}


@needs_ts
@pytest.mark.parametrize("change", list(TS_FLOW_FORBIDDEN), ids=list(TS_FLOW_FORBIDDEN))
def test_ts_name_and_flow_edits_are_caught(guard: ModuleType, repo: Path, change: str) -> None:
    old, new = TS_FLOW_FORBIDDEN[change]
    assert old in TS_FLOW_BASE
    code, lines = _run(guard, repo, "web/src/lib/watch.ts", TS_FLOW_BASE, TS_FLOW_BASE.replace(old, new, 1))
    assert code == guard.CHANGED, lines


TSX_ALLOWED = {
    "renaming a local": re.sub(r"\brow\b", "fixtureRow", TSX_BASE),
    "renaming a non-exported helper": TSX_BASE.replace("signOf", "signCharacter"),
    "extracting a named intermediate": TSX_BASE.replace(
        "  const row = { side: 'buy', qty: 1 };\n",
        "  const row = { side: 'buy', qty: 1 };\n  const magnitude = Math.abs(value) * 100;\n",
    ).replace("formatMoney(Math.abs(value) * 100)", "formatMoney(magnitude)"),
    "extracting a non-exported helper": TSX_BASE.replace(
        "formatMoney(Math.abs(value) * 100)", "formatMoney(scaled(value))"
    )
    + "\nfunction scaled(amount: number): number {\n  return Math.abs(amount) * 100;\n}\n",
    "adding comments": TSX_BASE.replace(
        "function signOf", "// The sign is text as well as colour (CLAUDE.md).\nfunction signOf"
    ),
}


@needs_ts
@pytest.mark.parametrize("change", list(TSX_ALLOWED), ids=list(TSX_ALLOWED))
def test_tsx_legibility_edit_passes(guard: ModuleType, repo: Path, change: str) -> None:
    after = TSX_ALLOWED[change]
    assert after != TSX_BASE
    code, lines = _run(guard, repo, "web/src/components/PnlCell.tsx", TSX_BASE, after)
    assert code == guard.OK, lines


PY_EARLY_BEFORE = """def accept(order) -> bool:
    if order.qty > 0 and order.price is not None:
        log.info("accepted")
        return True
    return False
"""

PY_EARLY_AFTER = """def accept(order) -> bool:
    if not (order.qty > 0 and order.price is not None):
        return False
    log.info("accepted")
    return True
"""


def test_python_early_return_keeping_the_condition_under_not_passes(guard: ModuleType, repo: Path) -> None:
    code, lines = _run(guard, repo, "m.py", PY_EARLY_BEFORE, PY_EARLY_AFTER)
    assert code == guard.OK, lines


def test_python_early_return_that_inverts_the_comparison_is_caught(guard: ModuleType, repo: Path) -> None:
    inverted = PY_EARLY_AFTER.replace("not (order.qty > 0 and order.price is not None)", "order.qty <= 0 or order.price is None")
    code, lines = _run(guard, repo, "m.py", PY_EARLY_BEFORE, inverted)
    assert code == guard.CHANGED, lines


TS_EARLY_BEFORE = """export function accept(qty: number, price: number | null): boolean {
  if (qty > 0 && price !== null) {
    console.info('accepted');
    return true;
  }
  return false;
}
"""

TS_EARLY_AFTER = """export function accept(qty: number, price: number | null): boolean {
  if (!(qty > 0 && price !== null)) return false;
  console.info('accepted');
  return true;
}
"""


@needs_ts
def test_ts_early_return_keeping_the_condition_under_bang_passes(guard: ModuleType, repo: Path) -> None:
    code, lines = _run(guard, repo, "web/src/lib/accept.ts", TS_EARLY_BEFORE, TS_EARLY_AFTER)
    assert code == guard.OK, lines


@needs_ts
def test_ts_early_return_that_inverts_the_comparison_is_caught(guard: ModuleType, repo: Path) -> None:
    inverted = TS_EARLY_AFTER.replace("!(qty > 0 && price !== null)", "qty <= 0 || price === null")
    code, lines = _run(guard, repo, "web/src/lib/accept.ts", TS_EARLY_BEFORE, inverted)
    assert code == guard.CHANGED, lines


@needs_ts
def test_a_tsx_parse_error_cannot_be_verified(guard: ModuleType, repo: Path) -> None:
    code, lines = _run(guard, repo, "web/src/x.tsx", TSX_BASE, TSX_BASE + "\nexport function (\n")
    assert code == guard.CANNOT_VERIFY, lines


def test_typescript_without_node_cannot_be_verified(guard: ModuleType, repo: Path) -> None:
    """Fails closed: no node is not a pass, whatever the helper would have said."""
    path = repo / "web" / "x.ts"
    path.parent.mkdir(parents=True)
    path.write_text("export const a = 1;\n", encoding="utf-8")
    snap, _ = guard.snapshot(repo, repo, ["web/x.ts"])
    assert snap is not None
    path.write_text("export const a = 2;\n", encoding="utf-8")
    missing = str(repo / "no-such-node.exe")
    verdicts = guard.check(repo, repo, snap, ["web/x.ts"], node=missing)
    assert guard.overall(verdicts) == guard.CANNOT_VERIFY


# ----------------------------------------------------------------- failing closed


def test_an_edited_unsupported_file_cannot_be_verified(guard: ModuleType, repo: Path) -> None:
    code, lines = _run(guard, repo, "web/src/index.css", ".a { color: red; }\n", ".a { color: blue; }\n")
    assert code == guard.CANNOT_VERIFY
    assert any("may not edit a .css file" in line for line in lines)


def test_an_unchanged_file_of_any_type_is_ok(guard: ModuleType, repo: Path) -> None:
    code, _ = _run(guard, repo, "notes.md", "# same\n", "# same\n")
    assert code == guard.OK


def test_a_file_missing_from_the_snapshot_cannot_be_verified(guard: ModuleType, repo: Path) -> None:
    (repo / "a.py").write_text("x = 1\n", encoding="utf-8")
    (repo / "b.py").write_text("y = 1\n", encoding="utf-8")
    snap, _ = guard.snapshot(repo, repo, ["a.py"])
    assert snap is not None
    verdicts = guard.check(repo, repo, snap, ["a.py", "b.py"])
    assert guard.overall(verdicts) == guard.CANNOT_VERIFY


def test_a_snapshot_without_a_manifest_cannot_be_verified(guard: ModuleType, repo: Path) -> None:
    verdicts = guard.check(repo, repo, repo / "nowhere", [])
    assert guard.overall(verdicts) == guard.CANNOT_VERIFY


def test_a_deleted_file_is_a_change(guard: ModuleType, repo: Path) -> None:
    (repo / "a.py").write_text("x = 1\n", encoding="utf-8")
    snap, _ = guard.snapshot(repo, repo, ["a.py"])
    assert snap is not None
    (repo / "a.py").unlink()
    assert guard.overall(guard.check(repo, repo, snap, [])) == guard.CHANGED


# ----------------------------------------------------------------- snapshot and CLI


def test_snapshot_lands_under_scratch_named_by_the_clock(guard: ModuleType, repo: Path) -> None:
    (repo / "a.py").write_text("x = 1\n", encoding="utf-8")
    fixed = dt.datetime(2026, 12, 8, 15, 30, 0, 123456, tzinfo=dt.UTC)
    snap, _ = guard.snapshot(repo, repo, ["a.py"], now=lambda: fixed)
    assert snap == repo / ".claude" / "scratch" / "simplify" / "20261208T153000123456Z"
    assert (snap / "a.py").read_text(encoding="utf-8") == "x = 1\n"
    again, _ = guard.snapshot(repo, repo, ["a.py"], now=lambda: fixed)
    assert again is not None and again != snap


def test_snapshot_refuses_a_path_outside_the_repo(guard: ModuleType, repo: Path, tmp_path_factory: pytest.TempPathFactory) -> None:
    outside = tmp_path_factory.mktemp("outside") / "x.py"
    outside.write_text("x = 1\n", encoding="utf-8")
    assert guard.main(["snapshot", str(outside)], cwd=repo) == guard.USAGE_ERROR


def test_snapshot_refuses_a_missing_file(guard: ModuleType, repo: Path) -> None:
    assert guard.main(["snapshot", "nope.py"], cwd=repo) == guard.USAGE_ERROR


def test_the_cli_round_trip(guard: ModuleType, repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (repo / "a.py").write_text("LIMIT = 7\n", encoding="utf-8")
    assert guard.main(["snapshot", "a.py"], cwd=repo) == guard.OK
    snap = capsys.readouterr().out.strip()
    assert guard.main(["check", snap, "a.py"], cwd=repo) == guard.OK
    (repo / "a.py").write_text("LIMIT = 8\n", encoding="utf-8")
    assert guard.main(["check", snap, "a.py"], cwd=repo) == guard.CHANGED
    out = capsys.readouterr().out
    assert "a.py: literal int 7 became int 8" in out
    assert "-> exit 1 ==" in out
