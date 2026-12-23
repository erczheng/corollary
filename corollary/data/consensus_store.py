"""Analyst consensus: the store, which leaders are due, and the job body.

Phase 3 step 9, unit U8 -- decisions S9, S10 and S13 of
``docs/superpowers/specs/2026-12-20-phase-3-step-9-social-consensus.md``.
The pure roll-up is :mod:`corollary.data.consensus`; this module is the only
writer of ``analyst_consensus`` and ``analyst_consensus_fetch``.

The rules, as implemented here
------------------------------

* **Every period a response returns is stored** (S10), upserted on
  ``(symbol, period)``. A row is never deleted, so an answer that omits a
  month cannot remove a newer stored one, and a leader that leaves the seed
  keeps its history (S9).
* **Each symbol's last successful fetch** is one ``analyst_consensus_fetch``
  row: ``ok`` with how many periods came back, or ``no_coverage``. **A failure
  writes nothing** (Q12), so a failed symbol is still due at the next run.
* **Due** (S9): no successful fetch on record; an ``ok`` one **7 or more
  New York calendar days** old; or a ``no_coverage`` one from **an earlier
  New York day** (owner, 2026-12-21: such a leader is asked again each
  trading day, so a returning rating is served the next morning, and the
  08:45 slot does not re-ask what the 07:00 catch-up just heard). Calendar
  days rather than instants, so a week's refetch is not split between the
  07:00 catch-up and the 08:45 slot by the minutes the previous week's
  pacing took. The rule is New York dates, not trading days, so the
  Saturday app's catch-up re-asks a Friday ``no_coverage`` too.
* **Served** (:func:`load_consensus`): every stored period, unless the
  newest successful fetch said ``no_coverage``. Then none is served -- they
  are kept, and counted in ``withheld`` -- because that answer is Finnhub
  saying it has no coverage *now*. A later ``ok`` serves them all again.
* **The job body** (:func:`run_consensus`) fetches the due leaders, one
  request every :data:`PACING_SECONDS`, storing each answer in its own short
  write transaction as it arrives, so a stop partway keeps what was fetched.
* **One symbol's failure never loses the run.** Any ``Exception`` from its
  request, and an answer that does not fit what was asked (another symbol,
  a period off the first of a month), fails that symbol only: logged under
  rule 8, never recorded, retried at the next run. A 401/403 stops the run
  (S9's ``consensus_refused``). A failure *writing* a checked answer is the
  database's, not the symbol's -- see :func:`run_consensus` -- and stops it.

Why "retry" needs memory in the process
---------------------------------------

S10 forbids recording a failure as a fetch, and the schema has no column for
one. So the tables cannot say a due leader *failed last time*.
:class:`ConsensusFailures` holds that, for one process: the 07:00 catch-up
and the 08:45 slot share one. It only **labels** a leader that is already
due; it can never make a fresh one due. A failure in an earlier process is
seen at the next start as ``never_fetched`` or ``stale``, and is fetched all
the same.

Rule 9
------

A context job, never a producer. This module imports nothing from
``corollary.engine``, ``corollary.api`` or the socket layer, and never reads
or writes the halt state.
"""

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import StrEnum
from typing import Final, Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from corollary.calendars import NYSE_TZ
from corollary.data.consensus import ConsensusOutcome, RecommendationPeriod
from corollary.data.providers.finnhub import (
    RECOMMENDATION_PATH,
    ConsensusAccessDenied,
    ConsensusProviderError,
    Recommendations,
)
from corollary.data.seeds import LEADERS_PER_FUND, SpdrSeed
from corollary.db.models import AnalystConsensus, AnalystConsensusFetch
from corollary.db.session import take_write_lock
from corollary.ratelimit import FINNHUB_HOST
from corollary.wire import require_aware

__all__ = [
    "ANSWER_MISMATCH",
    "CONSENSUS_INPUTS",
    "CONSENSUS_RULE",
    "PACING_SECONDS",
    "REFETCH_AFTER_DAYS",
    "ConsensusFailures",
    "ConsensusNotRun",
    "ConsensusPlan",
    "ConsensusRefusal",
    "ConsensusRunIncomplete",
    "ConsensusRunSummary",
    "DueLeader",
    "DueReason",
    "FetchRecord",
    "RecommendationSource",
    "StoredLeader",
    "current_leaders",
    "load_consensus",
    "load_fetches",
    "plan_fetches",
    "run_consensus",
    "store_recommendations",
]

