"""Repair the stored times of Finnhub's Benzinga articles, once (2026-12-24).

Finnhub stamps Benzinga stories four hours early all year. Until 2026-12-24
``correct_publisher_clock`` added five hours in EST, so each such row stored
since 2026-11-01 holds one of two wrong times:

* **an hour late**: the five-hour correction was applied; or
* **four hours early**: the correction landed past now, so the future guard
  kept Finnhub's raw stamp (``finnhub_publisher_clock_future``).

Which one is usually clear from how long after its stored time the row was
ingested. A guarded row was ingested four to five hours after its stored
time, and so was an ordinary row first seen five to six hours old. Those rows
are re-fetched from Finnhub through the fixed decoder, and the vendor's answer
decides. One the vendor no longer returns is left alone and listed, unless
:data:`SETTLED_BY_HAND` names it. One it answers with a third time is always
left alone and listed, and so is any other row whose planned time a re-fetched
day contradicts: Finnhub has restamped the story since.

    uv run --env-file C:/path/to/.env python scripts/repair_benzinga_clock.py --ingested-before TIME --dry-run

``--ingested-before`` is when the app last ran the old decoder: rows ingested
from then on are already right, and an hour's shift would break them. Give the
time the app was stopped for the update, such as ``2026-12-25T00:00Z``.

Run it from the directory that holds the app's ``corollary.db``, or set
``COROLLARY_DATABASE_URL``. The first line of output is the file it opened.
It needs ``FINNHUB_API_KEY`` and makes about one request per ambiguous row's
ticker and day (some 140 for the first run), inside the 60-a-minute budget.

**Order.** Merge the decoder fix, stop the app, update the app's checkout, back
up the database, run this, then ``scripts/relink_articles.py --since
2026-10-30`` to link the cross-vendor copies the wrong times kept apart, then
start the app. The live run refuses while the app's port answers, because rows
the old decoder stores during the pass would be missed.

**It cannot be applied twice.** The re-fetched days also carry rows whose
repair needed no fetch, and the vendor's times for those must match the
planned ones (:data:`MAX_MISMATCH` allows for a restamped story). After a
repair they no longer do, so a second run stops there. It also stops when there
are too few such rows to check, and when any of them is stored at the vendor's
own time, because a row that is already right means ``--ingested-before`` is
too late. Settle what a dry run lists before the live run: afterwards this
script cannot reach it. ``--dry-run`` makes the same requests and the same
checks, and writes nothing.

It writes ``published_at`` and nothing else, in one transaction. Audit grades
already recorded from the wrong times are not touched.

Exit status: 0 on success; 2 when the database is not an existing SQLite file;
3 when the live run refuses because the app is up; 4 when the vendor's times
contradict the plan, or are too few to check it; 5 when Finnhub
cannot be asked, for want of a key or because a request failed. Nothing is written on any of them, and a failed run can be run again.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Awaitable, Callable, Coroutine, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Final

REPO_ROOT: Final = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from relink_articles import EXIT_APP_RUNNING, api_accepts_connections, sqlite_file  # noqa: E402
from sqlalchemy import select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from corollary.data.news.article import NewsFeed, NewsProviderError  # noqa: E402
from corollary.data.providers.finnhub import FinnhubCredentialsError, FinnhubProvider  # noqa: E402
from corollary.db.models import NewsArticle, NewsArticleTicker  # noqa: E402
from corollary.db.session import (  # noqa: E402
    create_db_engine,
    database_url,
    session_factory,
    sqlite_url,
)

#: The earliest time the wrong five hours could produce: Finnhub's 02:00 stamp on
#: 2026-11-01, the first it read as EST. Rows before it had the right four. (A
#: guarded row could sit up to five hours earlier; none is stored there.)
FIRST_WRONG: Final = datetime(2026, 11, 1, 7, 0, tzinfo=timezone.utc)

#: What each kind of wrong time needs.
CORRECTED: Final = timedelta(hours=-1)
GUARDED: Final = timedelta(hours=4)

#: Ingest delay past the stored time, for a guarded row. The guard fires when
#: raw + 5h > now + 5min, so the delay is under 4h55. The story was already
#: out, so it is at least 4h, less a few minutes between the poll's start,
#: which ``ingested_at`` holds, and the response.
GUARDED_DELAY: Final = (timedelta(hours=3, minutes=50), timedelta(hours=4, minutes=55))

#: The vendor check: at least this many rows, and at most this share wrong. A
#: vendor may restamp the odd story, so one mismatch is not a contradiction.
MIN_CHECKED: Final = 20
MAX_MISMATCH: Final = 0.05

EXIT_CONTRADICTED: Final = 4
EXIT_VENDOR_FAILED: Final = 5

#: ``vendor_id`` -> its correction, for the nine ambiguous rows Finnhub had
#: stopped returning by 2026-12-24. The guarded four each have a Finnhub
#: ``"Yahoo"`` copy of the same headline stamped exactly four hours later. The
#: other five fit an hour late and no other way: Finnhub numbers a batch newest
#: first, and four hours later would put each ahead of the story before it.
SETTLED_BY_HAND: Final[Mapping[str, timedelta]] = {
    "144331070": GUARDED,
    "144419407": GUARDED,
    "144639941": GUARDED,
    "144728383": GUARDED,
    "143878794": CORRECTED,
    "143879603": CORRECTED,
    "143916310": CORRECTED,
    "144049198": CORRECTED,
    "144298618": CORRECTED,
}

#: ``(ticker, day) -> {vendor_id: published_at}``, by the fixed decoder.
Fetch = Callable[[str, date], Awaitable[Mapping[str, datetime]]]


@dataclass(frozen=True)
class StoredRow:
    id: int
    vendor_id: str
    published_at: datetime
    ingested_at: datetime
    tickers: tuple[str, ...]

    @property
    def ambiguous(self) -> bool:
        low, high = GUARDED_DELAY
        return low <= self.ingested_at - self.published_at <= high


@dataclass(frozen=True)
class Plan:
    #: article id -> its repaired ``published_at``
    repairs: Mapping[int, datetime]
    guarded: int
    #: Ambiguous rows nothing settled, left alone.
    unresolved: tuple[StoredRow, ...]
    requests: int
    #: Rows planned without the vendor, whose vendor time a request brought back.
    checked: int
    #: Those among them the vendor contradicts, left alone.
    mismatched: tuple[StoredRow, ...]
    #: Those in either list the vendor says were stored right. One is enough to stop.
    already_right: tuple[StoredRow, ...]

    @property
    def contradicted(self) -> bool:
        return bool(self.already_right) or self.checked < MIN_CHECKED or len(self.mismatched) > MAX_MISMATCH * self.checked


def stored_rows(session: Session, *, ingested_before: datetime) -> list[StoredRow]:
    """Every Benzinga row of the company feed the five-hour correction reached."""
    articles = session.scalars(
        select(NewsArticle)
        .where(
            NewsArticle.vendor == "finnhub",
            NewsArticle.feed == NewsFeed.FINNHUB_COMPANY.value,
            NewsArticle.publisher == "Benzinga",
            NewsArticle.published_at >= FIRST_WRONG,
            NewsArticle.ingested_at < ingested_before,
        )
        .order_by(NewsArticle.id)
    ).all()
    tickers: dict[int, list[str]] = {article.id: [] for article in articles}
    tags = select(NewsArticleTicker.article_id, NewsArticleTicker.ticker).order_by(
        NewsArticleTicker.ticker
    )
    for article_id, ticker in session.execute(tags):
        if article_id in tickers:
            tickers[article_id].append(ticker)
    return [
        StoredRow(a.id, a.vendor_id, a.published_at, a.ingested_at, tuple(tickers[a.id]))
        for a in articles
    ]


async def build_plan(rows: Sequence[StoredRow], fetch: Fetch) -> Plan:
    """Decide every row's repair, fetching only for the ambiguous ones."""
    asked: set[tuple[str, date]] = set()
    # A set, because Finnhub reuses an id: a recurring story can come back under
    # one id with a different time on another day.
    vendor: dict[str, set[datetime]] = {}

    def candidates(row: StoredRow) -> set[datetime]:
        """The repairs a row could need that the vendor's times so far support."""
        possible = {row.published_at + CORRECTED, row.published_at + GUARDED}
        return vendor.get(row.vendor_id, set()) & possible

    async def look_up(row: StoredRow) -> None:
        # Finnhub filters on its own raw stamp's date: the stored time itself
        # for a guarded row, five hours before it for a corrected one.
        days = sorted({row.published_at.date(), (row.published_at - timedelta(hours=5)).date()})
        for ticker in row.tickers:
            for day in days:
                if candidates(row):
                    return
                if (ticker, day) not in asked:
                    asked.add((ticker, day))
                    for vendor_id, published_at in (await fetch(ticker, day)).items():
                        vendor.setdefault(vendor_id, set()).add(published_at)

    repairs: dict[int, datetime] = {}
    unresolved: list[StoredRow] = []
    guarded = 0
    for row in rows:
        if not row.ambiguous:
            repairs[row.id] = row.published_at + CORRECTED
            continue
        await look_up(row)
        possible = candidates(row)
        if row.vendor_id not in vendor and row.vendor_id in SETTLED_BY_HAND:
            possible = {row.published_at + SETTLED_BY_HAND[row.vendor_id]}
        if len(possible) != 1:
            unresolved.append(row)
            continue
        (repairs[row.id],) = possible
        guarded += repairs[row.id] == row.published_at + GUARDED

    def check() -> tuple[list[StoredRow], tuple[StoredRow, ...]]:
        """The rows planned without the vendor that it has now timed, and those it contradicts."""
        checked = [r for r in rows if not r.ambiguous and r.vendor_id in vendor]
        return checked, tuple(r for r in checked if repairs[r.id] not in vendor[r.vendor_id])

    checked, mismatched = check()
    if len(mismatched) <= MAX_MISMATCH * len(checked):
        # The answer may be another day's use of the id: ask for the row's own day.
        for row in mismatched:
            await look_up(row)
        checked, mismatched = check()
    for row in mismatched:
        del repairs[row.id]
    return Plan(
        repairs=repairs,
        guarded=guarded,
        unresolved=tuple(unresolved),
        requests=len(asked),
        checked=len(checked),
        mismatched=mismatched,
        already_right=tuple(
            r
            for r in (*unresolved, *mismatched)
            if r.published_at in vendor.get(r.vendor_id, set())
        ),
    )


