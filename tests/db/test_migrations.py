"""Alembic, wired for the first time.

The load-bearing test is ``test_upgrade_head_matches_the_models``: it
autogenerates a diff between the migrated database and ``Base.metadata`` and
requires it to be empty. Without it, a hand-written migration and the models
drift and nothing notices until a query fails at runtime.

The seed values are duplicated between the migration and ``seed.py`` on
purpose — a migration is a frozen record of what the schema was on the day,
so it must not import defaults that can change underneath it. The duplication
is safe only because ``test_migration_seed_matches_the_seed_module`` fails
the moment the two disagree.
"""

import ast
import shutil
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import CheckConstraint, Engine, inspect
from sqlalchemy.orm import Session

from corollary.db.models import Base, DataFeed, EngineState, NotificationRoute, RiskLimit
from corollary.db.seed import (
    DATA_FEED_DEFAULTS,
    NOTIFICATION_ROUTE_DEFAULTS,
    RISK_LIMIT_DEFAULTS,
)
from corollary.db.session import create_db_engine, sqlite_url

REPO_ROOT = Path(__file__).resolve().parents[2]
ALEMBIC_INI = REPO_ROOT / "alembic.ini"

EXPECTED_TABLES = {
    # 0001 — config, audit, engine state
    "risk_limit",
    "data_feed",
    "notification_route",
    "audit_log",
    "engine_state",
    # 0002 — the ledger
    "fill",
    "realized_trade",
    "mleg_group",
    "mleg_leg",
    # 0004 — the refusals, kept so a gap in P&L can state its cause
    "ledger_rejection",
    # 0005 -- the bell's rows, and every delivery attempt behind them
    "notification",
    "notification_delivery",
    # 0007 -- FRED observations, the risk-free rate's source (decision 19)
    "fred_observation",
    # 0008 -- step 4: the article store, manual watches, the tradeability cache
    "news_article",
    "news_article_ticker",
    "watch_symbol",
    "ticker_tradeability",
    # 0009 -- owner decision Q12: the vendor's IPO date, cached per ticker
    "ticker_ipo_date",
    # 0010 -- step 4: the SPDR sector seed, built from SEC N-PORT
    "spdr_holdings_snapshot",
    "spdr_holding",
    # 0012 -- Q17: the OpenFIGI ISIN -> ticker cache
    "isin_ticker",
    # 0013 -- step 5: one label per (article, ticker, source)
    "sentiment_label",
    # 0014 -- step 6: the self-audit's runs, grades, counts and per-source state
    "audit_run",
    "label_outcome",
    "sentiment_accuracy",
    "sentiment_source_status",
    # 0015 -- step 7: the News calendar (Q22: merged second, renumbered from 0014).
    "calendar_event",
    # 0017 (R3's ``sentiment_accuracy.sessions``) adds a column, no table.
    # 0018 -- R4: the void tool's copy of a voided run's grades
    "label_outcome_voided",
    # 0019 -- U6d: economic first prints (Q22: numbered at merge, after 0018)
    "econ_release_value",
    "econ_release_fetch",
    # 0021 -- step 8, U3: the composite's raw components (Q22: numbered at merge)
    "composite_component_value",
    # 0022 -- step 9, U3: social counting's buckets, cursors and coverage
    "social_bucket",
    "social_cursor",
    "social_coverage",
    # 0023 -- step 9, U8: analyst consensus periods and fetch records
    "analyst_consensus",
    "analyst_consensus_fetch",
}

#: Everything 0023 created.
_0023_TABLES = {"analyst_consensus", "analyst_consensus_fetch"}

#: Everything 0022 created -- and 0023's with it, which revises it.
_0022_TABLES = {"social_bucket", "social_cursor", "social_coverage"} | _0023_TABLES

#: Everything 0021 created -- and 0022's with it, which revises it.
_0021_TABLES = {"composite_component_value"} | _0022_TABLES

#: Everything 0019 created -- and 0021's with it: 0020 adds no table, and
#: 0021 revises 0020, which revises 0019, so a downgrade below 0019 takes it.
_0019_TABLES = {"econ_release_value", "econ_release_fetch"} | _0021_TABLES

#: Everything 0018 created -- and 0019's tables with it, which revise it.
_0018_TABLES = {"label_outcome_voided"} | _0019_TABLES