logger = logging.getLogger(__name__)

#: S9: a successful fetch this many New York calendar days old is due again.
#: *Planner assumption.*
REFETCH_AFTER_DAYS: Final = 7

#: S9: one request every 5 seconds, about 4.6 minutes for 55 leaders.
PACING_SECONDS: Final = 5.0

#: What the failure logs lead with (rule 8), and what the scheduled job's
#: ``rule`` should say when round 2 registers it.
CONSENSUS_RULE: Final = (
    "the Research sector consensus panel's analyst counts from Finnhub "
    "(step 9, S9-S11); a symbol that fails keeps its stored periods and is "
    "retried at the next run"
)

#: The static facts of the call. A failure log adds the symbol; never a body.
CONSENSUS_INPUTS: Final[Mapping[str, str]] = {
    "host": FINNHUB_HOST,
    "endpoint": RECOMMENDATION_PATH,
}

UtcClock = Callable[[], datetime]
Sleeper = Callable[[float], Awaitable[None]]


class RecommendationSource(Protocol):
    """The one provider method this job needs (``FinnhubProvider.recommendations``)."""

    async def recommendations(self, symbol: str) -> Recommendations: ...


# --------------------------------------------------------------------------
# Records
# --------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class FetchRecord:
    """One symbol's last successful fetch, as ``analyst_consensus_fetch`` holds it."""

    symbol: str
    fetched_at: datetime
    outcome: ConsensusOutcome
    periods: int


@dataclass(frozen=True, slots=True)
class StoredLeader:
    """What U9's route reads for one leader.

    ``periods`` is what is **served** -- feed it to
    :class:`~corollary.data.consensus.LeaderInput`. It is empty when the
    leader was never fetched successfully (``fetch`` is ``None``) and when
    its newest fetch said ``no_coverage``; in that second case the stored
    periods are kept and ``withheld`` says how many.
    """

    symbol: str
    fetch: FetchRecord | None
    periods: tuple[RecommendationPeriod, ...]
    withheld: int


class DueReason(StrEnum):
    """Why a leader is fetched this run. The summary reports each separately."""

    #: Due, and this process failed on it at an earlier run (S9's same-morning retry).
    RETRY = "retry"
    #: No successful fetch on record: the first run, or a leader new to the seed.
    NEVER_FETCHED = "never_fetched"
    #: The last successful fetch was ``ok`` and is :data:`REFETCH_AFTER_DAYS`
    #: or more days old.
    STALE = "stale"
    #: The last successful fetch said ``no_coverage`` on an earlier New York
    #: day (owner, 2026-12-21), however long ago.
    NO_COVERAGE = "no_coverage"


@dataclass(frozen=True, slots=True)
class DueLeader:
    symbol: str
    reason: DueReason


@dataclass(frozen=True, slots=True)
class ConsensusPlan:
    """One run's split of the leaders: due in leader order, and fresh."""

    due: tuple[DueLeader, ...]
    fresh: tuple[str, ...]


class ConsensusFailures:
    """The symbols this process failed on and has not since fetched.

    One per job set, shared by the catch-up and the slot. It labels a due
    leader :attr:`DueReason.RETRY`; it never makes a leader due.
    """

    def __init__(self) -> None:
        self._symbols: set[str] = set()

    def add(self, symbol: str) -> None:
        self._symbols.add(symbol)

    def discard(self, symbol: str) -> None:
        self._symbols.discard(symbol)

    def __contains__(self, symbol: object) -> bool:
        return symbol in self._symbols

    def snapshot(self) -> frozenset[str]:
        return frozenset(self._symbols)


class ConsensusRefusal:
    """The latest Finnhub 401/403 refusal on ``/stock/recommendation``, for U9's route.

    Defined outside ``corollary.api`` so the job's rule 9 import scan stays
    clean. The lifespan hangs the same object on
    ``app.state.consensus_refusal`` and hands it to the job. In memory only:
    recorded on :class:`ConsensusAccessDenied` and cleared when any later
    fetch succeeds.
    """

    def __init__(self) -> None:
        self._state: tuple[int | None, datetime] | None = None

    def record(self, status: int | None, at: datetime) -> None:
        self._state = (status, _utc(at, "at"))

    def clear(self) -> None:
        self._state = None

    def current(self) -> tuple[int | None, datetime] | None:
        return self._state


