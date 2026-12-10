"""The composite's put/call component: fetch, map, compute, store (step 8, U6).

Spec: ``docs/superpowers/specs/2026-11-17-phase-3-step-8-composite.md``, C4,
C13 and unit U6. Two entry points:

* :func:`run_composite_put_call` -- the ``composite_put_call`` context job's
  after-close body: read the whole SPY chain once, sum the put and call
  ``dailyBar`` volume of the contracts dated on the session, and write one
  ``put_call`` row for it.
* :func:`start_up_gap` -- the job's start-up check. It **never reads the
  chain** (it is not given a source): C4 removed the pre-open catch-up
  (U0, 2026-12-08, every contract expiring on the session was delisted by
  07:15 the next morning, and the morning ratio differs), so a session the
  evening run missed is a **gap**, logged as one, and nothing invents it.
  A session still inside its own read window (:func:`readable_session`) is
  not missed yet: the job's start-up reads it the same evening, and its
  retry slots try again after a run that raised, until the window ends. The
  job's closing slot at the window's end runs step 2 below, so a session
  every read of which failed is logged a gap when its window closes, even
  if a later session's row is written before the next start.

Which session
-------------

The session is C14's :func:`~corollary.data.macro.composite.expected_as_of`
of the first clock reading: the latest NYSE session whose calendar close + 60
minutes has passed. At the 17:00 ET slot (14:00 on a half-day) that is the
slot's own session, and it can never be a session that has not closed, so a
future-dated row is impossible by construction. Its **deadline** is
:func:`read_window_end`: midnight America/New_York ending the session's
calendar date (or the next session's calendar open,
:func:`corollary.calendars.nyse_next_open`, if that were ever earlier -- it
never is). A run that starts, or a snapshot that returns, at or after it is
not the session's: by the next morning the session's expiring contracts are
delisted (U0 item 3), so a late slot that ran after a sleep would otherwise
write the depleted morning chain, and written-once means nothing would ever
replace it.

What one run does, in order
---------------------------

1. If a ``put_call`` row is stored for the session or later, nothing is
   fetched or written. C4: **written once** per session -- a row is never
   rewritten, and no earlier session is rechecked. Logged at DEBUG only: the
   job's retry slots (every 15 minutes to midnight ET) reach this every
   evening once the row is written, and it is no rejection. Checked first,
   so a retry slot that ran late after a sleep does not call a written
   session a gap.
2. If the deadline has already passed (the job's closing slot at the
   deadline itself, or a slot body that ran late, after a sleep -- including
   the next morning before the open, or a weekend), the session is a gap:
   logged with :data:`GAP_RULE`, nothing is fetched or written.
3. Fetch ``option_snapshots("SPY")`` with no expiry, strike or type filter
   (C4; pagination and the ``root_symbol`` filter are the provider's). A
   failure is logged with :data:`FETCH_RULE` (the exception's type, never its
   text) and raises; no row is touched.
4. Read the clock again. At or after the deadline the snapshot is discarded,
   logged with :data:`AFTER_READ_WINDOW_RULE` -- also a gap.
5. Map each snapshot (OCC root and put/call from
   :func:`corollary.instruments.parse_occ_symbol`; ``bar_session`` is the ET
   date of its ``dailyBar``; ``volume`` that bar's ``v``) and call U1's
   :func:`~corollary.data.macro.components.put_call`, which applies the
   session filter and the adjusted-root rule. Both run in
   :func:`asyncio.to_thread` (rule 9).
6. Upsert the one row through :func:`store.upsert_values`.

Rule 8
------

Each of these writes nothing and logs its rule, the session, the counts and
the time:

* an empty chain -- :data:`EMPTY_CHAIN_RULE`;
* no standard-root contract dated on the session, or zero call volume --
  :data:`NO_VALUE_EVENT` with U1's ``NoValueRule`` as the rule;
* a snapshot returned at or after the read window's end -- :data:`AFTER_READ_WINDOW_RULE`;
* a session never snapshotted in time -- :data:`GAP_RULE`.

The last two carry :data:`GAP_EVENT`: a gap is logged as a gap.

**Interpretation, stated so it can be overridden:** a chain symbol that is
not OCC is excluded from the ratio and logged once a run with
:data:`UNPARSED_RULE` (a count and a bounded sample), rather than failing the
run. Failing would turn one unreadable symbol into a gap that can never be
filled: every retry would fail the same way, and there is no next-morning
catch-up. U0's recordings held none.

Every record a run emits carries one ``correlation_id`` (``str(uuid4())``),
the caller's when it passes one.

Rule 9
------

A context job's body. It imports no engine runtime, state or socket, nothing
under ``corollary.api``, no broker and no vendor package (a test parses the
imports). The feed name comes from the source object (``source.feeds.options``),
never the environment. Mapping, summation, the SQLite read and the write run
in :func:`asyncio.to_thread`.

Decimal
-------

Volumes are ``int`` end to end (U1's :class:`OptionContractVolume` refuses a
float or a bool, and the run then raises); the ratio is U1's ``Decimal``,
quantized to ``1E-10``. No float is created anywhere on the path.
"""

