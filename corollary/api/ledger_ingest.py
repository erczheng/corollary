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
from datetime import datetime, timedelta, timezone
from typing import Final

from sqlalchemy import Engine

from corollary.api.deps import AccountMode, ServiceRegistry, confirmed_cash_broker
from corollary.engine.cash_session import CashSessionReader
from corollary.engine.ingest import IngestService

__all__ = ["LEDGER_INGEST_INTERVAL", "LEDGER_RETRY_INTERVAL", "LedgerIngester"]

logger = logging.getLogger(__name__)

#: How long a fill may take to reach the Activity page. A pass that finds
#: nothing new costs two reads of the 200 a minute the trading host allows, and
#: writes and logs nothing.
LEDGER_INGEST_INTERVAL: Final = timedelta(minutes=1)

#: How long a refusal waits to be tried again while the broker has nothing new.
#: Some heal, such as a settlement whose session has not closed yet, and some
#: never do. Each try logs every refusal again, and once a minute that would
#: push the halts out of ``logs/app.log``.
LEDGER_RETRY_INTERVAL: Final = timedelta(minutes=30)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class LedgerIngester:
    """Keeps the ledger tables level with the broker's own history.

    Paper on every pass. Cash only while a confirmed Cash session is active,
    asked again for each pass (rule 5).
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
        #: The error each book is failing with, so an outage logs once.
        self._failing: dict[AccountMode, str] = {}
        self._task: asyncio.Task[None] | None = None

    async def ingest(self) -> None:
        """One pass over each book that may be read. Never raises an ``Exception``."""
        for mode in (AccountMode.PAPER, AccountMode.CASH):
            try:
                await self._ingest_book(mode)
            except Exception as exc:
                self._report_failure(mode, type(exc).__name__)
            else:
                self._report_recovery(mode)

    async def _ingest_book(self, mode: AccountMode) -> None:
        service = self._service(mode)
        if service is None:
            return
        now = self._clock()
        changed = await service.pull()
        retry_at = self._retry_at.get(mode)
        if not changed and (retry_at is None or now < retry_at):
            return
        result = await service.book()
        if result.refusals:
            self._retry_at[mode] = now + LEDGER_RETRY_INTERVAL
        else:
            self._retry_at.pop(mode, None)

    def _service(self, mode: AccountMode) -> IngestService | None:
        """This book's service, or ``None`` while the book may not be read."""
        broker = (
            confirmed_cash_broker(self._registry, self._cash)
            if mode is AccountMode.CASH
            else self._registry.broker(mode)
        )
        if broker is None:
            # The failure goes too: a session that ended is not a recovery.
            self._services.pop(mode, None)
            self._failing.pop(mode, None)
            return None
        service = self._services.get(mode)
        if service is None:
            service = self._services[mode] = IngestService(
                broker=broker,
                provider=self._registry.provider,
                engine=self._engine,
                account=mode.value,
                secrets=self._secrets(),
            )
        return service

    def _report_failure(self, mode: AccountMode, error_type: str) -> None:
        """Class name only: a vendor's message could carry a credential (rule 6)."""
        if self._failing.get(mode) == error_type:
            return
        self._failing[mode] = error_type
        logger.error(
            "the %s ledger could not be updated; executions and realized P&L "
            "stay as they were until a pass succeeds",
            mode.value,
            extra={
                "event": "ledger_ingest_failed",
                "account": mode.value,
                "error_type": error_type,
                "at": self._clock().isoformat(),
                "retry_after_seconds": int(LEDGER_INGEST_INTERVAL.total_seconds()),
                "rule": (
                    "a failed ledger pass keeps the rows already booked, is "
                    "tried again, and is never a rule 9 input"
                ),
            },
        )

    def _report_recovery(self, mode: AccountMode) -> None:
        error_type = self._failing.pop(mode, None)
        if error_type is not None:
            logger.info(
                "the %s ledger is being updated again",
                mode.value,
                extra={
                    "event": "ledger_ingest_recovered",
                    "account": mode.value,
                    "error_type": error_type,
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
