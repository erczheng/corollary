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
from sqlalchemy import CheckConstraint, Engine, inspect
from sqlalchemy.orm import Session

from corollary.db.models import Base, DataFeed, EngineState, NotificationRoute, RiskLimit
from corollary.db.seed import (
    DATA_FEED_DEFAULTS,
    NOTIFICATION_ROUTE_DEFAULTS,
    RISK_LIMIT_DEFAULTS,
)
from corollary.db.session import create_db_engine, sqlite_url
from tests.fast_databases import create_migrated

REPO_ROOT = Path(__file__).resolve().parents[2]
ALEMBIC_INI = REPO_ROOT / "alembic.ini"

EXPECTED_TABLES = set(Base.metadata.tables)


def _config(url: str) -> Config:
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


@pytest.fixture
def migrated(db_path: Path) -> Engine:
    """A database built by ``alembic upgrade head``, not by create_all()."""
    return create_migrated(db_path)


def _tables(url: str) -> set[str]:
    eng = create_db_engine(url)
    try:
        return set(inspect(eng).get_table_names())
    finally:
        eng.dispose()


@pytest.mark.parametrize("revision", ["0004", "0006", "0008", "0009", "0010", "0011", "0014"])
def test_a_downgrade_leaves_the_tables_of_a_fresh_upgrade(
    db_path: Path, tmp_path: Path, revision: str
) -> None:
    fresh = sqlite_url(tmp_path / "fresh.db")
    command.upgrade(_config(fresh), revision)

    url = sqlite_url(db_path)
    cfg = _config(url)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, revision)
    assert _tables(url) == _tables(fresh)

    command.upgrade(cfg, "head")
    assert EXPECTED_TABLES <= _tables(url)


VERSIONS_DIR = REPO_ROOT / "corollary" / "db" / "migrations" / "versions"


def _declared(path: Path, name: str) -> object:
    """The literal a revision file assigns to module-level ``name``, read by
    parsing -- never by importing, and never through Alembic, whose scan is
    exactly what hides a duplicate. Anything but a constant is refused, a merge
    revision's tuple ``down_revision`` included."""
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
            raise AssertionError(f"{path.name}: {name} is not a literal")
    raise AssertionError(f"{path.name}: declares no {name}")


def _revision_chain_problems(versions: Path) -> list[str]:
    """Every way the files in ``versions`` fail to be one linear chain.

    Each file must declare a ``revision`` no other file declares, and walking
    ``down_revision`` from the head to ``None`` must visit every file exactly
    once. Each file's name must start with the revision it declares. A merge
    revision fails in :func:`_declared`: the history is linear, and a merge
    would be a deliberate change to this test.
    """
    files = sorted(p for p in versions.glob("*.py") if p.name != "__init__.py")
    problems: list[str] = []
    by_revision: dict[object, list[str]] = {}
    down: dict[object, object] = {}
    for path in files:
        revision = _declared(path, "revision")
        by_revision.setdefault(revision, []).append(path.name)
        if path.name.split("_", 1)[0] != revision:
            problems.append(f"{path.name} declares revision {revision!r}")
        down[revision] = _declared(path, "down_revision")
    for revision, names in sorted(by_revision.items(), key=lambda item: str(item[0])):
        if len(names) > 1:
            problems.append(f"revision {revision!r} is declared by {len(names)} files: {names}")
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
    and Alembic still reports one head. This reads the files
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

    command.downgrade(cfg, "0013")
    routes = _route_rows(url)
    assert not {event for event, _channel in routes} & {
        "sentiment_audit_requested", "sentiment_demoted", "sentiment_repromoted"
    }
    assert len(routes) == 30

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

    command.downgrade(cfg, "0011")
    assert _route_rows(url)[("spdr_seed_amended", "discord")] is True

    command.downgrade(cfg, "0010")
    routes = _route_rows(url)
    assert not {event for event, _channel in routes} & {"spdr_seed_amended"}
    assert len(routes) == 28

    command.upgrade(cfg, "head")
    assert _route_rows(url)[("spdr_seed_amended", "discord")] is True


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


def test_0015_rebuilds_calendar_event_whole_after_a_downgrade(db_path: Path) -> None:
    url = sqlite_url(db_path)
    cfg = _config(url)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "0014")
    command.upgrade(cfg, "head")
    eng = create_db_engine(url)
    indexes = {ix["name"] for ix in inspect(eng).get_indexes("calendar_event")}
    columns = {c["name"]: c for c in inspect(eng).get_columns("calendar_event")}
    checks = {ck["name"] for ck in inspect(eng).get_check_constraints("calendar_event")}
    eng.dispose()
    assert "ix_calendar_event_date" in indexes
    # Decision 7's earnings session survives the round trip, nullable.
    assert columns["session"]["nullable"] is True
    # Q15's IPO-only columns come back too, every one nullable.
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


# Autogenerate compares CHECK constraint names, not their SQL text; run the
# same rows against both the migrated schema and the models'.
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
        eng = create_migrated(db_path)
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
    assert len(_route_rows(url)) == len(NOTIFICATION_ROUTE_DEFAULTS)


@pytest.mark.parametrize(
    ("parent", "event", "channel", "enabled", "other_channel", "other_default"),
    [
        ("0005", "operator_halt", "bell", False, "discord", True),
        ("0007", "watchlist_changed", "bell", True, "discord", True),
        ("0010", "spdr_seed_amended", "discord", False, "bell", False),
        ("0013", "sentiment_repromoted", "discord", False, "bell", True),
        ("0014", "calendar_changed", "discord", False, "bell", False),
        ("0015", "cash_session_ended", "bell", False, "discord", True),
        ("0017", "sentiment_audit_voided", "discord", False, "bell", True),
    ],
)
def test_a_migration_leaves_route_rows_the_seed_already_wrote(
    db_path: Path,
    parent: str,
    event: str,
    channel: str,
    enabled: bool,
    other_channel: str,
    other_default: bool,
) -> None:
    """``seed.py`` runs on every startup; an edited row must survive the
    migration that seeds its event."""
    url = sqlite_url(db_path)
    cfg = _config(url)
    command.upgrade(cfg, parent)
    eng = create_db_engine(url)
    with Session(eng) as sess:
        sess.add(NotificationRoute(event=event, channel=channel, enabled=enabled))
        sess.commit()
    eng.dispose()

    command.upgrade(cfg, "head")
    routes = _route_rows(url)
    assert routes[(event, channel)] is enabled
    assert routes[(event, other_channel)] is other_default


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


# Autogenerate compares CHECK constraint names, not their SQL text, so the
# model/migration match test above cannot see differing constraint SQL. These
# run the same rows against both.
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
        eng = create_migrated(db_path)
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