import asyncio
import logging
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import Final, Protocol

from sqlalchemy.orm import Session

from corollary.calendars import NYSE_TZ, nyse_next_open, nyse_session_close, nyse_sessions_between
from corollary.data.macro.components import (
    ComponentKey,
    NoValue,
    NoValueRule,
    OptionContractVolume,
    RawValue,
    put_call,
)
from corollary.data.macro.composite import ComponentRow, expected_as_of
from corollary.data.macro.store import newest_dates, upsert_values
from corollary.data.providers.interface import OptionSnapshot
from corollary.instruments import OptionType, parse_occ_symbol

__all__ = [
    "AFTER_READ_WINDOW_RULE",
    "EMPTY_CHAIN_RULE",
    "FETCH_RULE",
    "GAP_EVENT",
    "GAP_RULE",
    "NO_VALUE_EVENT",
    "PUT_CALL_UNDERLYING",
    "SOURCE_PREFIX",
    "UNPARSED_RULE",
    "UNPARSED_SAMPLE",
    "OptionChainSource",
    "OptionFeeds",
    "PutCallCounts",
    "PutCallOutcome",
    "PutCallRunReport",
    "StartUpGap",
    "read_window_end",
    "run_composite_put_call",
    "start_up_gap",
]

logger = logging.getLogger(__name__)

#: C4: the owner chose SPY's chain. The underlying, not a feed name.
PUT_CALL_UNDERLYING: Final = "SPY"

#: ``source`` is ``f"{SOURCE_PREFIX}:{feed}"``, e.g. ``alpaca_option_snapshot:indicative``.
SOURCE_PREFIX: Final = "alpaca_option_snapshot"

#: Symbols named in the once-a-run unparsed-symbol record.
UNPARSED_SAMPLE: Final = 10

#: The chain request failed: the run raised and wrote nothing.
FETCH_RULE: Final = "composite_put_call_fetch"
#: The chain came back with no contracts at all: nothing written.
EMPTY_CHAIN_RULE: Final = "composite_put_call_empty_chain"
#: The snapshot returned at or after :func:`read_window_end`: discarded, a gap.
AFTER_READ_WINDOW_RULE: Final = "composite_put_call_after_read_window"
#: A session whose run began at or after :func:`read_window_end`, or whose
#: after-close slot never ran: a gap (C4: no next-morning catch-up).
GAP_RULE: Final = "composite_put_call_gap"
#: Chain symbols that are not OCC, excluded from the ratio.
UNPARSED_RULE: Final = "composite_put_call_unparsed_symbols"
#: The event every gap record carries, whichever rule produced it.
GAP_EVENT: Final = "composite_put_call_gap"
#: U1's ``NoValue`` for the session (its ``rule`` is the ``NoValueRule``). The
#: same event name the price components log theirs under.
NO_VALUE_EVENT: Final = "composite_no_value"


# --- What this module needs from the outside -------------------------------------


class OptionFeeds(Protocol):
    """The feed configuration's one field read here. ``AlpacaProvider.feeds`` satisfies it."""

    @property
    def options(self) -> str: ...