def apply_plan(session: Session, plan: Plan) -> None:
    """Write the repaired times. Does not commit."""
    for article_id, published_at in plan.repairs.items():
        session.get_one(NewsArticle, article_id).published_at = published_at


async def _plan_from_vendor(rows: Sequence[StoredRow]) -> Plan:
    async with FinnhubProvider.from_env() as provider:

        async def fetch(ticker: str, day: date) -> Mapping[str, datetime]:
            news = await provider.company_news(ticker, day, day)
            return {article.vendor_id: article.published_at for article in news.articles}

        return await build_plan(rows, fetch)


def _report(plan: Plan) -> None:
    print(
        f"{len(plan.repairs)} row(s) to repair: {len(plan.repairs) - plan.guarded} an hour late, "
        f"{plan.guarded} four hours early; {len(plan.unresolved)} unresolved and left alone"
    )
    print(
        f"vendor check: {plan.checked} row(s) compared, {len(plan.mismatched)} mismatched "
        f"({plan.requests} request(s))"
    )
    for reason, rows in (("unresolved", plan.unresolved), ("mismatched", plan.mismatched)):
        for row in rows:
            print(
                f"  {reason}, left alone: article {row.id} (vendor_id {row.vendor_id}), "
                f"stored {row.published_at.isoformat()}"
            )
    if plan.already_right:
        print(f"{len(plan.already_right)} of them already right: --ingested-before is too late")


