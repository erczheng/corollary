"""The API contract, checked against ``web/src/lib/types.ts`` field by field.

The design spec's Testing section asks for *"API -- schema round-trip against
the TS types"*, and this is it. The failure it exists to catch is quiet: a
renamed or dropped field typechecks on both sides -- Python is happy, TypeScript
is happy, the browser receives an object with a key the component never reads
-- and the symptom is one empty column on one page.

So the TypeScript is parsed rather than transcribed. A transcription is a
third copy to keep in step, and the first thing anyone would forget to update.
"""

import re
from pathlib import Path
from typing import Mapping

import pytest

from corollary.api import schemas
from corollary.api.schemas import ApiModel

TYPES_TS = (
    Path(__file__).resolve().parents[2] / "web" / "src" / "lib" / "types.ts"
)

#: Every interface this API serves, and the model that mirrors it.
MIRRORED: Mapping[str, type[ApiModel]] = {
    "AccountSnapshot": schemas.AccountSnapshot,
    "CashSessionState": schemas.CashSessionState,
    "ActivityItem": schemas.ActivityItem,
    "ActivityStats": schemas.ActivityStats,
    "ApiKeyPresence": schemas.ApiKeyPresence,
    "AttachedExit": schemas.AttachedExit,
    "AuditLogEntry": schemas.AuditLogEntry,
    "CalendarEvent": schemas.CalendarEventItem,
    # U6f: ``releaseFigures`` is gone from both sides (spec *API*: the blanket
    # "not filled yet" reason is removed), and this pins that it stays gone.
    "CalendarNotices": schemas.CalendarNotices,
    "ChainSpec": schemas.ChainSpec,
    # Phase 3 step 9, U9: GET /api/news/consensus (SectorConsensus below).
    "ConsensusLeader": schemas.ConsensusLeader,
    "ConsensusSector": schemas.ConsensusSector,
    "ConsensusSeed": schemas.ConsensusSeed,
    "DataFeed": schemas.DataFeed,
    "DataSourceStatus": schemas.DataSourceStatus,
    "DiscoveryEvaluation": schemas.DiscoveryEvaluation,
    "DiscoveryFeedFreshness": schemas.DiscoveryFeedFreshness,
    "IntradayPoint": schemas.IntradayPoint,
    "ManagedExit": schemas.ManagedExit,
    # Phase 3 step 5: the feed's labels and decision 21's movers panel.
    "NewsLabel": schemas.NewsLabel,
    "NewsMover": schemas.NewsMover,
    "AuditRunSummary": schemas.AuditRunSummary,
    "SentimentAuditStarted": schemas.SentimentAuditStarted,
    "SentimentAuditStatus": schemas.SentimentAuditStatus,
    "VoidedAuditRun": schemas.VoidedAuditRun,
    "SentimentCounts": schemas.SentimentCounts,
    "SentimentEligibility": schemas.SentimentEligibility,
    "SentimentSourceAudit": schemas.SentimentSourceAudit,
    "SentimentWindowAccuracy": schemas.SentimentWindowAccuracy,
    "SentimentWindowProgress": schemas.SentimentWindowProgress,
    "NewsMoverArticle": schemas.NewsMoverArticle,
    "NewsMoverEvidence": schemas.NewsMoverEvidence,
    "NewsMoverReason": schemas.NewsMoverReason,
    "NewsMovers": schemas.NewsMovers,
    "Notification": schemas.NotificationItem,
    "NotificationRoute": schemas.NotificationRoute,
    "OptionContract": schemas.OptionContract,
    "Position": schemas.Position,
    "PositionLeg": schemas.PositionLeg,
    "PricePoint": schemas.PricePoint,
    "RiskLimit": schemas.RiskLimit,
    "SectorConsensus": schemas.SectorConsensus,
    "StockQuote": schemas.StockQuote,
    "Trend": schemas.Trend,
    "UnderlyingQuote": schemas.UnderlyingQuote,
    "WorkingOrder": schemas.WorkingOrder,
}

#: Fields the server sends that ``types.ts`` does not declare yet, with the
#: reason. Listed rather than tolerated: an undeclared field is normally a
#: typo, and the only way to tell the two apart is to write down which ones
#: are deliberate.
DELIBERATE_ADDITIONS: Mapping[str, frozenset[str]] = {
    # Decision 10: vendor analytics pass through where Alpaca's own solve
    # succeeds and are derived where it does not, and a chain must record
    # which of the two a number came from. Phase 3 decision 19: a derived one
    # also states the risk-free rate it was solved at, and where that came
    # from (FRED DGS3MO and its date, or the default). ``riskFreeRate`` is the
    # continuously compounded rate pricing used, not FRED's quoted yield
    # (owner decision Q16); tests/api/test_chain_risk_free_rate.py pins it.
    "OptionContract": frozenset(
        {"ivSource", "riskFreeRate", "riskFreeRateSource", "riskFreeRateDate"}
    ),
}