class OptionChainSource(Protocol):
    """Market data, never a broker: the raw option chain and the feed it comes from.

    ``option_snapshots`` takes the underlying **only**: C4 reads the whole
    chain, so this protocol has no way to pass an expiry or strike filter.
    The scheduler's ``macro_prices`` protocol is a superset of this one.
    """

    @property
    def feeds(self) -> OptionFeeds: ...

    async def option_snapshots(self, underlying: str) -> Mapping[str, OptionSnapshot]: ...


# --- The report ------------------------------------------------------------------


class PutCallOutcome(StrEnum):
    """What one run did. Only ``WRITTEN`` stored a row."""

    WRITTEN = "written"
    #: A row for the session (or a later one) was already stored: written once (C4).
    ALREADY_WRITTEN = "already_written"
    #: The read window had closed before the fetch: a gap, nothing fetched.
    GAP = "gap"
    #: The snapshot came back at or after the read window's end: discarded, a gap.
    AFTER_READ_WINDOW = "after_read_window"
    #: The chain held no contracts.
    EMPTY_CHAIN = "empty_chain"
    #: U1 returned a ``NoValue`` (no contract dated *t*, or zero call volume).
    NO_VALUE = "no_value"


@dataclass(frozen=True)
class PutCallCounts:
    """What the chain held, for the logs and the report.

    ``contracts`` is every snapshot returned. Of those, ``unparsed`` are not
    OCC and are dropped here; ``adjusted`` have a root other than SPY;
    ``no_daily_bar`` carry no ``dailyBar``; ``dated_other_session`` are
    standard roots whose ``dailyBar`` is dated another session; and
    ``dated_on_session`` are the standard roots dated *t* -- U1's
    ``members``. ``put_volume`` and ``call_volume`` sum those. The stored
    ratio is U1's, never computed from these.
    """

    contracts: int
    unparsed: int
    adjusted: int
    no_daily_bar: int
    dated_other_session: int
    dated_on_session: int
    put_volume: int
    call_volume: int

    def as_log(self) -> dict[str, int]:
        return {
            "contracts": self.contracts,
            "unparsed": self.unparsed,
            "adjusted": self.adjusted,
            "no_daily_bar": self.no_daily_bar,
            "dated_other_session": self.dated_other_session,
            "dated_on_session": self.dated_on_session,
            "put_volume": self.put_volume,
            "call_volume": self.call_volume,
        }


@dataclass(frozen=True)
class PutCallRunReport:
    """One run's result, enough for the job's one summary line.

    ``value`` and ``members`` are set only when ``outcome`` is ``WRITTEN``;
    ``counts`` and ``fetched_at`` only when the chain was read and kept
    (``AFTER_READ_WINDOW`` has ``fetched_at`` but no counts). ``detail`` says
    in words why nothing was written, empty when a row was.
    ``read_window_end`` is the deadline both instants were checked against.
    ``no_value_rule`` is U1's rule, set only when ``outcome`` is ``NO_VALUE``.
    """

    session: date
    outcome: PutCallOutcome
    correlation_id: str
    feed: str
    next_open: datetime
    read_window_end: datetime
    detail: str
    value: Decimal | None = None
    members: int | None = None
    counts: PutCallCounts | None = None
    fetched_at: datetime | None = None
    no_value_rule: NoValueRule | None = None

    @property
    def written(self) -> bool:
        return self.outcome is PutCallOutcome.WRITTEN


@dataclass(frozen=True)
class StartUpGap:
    """The start-up check's finding: the sessions missed since the newest row.

    ``missed`` is every NYSE session after ``newest_stored`` through
    ``latest_completed``, each a gap -- except ``latest_completed`` itself
    while its read window is still open (:func:`readable_session`), which
    is not missed yet. Empty when the store is current, and
    when it holds no ``put_call`` row at all (put/call has no history to
    load, C13). ``reason`` is the sentence the scheduler records as a skip.
    """

    latest_completed: date
    newest_stored: date | None
    missed: tuple[date, ...]
    reason: str