#: Everything 0015 created -- and, since 0016, 0017, 0018 and 0019 each
#: revise the one before, 0018's and 0019's tables with it, so every
#: downgrade below 0015 that subtracts this subtracts all of them.
_0015_TABLES = {"calendar_event"} | _0018_TABLES

#: Everything 0014 created -- and every later revision's tables with it
#: (``_0015_TABLES``: 0015 through 0019), so every downgrade below 0014 that
#: subtracts this subtracts them all.
_0014_TABLES = {
    "audit_run",
    "label_outcome",
    "sentiment_accuracy",
    "sentiment_source_status",
} | _0015_TABLES

#: Everything 0013 created -- and 0014's tables with it, which revise it, so
#: every downgrade below 0013 that subtracts this subtracts both.
_0013_TABLES = {"sentiment_label"} | _0014_TABLES

#: Everything 0012 created.
_0012_TABLES = {"isin_ticker"}

#: Everything 0010 created.
_0010_TABLES = {"spdr_holdings_snapshot", "spdr_holding"}

#: Everything 0008 created, so a downgrade past it can say so once.
_0008_TABLES = {
    "news_article",
    "news_article_ticker",
    "watch_symbol",
    "ticker_tradeability",
}


def _config(url: str) -> Config:
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


@pytest.fixture
def migrated(db_path: Path) -> Engine:
    """A database built by ``alembic upgrade head``, not by create_all()."""
    url = sqlite_url(db_path)
    command.upgrade(_config(url), "head")
    return create_db_engine(url)


def test_alembic_ini_exists() -> None:
    assert ALEMBIC_INI.is_file()


def test_upgrade_head_creates_every_table_the_models_declare(
    migrated: Engine,
) -> None:
    tables = set(inspect(migrated).get_table_names())
    assert EXPECTED_TABLES <= tables


def test_0005_downgrades_to_0004_and_back(db_path: Path) -> None:
    """The notification tables come and go alone; nothing earlier is touched."""
    url = sqlite_url(db_path)
    cfg = _config(url)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "0004")
    eng = create_db_engine(url)
    tables = set(inspect(eng).get_table_names())
    eng.dispose()
    assert "notification" not in tables
    assert "notification_delivery" not in tables
    # Everything newer than 0004 goes with it -- 0007's and 0008's included.
    assert EXPECTED_TABLES - {
        "notification",
        "notification_delivery",
        "fred_observation",
        "ticker_ipo_date",
    } - _0008_TABLES - _0010_TABLES - _0012_TABLES - _0013_TABLES - _0014_TABLES <= tables

    command.upgrade(cfg, "head")
    eng = create_db_engine(url)
    tables = set(inspect(eng).get_table_names())
    eng.dispose()
    assert EXPECTED_TABLES <= tables


def test_there_is_exactly_one_head(db_path: Path) -> None:
    """Two revisions revising 0001 breaks ``alembic upgrade head`` outright.

    Steps 5 and 6 both want new tables and both run against ``0002``, in
    parallel. Either one adding its own revision on top of ``0001`` gives
    Alembic two heads and an ambiguous target — which is why the ledger
    schema is one revision written ahead of both, and why this test exists
    rather than the convention being left to memory.

    ``0009`` is the head now: owner decision Q12's ``ticker_ipo_date``, the
    vendor's IPO date cached per ticker. ``0008`` before it: step 4's article store, manual watches, the
    tradeability cache, the ``watchlist`` audit category and the
    ``watchlist_changed`` routes. ``0007`` before it added
    ``fred_observation``, the risk-free rate's source. ``0006`` before it seeded the routing for the owner's own actions,
    ``0005`` added ``notification`` and ``notification_delivery``,
    the tables rule 9's halt alert lands in, and ``0004`` ``ledger_rejection``.
    """
    script = ScriptDirectory.from_config(_config(sqlite_url(db_path)))
    # 0023 (step 9 U8's analyst consensus) revises 0022 (step 9 U3's social
    # tables), which revises 0021 (step 8 U3's
    # composite_component_value), which revises 0020 (Q24a's
    # off_watch_unverdicted), which revises 0019 (U6d's econ tables), which
    # revises 0018 (R4's void tool): Q22 numbers a revision at merge.
    assert script.get_heads() == ["0023"]