@dataclass(frozen=True, slots=True)
class ConsensusNotRun:
    """The body did not look at the leaders: no provider, or no seed. No summary is logged."""

    reason: str


@dataclass(frozen=True, slots=True)
class ConsensusRunSummary:
    """One run, as its INFO summary reports it. Symbol tuples are in leader order."""

    correlation_id: str
    phase: str
    at: datetime
    leaders: int
    fresh: tuple[str, ...]
    due: tuple[DueLeader, ...]
    ok: tuple[str, ...]
    no_coverage: tuple[str, ...]
    failed: tuple[str, ...]
    #: A 401/403 stopped the run (S9's ``consensus_refused``).
    refused: bool
    #: Due leaders never asked: after a refusal, or a stop.
    not_attempted: tuple[str, ...]
    #: ``None`` for a run that finished; otherwise what ended it
    #: (``CancelledError`` for a shutdown, such as the Saturday app's stop).
    stopped_by: str | None

    @property
    def fetched(self) -> int:
        """Successful fetches, either outcome."""
        return len(self.ok) + len(self.no_coverage)

    def due_for(self, reason: DueReason) -> tuple[str, ...]:
        return tuple(item.symbol for item in self.due if item.reason is reason)


class ConsensusRunIncomplete(RuntimeError):
    """Raised after the summary when any symbol failed or the run was refused.

    So the scheduler records the run as a failure under the job's ``rule``
    and ``inputs``; each failed symbol has already been logged on its own.
    Everything that succeeded is stored.
    """

    def __init__(self, summary: ConsensusRunSummary) -> None:
        self.summary = summary
        # A refusal ends the run the moment it is logged, so the refused
        # symbol is the last one failed; any before it merely failed.
        failed = summary.failed[:-1] if summary.refused else summary.failed
        causes = [f"failed for {', '.join(failed)}"] if failed else []
        if summary.refused:
            causes.append(f"refused (401/403) for {summary.failed[-1]}")
        super().__init__(
            f"analyst consensus {summary.phase} run {'; '.join(causes)}; "
            f"{len(summary.not_attempted)} not attempted"
        )


# --------------------------------------------------------------------------
# Pure: the leaders and the plan
# --------------------------------------------------------------------------


def current_leaders(seed: SpdrSeed, per_fund: int = LEADERS_PER_FUND) -> tuple[str, ...]:
    """Decision 6's set: every fund's leaders, each symbol once, in fund order.

    A symbol leading two funds is one leader to fetch; its two weights are
    the roll-up's business (:func:`~corollary.data.consensus.leader_holdings`).
    """
    seen: dict[str, None] = {}
    for symbols in seed.leaders(per_fund).values():
        for symbol in symbols:
            seen.setdefault(symbol, None)
    return tuple(seen)


def _utc(moment: datetime, name: str) -> datetime:
    require_aware(moment, name)
    return moment.astimezone(timezone.utc)


def plan_fetches(
    leaders: Sequence[str],
    fetches: Mapping[str, FetchRecord],
    *,
    at: datetime,
    failed_earlier: frozenset[str],
) -> ConsensusPlan:
    """Which leaders are due at ``at`` (S9), and why. Pure.

    Due when there is no successful fetch; when it was ``ok`` and its New
    York date is :data:`REFETCH_AFTER_DAYS` or more before ``at``'s; or when
    it was ``no_coverage`` and its New York date is before ``at``'s (owner,
    2026-12-21). A due leader in ``failed_earlier`` is labelled
    :attr:`DueReason.RETRY`.
    """
    today = _utc(at, "at").astimezone(NYSE_TZ).date()
    due: list[DueLeader] = []
    fresh: list[str] = []
    for symbol in leaders:
        record = fetches.get(symbol)
        if record is None:
            reason = DueReason.NEVER_FETCHED
        else:
            fetched_on = _utc(record.fetched_at, "fetched_at").astimezone(NYSE_TZ).date()
            age_days = (today - fetched_on).days
            if record.outcome is ConsensusOutcome.NO_COVERAGE:
                if age_days < 1:
                    fresh.append(symbol)
                    continue
                reason = DueReason.NO_COVERAGE
            else:
                if age_days < REFETCH_AFTER_DAYS:
                    fresh.append(symbol)
                    continue
                reason = DueReason.STALE
        if symbol in failed_earlier:
            reason = DueReason.RETRY
        due.append(DueLeader(symbol=symbol, reason=reason))
    return ConsensusPlan(due=tuple(due), fresh=tuple(fresh))