#: Fields ``types.ts`` still declares that the server has deliberately
#: stopped sending, with the reason -- the mirror of DELIBERATE_ADDITIONS for
#: a retirement that lands server-side first. Same rule: listed, not
#: tolerated, and the listing fails once ``types.ts`` drops the field.
DELIBERATE_RETIREMENTS: Mapping[str, frozenset[str]] = {}

#: Named TS unions this API reproduces. Values, not just names -- a dropped
#: member is a value the server can send that the client will not narrow.
MIRRORED_UNIONS: Mapping[str, object] = {
    "AccountMode": schemas.AccountMode,
    "ActivityStatus": schemas.ActivityStatus,
    "ActivityAction": schemas.ActivityAction,
    "TimeInForce": schemas.TimeInForce,
    "ExitHolder": schemas.ExitHolder,
    "OrderSide": schemas.OrderSide,
    "RiskLimitKey": schemas.RiskLimitKey,
    "AuditCategory": schemas.AuditCategory,
    "NotificationEvent": schemas.NotificationEvent,
    "FeedKey": schemas.FeedKey,
    "SessionState": schemas.SessionState,
    # Phase 3 step 5. All single-line declarations, so ``ts_union_members``
    # (which reads to the next blank line) takes exactly the one union.
    "NewsLabelSource": schemas.NewsLabelSource,
    "NewsSourceStatus": schemas.NewsSourceStatus,
    "NewsAttribution": schemas.NewsAttribution,
    "NewsLookback": schemas.NewsLookback,
    "DiscoveryFeedName": schemas.DiscoveryFeedName,
    "MoverRankGroup": schemas.MoverRankGroup,
    "MoverDirection": schemas.MoverDirection,
    "SentimentWindow": schemas.SentimentWindow,
    "SentimentAccuracyBasis": schemas.SentimentAccuracyBasis,
    "AuditRunTrigger": schemas.AuditRunTrigger,
    "AuditRunStatus": schemas.AuditRunStatus,
    "SentimentEligibilityKind": schemas.SentimentEligibilityKind,
    # U6f: an economic row's R8 display state.
    "CalendarValueState": schemas.CalendarValueState,
    # Phase 3 step 9, U9.
    "ConsensusExcludedReason": schemas.ConsensusExcludedReason,
}

_BLOCK_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
_LINE_COMMENT = re.compile(r"//[^\n]*")
_FIELD = re.compile(r"^  (\w+)\??:", re.MULTILINE)


def _source() -> str:
    text = TYPES_TS.read_text(encoding="utf-8")
    return _LINE_COMMENT.sub("", _BLOCK_COMMENT.sub("", text))


def ts_interface_fields(name: str) -> frozenset[str]:
    """The top-level field names of one ``export interface``.

    Two-space indentation is the discriminator, which is what keeps the
    members of an inline object literal (``backtest: { winRate: number }``,
    all on one line) out of the result.
    """
    source = _source()
    opener = f"export interface {name} {{"
    start = source.index(opener) + len(opener)
    end = source.index("\n}", start)
    body = source[start:end]
    return frozenset(
        match.group(1) for match in _FIELD.finditer(body) if match.group(1)
    )


def ts_union_members(name: str) -> frozenset[str]:
    """The string literals of an ``export type X = 'a' | 'b'``."""
    source = _source()
    opener = f"export type {name} ="
    start = source.index(opener) + len(opener)
    end = source.index("\n\n", start)
    return frozenset(re.findall(r"'([^']*)'", source[start:end]))


def wire_fields(model: type[ApiModel]) -> frozenset[str]:
    """What this model actually puts on the wire, aliases resolved."""
    return frozenset(
        info.alias or name for name, info in model.model_fields.items()
    )


def python_union_members(target: object) -> frozenset[str]:
    import enum
    import typing

    if isinstance(target, type) and issubclass(target, enum.Enum):
        return frozenset(str(member.value) for member in target)
    return frozenset(str(arg) for arg in typing.get_args(target))


def test_the_types_file_is_where_it_is_expected() -> None:
    assert TYPES_TS.exists(), TYPES_TS


@pytest.mark.parametrize("name", sorted(MIRRORED))
def test_every_ts_field_is_served(name: str) -> None:
    missing = ts_interface_fields(name) - wire_fields(MIRRORED[name])

    assert not missing, f"{name} is missing {sorted(missing)}"