def _instant(text: str) -> datetime:
    """An ISO 8601 instant with its offset, in UTC."""
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"not an ISO 8601 time: {text!r}") from exc
    if parsed.tzinfo is None:
        raise argparse.ArgumentTypeError(f"{text!r} has no UTC offset; end it with Z")
    return parsed.astimezone(timezone.utc)


def _refuse_running_app() -> int:
    print("refusing the live run: the app is up. Stop it first. Nothing was written.", file=sys.stderr)
    return EXIT_APP_RUNNING


def main(
    argv: Sequence[str] | None = None,
    *,
    api_is_up: Callable[[], bool] = api_accepts_connections,
    make_plan: Callable[[Sequence[StoredRow]], Coroutine[Any, Any, Plan]] = _plan_from_vendor,
) -> int:
    """Run the repair. ``api_is_up`` and ``make_plan`` are injectable for tests."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument(
        "--dry-run", action="store_true", help="plan and check against Finnhub, write nothing"
    )
    parser.add_argument(
        "--ingested-before",
        required=True,
        type=_instant,
        metavar="TIME",
        help="when the app last ran the old decoder, e.g. 2026-12-25T00:00Z; later rows are right",
    )
    args = parser.parse_args(argv)
    dry_run: bool = args.dry_run

    path = sqlite_file(database_url())
    if path is None or not path.exists():
        print(f"no SQLite database file at {path}. Nothing was created.", file=sys.stderr)
        return 2
    print(f"database: {path}")
    if not dry_run and api_is_up():
        return _refuse_running_app()

    engine = create_db_engine(sqlite_url(path))
    try:
        with session_factory(engine)() as session:
            rows = stored_rows(session, ingested_before=args.ingested_before)
            every = stored_rows(session, ingested_before=datetime.max.replace(tzinfo=timezone.utc))
            print(
                f"{len(rows)} Benzinga row(s) ingested before {args.ingested_before.isoformat()}; "
                f"{len(every) - len(rows)} later one(s) taken as already right"
            )
            # Ends the read transaction: the requests take minutes.
            session.rollback()
            try:
                plan = asyncio.run(make_plan(rows))
            except (NewsProviderError, FinnhubCredentialsError) as exc:
                print(f"Finnhub failed: {exc}. Nothing was written; run it again.", file=sys.stderr)
                return EXIT_VENDOR_FAILED
            _report(plan)
            if plan.contradicted:
                print(
                    "stopping: Finnhub's times do not support this plan. The repair may "
                    "already have run. Nothing was written.",
                    file=sys.stderr,
                )
                return EXIT_CONTRADICTED
            if dry_run:
                print("dry run: nothing written")
                return 0
            # Asked again: the requests gave the app minutes to start.
            if api_is_up():
                return _refuse_running_app()
            apply_plan(session, plan)
            session.commit()
        print(f"repaired {len(plan.repairs)} row(s)")
        return 0
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