VERSIONS_DIR = REPO_ROOT / "corollary" / "db" / "migrations" / "versions"


def _string_tuple(value: ast.expr) -> tuple[str, ...] | None:
    """``value`` as a tuple of strings if it is a tuple of string literals --
    a merge revision's ``down_revision`` -- else ``None``."""
    if not isinstance(value, ast.Tuple):
        return None
    strings: list[str] = []
    for element in value.elts:
        if not (isinstance(element, ast.Constant) and isinstance(element.value, str)):
            return None
        strings.append(element.value)
    return tuple(strings)


def _declared(path: Path, name: str) -> object:
    """The literal a revision file assigns to module-level ``name``, read by
    parsing -- never by importing, and never through Alembic, whose scan is
    exactly what hides a duplicate. A constant, or a tuple of string
    constants (a merge revision's ``down_revision``), which
    :func:`_revision_chain_problems` then reports as non-linear."""
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            targets, value = [node.target.id], node.value
        elif isinstance(node, ast.Assign):
            targets = [t.id for t in node.targets if isinstance(t, ast.Name)]
            value = node.value
        else:
            continue
        if name in targets:
            if isinstance(value, ast.Constant):
                return value.value
            strings = _string_tuple(value) if value is not None else None
            if strings is None:
                raise AssertionError(f"{path.name}: {name} is not a literal")
            return strings
    raise AssertionError(f"{path.name}: declares no {name}")


def _revision_chain_problems(versions: Path) -> list[str]:
    """Every way the files in ``versions`` fail to be one linear chain.

    Each file must declare a ``revision`` no other file declares, and walking
    ``down_revision`` from the head to ``None`` must visit every file exactly
    once. A merge revision (a tuple ``down_revision``) is reported too: the
    history is linear, and a merge would be a deliberate change to this test.
    """
    files = sorted(p for p in versions.glob("*.py") if p.name != "__init__.py")
    problems: list[str] = []
    by_revision: dict[object, list[str]] = {}
    down: dict[object, object] = {}
    for path in files:
        revision = _declared(path, "revision")
        by_revision.setdefault(revision, []).append(path.name)
        down[revision] = _declared(path, "down_revision")
    for revision, names in sorted(by_revision.items(), key=lambda item: str(item[0])):
        if len(names) > 1:
            problems.append(f"revision {revision!r} is declared by {len(names)} files: {names}")
    for revision, parent in sorted(down.items(), key=lambda item: str(item[0])):
        if parent is not None and not isinstance(parent, str):
            problems.append(f"revision {revision!r} has a non-linear down_revision {parent!r}")
    parents = set(down.values())
    heads = sorted(str(r) for r in down if r not in parents)
    if len(heads) != 1:
        return problems + [f"expected one head, found {heads}"]
    walked: list[object] = []
    at: object = heads[0]
    while at is not None and at in down and at not in walked:
        walked.append(at)
        at = down[at]
    if at is not None:
        problems.append(f"the chain from {heads[0]!r} breaks at {at!r}")
    if len(walked) != len(files):
        unreached = sorted(
            name for r, names in by_revision.items() if r not in walked for name in names
        )
        problems.append(
            f"the chain from {heads[0]!r} visits {len(walked)} revision(s) for "
            f"{len(files)} file(s); unreached: {unreached or 'none (a duplicate)'}"
        )
    return problems


def test_every_revision_file_is_one_link_in_one_chain() -> None:
    """Two branches each adding ``0019`` under different file names merge
    cleanly in git, and Alembic then only *warns* "Revision 0019 is present
    more than once" and keeps one of the two -- so the other's DDL never runs,
    and ``test_there_is_exactly_one_head`` still passes. This reads the files
    themselves rather than Alembic's deduplicated map."""
    assert _revision_chain_problems(VERSIONS_DIR) == []