# --------------------------------------------------------------------------
# The store. The caller owns the transaction: take_write_lock, then commit.
# --------------------------------------------------------------------------


def store_recommendations(
    session: Session, answer: Recommendations, *, fetched_at: datetime
) -> None:
    """Upsert every period in ``answer`` and record the fetch (S10).

    ``no_coverage`` writes the fetch record only; stored periods stay.
    Raises ``ValueError`` for a naive ``fetched_at`` or a period that names
    another symbol, before writing anything.
    """
    at = _utc(fetched_at, "fetched_at")
    for item in answer.periods:
        if item.symbol != answer.symbol:
            raise ValueError(
                f"an answer for {answer.symbol} carries a period for {item.symbol}"
            )
    for item in answer.periods:
        row = session.get(AnalystConsensus, (item.symbol, item.period))
        if row is None:
            row = AnalystConsensus(symbol=item.symbol, period=item.period)
            session.add(row)
        row.strong_buy = item.strong_buy
        row.buy = item.buy
        row.hold = item.hold
        row.sell = item.sell
        row.strong_sell = item.strong_sell
        row.fetched_at = at
    record = session.get(AnalystConsensusFetch, answer.symbol)
    if record is None:
        record = AnalystConsensusFetch(symbol=answer.symbol)
        session.add(record)
    record.fetched_at = at
    record.outcome = answer.outcome.value
    record.periods = len(answer.periods)
    session.flush()


def load_fetches(session: Session, symbols: Iterable[str]) -> dict[str, FetchRecord]:
    """The fetch records for ``symbols`` that have one."""
    wanted = list(dict.fromkeys(symbols))
    if not wanted:
        return {}
    rows = session.scalars(
        select(AnalystConsensusFetch).where(AnalystConsensusFetch.symbol.in_(wanted))
    ).all()
    return {
        row.symbol: FetchRecord(
            symbol=row.symbol,
            fetched_at=row.fetched_at,
            outcome=ConsensusOutcome(row.outcome),
            periods=row.periods,
        )
        for row in rows
    }


def load_consensus(session: Session, symbols: Iterable[str]) -> dict[str, StoredLeader]:
    """Each of ``symbols`` as U9 serves it; see :class:`StoredLeader`.

    Rows for symbols not asked for -- leaders that left the seed -- are not read.
    """
    wanted = list(dict.fromkeys(symbols))
    fetches = load_fetches(session, wanted)
    stored: dict[str, list[RecommendationPeriod]] = {symbol: [] for symbol in wanted}
    if wanted:
        rows = session.scalars(
            select(AnalystConsensus).where(AnalystConsensus.symbol.in_(wanted))
        ).all()
        for row in rows:
            stored[row.symbol].append(
                RecommendationPeriod(
                    symbol=row.symbol,
                    period=row.period,
                    strong_buy=row.strong_buy,
                    buy=row.buy,
                    hold=row.hold,
                    sell=row.sell,
                    strong_sell=row.strong_sell,
                )
            )
    out: dict[str, StoredLeader] = {}
    for symbol in wanted:
        periods = tuple(sorted(stored[symbol], key=lambda item: item.period, reverse=True))
        fetch = fetches.get(symbol)
        served = fetch is not None and fetch.outcome is ConsensusOutcome.OK
        out[symbol] = StoredLeader(
            symbol=symbol,
            fetch=fetch,
            periods=periods if served else (),
            withheld=0 if served else len(periods),
        )
    return out


# --------------------------------------------------------------------------
# The job body
# --------------------------------------------------------------------------


def _read_fetches(
    session_factory: Callable[[], Session], symbols: Sequence[str]
) -> dict[str, FetchRecord]:
    with session_factory() as session:
        return load_fetches(session, symbols)


def _store_one(
    session_factory: Callable[[], Session], answer: Recommendations, fetched_at: datetime
) -> None:
    """One symbol's answer in one short write transaction. Only via ``to_thread``."""
    with session_factory() as session:
        take_write_lock(session)
        store_recommendations(session, answer, fetched_at=fetched_at)
        session.commit()


#: ``error_type`` for an answer that does not fit what was asked.
ANSWER_MISMATCH: Final = "answer_mismatch"