# --- Pure helpers ----------------------------------------------------------------


def _require_aware(moment: datetime, name: str) -> datetime:
    if not isinstance(moment, datetime) or moment.tzinfo is None or moment.utcoffset() is None:
        raise ValueError(f"{name} must be an aware datetime, got {moment!r}")
    return moment


def _bar_session(at: datetime, symbol: str) -> date:
    """A daily bar's session: its opening stamp's date in New York (midnight ET)."""
    if at.tzinfo is None or at.utcoffset() is None:
        raise ValueError(f"{symbol}'s dailyBar stamp is naive: {at!r}")
    return at.astimezone(NYSE_TZ).date()


def read_window_end(session: date) -> datetime:
    """The end of *session*'s read window: midnight America/New_York ending its date, in UTC.

    A put/call read counts for *session* only if **both** the run's start and
    the fetch's return fall strictly before this instant. U0 item 3
    (2026-12-08) measured the chain at 18:10 ET the same evening as complete
    and at 07:15 ET the next morning as depleted -- every contract expiring on
    the session delisted, the ratio 1.1193 against 1.2669 that evening -- and
    nothing in between, so the bound is the session's own calendar date:
    fail-closed, the latest instant U0 can vouch for. It is the **owner's to
    move**; this one function is the place to move it.

    The conversion goes through :data:`NYSE_TZ`, so a DST change is the
    zone's, never a fixed offset.
    """
    midnight = datetime.combine(session + timedelta(days=1), datetime.min.time(), NYSE_TZ)
    return midnight.astimezone(UTC)


def _deadline(session: date) -> datetime:
    """The next session's calendar open.

    Always later than :func:`read_window_end`'s bound, so that bound governs.
    """
    close = nyse_session_close(session)
    if close is None:  # expected_as_of only ever answers a session
        raise ValueError(f"{session} is not an NYSE session")
    return nyse_next_open(close)


def _window_end(session: date) -> datetime:
    """The instant a read stops counting for *session*: the earlier of the two bounds."""
    # Midnight ET is always the earlier; the min keeps the next open as a bound too.
    return min(read_window_end(session), _deadline(session))


def readable_session(now: datetime) -> date | None:
    """The session whose chain may still be read at ``now``, or ``None``.

    That is C14's latest completed session (its close + 60 minutes is at or
    before ``now``, so the job's after-close slot has come) while ``now`` is
    strictly before its read window's end (:func:`read_window_end`). It is a
    **same-evening** read inside the window U0 measured as sound, not the
    pre-open catch-up C4 forbids: from midnight ET on this answers ``None``.
    """
    session = expected_as_of(_require_aware(now, "now"))
    return session if now < _window_end(session) else None


@dataclass(frozen=True)
class _Computed:
    value: RawValue | NoValue
    counts: PutCallCounts
    unparsed: tuple[str, ...]


def _compute(snapshots: Mapping[str, OptionSnapshot], session: date) -> _Computed:
    """Map the chain to U1's inputs and compute the ratio. Runs in a worker thread."""
    contracts: list[OptionContractVolume] = []
    unparsed: list[str] = []
    for symbol, snapshot in snapshots.items():
        try:
            occ = parse_occ_symbol(symbol)
        except ValueError:
            unparsed.append(symbol)
            continue
        bar = snapshot.daily_bar
        contracts.append(
            OptionContractVolume(
                symbol=occ.symbol,
                root=occ.root,
                underlying=PUT_CALL_UNDERLYING,
                is_put=occ.option_type is OptionType.PUT,
                bar_session=None if bar is None else _bar_session(bar.at, symbol),
                volume=0 if bar is None else bar.volume,
            )
        )
    value = put_call(contracts, session)

    adjusted = no_bar = other = on_session = puts = calls = 0
    for contract in contracts:
        if contract.root.upper() != contract.underlying.upper():
            adjusted += 1
        elif contract.bar_session is None:
            no_bar += 1
        elif contract.bar_session != session:
            other += 1
        else:
            on_session += 1
            if contract.is_put:
                puts += contract.volume
            else:
                calls += contract.volume
    counts = PutCallCounts(
        contracts=len(snapshots),
        unparsed=len(unparsed),
        adjusted=adjusted,
        no_daily_bar=no_bar,
        dated_other_session=other,
        dated_on_session=on_session,
        put_volume=puts,
        call_volume=calls,
    )
    return _Computed(value, counts, tuple(sorted(unparsed)))