def test_the_chain_guard_catches_a_second_file_declaring_a_revision(tmp_path: Path) -> None:
    """The guard above, proven to bite: a scratch copy of the directory with a
    second ``0019`` beside the real one -- the shape the merge would produce."""
    scratch = tmp_path / "versions"
    shutil.copytree(VERSIONS_DIR, scratch, ignore=shutil.ignore_patterns("__pycache__"))
    (scratch / "0019_another_branch.py").write_text(
        'revision: str = "0019"\ndown_revision: str | None = "0018"\n', encoding="utf-8"
    )
    problems = _revision_chain_problems(scratch)
    assert any("revision '0019' is declared by 2 files" in p for p in problems)
    assert any("visits" in p for p in problems)

    # And one dangling off the chain, which no head reaches, is caught too.
    (scratch / "0019_another_branch.py").unlink()
    (scratch / "0099_dangling.py").write_text(
        'revision = "0099"\ndown_revision = "0007"\n', encoding="utf-8"
    )
    assert any("expected one head" in p for p in _revision_chain_problems(scratch))


def test_the_chain_guard_reports_a_merge_revision_as_non_linear(tmp_path: Path) -> None:
    """A tuple ``down_revision`` -- Alembic's merge revision -- is read as the
    tuple it is and reported, rather than refused as "not a literal" before
    the guard's own check can say what is wrong."""
    scratch = tmp_path / "versions"
    shutil.copytree(VERSIONS_DIR, scratch, ignore=shutil.ignore_patterns("__pycache__"))
    (scratch / "0099_merge.py").write_text(
        'revision = "0099"\ndown_revision = ("0019", "0018")\n', encoding="utf-8"
    )
    assert _declared(scratch / "0099_merge.py", "down_revision") == ("0019", "0018")
    problems = _revision_chain_problems(scratch)
    assert "revision '0099' has a non-linear down_revision ('0019', '0018')" in problems

    # A tuple of anything but string literals is still no literal.
    (scratch / "0099_merge.py").write_text(
        'revision = "0099"\ndown_revision = ("0019", PARENT)\n', encoding="utf-8"
    )
    with pytest.raises(AssertionError, match="down_revision is not a literal"):
        _revision_chain_problems(scratch)


def test_0009_downgrades_to_0008_and_back(db_path: Path) -> None:
    """``ticker_ipo_date`` comes and goes alone; 0008's tables are untouched."""
    url = sqlite_url(db_path)
    cfg = _config(url)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "0008")
    eng = create_db_engine(url)
    tables = set(inspect(eng).get_table_names())
    eng.dispose()
    assert "ticker_ipo_date" not in tables
    assert EXPECTED_TABLES - {"ticker_ipo_date"} - _0010_TABLES - _0012_TABLES - _0013_TABLES - _0014_TABLES <= tables

    command.upgrade(cfg, "head")
    eng = create_db_engine(url)
    tables = set(inspect(eng).get_table_names())
    eng.dispose()
    assert EXPECTED_TABLES <= tables



def test_0014_seeds_the_sentiment_audit_requested_routes_and_downgrades_to_0013(
    db_path: Path,
) -> None:
    """Bell off, Discord on (decision 20's info defaults), folded into 0014."""
    url = sqlite_url(db_path)
    cfg = _config(url)
    command.upgrade(cfg, "head")
    routes = _route_rows(url)
    assert routes[("sentiment_audit_requested", "bell")] is False
    assert routes[("sentiment_audit_requested", "discord")] is True
    at_head = len(routes)

    command.downgrade(cfg, "0013")
    routes = _route_rows(url)
    assert not {event for event, _channel in routes} & {
        "sentiment_audit_requested", "sentiment_demoted", "sentiment_repromoted"
    }
    # 0014's six sentiment rows, and 0015's two ``calendar_changed`` rows,
    # 0016's four Cash session rows and 0018's two ``sentiment_audit_voided``
    # rows with them, since each revises the one before.
    assert len(routes) == at_head - 14

    command.upgrade(cfg, "head")
    assert _route_rows(url)[("sentiment_audit_requested", "discord")] is True


def test_0011_seeds_the_spdr_seed_amended_routes_and_downgrades_to_0010(
    db_path: Path,
) -> None:
    """Bell off, Discord on (decision 20's info defaults); route rows only, no schema."""
    url = sqlite_url(db_path)
    cfg = _config(url)
    command.upgrade(cfg, "head")
    routes = _route_rows(url)
    assert routes[("spdr_seed_amended", "bell")] is False
    assert routes[("spdr_seed_amended", "discord")] is True

    command.downgrade(cfg, "0010")
    routes = _route_rows(url)
    assert not {event for event, _channel in routes} & {"spdr_seed_amended"}
    assert len(routes) == 28
    eng = create_db_engine(url)
    tables = set(inspect(eng).get_table_names())
    eng.dispose()
    assert EXPECTED_TABLES - _0012_TABLES - _0013_TABLES - _0014_TABLES <= tables  # 0011 dropped nothing

    command.upgrade(cfg, "head")
    assert _route_rows(url)[("spdr_seed_amended", "discord")] is True