def _answer_problem(asked: str, answer: Recommendations) -> str | None:
    """Why ``answer`` cannot be stored as ``asked``'s, or ``None``. Pure.

    Checked before any write, so a bad answer fails its own symbol rather
    than reaching the store (whose ``ValueError`` or the table's CHECK would
    otherwise stop the run). The description names symbols and dates only,
    never a body, so it may be logged.
    """
    if answer.symbol != asked:
        return f"asked for {asked}, answered for {answer.symbol}"
    for item in answer.periods:
        if item.symbol != asked:
            return f"asked for {asked}, carries a period for {item.symbol}"
        if item.period.day != 1:
            return f"period {item.period.isoformat()} is not the first of a month"
    return None


def _log_failure(
    event: str,
    symbol: str,
    reason: DueReason,
    *,
    error_type: str,
    status: int | None,
    detail: str | None,
    phase: str,
    correlation_id: str,
    at: datetime,
) -> None:
    """Rule 8: the rule, the inputs, the time.

    Never an exception's message, which may quote a body, and never
    ``exc_info``, whose traceback would print it. ``detail`` is only ever
    :func:`_answer_problem`'s text.
    """
    logger.warning(
        "analyst consensus for %s %s (%s)",
        symbol,
        "was refused" if event == "consensus_refused" else "failed",
        error_type,
        extra={
            "event": event,
            "rule": CONSENSUS_RULE,
            "inputs": {**CONSENSUS_INPUTS, "symbol": symbol},
            "error_type": error_type,
            "status": status,
            "detail": detail,
            "reason": reason.value,
            "phase": phase,
            "correlation_id": correlation_id,
            "at": at.isoformat(),
        },
    )


def _log_summary(summary: ConsensusRunSummary) -> None:
    logger.info(
        "analyst consensus %s: %d fetched (%d no coverage), %d fresh, %d failed%s",
        summary.phase,
        summary.fetched,
        len(summary.no_coverage),
        len(summary.fresh),
        len(summary.failed),
        f"; stopped by {summary.stopped_by}" if summary.stopped_by else "",
        extra={
            "event": "analyst_consensus_run",
            "correlation_id": summary.correlation_id,
            "phase": summary.phase,
            "at": summary.at.isoformat(),
            "leaders": summary.leaders,
            "fresh": len(summary.fresh),
            "due": len(summary.due),
            "retried": list(summary.due_for(DueReason.RETRY)),
            "never_fetched": list(summary.due_for(DueReason.NEVER_FETCHED)),
            "stale": list(summary.due_for(DueReason.STALE)),
            "rechecked_no_coverage": list(summary.due_for(DueReason.NO_COVERAGE)),
            "fetched": summary.fetched,
            "ok": len(summary.ok),
            "no_coverage": len(summary.no_coverage),
            "no_coverage_symbols": list(summary.no_coverage),
            "failed": len(summary.failed),
            "failed_symbols": list(summary.failed),
            "refused": summary.refused,
            "not_attempted": list(summary.not_attempted),
            "stopped": summary.stopped_by is not None,
            "stopped_by": summary.stopped_by,
        },
    )