# --- Database (runs in a worker thread) -------------------------------------------------


def _read_newest(session_factory: Callable[[], Session]) -> date | None:
    with session_factory() as session:
        return newest_dates(session).get(ComponentKey.PUT_CALL)


def _write(session_factory: Callable[[], Session], row: ComponentRow, newest: date | None) -> int:
    stored = {} if newest is None else {ComponentKey.PUT_CALL: newest}
    with session_factory() as session:
        written = upsert_values(session, [row], newest_stored=stored)
        session.commit()
        return written


# --- Logging ----------------------------------------------------------------------------


def _log_gap(
    *,
    rule: str,
    session: date,
    next_open: datetime,
    window_end: datetime,
    at: datetime,
    correlation_id: str,
    message: str,
    **extra: object,
) -> None:
    logger.warning(
        "composite put_call gap for %s: %s; nothing written",
        session,
        message,
        extra={
            "event": GAP_EVENT,
            "rule": rule,
            "correlation_id": correlation_id,
            "component": ComponentKey.PUT_CALL.value,
            "session": session.isoformat(),
            "next_open": next_open.isoformat(),
            "read_window_end": window_end.isoformat(),
            "at": at.isoformat(),
            **extra,
        },
    )


# --- The entry points --------------------------------------------------------------------


async def run_composite_put_call(
    source: OptionChainSource,
    session_factory: Callable[[], Session],
    *,
    clock: Callable[[], datetime],
    correlation_id: str | None = None,
    no_value_logged: bool = False,
    on_no_row: Callable[[], None] | None = None,
) -> PutCallRunReport:
    """Read the SPY chain once and write ``put_call`` for the session (module docstring).

    ``clock`` is read twice: once to fix the session and check its deadline
    (:func:`read_window_end`), and once after the fetch returns, to discard a
    snapshot that came back at or after it. It must return aware instants. ``correlation_id`` goes on
    every log record and the report; ``None`` generates one.
    ``no_value_logged`` says the caller already logged this session's
    no-contract-dated-on-the-session ``NoValue`` at WARNING (a retry): a
    repeat of *that* rule is then logged at DEBUG, under the same rule and
    fields; any other ``NoValue`` is still logged at WARNING.
    ``on_no_row`` is called once the written-once check has answered that no
    row is stored for the session, before anything else: a caller that sees
    an exception afterwards knows the session is still unwritten, and one
    that sees it without the call does not (the check itself may have raised).

    Raises on a fetch failure (logged with :data:`FETCH_RULE`), on a volume
    that is not an ``int`` and on a store refusal; nothing is written then.
    Every other outcome is in the report, and only ``WRITTEN`` stored a row.
    """
    run_id = str(uuid.uuid4()) if correlation_id is None else correlation_id
    started = _require_aware(clock(), "clock()")
    session = expected_as_of(started)
    next_open = _deadline(session)
    window_end = _window_end(session)
    feed = source.feeds.options

    def report(
        outcome: PutCallOutcome,
        detail: str,
        *,
        value: Decimal | None = None,
        members: int | None = None,
        counts: PutCallCounts | None = None,
        fetched_at: datetime | None = None,
        no_value_rule: NoValueRule | None = None,
    ) -> PutCallRunReport:
        return PutCallRunReport(
            session=session,
            outcome=outcome,
            correlation_id=run_id,
            feed=feed,
            next_open=next_open,
            read_window_end=window_end,
            detail=detail,
            value=value,
            members=members,
            counts=counts,
            fetched_at=fetched_at,
            no_value_rule=no_value_rule,
        )

    newest = await asyncio.to_thread(_read_newest, session_factory)
    if newest is not None and newest >= session:
        detail = (
            f"a put_call row is stored through {newest.isoformat()}; {session} is "
            "written once (C4) and not rewritten"
        )
        # DEBUG: the retry slots reach this every evening once written.
        logger.debug(
            "composite put_call for %s already written; nothing fetched",
            session,
            extra={
                "event": "composite_put_call_already_written",
                "correlation_id": run_id,
                "component": ComponentKey.PUT_CALL.value,
                "session": session.isoformat(),
                "newest_stored": newest.isoformat(),
                "at": started.isoformat(),
            },
        )
        return report(PutCallOutcome.ALREADY_WRITTEN, detail)
    if on_no_row is not None:
        on_no_row()

    if started >= window_end:
        detail = (
            f"the run began at {started.isoformat()}, at or after the read window's "
            f"end {window_end.isoformat()} (midnight ET ending {session}; by the next "
            "morning the session's expiring contracts are delisted, U0 item 3); the "
            "chain was not read (C4: no next-morning catch-up)"
        )
        _log_gap(
            rule=GAP_RULE,
            session=session,
            next_open=next_open,
            window_end=window_end,
            at=started,
            correlation_id=run_id,
            message=detail,
            started=started.isoformat(),
            fetched_at=None,
        )
        return report(PutCallOutcome.GAP, detail)

    try:
        snapshots = await source.option_snapshots(PUT_CALL_UNDERLYING)
    except Exception as exc:
        # The exception's type only: its text could carry a request URL.
        logger.error(
            "composite put_call: the %s chain request failed (%s); nothing was written",
            PUT_CALL_UNDERLYING,
            type(exc).__name__,
            extra={
                "event": "composite_put_call_fetch_failed",
                "rule": FETCH_RULE,
                "correlation_id": run_id,
                "underlying": PUT_CALL_UNDERLYING,
                "feed": feed,
                "session": session.isoformat(),
                "error": type(exc).__name__,
                "at": started.isoformat(),
            },
        )
        raise
    fetched_at = _require_aware(clock(), "clock()")

    if fetched_at >= window_end:
        detail = (
            f"the snapshot returned at {fetched_at.isoformat()}, at or after the read "
            f"window's end {window_end.isoformat()} (midnight ET ending {session}), "
            f"so it is not {session}'s"
        )
        _log_gap(
            rule=AFTER_READ_WINDOW_RULE,
            session=session,
            next_open=next_open,
            window_end=window_end,
            at=fetched_at,
            correlation_id=run_id,
            message=detail,
            contracts=len(snapshots),
            started=started.isoformat(),
            fetched_at=fetched_at.isoformat(),
        )
        return report(PutCallOutcome.AFTER_READ_WINDOW, detail, fetched_at=fetched_at)

    if not snapshots:
        detail = f"the {PUT_CALL_UNDERLYING} chain returned no contracts"
        logger.warning(
            "composite put_call has no value for %s: %s; nothing written",
            session,
            detail,
            extra={
                "event": "composite_put_call_not_written",
                "rule": EMPTY_CHAIN_RULE,
                "correlation_id": run_id,
                "component": ComponentKey.PUT_CALL.value,
                "session": session.isoformat(),
                "contracts": 0,
                "feed": feed,
                "at": fetched_at.isoformat(),
            },
        )
        return report(PutCallOutcome.EMPTY_CHAIN, detail, fetched_at=fetched_at)

    computed = await asyncio.to_thread(_compute, snapshots, session)
    counts = computed.counts

    if computed.unparsed:
        logger.warning(
            "composite put_call excluded %d chain symbol(s) that are not OCC",
            len(computed.unparsed),
            extra={
                "event": "composite_put_call_unparsed",
                "rule": UNPARSED_RULE,
                "correlation_id": run_id,
                "session": session.isoformat(),
                "unparsed": len(computed.unparsed),
                "sample": list(computed.unparsed[:UNPARSED_SAMPLE]),
                "at": fetched_at.isoformat(),
            },
        )

    if isinstance(computed.value, NoValue):
        no_value = computed.value
        # Only the retrying outcome's repeat is demoted: any other NoValue
        # after it is final for the session, and said at WARNING.
        repeat = no_value_logged and no_value.rule is NoValueRule.NO_CONTRACTS_ON_SESSION
        logger.log(
            logging.DEBUG if repeat else logging.WARNING,
            "composite put_call has no value for %s: %s (%s)",
            session,
            no_value.rule.value,
            no_value.detail,
            extra={
                "event": NO_VALUE_EVENT,
                "rule": no_value.rule.value,
                "correlation_id": run_id,
                "component": ComponentKey.PUT_CALL.value,
                "session": session.isoformat(),
                "detail": no_value.detail,
                **counts.as_log(),
                "at": fetched_at.isoformat(),
            },
        )
        return report(
            PutCallOutcome.NO_VALUE,
            f"{no_value.rule.value}: {no_value.detail}",
            counts=counts,
            fetched_at=fetched_at,
            no_value_rule=no_value.rule,
        )

    raw = computed.value
    row = ComponentRow(
        component=ComponentKey.PUT_CALL,
        session=session,
        raw_value=raw.value,
        source=f"{SOURCE_PREFIX}:{feed}",
        members=raw.members,
        universe_as_of=None,
        computed_at=fetched_at,
    )
    await asyncio.to_thread(_write, session_factory, row, newest)
    return report(
        PutCallOutcome.WRITTEN,
        "",
        value=raw.value,
        members=raw.members,
        counts=counts,
        fetched_at=fetched_at,
    )