def test_0011_leaves_rows_the_seed_already_wrote(db_path: Path) -> None:
    """``seed.py`` runs on every startup; an edited row must survive 0011."""
    url = sqlite_url(db_path)
    cfg = _config(url)
    command.upgrade(cfg, "0010")
    eng = create_db_engine(url)
    with Session(eng) as sess:
        sess.add(NotificationRoute(event="spdr_seed_amended", channel="discord", enabled=False))
        sess.commit()
    eng.dispose()

    command.upgrade(cfg, "head")
    routes = _route_rows(url)
    assert routes[("spdr_seed_amended", "discord")] is False
    assert routes[("spdr_seed_amended", "bell")] is False


def test_0012_downgrades_to_0011_and_back(db_path: Path) -> None:
    """``isin_ticker`` comes and goes alone; 0011's routes and 0010's tables stay."""
    url = sqlite_url(db_path)
    cfg = _config(url)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "0011")
    eng = create_db_engine(url)
    tables = set(inspect(eng).get_table_names())
    eng.dispose()
    assert tables & (_0012_TABLES | _0013_TABLES | _0014_TABLES) == set()
    assert EXPECTED_TABLES - _0012_TABLES - _0013_TABLES - _0014_TABLES <= tables
    assert _route_rows(url)[("spdr_seed_amended", "discord")] is True

    command.upgrade(cfg, "head")
    eng = create_db_engine(url)
    tables = set(inspect(eng).get_table_names())
    eng.dispose()
    assert EXPECTED_TABLES <= tables


def test_0015_seeds_the_calendar_changed_routes_and_downgrades_them(
    db_path: Path,
) -> None:
    """Unit 7.3: decision 20's info defaults."""
    url = sqlite_url(db_path)
    cfg = _config(url)
    command.upgrade(cfg, "head")
    routes = _route_rows(url)
    assert routes[("calendar_changed", "bell")] is False
    assert routes[("calendar_changed", "discord")] is True

    command.downgrade(cfg, "0014")
    routes = _route_rows(url)
    assert not {event for event, _channel in routes} & {"calendar_changed"}
    # 0014's 36, every one of 0014's sentiment rows still there.
    assert len(routes) == 36

    command.upgrade(cfg, "head")
    assert _route_rows(url)[("calendar_changed", "discord")] is True


def test_0015_leaves_calendar_routes_the_seed_already_wrote(db_path: Path) -> None:
    """``seed.py`` runs on every startup; an edited row must survive 0015."""
    url = sqlite_url(db_path)
    cfg = _config(url)
    command.upgrade(cfg, "0014")
    eng = create_db_engine(url)
    with Session(eng) as sess:
        sess.add(NotificationRoute(event="calendar_changed", channel="discord", enabled=False))
        sess.commit()
    eng.dispose()

    command.upgrade(cfg, "head")
    routes = _route_rows(url)
    assert routes[("calendar_changed", "discord")] is False
    assert routes[("calendar_changed", "bell")] is False


