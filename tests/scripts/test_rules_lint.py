"""scripts/rules_lint.py: the mechanical half of the rules audit.

Every rule gets two synthetic sources: one that must trip it, and a near miss
that must not (the shape in prose, in a comment, in the one file the rule is
about, or a lookalike that is fine). Then the real tree must be clean, and
every scope and allowlist path must still exist, because a rule whose scope
has evaporated passes in silence -- the failure ``tests/test_hard_rules.py``'s
``_sources`` exists to end, applied here.

The ``risk`` marker follows the line at the top of ``tests/engine/test_runtime.py``
(and ``tests/test_hard_rules.py``'s amendment that a leaked credential counts):
a rule is tagged when its failure means money computed in floats, a
multiplier that sizes adjusted contracts wrong, or ``.env`` reaching a
process that must not hold keys. The token and timezone rules are bugs, not
money, and stay bare.
"""

from __future__ import annotations

import importlib.util
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPTS = REPO / "scripts"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("rules_lint", SCRIPTS / "rules_lint.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["rules_lint"] = module
    spec.loader.exec_module(module)
    return module


lint_module = _load()
MONEY_RULES = {rule.id for rule in lint_module.RULES if rule.money}


@pytest.fixture()
def rules_lint() -> Iterator[ModuleType]:
    yield lint_module


def _hits(module: ModuleType, tmp_path: Path, rel: str, text: str, rule_id: str) -> list[str]:
    path = tmp_path / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    found = module.lint(tmp_path, [rel], allowlist=())
    return [hit.message for hit in found if hit.rule == rule_id]


def _case(rule_id: str, rel: str, text: str, *, trips: bool) -> object:
    marks = [pytest.mark.risk] if rule_id in MONEY_RULES else []
    label = f"{rule_id}-{'trips' if trips else 'quiet'}-{rel.rsplit('/', 1)[-1]}"
    return pytest.param(rule_id, rel, text, trips, marks=marks, id=label)


CASES = [
    # PY-DOTENV
    _case("PY-DOTENV", "corollary/api/app.py", "from dotenv import load_dotenv\nload_dotenv()\n", trips=True),
    _case("PY-DOTENV", "corollary/api/boot.py", "import dotenv\n", trips=True),
    _case(
        "PY-DOTENV", "corollary/api/app.py",
        '"""We never call load_dotenv here: the launcher passes --env-file."""\n# import dotenv\n',
        trips=False,
    ),
    _case("PY-DOTENV", "scripts/launch.py", "from dotenv import load_dotenv\n", trips=False),
    # PY-LOG-CONFIG
    _case("PY-LOG-CONFIG", "corollary/api/app.py", "import logging\nlogging.basicConfig(level=10)\n", trips=True),
    _case("PY-LOG-CONFIG", "corollary/x.py", "import logging.config\nlogging.config.dictConfig({})\n", trips=True),
    _case(
        "PY-LOG-CONFIG", "corollary/db/migrations/env.py",
        "from logging.config import fileConfig\nfileConfig('alembic.ini')\n", trips=False,
    ),
    _case("PY-LOG-CONFIG", "corollary/x.py", "import logging\nlog = logging.getLogger(__name__)\n", trips=False),
    # PY-NAIVE-TIME
    _case("PY-NAIVE-TIME", "corollary/x.py", "from datetime import datetime\nt = datetime.utcnow()\n", trips=True),
    _case("PY-NAIVE-TIME", "corollary/x.py", "import datetime as dt\nt = dt.datetime.now()\n", trips=True),
    _case("PY-NAIVE-TIME", "corollary/x.py", "from datetime import date\nd = date.today()\n", trips=True),
    _case("PY-NAIVE-TIME", "corollary/x.py", "from datetime import datetime\nt = datetime.fromtimestamp(0)\n", trips=True),
    _case(
        "PY-NAIVE-TIME", "corollary/x.py",
        "from datetime import UTC, datetime\nt = datetime.now(UTC)\nu = datetime.fromtimestamp(0, tz=UTC)\n"
        "v = clock.now()\n",
        trips=False,
    ),
    # PY-DECIMAL-FROM-FLOAT
    _case("PY-DECIMAL-FROM-FLOAT", "corollary/x.py", "from decimal import Decimal\nx = Decimal(0.1)\n", trips=True),
    _case("PY-DECIMAL-FROM-FLOAT", "corollary/x.py", "from decimal import Decimal\nx = Decimal(float(y))\n", trips=True),
    _case("PY-DECIMAL-FROM-FLOAT", "corollary/x.py", "from decimal import Decimal\nx = Decimal(-2.5)\n", trips=True),
    _case(
        "PY-DECIMAL-FROM-FLOAT", "corollary/x.py",
        "from decimal import Decimal\nx = Decimal('0.1')\ny = Decimal(str(z))\nw = Decimal(7)\n", trips=False,
    ),
    # PY-MONEY-FLOAT
    _case("PY-MONEY-FLOAT", "corollary/engine/ledger.py", "def pnl(x):\n    return float(x)\n", trips=True),
    _case("PY-MONEY-FLOAT", "corollary/engine/risk/limits.py", "def cap(pct: float) -> None: ...\n", trips=True),
    _case("PY-MONEY-FLOAT", "corollary/wire.py", "def f() -> float | None: ...\n", trips=True),
    _case("PY-MONEY-FLOAT", "corollary/engine/execution/sim.py", "fill: float = 0\n", trips=True),
    _case(
        "PY-MONEY-FLOAT", "corollary/engine/execution/alpaca.py",
        "from typing import Any, Callable\n"
        "def __init__(sleep: Callable[[float], Any] | None = None) -> None:\n"
        "    if isinstance(sleep, float):\n        raise TypeError\n"
        "    client = make(timeout=15.0)\n",
        trips=False,
    ),
    _case("PY-MONEY-FLOAT", "corollary/pricing/blackscholes.py", "def iv(x: float) -> float:\n    return float(x)\n", trips=False),
    # PY-SQL-INEXACT
    _case("PY-SQL-INEXACT", "corollary/db/models.py", "from sqlalchemy import Float\n", trips=True),
    _case("PY-SQL-INEXACT", "corollary/db/models.py", "import sqlalchemy as sa\ncol = sa.Column(sa.Numeric(20, 8))\n", trips=True),
    _case(
        "PY-SQL-INEXACT", "corollary/db/migrations/versions/0099_x.py",
        "import sqlalchemy as sa\ncol = sa.Column('p', sa.Float())\n", trips=True,
    ),
    _case("PY-SQL-INEXACT", "corollary/db/types.py", "from sqlalchemy import Numeric\nNumeric(20, 8)\n", trips=False),
    _case(
        "PY-SQL-INEXACT", "corollary/db/models.py",
        "import sqlalchemy as sa\nfrom corollary.db.types import Money\ncol = sa.Column(Money())\nn = stats.Float\n",
        trips=False,
    ),
    # PY-FEED-LITERAL
    _case("PY-FEED-LITERAL", "corollary/data/macro/prices.py", "bars = provider.bars('SPY', feed='iex')\n", trips=True),
    _case("PY-FEED-LITERAL", "corollary/engine/scan.py", "params = {'feed': 'sip'}\n", trips=True),
    _case(
        "PY-FEED-LITERAL", "corollary/engine/scan.py",
        "import os\nfeed = os.environ.get('ALPACA_STOCK_FEED_HISTORICAL', 'iex')\n", trips=True,
    ),
    _case("PY-FEED-LITERAL", "corollary/engine/scan.py", "def load(stock_feed: str = 'iex') -> None: ...\n", trips=True),
    _case(
        "PY-FEED-LITERAL", "corollary/data/providers/alpaca.py",
        "OPTION_FEEDS = frozenset({'opra', 'indicative'})\nparams = {'feed': 'sip'}\n", trips=False,
    ),
    _case(
        "PY-FEED-LITERAL", "corollary/data/macro/prices.py",
        "CONSOLIDATED_FEED = 'sip'\nif feed != CONSOLIDATED_FEED:\n    raise ValueError('not sip')\n"
        "params = {'feed': config.stock}\n",
        trips=False,
    ),
    # PY-SESSION-TIME
    _case("PY-SESSION-TIME", "corollary/engine/scheduler.py", "from datetime import time\nOPEN = time(9, 30)\n", trips=True),
    _case("PY-SESSION-TIME", "corollary/engine/scheduler.py", "import datetime\nCLOSE = datetime.time(16)\n", trips=True),
    _case("PY-SESSION-TIME", "corollary/engine/scheduler.py", "from datetime import time\nX = time(hour=13, minute=0)\n", trips=True),
    _case("PY-SESSION-TIME", "corollary/engine/scheduler.py", "OPEN = '09:30'\n", trips=True),
    _case(
        "PY-SESSION-TIME", "corollary/engine/scheduler.py",
        '"""Runs at 16:00 -- no: "16:00" is in prose here."""\nfrom datetime import time\n'
        "FRED_AT = time(10, 0)\nAUDIT_AT = time(16, 30)\n",
        trips=False,
    ),
    _case("PY-SESSION-TIME", "corollary/calendars.py", "from datetime import time\nNYSE_DEFAULT_CLOSE = time(16, 0)\n", trips=False),
    # PY-MULTIPLIER-100
    _case("PY-MULTIPLIER-100", "corollary/engine/sizing.py", "CONTRACT_MULTIPLIER = 100\n", trips=True),
    _case("PY-MULTIPLIER-100", "corollary/engine/sizing.py", "from decimal import Decimal\nmultiplier: Decimal = Decimal('100')\n", trips=True),
    _case("PY-MULTIPLIER-100", "corollary/engine/sizing.py", "x = book(qty, multiplier=100)\n", trips=True),
    _case("PY-MULTIPLIER-100", "corollary/engine/sizing.py", "def cost(q, multiplier=100): ...\n", trips=True),
    _case("PY-MULTIPLIER-100", "corollary/engine/sizing.py", "terms = {'multiplier': 100}\n", trips=True),
    _case(
        "PY-MULTIPLIER-100", "corollary/engine/sizing.py",
        "multiplier = terms.multiplier\nPERCENT = 100\nx = book(qty, multiplier=terms[symbol])\n", trips=False,
    ),
    # WEB-SPACING-NAME
    _case("WEB-SPACING-NAME", "web/src/index.css", "@theme {\n  --spacing-md: 24px;\n}\n", trips=True),
    _case(
        "WEB-SPACING-NAME", "web/src/index.css",
        "/* never --spacing-md: 24px; */\n@theme {\n  --spacing-gutter: 32px;\n  --spacing-margin-desktop: 48px;\n}\n",
        trips=False,
    ),
    # WEB-DURATION-KEY
    _case("WEB-DURATION-KEY", "web/src/index.css", "@theme {\n  --duration-fast: 100ms;\n}\n", trips=True),
    _case(
        "WEB-DURATION-KEY", "web/src/index.css",
        "/* reads --transition-duration-*, not --duration-*: */\n@theme {\n  --transition-duration-fast: 100ms;\n}\n",
        trips=False,
    ),
    # WEB-OUTLINE-TEXT
    _case("WEB-OUTLINE-TEXT", "web/src/components/Row.tsx", "const c = 'px-2 text-outline'\n", trips=True),
    _case("WEB-OUTLINE-TEXT", "web/src/components/Row.tsx", "<input className=\"placeholder:text-outline-warm\" />\n", trips=True),
    _case("WEB-OUTLINE-TEXT", "web/src/components/Row.tsx", "const c = `hover:text-neutral/80 ${x}`\n", trips=True),
    _case("WEB-OUTLINE-TEXT", "web/src/index.css", ".cap { @apply text-outline-variant; }\n", trips=True),
    _case(
        "WEB-OUTLINE-TEXT", "web/src/components/Row.tsx",
        "// never text-outline here\nconst c = 'text-on-surface-variant border-outline disabled:text-outline "
        "bg-neutral-container text-on-neutral-container'\n",
        trips=False,
    ),
    _case("WEB-OUTLINE-TEXT", "web/src/components/Row.test.tsx", "expect(c).not.toContain('text-outline')\n", trips=False),
    # WEB-MATH-RANDOM
    _case("WEB-MATH-RANDOM", "web/src/lib/mockData.ts", "export const x = Math.random()\n", trips=True),
    _case(
        "WEB-MATH-RANDOM", "web/src/lib/mockData.ts",
        "/** a seeded PRNG, not Math.random() */\nconst note = 'never Math.random()'\nexport const x = rng()\n",
        trips=False,
    ),
    _case("WEB-MATH-RANDOM", "web/src/lib/store.test.ts", "const x = Math.random()\n", trips=False),
    # WEB-STORAGE
    _case("WEB-STORAGE", "web/src/lib/store.ts", "window.localStorage.setItem('mode', 'cash')\n", trips=True),
    _case("WEB-STORAGE", "web/src/hooks/useX.ts", "sessionStorage.getItem('k')\n", trips=True),
    _case("WEB-STORAGE", "web/src/lib/theme.ts", "window.localStorage.getItem(KEY)\n", trips=False),
    _case(
        "WEB-STORAGE", "web/src/lib/store.ts",
        "// a general 'save the store to localStorage' helper is the change rule 5 forbids\n"
        "const why = 'localStorage would restore Cash'\n",
        trips=False,
    ),
    # WEB-REMOTE-ASSET
    _case(
        "WEB-REMOTE-ASSET", "web/index.html",
        '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Montserrat">\n', trips=True,
    ),
    _case("WEB-REMOTE-ASSET", "web/src/index.css", "@import url('https://cdn.example.com/x.css');\n", trips=True),
    _case("WEB-REMOTE-ASSET", "web/index.html", '<script type="module" src="//cdn.example.com/a.js"></script>\n', trips=True),
    _case(
        "WEB-REMOTE-ASSET", "web/index.html",
        '<!-- no <link href="https://fonts.googleapis.com"> here -->\n<link rel="icon" href="/favicon.svg">\n'
        '<script type="module" src="/src/main.tsx"></script>\n',
        trips=False,
    ),
    _case(
        "WEB-REMOTE-ASSET", "web/src/index.css",
        "@import 'tailwindcss';\n@import '@fontsource-variable/montserrat';\n", trips=False,
    ),
]


@pytest.mark.parametrize(("rule_id", "rel", "text", "trips"), CASES)
def test_each_rule_trips_on_its_shape_and_not_on_a_near_miss(
    rules_lint: ModuleType, tmp_path: Path, rule_id: str, rel: str, text: str, trips: bool
) -> None:
    found = _hits(rules_lint, tmp_path, rel, text, rule_id)
    if trips:
        assert found, f"{rule_id} missed its shape in {rel}"
    else:
        assert not found, f"{rule_id} fired on a near miss in {rel}: {found}"


def test_every_rule_has_a_tripping_and_a_quiet_case() -> None:
    covered: dict[str, set[bool]] = {}
    for case in CASES:
        rule_id, _rel, _text, trips = case.values  # type: ignore[attr-defined]
        covered.setdefault(rule_id, set()).add(trips)
    for rule in lint_module.RULES:
        assert covered.get(rule.id) == {True, False}, f"{rule.id} lacks a tripping or a quiet case"


# ----------------------------------------------------------------- the real tree


@pytest.fixture(scope="module")
def real_tree_hits() -> list[object]:
    return list(lint_module.lint(REPO, lint_module.tracked_files(REPO), whole_tree=True))


@pytest.mark.whole_tree
@pytest.mark.parametrize(
    "rule_id",
    [
        pytest.param(rule.id, marks=[pytest.mark.risk] if rule.money else [], id=rule.id)
        for rule in lint_module.RULES
    ]
    + [pytest.param("ALLOWLIST-STALE", id="ALLOWLIST-STALE")],
)
def test_the_real_tree_is_clean(real_tree_hits: list[object], rule_id: str) -> None:
    mine = [hit.render() for hit in real_tree_hits if hit.rule == rule_id]  # type: ignore[attr-defined]
    assert not mine, "\n".join(mine)


@pytest.mark.risk
@pytest.mark.whole_tree
def test_every_rule_scope_and_exemption_still_exists() -> None:
    """A rule whose scope evaporated lints nothing and reports clean."""
    for rule in lint_module.RULES:
        for path in (*rule.scope, *rule.exempt):
            target = REPO / path
            assert (target.is_dir() if path.endswith("/") else target.is_file()), f"{rule.id}: {path} is gone"


@pytest.mark.whole_tree
def test_every_allowlist_entry_names_a_real_file_and_rule_and_a_reason() -> None:
    for path, rule_id, snippet, reason in lint_module.ALLOWLIST:
        assert (REPO / path).is_file(), path
        assert rule_id in lint_module.RULE_IDS, rule_id
        assert snippet and reason.startswith("pre-existing"), (path, rule_id)


def test_a_stale_allowlist_entry_is_itself_a_hit(rules_lint: ModuleType, tmp_path: Path) -> None:
    (tmp_path / "corollary").mkdir()
    (tmp_path / "corollary" / "x.py").write_text("x = 1\n", encoding="utf-8")
    stale = (("corollary/x.py", "PY-SESSION-TIME", "time(16, 0)", "pre-existing, test"),)
    hits = rules_lint.lint(tmp_path, ["corollary/x.py"], whole_tree=True, allowlist=stale)
    assert [h.rule for h in hits] == ["ALLOWLIST-STALE"]


def test_an_allowlisted_hit_is_quiet_and_its_neighbour_is_not(rules_lint: ModuleType, tmp_path: Path) -> None:
    (tmp_path / "corollary").mkdir()
    text = "from datetime import time\n_MARKET_CLOSE = time(16, 0)\nOPEN = time(9, 30)\n"
    (tmp_path / "corollary" / "x.py").write_text(text, encoding="utf-8")
    allow = (("corollary/x.py", "PY-SESSION-TIME", "_MARKET_CLOSE = time(16, 0)", "pre-existing, test"),)
    hits = rules_lint.lint(tmp_path, ["corollary/x.py"], whole_tree=True, allowlist=allow)
    assert [(h.rule, h.line) for h in hits] == [("PY-SESSION-TIME", 3)]


def test_a_byte_order_mark_hides_nothing(rules_lint: ModuleType, tmp_path: Path) -> None:
    """PowerShell writes one, and Python imports the file all the same."""
    assert _hits(rules_lint, tmp_path, "corollary/x.py", "\ufeffimport dotenv\n", "PY-DOTENV")


def test_python_that_does_not_parse_is_a_hit_not_a_pass(rules_lint: ModuleType, tmp_path: Path) -> None:
    assert _hits(rules_lint, tmp_path, "corollary/x.py", "import dotenv\ndef (\n", "LINT-UNREADABLE")


# ----------------------------------------------------------------- comment blanking


def test_blanking_keeps_line_numbers_and_strings(rules_lint: ModuleType) -> None:
    text = "const a = 'x' // it's a comment\n/* 'b' */ const url = 'https://x.y'\nconst t = `a${f('}')}b`\n"
    blanked = rules_lint.blank_ts(text, strings=False)
    assert blanked.count("\n") == text.count("\n")
    assert "comment" not in blanked and "'b'" not in blanked
    assert "https://x.y" in blanked, "a // inside a string is not a comment"
    assert "f('}')" in blanked


def test_a_quote_in_a_regex_literal_opens_no_string(rules_lint: ModuleType) -> None:
    text = "const re = /['\"]/g\nconst c = 'text-outline'\n"
    found = rules_lint.blank_ts(text, strings=False)
    assert "text-outline" in found
    hits = list(rules_lint.RULES[[r.id for r in rules_lint.RULES].index("WEB-OUTLINE-TEXT")].check(
        rules_lint.Source("web/src/x.ts", text, text.splitlines())
    ))
    assert [line for line, _ in hits] == [2]


def test_division_is_not_a_regex(rules_lint: ModuleType) -> None:
    text = "const half = total / 2 // localStorage\nconst x = a / b / c\n"
    assert "localStorage" not in rules_lint.blank_ts(text, strings=True)


# ----------------------------------------------------------------- the command line


def test_the_cli_exits_by_what_it_found(rules_lint: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "corollary").mkdir()
    clean = tmp_path / "corollary" / "a.py"
    clean.write_text("x = 1\n", encoding="utf-8")
    assert rules_lint.main(["--root", str(tmp_path), "--part", "backend", str(clean)]) == rules_lint.OK
    dirty = tmp_path / "corollary" / "b.py"
    dirty.write_text("import dotenv\n", encoding="utf-8")
    assert rules_lint.main(["--root", str(tmp_path), str(dirty)]) == rules_lint.HITS
    out = capsys.readouterr().out
    assert "corollary/b.py:1 PY-DOTENV" in out
    assert rules_lint.main(["--root", str(tmp_path), str(tmp_path / "corollary" / "nope.py")]) == rules_lint.USAGE_ERROR
    assert rules_lint.main(["--root", str(tmp_path), "--part", "nonsense"]) == rules_lint.USAGE_ERROR


def test_a_part_selects_only_its_rules(rules_lint: ModuleType, tmp_path: Path) -> None:
    (tmp_path / "corollary").mkdir()
    (tmp_path / "corollary" / "b.py").write_text("import dotenv\n", encoding="utf-8")
    assert rules_lint.main(["--root", str(tmp_path), "--part", "web"]) == rules_lint.OK
    assert rules_lint.main(["--root", str(tmp_path), "--part", "backend"]) == rules_lint.HITS


# ----------------------------------------------------------------- TypeScript, by the parser
#
# The parser distinguishes JSX closing tags and apostrophes in JSX text from
# regexes and strings, so a rule-5 storage call after either is still caught.


@pytest.mark.parametrize(
    "line",
    [
        "const c = <tr><td>1</td>{localStorage.getItem('mode')}</tr>;",
        "const c = <p>Don't {String(window.sessionStorage.length)}</p>;",
        "const c = <p>// not a comment {localStorage.clear()}</p>;",
        "const c = <a href='x'>/</a>; localStorage.setItem('k', 'v');",
    ],
)
def test_storage_after_jsx_text_or_a_closing_tag_is_still_found(
    rules_lint: ModuleType, tmp_path: Path, line: str
) -> None:
    assert _hits(rules_lint, tmp_path, "web/src/components/Row.tsx", line + "\n", "WEB-STORAGE")


def test_jsx_text_and_comments_that_mention_storage_are_quiet(rules_lint: ModuleType, tmp_path: Path) -> None:
    text = "// localStorage is theme.ts's alone\nconst c = <p>Never localStorage here</p>;\n"
    assert not _hits(rules_lint, tmp_path, "web/src/components/Row.tsx", text, "WEB-STORAGE")


# A comment on the same line as the token before it is that token's trailing
# trivia, so it must be stripped like a leading comment.
@pytest.mark.parametrize(
    ("rule", "line"),
    [
        ("WEB-STORAGE", "const a = 1; // localStorage is theme.ts's alone"),
        ("WEB-STORAGE", "foo(/* sessionStorage.clear() */ b);"),
        ("WEB-MATH-RANDOM", "const r = seeded(); // never Math.random()"),
        ("WEB-MATH-RANDOM", "const r = pick(/* Math.random() */ rng);"),
        ("WEB-OUTLINE-TEXT", "const c = 'px-2'; // text-outline is not a text colour"),
        ("WEB-OUTLINE-TEXT", "const c = cx('px-2' /* text-outline-warm */);"),
    ],
)
def test_a_trailing_comment_is_a_comment(rules_lint: ModuleType, tmp_path: Path, rule: str, line: str) -> None:
    assert not _hits(rules_lint, tmp_path, "web/src/components/Row.tsx", line + "\n", rule)


@pytest.mark.parametrize(
    ("rule", "line"),
    [
        ("WEB-STORAGE", "/** @type {string} // x */ let m = localStorage;"),
        ("WEB-MATH-RANDOM", "/** @param {number} n // seed */ export const r = (n: number) => Math.random() * n;"),
        ("WEB-STORAGE", "/* a // b */ sessionStorage.clear();"),
    ],
)
def test_code_after_a_comment_holding_slashes_is_still_code(
    rules_lint: ModuleType, tmp_path: Path, rule: str, line: str
) -> None:
    """A `//` inside `/** … */` must not start a line comment past its `*/`."""
    assert _hits(rules_lint, tmp_path, "web/src/components/Row.tsx", line + "\n", rule)


@pytest.mark.parametrize(
    "line",
    [
        "const c = <td>// a{localStorage.clear()}</td>;",
        "const c = <td>/* a */{localStorage.clear()}</td>;",
    ],
)
def test_comment_shaped_jsx_text_is_still_text(rules_lint: ModuleType, tmp_path: Path, line: str) -> None:
    """The trailing walk lands in JSX text after ``<td>``; that range is text, not a comment."""
    assert _hits(rules_lint, tmp_path, "web/src/components/Row.tsx", line + "\n", "WEB-STORAGE")


def test_typescript_the_parser_cannot_read_is_a_hit_not_a_pass(
    rules_lint: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(rules_lint.shutil, "which", lambda _name: None)
    monkeypatch.setattr(rules_lint, "_TS_BLANKED", {})
    rel = "web/src/lib/fresh.ts"
    (tmp_path / rel).parent.mkdir(parents=True)
    (tmp_path / rel).write_text("export const x = 1;\n", encoding="utf-8")
    hits = rules_lint.lint(tmp_path, [rel], allowlist=())
    assert [(h.rule, h.path) for h in hits] == [("LINT-UNREADABLE", rel)]