async def start_up_gap(
    session_factory: Callable[[], Session],
    *,
    now: datetime,
    correlation_id: str | None = None,
) -> StartUpGap:
    """The start-up check: log every session missed since the newest row as a gap.

    Takes no source, so it cannot read the chain (C4/C13: no pre-open
    catch-up). It reads the newest stored ``put_call`` date and, when that is
    before the last session that can no longer be read, logs one
    :data:`GAP_RULE` record naming how many sessions were missed and the
    first and last. That last session is C14's latest completed session at
    ``now`` -- or, while ``now`` is inside that session's own read window
    (:func:`readable_session`), the session before it: tonight's chain is
    still sound, and the job's start-up reads it rather than calling it
    missed. Writes nothing, ever. A restart logs a standing gap again: the
    record is the truth on every start, not a one-off alert.
    """
    run_id = str(uuid.uuid4()) if correlation_id is None else correlation_id
    moment = _require_aware(now, "now")
    latest = expected_as_of(moment)
    # The newest session no read can still fill: tonight's is not missed yet.
    through = latest
    if moment < _window_end(latest):
        through = nyse_sessions_between(latest - timedelta(days=14), latest - timedelta(days=1))[-1]
    newest = await asyncio.to_thread(_read_newest, session_factory)
    if newest is None:
        return StartUpGap(
            latest_completed=latest,
            newest_stored=None,
            missed=(),
            reason=(
                "no put_call row is stored yet; put/call has no history to load (C13), "
                "so the first row is the next close's"
            ),
        )
    if newest >= through:
        return StartUpGap(
            latest_completed=latest,
            newest_stored=newest,
            missed=(),
            reason=f"put_call is current through {newest.isoformat()}",
        )
    missed: Sequence[date] = nyse_sessions_between(newest + timedelta(days=1), through)
    first, last = missed[0], missed[-1]
    span = first.isoformat() if first == last else f"{first.isoformat()} to {last.isoformat()}"
    reason = (
        f"put_call has a gap of {len(missed)} session(s), {span}: the after-close "
        "slot did not run in this process for the session(s) missed, and C4 has "
        "no catch-up once a session's read window has closed; nothing written"
    )
    _log_gap(
        rule=GAP_RULE,
        session=last,
        next_open=_deadline(last),
        window_end=read_window_end(last),
        at=moment,
        correlation_id=run_id,
        message=reason,
        missed=len(missed),
        first_missed=first.isoformat(),
        last_missed=last.isoformat(),
        newest_stored=newest.isoformat(),
        phase="start_up",
    )
    return StartUpGap(
        latest_completed=latest,
        newest_stored=newest,
        missed=tuple(missed),
        reason=reason,
    )