def test_0015_downgrades_to_0014_and_back(db_path: Path) -> None:
    """``calendar_event`` comes and goes with the later revisions' tables
    (0018's and 0019's, in ``_0015_TABLES``); 0014's audit tables, 0013's
    labels and 0012's cache stay."""
    url = sqlite_url(db_path)
    cfg = _config(url)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "0014")
    eng = create_db_engine(url)
    tables = set(inspect(eng).get_table_names())
    eng.dispose()
    assert tables & _0015_TABLES == set()
    assert EXPECTED_TABLES - _0015_TABLES <= tables

    command.upgrade(cfg, "head")
    eng = create_db_engine(url)
    tables = set(inspect(eng).get_table_names())
    indexes = {ix["name"] for ix in inspect(eng).get_indexes("calendar_event")}
    columns = {c["name"]: c for c in inspect(eng).get_columns("calendar_event")}
    checks = {ck["name"] for ck in inspect(eng).get_check_constraints("calendar_event")}
    eng.dispose()
    assert EXPECTED_TABLES <= tables
    assert "ix_calendar_event_date" in indexes
    # Decision 7's earnings session survives the round trip, nullable.
    assert columns["session"]["nullable"] is True
    # Q15's IPO-only columns (amended into the calendar migration in-branch,
    # unit 7.2b-F, when it was still numbered 0013) come
    # back too, every one nullable.
    for name in ("exchange", "shares", "price_low", "price_high", "ipo_status"):
        assert columns[name]["nullable"] is True, name
    assert {
        "ck_calendar_event_ipo_fields",
        "ck_calendar_event_exchange",
        "ck_calendar_event_shares",
        "ck_calendar_event_price_low",
        "ck_calendar_event_price_high",
        "ck_calendar_event_price_pair",
        "ck_calendar_event_ipo_status",
    } <= checks


# Autogenerate does not compare CHECK constraints; run the same rows against
# both the migrated schema and the models'.
_ISIN_TICKER_CASES = [
    # (isin, ticker, composite_figi, source, accepted)
    ("IE000S9YS762", "LIN", "BBG01FND0CC1", "openfigi", True),
    ("US0846707026", "BRK.B", None, "openfigi", True),
    ("IE000S9YS76", "LIN", None, "openfigi", False),  # ck_isin_ticker_isin: eleven
    ("ie000s9ys762", "LIN", None, "openfigi", False),  # ck_isin_ticker_isin: lower case
    ("IE000S9YS762", "", None, "openfigi", False),  # ck_isin_ticker_ticker: empty
    ("IE000S9YS762", "lin", None, "openfigi", False),  # ck_isin_ticker_ticker: lower
    ("IE000S9YS762", "LIN", "BBG01FND0CC", "openfigi", False),  # composite: eleven
    ("IE000S9YS762", "LIN", None, "name", False),  # ck_isin_ticker_source
]


@pytest.mark.parametrize("built_by", ["alembic", "models"])
@pytest.mark.parametrize(
    ("isin", "ticker", "composite_figi", "source", "accepted"), _ISIN_TICKER_CASES
)
def test_0012_isin_ticker_checks(
    db_path: Path,
    built_by: str,
    isin: str,
    ticker: str,
    composite_figi: str | None,
    source: str,
    accepted: bool,
) -> None:
    from datetime import datetime, timezone

    from sqlalchemy.exc import IntegrityError

    from corollary.db.models import IsinTicker

    url = sqlite_url(db_path)
    if built_by == "alembic":
        command.upgrade(_config(url), "head")
        eng = create_db_engine(url)
    else:
        eng = create_db_engine(url)
        Base.metadata.create_all(eng)
    row = IsinTicker(
        isin=isin,
        ticker=ticker,
        composite_figi=composite_figi,
        source=source,
        resolved_at=datetime(2026, 10, 1, 14, 0, tzinfo=timezone.utc),
    )
    try:
        if not accepted:
            with Session(eng) as sess:
                sess.add(row)
                with pytest.raises(IntegrityError):
                    sess.commit()
            return
        with Session(eng) as sess:
            sess.add(row)
            sess.commit()
        with Session(eng) as sess:
            stored = sess.get(IsinTicker, isin)
            assert stored is not None
            assert stored.resolved_at == datetime(2026, 10, 1, 14, 0, tzinfo=timezone.utc)
            assert stored.resolved_at.tzinfo is not None
    finally:
        eng.dispose()


def test_0010_downgrades_to_0009_and_back(db_path: Path) -> None:
    """The two snapshot tables come and go together; 0009's are untouched."""
    url = sqlite_url(db_path)
    cfg = _config(url)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "0009")
    eng = create_db_engine(url)
    tables = set(inspect(eng).get_table_names())
    eng.dispose()
    assert tables & _0010_TABLES == set()
    assert EXPECTED_TABLES - _0010_TABLES - _0012_TABLES - _0013_TABLES - _0014_TABLES <= tables

    command.upgrade(cfg, "head")
    eng = create_db_engine(url)
    tables = set(inspect(eng).get_table_names())
    eng.dispose()
    assert EXPECTED_TABLES <= tables