async def run_consensus(
    *,
    source: RecommendationSource | None,
    seed_loader: Callable[[], SpdrSeed | None],
    session_factory: Callable[[], Session],
    failures: ConsensusFailures,
    phase: str,
    now: UtcClock,
    sleep: Sleeper = asyncio.sleep,
    refusal: ConsensusRefusal | None = None,
) -> ConsensusRunSummary | ConsensusNotRun:
    """One ``analyst_consensus`` run: the catch-up and the 08:45 slot alike (S9, S13).

    Fetches the due leaders in leader order, :data:`PACING_SECONDS` apart,
    storing each answer as it arrives. Then logs one INFO summary carrying
    ``phase``.

    * **Any** ``Exception`` from one symbol's request, or an answer that does
      not fit what was asked (:func:`_answer_problem`), fails that symbol: it
      is logged under rule 8, nothing is written for it, and the run goes on.
    * A :class:`ConsensusAccessDenied` (401/403) is logged as
      ``consensus_refused`` and stops the run: the rest would be refused too.
    * A failure **writing** a checked answer is logged for its symbol and
      **stops** the run. What is left to fail there is the database --
      locked past the busy timeout, the disk, an unapplied migration -- which
      every later symbol would hit too, so asking them would spend the
      Finnhub bucket to store nothing. Every leader stays due.

    After a symbol failure or a refusal, :class:`ConsensusRunIncomplete` is
    raised after the summary. A cancellation (a shutdown, the Saturday app's
    stop), any other ``BaseException``, or a write failure logs the summary
    as stopped and propagates. Returns :class:`ConsensusNotRun` without a
    provider or seed.
    """
    if not phase.strip():
        raise ValueError("a consensus run needs a phase name (catch_up or its slot)")
    if source is None:
        return ConsensusNotRun(
            "Finnhub recommendations are unavailable (FINNHUB_API_KEY is unset); "
            "nothing was fetched"
        )
    seed = await asyncio.to_thread(seed_loader)
    if seed is None:
        return ConsensusNotRun("no accepted SPDR seed, so there are no leaders to fetch")

    correlation_id = str(uuid.uuid4())
    at = _utc(now(), "now()")
    leaders = current_leaders(seed)
    fetches = await asyncio.to_thread(_read_fetches, session_factory, leaders)
    plan = plan_fetches(leaders, fetches, at=at, failed_earlier=failures.snapshot())

    ok: list[str] = []
    no_coverage: list[str] = []
    failed: list[str] = []
    refused = False
    stopped_by: str | None = None

    def summary() -> ConsensusRunSummary:
        settled = {*ok, *no_coverage, *failed}
        return ConsensusRunSummary(
            correlation_id=correlation_id,
            phase=phase,
            at=at,
            leaders=len(leaders),
            fresh=plan.fresh,
            due=plan.due,
            ok=tuple(ok),
            no_coverage=tuple(no_coverage),
            failed=tuple(failed),
            refused=refused,
            not_attempted=tuple(
                item.symbol for item in plan.due if item.symbol not in settled
            ),
            stopped_by=stopped_by,
        )

    def fail(
        event: str,
        item: DueLeader,
        *,
        error_type: str,
        status: int | None = None,
        detail: str | None = None,
        at: datetime | None = None,
    ) -> None:
        failed.append(item.symbol)
        failures.add(item.symbol)
        _log_failure(
            event,
            item.symbol,
            item.reason,
            error_type=error_type,
            status=status,
            detail=detail,
            phase=phase,
            correlation_id=correlation_id,
            at=_utc(now(), "now()") if at is None else at,
        )

    try:
        for index, item in enumerate(plan.due):
            if index:
                await sleep(PACING_SECONDS)
            try:
                answer = await source.recommendations(item.symbol)
            except ConsensusAccessDenied as exc:
                refused = True
                refused_at = _utc(now(), "now()")
                if refusal is not None:
                    refusal.record(exc.status, refused_at)
                fail(
                    "consensus_refused",
                    item,
                    error_type=type(exc).__name__,
                    status=exc.status,
                    at=refused_at,
                )
                break
            except Exception as exc:
                # Deliberately broad (task: whatever the provider raises): a
                # ValueError or InvalidOperation out of decode_json, a bug in
                # one row's parsing. CancelledError is a BaseException and is
                # not caught here.
                fail(
                    "analyst_consensus_symbol_failed",
                    item,
                    error_type=type(exc).__name__,
                    status=exc.status if isinstance(exc, ConsensusProviderError) else None,
                )
                continue
            problem = _answer_problem(item.symbol, answer)
            if problem is not None:
                fail(
                    "analyst_consensus_symbol_failed",
                    item,
                    error_type=ANSWER_MISMATCH,
                    detail=problem,
                )
                continue
            try:
                await asyncio.to_thread(
                    _store_one, session_factory, answer, _utc(now(), "now()")
                )
            except Exception as exc:
                fail("analyst_consensus_store_failed", item, error_type=type(exc).__name__)
                raise
            failures.discard(item.symbol)
            if refusal is not None:
                refusal.clear()
            if answer.outcome is ConsensusOutcome.OK:
                ok.append(item.symbol)
            else:
                no_coverage.append(item.symbol)
    except BaseException as exc:
        # A cancellation (a shutdown, the Saturday app's stop), a write
        # failure, or a bug in this body: the summary still says how far the
        # run got. A symbol in flight has no outcome, so it is listed as not
        # attempted -- though a cancel landing while its write runs in the
        # worker thread may still see that write commit, and the next run
        # then finds it fresh.
        stopped_by = type(exc).__name__
        _log_summary(summary())
        raise

    result = summary()
    _log_summary(result)
    if failed:
        raise ConsensusRunIncomplete(result)
    return result
