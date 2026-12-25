"""What runs the ledger: one ingestion pass at start, then one a minute.

``engine/ingest.py`` is the only writer of ``fill``, ``realized_trade``,
``mleg_group`` and ``ledger_rejection``, so the Activity page, the lifetime
P&L and every value history are only as current as its last pass.
:class:`LedgerIngester` is what calls it, in every shipped app.

It lives here rather than in the context scheduler because it holds a broker,
which no context job may. Like the position refreshers in ``deps.py`` it is the
lifespan's own, it reads through ``BrokerAccount`` alone (rule 1), and it is
handed no runtime, so it can neither halt nor resume the engine (rule 9).
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Final

from sqlalchemy import Engine

from corollary.api.deps import AccountMode, ServiceRegistry, confirmed_cash_broker
from corollary.engine.cash_session import CashSession, CashSessionReader
from corollary.engine.execution.interface import BrokerAccount
from corollary.engine.ingest import IngestService, IngestStopped

__all__ = ["LEDGER_INGEST_INTERVAL", "LEDGER_RETRY_INTERVAL", "LedgerIngester"]

logger = logging.getLogger(__name__)

#: How long a fill may take to reach the Activity page. A pass that finds
#: nothing new costs two reads of the 200 a minute the trading host allows, and
#: writes and logs nothing.
LEDGER_INGEST_INTERVAL: Final = timedelta(minutes=1)

#: How long a refusal waits to be tried again while the broker has nothing new.
#: Some heal, such as a settlement whose session has not closed yet, and some
#: never do. Each try logs every refusal again, and once a minute that would
#: push the halts out of ``logs/app.log``. Also the longest wait between tries
#: while a book is failing.
LEDGER_RETRY_INTERVAL: Final = timedelta(minutes=30)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True, slots=True)
class _Failure:
    error_type: str
    wait: timedelta
    retry_at: datetime


class LedgerIngester:
    """Keeps the ledger tables level with the broker's own history.

    Paper on every pass. Cash only while a confirmed Cash session is active,
    asked again before each read and before the commit (rule 5).

    A book that keeps failing is tried after one minute, then two, then four,
    up to :data:`LEDGER_RETRY_INTERVAL`. A failed pass can cost far more than
    two reads, and it can log every refusal again.
    """

    def __init__(
        self,
        *,
        registry: ServiceRegistry,
        engine: Engine,
        cash: CashSessionReader,
        secrets: Callable[[], Sequence[str]],
        clock: Callable[[], datetime] = _utc_now,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._registry = registry
        self._engine = engine
        self._cash = cash
        self._secrets = secrets
        self._clock = clock
        self._sleep = sleep
        #: Kept between passes: the matcher needs the whole history, and a
        #: service holds what it has already pulled.
        self._services: dict[AccountMode, IngestService] = {}
        self._retry_at: dict[AccountMode, datetime] = {}
        self._failing: dict[AccountMode, _Failure] = {}
        #: The session the Cash entries above were built under.
        self._cash_session: CashSession | None = None
        self._task: asyncio.Task[None] | None = None

    async def ingest(self) -> None:
        """One pass over each book that may be read. Never raises an ``Exception``."""
        for mode in (AccountMode.PAPER, AccountMode.CASH):
            try:
                passed = await self._ingest_book(mode)
            except IngestStopped:
                self._report_stopped(mode)
            except Exception as exc:
                self._report_failure(mode, type(exc).__name__)
            else:
                if passed:
                    self._report_recovery(mode)

    async def _ingest_book(self, mode: AccountMode) -> bool:
        """``False`` when the book was left alone: not to be read, or backing off."""
        service = self._service(mode)
        if service is None:
            return False
        now = self._clock()
        failure = self._failing.get(mode)
        if failure is not None and now < failure.retry_at:
            return False
        changed = await service.pull()
        retry_at = self._retry_at.get(mode)
        if not changed and (retry_at is None or now < retry_at):
            return True
        result = await service.book()
        if result.refusals:
            self._retry_at[mode] = now + LEDGER_RETRY_INTERVAL
        else:
            self._retry_at.pop(mode, None)
        return True

    def _service(self, mode: AccountMode) -> IngestService | None:
        """This book's service, or ``None`` while the book may not be read."""
        session = self._cash.current()
        broker: BrokerAccount | None
        if mode is AccountMode.CASH:
            if session is not self._cash_session:
                # Ended, or confirmed anew: nothing carries over, and a failure
                # that ended with its session is not a recovery.
                self._cash_session = session
                self._services.pop(mode, None)
                self._retry_at.pop(mode, None)
                self._failing.pop(mode, None)
            broker = confirmed_cash_broker(self._registry, self._cash)
        else:
            broker = self._registry.broker(mode)
        if broker is None:
            return None
        service = self._services.get(mode)
        if service is None:
            service = self._services[mode] = IngestService(
                broker=broker,
                provider=self._registry.provider,
                engine=self._engine,
                account=mode.value,
                secrets=self._secrets(),
                may_read=lambda: (
                    mode is not AccountMode.CASH or self._cash.current() is session
                ),
            )
        return service

    def _report_stopped(self, mode: AccountMode) -> None:
        logger.info(
            "the %s session ended during a ledger pass; nothing that pass read "
            "was stored",
            mode.value,
            extra={
                "event": "ledger_ingest_stopped",
                "account": mode.value,
                "at": self._clock().isoformat(),
                "rule": "rule 5: Cash is read only while its session is confirmed",
            },
        )

    def _report_failure(self, mode: AccountMode, error_type: str) -> None:
        """Class name only: a vendor's message could carry a credential (rule 6)."""
        before = self._failing.get(mode)
        wait = (
            LEDGER_INGEST_INTERVAL
            if before is None
            else min(before.wait * 2, LEDGER_RETRY_INTERVAL)
        )
        now = self._clock()
        self._failing[mode] = _Failure(error_type, wait, now + wait)
        if before is not None and before.error_type == error_type:
            return
        logger.error(
            "the %s ledger could not be updated; executions and realized P&L "
            "stay as they were until a pass succeeds",
            mode.value,
            extra={
                "event": "ledger_ingest_failed",
                "account": mode.value,
                "error_type": error_type,
                "at": now.isoformat(),
                "retry_after_seconds": int(wait.total_seconds()),
                "rule": (
                    "a failed ledger pass keeps the rows already booked, is "
                    "tried again, and is never a rule 9 input"
                ),
            },
        )

    def _report_recovery(self, mode: AccountMode) -> None:
        failure = self._failing.pop(mode, None)
        if failure is not None:
            logger.info(
                "the %s ledger is being updated again",
                mode.value,
                extra={
                    "event": "ledger_ingest_recovered",
                    "account": mode.value,
                    "error_type": failure.error_type,
                },
            )

    async def _run(self) -> None:
        while True:
            await self.ingest()
            await self._sleep(LEDGER_INGEST_INTERVAL.total_seconds())

    def start(self) -> None:
        """Start the loop. Call once, from the running event loop."""
        if self._task is not None:
            raise RuntimeError("the ledger ingester is already running")
        self._task = asyncio.get_running_loop().create_task(
            self._run(), name="ledger-ingest"
        )

    async def aclose(self) -> None:
        """Stop the loop and wait for it. Safe to call more than once. Never raises."""
        task, self._task = self._task, None
        if task is None:
            return
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