_OPERATOR_EVENTS = {
    "operator_halt",
    "operator_resume",
    "risk_limits_changed",
    "data_feeds_changed",
    "notification_routes_changed",
}


def _route_rows(url: str) -> dict[tuple[str, str], bool]:
    eng = create_db_engine(url)
    try:
        with Session(eng) as sess:
            return {
                (row.event, row.channel): row.enabled
                for row in sess.query(NotificationRoute).all()
            }
    finally:
        eng.dispose()


def test_0006_seeds_the_operator_routes_and_downgrades_to_0005(
    db_path: Path,
) -> None:
    url = sqlite_url(db_path)
    cfg = _config(url)
    command.upgrade(cfg, "head")
    routes = _route_rows(url)
    assert routes[("operator_halt", "bell")] is True
    assert routes[("operator_resume", "discord")] is True
    assert routes[("risk_limits_changed", "bell")] is False
    assert routes[("notification_routes_changed", "discord")] is True

    command.downgrade(cfg, "0005")
    routes = _route_rows(url)
    assert not {event for event, _channel in routes} & _OPERATOR_EVENTS
    assert len(routes) == 16  # 0001's table, untouched

    command.upgrade(cfg, "head")
    # 0006's ten back, plus 0008's two ``watchlist_changed`` rows,
    # 0011's two ``spdr_seed_amended`` rows, 0014's four sentiment rows
    # plus its two ``sentiment_audit_requested`` rows, 0015's two
    # ``calendar_changed`` rows, 0016's four Cash session rows, and 0018's
    # two ``sentiment_audit_voided`` rows.
    assert len(_route_rows(url)) == 44


def test_0006_leaves_rows_the_seed_already_wrote(db_path: Path) -> None:
    """``seed.py`` runs on every startup; an edited row must survive 0006."""
    url = sqlite_url(db_path)
    cfg = _config(url)
    command.upgrade(cfg, "0005")
    eng = create_db_engine(url)
    with Session(eng) as sess:
        sess.add(NotificationRoute(event="operator_halt", channel="bell", enabled=False))
        sess.commit()
    eng.dispose()

    command.upgrade(cfg, "head")
    routes = _route_rows(url)
    assert routes[("operator_halt", "bell")] is False
    assert routes[("operator_halt", "discord")] is True


def test_0007_downgrades_to_0006_and_back(db_path: Path) -> None:
    """``fred_observation`` comes and goes alone; nothing earlier is touched."""
    url = sqlite_url(db_path)
    cfg = _config(url)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "0006")
    eng = create_db_engine(url)
    tables = set(inspect(eng).get_table_names())
    eng.dispose()
    assert "fred_observation" not in tables
    assert (
        EXPECTED_TABLES
        - {"fred_observation", "ticker_ipo_date"}
        - _0008_TABLES
        - _0010_TABLES
        - _0012_TABLES
        - _0013_TABLES
        - _0014_TABLES
        <= tables
    )

    command.upgrade(cfg, "head")
    eng = create_db_engine(url)
    tables = set(inspect(eng).get_table_names())
    eng.dispose()
    assert EXPECTED_TABLES <= tables


def test_upgrade_head_matches_the_models(migrated: Engine) -> None:
    def _skip_alembic_version(
        obj: Any, name: str | None, type_: str, reflected: bool, compare_to: Any
    ) -> bool:
        return not (type_ == "table" and name == "alembic_version")

    # Alembic compares CHECKs by name from ``Table.constraints`` only, so a
    # CHECK the model declares on a *column* -- ``ck_audit_run_voided``, which
    # 0018 can only add with its column (see its docstring) -- is invisible on
    # the model side and reported as "remove" against any database, a
    # ``create_all()`` one included. Exactly those names are left out here,
    # computed from the models rather than listed;
    # ``tests/db/test_audit_void_migration.py`` compares their tables' DDL
    # with ``create_all()``'s text instead, which is the stronger check.
    column_checks = {
        constraint.name
        for table in Base.metadata.tables.values()
        for column in table.columns
        for constraint in column.constraints
        if isinstance(constraint, CheckConstraint)
    }
    # Pinned, not merely computed: a new column-level CHECK -- named or not --
    # must be a decision (a table-level CHECK Alembic can compare, or an entry
    # here with its own DDL test), never a name this filter drops silently.
    assert column_checks == {"ck_audit_run_voided"}

    def _skip_column_checks(name: str | None, type_: str, parent_names: Any) -> bool:
        return not (type_ == "check_constraint" and name in column_checks)

    with migrated.connect() as conn:
        ctx = MigrationContext.configure(
            conn,
            opts={
                "compare_type": True,
                "include_object": _skip_alembic_version,
                "include_name": _skip_column_checks,
            },
        )
        diff = compare_metadata(ctx, Base.metadata)
    assert diff == []