@pytest.mark.parametrize("name", sorted(MIRRORED))
def test_the_server_sends_nothing_undeclared(name: str) -> None:
    """Both directions, because a deliberate addition is a temporary state.

    The failure that reads oddly otherwise is the *second* one: once
    ``types.ts`` declares a field that was listed here, ``extra`` is empty
    and the old message said the model sent nothing types.ts did not
    declare. Naming which side is stale is what makes that a one-line fix
    rather than a puzzle.
    """
    extra = wire_fields(MIRRORED[name]) - ts_interface_fields(name)
    deliberate = DELIBERATE_ADDITIONS.get(name, frozenset())

    assert extra == deliberate, (
        f"{name} sends {sorted(extra - deliberate)}, which types.ts does not "
        f"declare; and DELIBERATE_ADDITIONS still lists "
        f"{sorted(deliberate - extra)}, which types.ts now declares"
    )


@pytest.mark.parametrize("name", sorted(MIRRORED_UNIONS))
def test_unions_have_the_same_members(name: str) -> None:
    assert python_union_members(MIRRORED_UNIONS[name]) == ts_union_members(name)


def test_the_parser_finds_something(
) -> None:
    """A parser that silently matched nothing would make every test above pass."""
    assert ts_interface_fields("Trend") == {"changePct", "comparedTo"}
    assert ts_union_members("AccountMode") == {"paper", "cash"}


def test_volume24h_keeps_its_lowercase_h() -> None:
    """The one alias ``to_camel`` cannot generate, pinned on its own.

    ``to_camel`` uppercases the letter after a digit, so ``volume_24h``,
    ``volume24h`` and ``volume_24_h`` all produce ``volume24H``. Remove the
    explicit alias and the Account page loses its volume card with nothing
    raising.
    """
    from pydantic.alias_generators import to_camel

    assert to_camel("volume_24h") == "volume24H"
    assert "volume24h" in wire_fields(schemas.AccountSnapshot)


SETTINGS_TS = TYPES_TS.with_name("settings.ts")


def _ts_const(name: str) -> int:
    match = re.search(
        rf"^export const {name} = (\d+)\s*$",
        SETTINGS_TS.read_text(encoding="utf-8"),
        re.MULTILINE,
    )
    assert match is not None, f"{name} not found in {SETTINGS_TS}"
    return int(match.group(1))


def test_sentiment_thresholds_match_the_engine() -> None:
    """The Settings page states decision 13's thresholds in words; they are the engine's.

    ``settings.ts`` restates them for display (the API serves the per-source
    sample floor but not the percentages), so a change on either side that is
    not made on the other would leave the page quoting a rule the audit no
    longer applies.
    """
    from corollary.data.news import audit

    assert _ts_const("SENTIMENT_FLOOR") == audit.DEMOTE_BELOW_PCT
    assert _ts_const("SENTIMENT_REPROMOTE") == audit.REPROMOTE_AT_PCT
    assert _ts_const("SENTIMENT_DEMOTE_SAMPLE") == audit.DEMOTION_FLOOR
    assert _ts_const("SENTIMENT_REPROMOTE_SAMPLE") == audit.REPROMOTION_FLOOR


def _ts_string_const(path: Path, name: str) -> str:
    """A single-quoted ``export const NAME = '...'`` string, read from ``path``."""
    match = re.search(
        rf"^export const {name} = '([^'\\]*)'\s*$",
        path.read_text(encoding="utf-8"),
        re.MULTILINE,
    )
    assert match is not None, f"{name} not found in {path}"
    return match.group(1)


def test_consensus_not_fetched_reason_matches_the_server() -> None:
    """News' consensus panel tells "not fetched yet" from a refusal by this text.

    ``unavailableReason`` is a sentence, not an enum, so ``types.ts`` restates
    the server's not-fetched wording to recognise it and print the first-fetch
    timing in its place (step 9 U10). A change on one side only would leave the
    panel printing the server's bare sentence where it should say when the
    first fetch runs.
    """
    from corollary.api.consensus import NOT_FETCHED_REASON

    assert (
        _ts_string_const(TYPES_TS, "CONSENSUS_NOT_FETCHED_REASON") == NOT_FETCHED_REASON
    )


def test_consensus_refused_prefix_matches_the_server() -> None:
    """News' consensus panel prints a Finnhub refusal in ``error`` by this prefix.

    ``types.ts`` restates how ``refused_reason()`` begins, so the panel can
    tell a refusal (a vendor failure, ``error``) from the no-key and
    not-fetched notices (``on-surface-variant``). A change to the server's
    wording that is not made here would print a refusal in the notices' grey.
    """
    from corollary.api import consensus

    prefix = _ts_string_const(TYPES_TS, "CONSENSUS_REFUSED_PREFIX")
    assert prefix == consensus.refused_reason(None)
    assert consensus.refused_reason(403).startswith(prefix)
    assert not consensus.NO_KEY_REASON.startswith(prefix)
    assert not consensus.NOT_FETCHED_REASON.startswith(prefix)