def test_migration_seed_matches_the_seed_module(migrated: Engine) -> None:
    with Session(migrated) as sess:
        limits = {row.key: row.value for row in sess.query(RiskLimit).all()}
        feeds = {row.key: row.value for row in sess.query(DataFeed).all()}
        routes = {
            (row.event, row.channel): row.enabled
            for row in sess.query(NotificationRoute).all()
        }
        state = sess.query(EngineState).one()

    assert limits == dict(RISK_LIMIT_DEFAULTS)
    assert all(type(v) is Decimal for v in limits.values())
    assert feeds == dict(DATA_FEED_DEFAULTS)
    assert routes == {(e, c): enabled for e, c, enabled in NOTIFICATION_ROUTE_DEFAULTS}
    assert state.id == 1
    assert state.halted is True


def test_downgrade_removes_everything(db_path: Path) -> None:
    url = sqlite_url(db_path)
    cfg = _config(url)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "base")

    eng = create_db_engine(url)
    tables = set(inspect(eng).get_table_names())
    eng.dispose()
    assert tables & EXPECTED_TABLES == set()


# Autogenerate does not compare CHECK constraints, so the model/migration match
# test above cannot see a CHECK that one side has and the other lacks. These run
# the same rows against both.
_SPDR_ID_CASES = [
    # (cusip, isin, accepted)
    ("67066G104", None, True),  # a CUSIP line
    (None, "IE000S9YS762", True),  # an ISIN-only line resolved through the seam
    ("67066G104", "US67066G1040", True),
    (None, None, False),  # ck_spdr_holding_identifier: nothing to trace it by
    ("67066G10", None, False),  # ck_spdr_holding_cusip: eight characters
    ("67066g104", None, False),  # ck_spdr_holding_cusip: lower case
    (None, "IE000S9YS76", False),  # ck_spdr_holding_isin: eleven characters
    (None, "ie000s9ys762", False),  # ck_spdr_holding_isin: lower case
]


@pytest.mark.parametrize("built_by", ["alembic", "models"])
@pytest.mark.parametrize(("cusip", "isin", "accepted"), _SPDR_ID_CASES)
def test_0010_spdr_holding_identifier_checks(
    db_path: Path, built_by: str, cusip: str | None, isin: str | None, accepted: bool
) -> None:
    from datetime import date, datetime, timezone

    from sqlalchemy.exc import IntegrityError

    from corollary.db.models import SpdrHoldingRow, SpdrHoldingsSnapshot

    url = sqlite_url(db_path)
    if built_by == "alembic":
        command.upgrade(_config(url), "head")
        eng = create_db_engine(url)
    else:
        eng = create_db_engine(url)
        Base.metadata.create_all(eng)
    try:
        with Session(eng) as sess, sess.begin():
            snap = SpdrHoldingsSnapshot(
                report_date=date(2026, 6, 30), filed_date=date(2026, 8, 28),
                built_at=datetime(2026, 9, 28, tzinfo=timezone.utc),
                status="accepted", rule=None, reason=None, skipped_lines=0,
            )
            sess.add(snap)
            sess.flush()
            snapshot_id = snap.id
        row = SpdrHoldingRow(
            snapshot_id=snapshot_id, etf="XLB", symbol="SYNA", sector="Materials",
            series_id="S000006414", accession="0000000000-26-000000",
            cusip=cusip, isin=isin, name="SYNTHETIC", weight=Decimal("1.5"),
        )
        with Session(eng) as sess:
            sess.add(row)
            if accepted:
                sess.commit()
            else:
                with pytest.raises(IntegrityError):
                    sess.commit()
    finally:
        eng.dispose()
