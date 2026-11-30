"""Phase 3 step 8, unit U0 -- the keyed pre-flight probes.

Spec: ``docs/superpowers/specs/2026-11-17-phase-3-step-8-composite.md``,
*Not verified* items 1-11 and *Order of work* U0. Run by hand, never by the
test suite, and **only through the launcher**, so no agent reads ``.env``
(rule 6)::

    uv run --env-file .env python scripts/probe_phase3_step8.py <check>
    uv run --env-file .env python scripts/probe_phase3_step8.py <check> --overwrite

**Stop the app first.** Alpaca's 200 requests a minute is per *account*. The
script refuses (exit 5) while anything answers ``GET /api/health`` on
127.0.0.1:8000, the precedent ``scripts/backfill_verdicts.py`` set. It never
starts the app and is not a job, so it is no rule 9 producer.

The checks, and when each one means something (the calendar decides; a check
run outside its window is refused with exit 3 unless ``--ignore-clock``):

============== ======================================== =========================
check          when                                     *Not verified* items
============== ======================================== =========================
chain-close    a session day, after close + 60 min       1, 2, 3 (the close half)
               (17:00 ET; 14:00 on a half-day)
bars-close     the same evening                          5, 6 (first fetch), 7, 10
chain-preopen  the next session, before the open         2, 3 (and C4's catch-up)
               (about 08:45 ET)
bars-morning   the next session, before the open         6 (the comparison)
fred           a session day, once near 10:00 ET and     8, 9
               once near 11:15 ET (both are recorded)
sectors        any time; during the session is best      11
chain-eth      as chain-close, on or after 2026-12-04    4
============== ======================================== =========================

**What it is allowed to do.** GET only: every request goes through
``probe_phase3.Http.get``, which calls ``httpx.Client.get`` and nothing else,
so the rule 1 guard over ``scripts/*.py`` applies unchanged. No MCP (rule 3),
no ``alpaca`` SDK, no ``corollary`` provider class. It reads the app's SQLite
file for one thing -- the accepted SPDR seed, the bars universe (C3) -- and
writes nothing to it.

**Rule 8.** Every refusal -- the app running, keys missing, the wrong hour,
no seed, a vendor error -- is one JSON line on stderr carrying the rule, the
inputs and the time. Never a key, and never a URL that held one: recorded
URLs pass ``probe_phase3.safe_url`` and every line passes ``redact``.

**Decimal.** Every body is parsed from its raw text with
``parse_float=Decimal``; no figure in a report or a scratch file has been
through a float. The fixtures keep **the raw response text** (``body_raw``)
of a deliberately small request, because the parent's step 0 fixtures were
re-serialised from parsed JSON and their numbers went through a float. A
fixture's truncated ``body`` field is ``probe_phase3.Http``'s float parse and
says so (``body_note``); read exact figures from a ``*_raw`` fixture.

**The app is asked for again before every page**, not only at launch, so
the weekday runner starting at 08:30 ET stops a probe mid-run (exit 5)
rather than sharing the account's 200/min with it. Only a refused
connection counts as "nothing there"; a slow answer counts as running.

Outputs:

* ``tests/fixtures/{alpaca,fred}/p8_*.json`` -- redacted, scanned, committed
  evidence. The ``p8_`` prefix is enforced, and every name carries its
  session (``_20261130``), plus the ET time for ``chain-preopen`` and
  ``sectors``, which are re-run. A run whose fixtures already exist is
  refused **before any request** (exit 8) unless ``--overwrite`` is passed,
  except ``fred``'s, which is meant to be run daily: a second run keeps the
  first fixture and says so.
* ``chain-preopen`` compares against the evening read of the same session,
  ``chain-close``'s or, after go-live, ``chain-eth``'s.
* ``.claude/scratch/phase3_step8_probe/`` (gitignored) -- the full results,
  and the compact per-contract and per-bar state that the morning checks
  compare against. **Run the evening and morning halves from the same
  checkout**, or the morning half has nothing to compare with.
* ``RESULT item N:`` lines on stdout, written to be pasted into the spec's
  *Not verified* list.

Exit codes: 0 done; 3 outside the check's window; 4 keys missing; 5 the app
is running; 6 no universe (database or accepted seed missing, or the
historical feed is not ``sip``); 7 a vendor request failed (the rest of the
check still ran, and what it found is reported, its bars lines marked
INCOMPLETE when a batch was lost); 8 the run's fixtures already exist.
``--ignore-clock`` marks every RESULT line it produces, and never lifts
``chain-eth``'s 2026-12-04 go-live gate.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from decimal import ROUND_HALF_EVEN, Decimal
from pathlib import Path
from typing import Any, Callable, Final, Iterable, Mapping, NoReturn, Sequence
from zoneinfo import ZoneInfo

import httpx

from probe_phase3 import (
    ALPACA_DATA,
    FIXTURES,
    FRED,
    REPO_ROOT,
    Http,
    Reply,
    _SK_TOKEN,
    _WEBHOOK,
    leaked,
    redact,
    say,
    truncate,
)

from corollary.calendars import (  # noqa: E402
    nyse_session_close,
    nyse_session_open,
    nyse_sessions_between,
)
from corollary.data.macro.components import (  # noqa: E402
    Adjustment,
    BarSeries,
    DailyBar,
    NoValue,
    OptionContractVolume,
    RawValue,
    breadth,
    momentum,
    put_call,
    safe_haven,
    strength,
)
from corollary.data.macro.store import RECHECK_SESSIONS  # noqa: E402
from corollary.data.seeds import SPDR_FUNDS  # noqa: E402
from corollary.instruments import parse_occ_symbol  # noqa: E402

ET: Final = ZoneInfo("America/New_York")
SCRATCH: Final = REPO_ROOT / ".claude" / "scratch" / "phase3_step8_probe"

UNDERLYING: Final = "SPY"
BOND: Final = "TLT"

#: C4 / C13: the chain and the bars are read at the calendar close + 60 min.
CLOSE_OFFSET: Final = timedelta(minutes=60)
#: SPY options trade to 16:15 ET (the "Curb" after-hours session, from Dec 4).
CURB: Final = timedelta(minutes=15)
#: Equity options extended hours go live (spec *Constraints*).
ETH_GO_LIVE: Final = date(2026, 12, 4)
#: The morning extended session ("GTH"), 07:30-09:25 ET, from ETH_GO_LIVE.
GTH_START: Final = time(7, 30)

#: The provider's own page size and page cap for the chain
#: (``_OPTION_CHAIN_PAGE_LIMIT`` / ``_MAX_PAGES`` in ``data/providers/alpaca.py``).
CHAIN_PAGE_LIMIT: Final = 1000
MAX_PAGES: Final = 50
#: Historical option bars and trades take at most 100 contract symbols a call
#: (``docs.alpaca.markets/us/reference/optionbars.md``, read 2026-11-29).
OPTION_SYMBOLS_PER_CALL: Final = 100
#: How many contracts each cross-check samples. Bounded so a chain-close costs
#: about 25 requests, not one per contract.
DATED_SAMPLE: Final = 100
UNDATED_SAMPLE: Final = 200
MINUTE_SAMPLE: Final = 50

#: ``/v2/stocks/bars``' maximum page, in data points across all symbols.
BARS_PAGE_LIMIT: Final = 10_000
#: The provider's ADV batch ceiling (``ADV_MAX_SYMBOLS``), which step 8 batches at.
BARS_BATCH: Final = 200
#: Two years: strength's 252-session window, re-computable for a year (U0).
UNIVERSE_SESSIONS: Final = 504
#: safe_haven needs 21 ``all`` bars ending each recheck session; 40 is ample.
TOTAL_RETURN_SESSIONS: Final = 40

FRED_SERIES: Final = ("VIXCLS", "BAMLH0A0HYM2")
FRED_LIMIT: Final = 400
#: Deep enough for junk's three years, without pulling VIX back to 1990.
FRED_DEPTH_YEARS: Final = 4
STRENGTH_WINDOW: Final = 252

APP_HEALTH_URL: Final = "http://127.0.0.1:8000/api/health"
APP_HEALTH_TIMEOUT_SECONDS: Final = 2.0

EXIT_CLOCK: Final = 3
EXIT_KEYS: Final = 4
EXIT_APP_RUNNING: Final = 5
EXIT_NO_UNIVERSE: Final = 6
EXIT_VENDOR: Final = 7
EXIT_FIXTURE_EXISTS: Final = 8

APP_RULE: Final = (
    "U0 rule 9 note: Alpaca's 200/min is per account, so the probe refuses while "
    f"anything answers {APP_HEALTH_URL} (the backfill_verdicts precedent); stop the app first"
)
KEYS_RULE: Final = (
    "rule 6: keys come only from the launcher's environment (uv run --env-file .env); "
    "this check needs every variable named in inputs.missing"
)
CLOCK_RULE: Final = (
    "U0: each check answers a question about one moment in the session calendar; "
    "run outside that moment it measures something else. Pass --ignore-clock to run anyway"
)
UNIVERSE_RULE: Final = (
    "C3: the bars universe is the latest accepted SPDR snapshot in the app's database; "
    "without it there is nothing to probe"
)
FEED_RULE: Final = (
    "C2: breadth and strength refuse anything but the sip historical feed "
    "(CLAUDE.md's min_avg_volume warning), so the probe measures sip or nothing"
)
FIXTURE_RULE: Final = (
    "U0: a p8_ fixture is committed evidence; a run whose fixture names already exist "
    "is refused before any request (pass --overwrite to replace them)"
)
VENDOR_RULE: Final = (
    "U0 rule 8: a vendor request that did not answer 200 is logged with its "
    "redacted request and status; the check goes on with what it has"
)

ALPACA_KEYS: Final = ("ALPACA_PAPER_API_KEY", "ALPACA_PAPER_SECRET_KEY")

CHECKS: Final = (
    "chain-close",
    "chain-preopen",
    "chain-eth",
    "bars-close",
    "bars-morning",
    "fred",
    "sectors",
)

#: The variables each check reads, every one checked before any request.
CHECK_ENV: Final[Mapping[str, tuple[str, ...]]] = {
    "chain-close": (*ALPACA_KEYS, "ALPACA_OPTIONS_FEED"),
    "chain-preopen": (*ALPACA_KEYS, "ALPACA_OPTIONS_FEED"),
    "chain-eth": (*ALPACA_KEYS, "ALPACA_OPTIONS_FEED"),
    "bars-close": (*ALPACA_KEYS, "ALPACA_STOCK_FEED_HISTORICAL"),
    "bars-morning": (*ALPACA_KEYS, "ALPACA_STOCK_FEED_HISTORICAL"),
    "fred": ("FRED_API_KEY",),
    "sectors": (*ALPACA_KEYS, "ALPACA_STOCK_FEED_REALTIME"),
}


# --------------------------------------------------------------------------
# Rule 8: one JSON line on stderr per refusal or vendor error
# --------------------------------------------------------------------------


def log_event(event: str, rule: str, inputs: Mapping[str, Any], *, at: datetime,
              exit_code: int | None = None) -> None:
    """The rule, the inputs and the time, as one redacted JSON line on stderr."""
    line = json.dumps(
        {
            "event": event,
            "rule": rule,
            "inputs": dict(inputs),
            "at": at.isoformat(timespec="seconds"),
            "exit_code": exit_code,
        },
        default=str,
        sort_keys=True,
    )
    print(redact(line), file=sys.stderr, flush=True)


def refuse(rule: str, inputs: Mapping[str, Any], *, at: datetime, exit_code: int) -> NoReturn:
    log_event("refused", rule, inputs, at=at, exit_code=exit_code)
    raise SystemExit(exit_code)


@dataclass
class Run:
    """One invocation: its clock, its flags, and the vendor errors it met."""

    check: str
    now: datetime
    overwrite: bool = False
    clock_ignored: bool = False
    #: A bars batch failed, so the universe behind the RESULT lines is partial.
    partial: bool = False
    #: Appended to every fixture name: the session, and for ``chain-preopen``
    #: the run's ET time too, so the scheduled re-runs never collide.
    suffix: str = ""
    vendor_errors: int = 0
    results: dict[str, Any] = field(default_factory=dict)

    def vendor_error(self, what: str, reply: Reply | None) -> None:
        self.vendor_errors += 1
        inputs: dict[str, Any] = {"check": self.check, "what": what}
        if reply is None:
            inputs["status"] = "transport error"
        else:
            inputs.update(request=reply.url, status=reply.status, body_head=head(reply.text, 200))
        log_event("vendor_error", VENDOR_RULE, inputs, at=self.now)

    def fx(self, stem: str) -> str:
        return f"{stem}_{self.suffix}"

    def result(self, item: str, text: str) -> None:
        """A line written to be pasted into *Not verified* -- so it says when it was forced."""
        if self.partial:
            text = f"[INCOMPLETE: a batch failed, see vendor_error on stderr] {text}"
        if self.clock_ignored:
            text = f"[--ignore-clock, run {self.now.astimezone(ET):%Y-%m-%d %H:%M} ET] {text}"
        self.results.setdefault("RESULT", {})[item] = text
        say(f"RESULT item {item}: {text}")


def head(text: str, size: int) -> str:
    """Redact, *then* cut: a cut first could leave a key fragment ``redact`` no longer matches."""
    return redact(text)[:size]


# --------------------------------------------------------------------------
# Refusals: the app, the keys, the clock
# --------------------------------------------------------------------------


def app_answers_health() -> bool:
    """Whether anything holds 127.0.0.1:8000 -- any answer at all, or a slow one.

    Only a refused (or never-accepted) connection means nothing is there. A
    read timeout after a connect is something holding the port -- the weekday
    runner's app mid-startup, say -- and counts as running, so the probe never
    shares the account's 200/min with it.
    """
    try:
        httpx.get(APP_HEALTH_URL, timeout=APP_HEALTH_TIMEOUT_SECONDS)
    except (httpx.ConnectError, httpx.ConnectTimeout):
        return False
    except httpx.HTTPError:
        return True
    return True


def require_app_stopped(run: Run) -> None:
    """Asked at launch and again before every page, so an app started mid-run stops the probe."""
    if app_answers_health():
        refuse(APP_RULE, {"check": run.check, "health": APP_HEALTH_URL}, at=utc_now(),
               exit_code=EXIT_APP_RUNNING)


def missing_env(names: Iterable[str]) -> list[str]:
    """The names (never the values) of the variables that are unset or blank."""
    return [name for name in names if not os.environ.get(name, "").strip()]


def env(name: str) -> str:
    """A variable already checked by :func:`missing_env`."""
    return os.environ[name].strip()


def alpaca_headers() -> dict[str, str]:
    return {
        "APCA-API-KEY-ID": env("ALPACA_PAPER_API_KEY"),
        "APCA-API-SECRET-KEY": env("ALPACA_PAPER_SECRET_KEY"),
    }


def et_date(instant: datetime) -> date:
    return instant.astimezone(ET).date()


def previous_session(day: date) -> date:
    return nyse_sessions_between(day - timedelta(days=14), day - timedelta(days=1))[-1]


def sessions_ending(day: date, count: int) -> tuple[date, ...]:
    """The ``count`` NYSE sessions ending ``day`` (``day`` included if a session)."""
    return nyse_sessions_between(day - timedelta(days=2 * count + 14), day)[-count:]


def at_et(day: date, clock: time) -> datetime:
    return datetime.combine(day, clock, tzinfo=ET).astimezone(timezone.utc)


@dataclass(frozen=True)
class Window:
    """What a check's moment resolves to: the session it describes, or why not."""

    session: date | None
    reason: str
    today: date | None = None


def after_close_window(now: datetime) -> Window:
    """Today's session, if its close + 60 min has passed (the evening checks)."""
    today = et_date(now)
    close = nyse_session_close(today)
    if close is None:
        return Window(None, f"{today} is not an NYSE session")
    ready = close + CLOSE_OFFSET
    if now < ready:
        return Window(None, f"before {today}'s close + 60 min ({ready.astimezone(ET):%H:%M} ET)")
    return Window(today, "", today)


def before_open_window(now: datetime) -> Window:
    """The previous session, if today is a session that has not opened (the morning checks)."""
    today = et_date(now)
    opens = nyse_session_open(today)
    if opens is None:
        return Window(None, f"{today} is not an NYSE session")
    if now >= opens:
        return Window(None, f"{today}'s session opened at {opens.astimezone(ET):%H:%M} ET")
    return Window(previous_session(today), "", today)


def check_window(check: str, now: datetime) -> Window:
    if check in ("chain-close", "bars-close"):
        return after_close_window(now)
    if check == "chain-eth":
        if et_date(now) < ETH_GO_LIVE:
            return Window(None, f"extended hours go live on {ETH_GO_LIVE}; it is {et_date(now)}")
        return after_close_window(now)
    if check in ("chain-preopen", "bars-morning"):
        return before_open_window(now)
    # fred and sectors are timed by the owner and record their own time.
    today = et_date(now)
    sessions = nyse_sessions_between(today - timedelta(days=14), today)
    return Window(sessions[-1], "", today)


def ignored_clock_window(check: str, now: datetime) -> Window:
    """``--ignore-clock``: the most recent session whose close + 60 min has passed."""
    day = et_date(now)
    for _ in range(15):
        close = nyse_session_close(day)
        if close is not None and close + CLOSE_OFFSET <= now:
            return Window(day, "", et_date(now))
        day -= timedelta(days=1)
    raise SystemExit("no session in the last fortnight")  # pragma: no cover


# --------------------------------------------------------------------------
# Parsing: exact, from the raw text
# --------------------------------------------------------------------------


def exact(text: str) -> Any:
    return json.loads(text, parse_float=Decimal)


_FRACTION = re.compile(r"(\.\d{6})\d+")


def parse_ts(value: Any) -> datetime | None:
    """An RFC 3339 stamp (nanoseconds allowed) as an aware UTC instant, or ``None``."""
    if not isinstance(value, str) or not value:
        return None
    text = _FRACTION.sub(r"\1", value.replace("Z", "+00:00"))
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def bar_date(bar: Any) -> date | None:
    """The New York date a bar is stamped with (Alpaca stamps daily bars at midnight ET)."""
    if not isinstance(bar, Mapping):
        return None
    stamp = parse_ts(bar.get("t"))
    return None if stamp is None else et_date(stamp)


def volume_of(value: Any) -> int | None:
    """A bar's ``v`` as an ``int``; ``None`` for anything that is not a whole number."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, Decimal) and value.is_finite() and value == value.to_integral_value():
        return int(value)
    return None


def decimal_of(value: Any) -> Decimal | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, Decimal) and value.is_finite():
        return value
    return None


def ratio_text(numerator: int, denominator: int) -> str | None:
    if denominator == 0:
        return None
    return str((Decimal(numerator) / Decimal(denominator)).quantize(Decimal("1E-10"), ROUND_HALF_EVEN))


def raw_text(value: RawValue | NoValue) -> dict[str, Any]:
    if isinstance(value, RawValue):
        return {"value": str(value.value), "members": value.members}
    return {"no_value": value.rule.value, "detail": value.detail}


# --------------------------------------------------------------------------
# Fixtures and scratch
# --------------------------------------------------------------------------


def save_fixture(vendor: str, name: str, envelope: Mapping[str, Any], *, overwrite: bool,
                 keep_existing: bool = False) -> Path | None:
    """Scrub, scan the text as written, then refuse or keep an existing file, then write.

    The ``probe_phase3`` order and guarantee, with the ``p8_`` prefix. With
    ``keep_existing`` (``fred``, which is run more than once) an existing file
    is kept rather than refused; ``--overwrite`` still replaces it.
    """
    if not name.startswith("p8_"):
        raise SystemExit(f"refusing fixture name {name!r}: must start with p8_")
    text = redact(json.dumps(envelope, indent=2, ensure_ascii=False, default=str)) + "\n"
    hits = leaked(text)
    if hits or _SK_TOKEN.search(text) or _WEBHOOK.search(text):
        raise SystemExit(f"ABORTED: {vendor}/{name} still holds {hits}; nothing written")
    out = FIXTURES / vendor / f"{name}.json"
    if out.exists() and not overwrite:
        if keep_existing:
            say(f"  kept existing tests/fixtures/{vendor}/{name}.json (--overwrite replaces it)")
            return None
        # A backstop: main() refuses before any request when a planned name exists.
        refuse(FIXTURE_RULE, {"fixture": f"{vendor}/{name}.json"}, at=utc_now(),
               exit_code=EXIT_FIXTURE_EXISTS)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    say(f"  wrote tests/fixtures/{vendor}/{name}.json ({len(text):,} bytes)")
    return out


#: ``probe_phase3.Http`` parses ``body`` with ``r.json()``, so its numbers went
#: through a float. Said in every fixture, so no test mistakes it for exact.
BODY_NOTE: Final = (
    "body was parsed through a float (probe_phase3.Http); read exact figures from "
    "body_raw here, or from the matching *_raw fixture"
)


def _envelope(reply: Reply, body: Any, cut: Mapping[str, int], summary: Mapping[str, Any]) -> dict[str, Any]:
    env_ = reply.envelope(body, truncated=dict(cut), summary=dict(summary), body_note=BODY_NOTE)
    if "body_text_head" in env_:
        # Reply.envelope cuts before anything redacts; redact first, then cut.
        env_["body_text_head"] = head(reply.text, 500)
    return env_


#: **The repository is public** (checked 2026-11-29), so a fixture is a
#: publication. Vendor data goes in as a sample, never as a series or a whole
#: universe: ICE forbids reproducing ``BAMLH0A0HYM2`` (C15), and Alpaca's
#: market data is licensed for use, not redistribution. A ``body_raw`` is
#: therefore always the text of a deliberately small request.
PUBLIC_SAMPLE: Final = 10

#: The map keys under which Alpaca returns one entry per symbol or contract.
_PER_SYMBOL_MAPS: Final = ("bars", "trades", "snapshots")


def _cut(body: Any, keep: int) -> tuple[Any, dict[str, int]]:
    """``probe_phase3.truncate``, plus a cut of the per-symbol maps it lets through.

    ``truncate`` shortens lists, and dicts only when every value is a dict, so
    ``{"bars": {symbol: [...]}}`` kept all 499 symbols. Cut those maps first.
    """
    cut: dict[str, int] = {}
    if isinstance(body, dict):
        body = dict(body)
        for key in _PER_SYMBOL_MAPS:
            value = body.get(key)
            if isinstance(value, dict) and len(value) > keep:
                cut[f".{key}"] = len(value)
                body[key] = dict(list(value.items())[:keep])
    trimmed, more = truncate(body, keep=keep)
    return trimmed, {**cut, **more}


def raw_envelope(reply: Reply, *, summary: Mapping[str, Any] | None = None,
                 keep: int = 5) -> dict[str, Any]:
    """A fixture envelope that keeps the response text verbatim (``body_raw``).

    Call it only on a deliberately small request: ``body_raw`` is not cut.
    """
    body, cut = _cut(reply.body, keep) if reply.body is not None else (None, {})
    env_ = _envelope(reply, body, cut, summary or {})
    env_["body_raw"] = reply.text
    return env_


def summary_envelope(reply: Reply | None, summary: Mapping[str, Any], *, keep: int = 5) -> dict[str, Any]:
    """A fixture envelope for a large response: the summary and a cut body only."""
    if reply is None:
        return {"recorded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "summary": dict(summary)}
    body, cut = _cut(reply.body, keep) if reply.body is not None else (None, {})
    return _envelope(reply, body, cut, summary)


def fixture_suffix(check: str, session: date, now: datetime) -> str:
    if check == "chain-preopen":
        return f"{session:%Y%m%d}_at{now.astimezone(ET):%H%M}"
    if check == "sectors":
        return f"{now.astimezone(ET):%Y%m%d_%H%M}"
    return f"{session:%Y%m%d}"


def planned_fixtures(check: str, suffix: str) -> list[str]:
    """Every fixture a check writes, as ``vendor/name``. ``fred`` keeps its first instead."""
    if check.startswith("chain-"):
        tag = check.removeprefix("chain-")
        stems = [f"alpaca/p8_option_chain_spy_{tag}", f"alpaca/p8_option_chain_spy_{tag}_expiring_raw"]
    elif check == "bars-close":
        stems = ["alpaca/p8_stock_bars_symbol_cap_200", "alpaca/p8_stock_bars_symbol_cap_all",
                 "alpaca/p8_stock_bars_spy_minute_at_close", "alpaca/p8_stock_bars_universe_close",
                 "alpaca/p8_stock_bars_spy_tlt_close_raw"]
    elif check == "bars-morning":
        stems = ["alpaca/p8_stock_bars_universe_morning", "alpaca/p8_stock_bars_spy_tlt_morning_raw"]
    elif check == "sectors":
        stems = ["alpaca/p8_stock_snapshots_sectors"]
    else:
        stems = []
    return [f"{stem}_{suffix}" for stem in stems]


def save_scratch(name: str, payload: Any) -> Path:
    SCRATCH.mkdir(parents=True, exist_ok=True)
    text = redact(json.dumps(payload, indent=2, ensure_ascii=False, default=str))
    if leaked(text):
        raise SystemExit(f"ABORTED: scratch {name} holds a credential")
    out = SCRATCH / name
    out.write_text(text + "\n", encoding="utf-8")
    return out


def load_scratch(name: str) -> Any | None:
    path = SCRATCH / name
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"), parse_float=Decimal)


# --------------------------------------------------------------------------
# Paginated GET
# --------------------------------------------------------------------------


@dataclass
class Pages:
    """Every page of one paginated read, merged by the response's map key."""

    merged: dict[str, Any] = field(default_factory=dict)
    first: Reply | None = None
    pages: int = 0
    finished: bool = False
    repeats: int = 0


def get_pages(http: Http, run: Run, url: str, params: Mapping[str, Any],
              headers: Mapping[str, str], key: str, what: str, *,
              list_values: bool) -> Pages:
    """Follow ``next_page_token`` up to :data:`MAX_PAGES`, parsing each page exactly.

    ``list_values``: the map's values are lists that may continue across a
    page boundary (bars), and are concatenated; otherwise a key seen twice is
    counted as a repeat (the chain) and the later value kept.
    """
    out = Pages()
    token: str | None = None
    for _ in range(MAX_PAGES):
        require_app_stopped(run)
        page_params = dict(params)
        if token:
            page_params["page_token"] = token
        reply = http.get(url, page_params, headers)
        if reply is None or reply.status != 200:
            run.vendor_error(what, reply)
            out.first = out.first or reply
            return out
        out.first = out.first or reply
        out.pages += 1
        body = exact(reply.text)
        for name, value in (body.get(key) or {}).items():
            if list_values:
                out.merged.setdefault(name, []).extend(value or [])
            else:
                if name in out.merged:
                    out.repeats += 1
                out.merged[name] = value
        token = body.get("next_page_token")
        if not token:
            out.finished = True
            return out
    return out


def chunks(items: Sequence[str], size: int) -> list[list[str]]:
    return [list(items[i:i + size]) for i in range(0, len(items), size)]


def historical_end(day_end: datetime, now: datetime) -> datetime:
    """A window's end, kept 16 minutes behind ``now`` (the 15-minute embargo)."""
    return min(day_end, now - timedelta(minutes=16))


def rfc3339(instant: datetime) -> str:
    return instant.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


# --------------------------------------------------------------------------
# The chain (items 1-4)
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class ChainRow:
    """One contract as the probe reads it. Every figure is exact."""

    symbol: str
    root: str
    expiration: date
    is_put: bool
    daily_session: date | None
    daily_volume: int | None
    daily_close: Decimal | None
    prev_session: date | None
    prev_volume: int | None
    latest_trade_at: datetime | None


def chain_rows(snapshots: Mapping[str, Any]) -> tuple[list[ChainRow], list[str]]:
    """Every parseable contract, and the symbols that would not parse as OCC."""
    rows: list[ChainRow] = []
    unparsed: list[str] = []
    for symbol, snap in sorted(snapshots.items()):
        try:
            occ = parse_occ_symbol(symbol)
        except ValueError:
            unparsed.append(symbol)
            continue
        snap = snap if isinstance(snap, Mapping) else {}
        daily = snap.get("dailyBar")
        prev = snap.get("prevDailyBar")
        trade = snap.get("latestTrade")
        rows.append(
            ChainRow(
                symbol=occ.symbol,
                root=occ.root,
                expiration=occ.expiration,
                is_put=occ.option_type.value == "put",
                daily_session=bar_date(daily),
                daily_volume=volume_of(daily.get("v")) if isinstance(daily, Mapping) else None,
                daily_close=decimal_of(daily.get("c")) if isinstance(daily, Mapping) else None,
                prev_session=bar_date(prev),
                prev_volume=volume_of(prev.get("v")) if isinstance(prev, Mapping) else None,
                latest_trade_at=parse_ts(trade.get("t")) if isinstance(trade, Mapping) else None,
            )
        )
    return rows, unparsed


def contract_volumes(rows: Sequence[ChainRow]) -> list[OptionContractVolume]:
    """U1's input for :func:`put_call`. A contract with an unreadable ``v`` counts as no bar."""
    return [
        OptionContractVolume(
            symbol=row.symbol,
            root=row.root,
            underlying=UNDERLYING,
            is_put=row.is_put,
            bar_session=row.daily_session if row.daily_volume is not None else None,
            volume=row.daily_volume or 0,
        )
        for row in rows
    ]


def side_volumes(rows: Iterable[ChainRow]) -> dict[str, int]:
    put_volume = call_volume = 0
    for row in rows:
        if row.is_put:
            put_volume += row.daily_volume or 0
        else:
            call_volume += row.daily_volume or 0
    return {"put_volume": put_volume, "call_volume": call_volume}


def histogram(values: Iterable[date | None]) -> dict[str, int]:
    counts = Counter("none" if v is None else v.isoformat() for v in values)
    return dict(sorted(counts.items(), reverse=True))


def analyse_chain(rows: Sequence[ChainRow], session: date) -> dict[str, Any]:
    """Items 1-3 from one chain, for the session the snapshot is meant to describe."""
    standard = [r for r in rows if r.root == UNDERLYING]
    dated = [r for r in standard if r.daily_session == session and r.daily_volume is not None]
    expiring = [r for r in standard if r.expiration == session]
    expiring_dated = [r for r in expiring if r.daily_session == session]
    close = nyse_session_close(session)
    opens = nyse_session_open(session)
    curb_end = None if close is None else close + CURB
    traded_curb = [
        r for r in standard
        if r.latest_trade_at is not None and close is not None and curb_end is not None
        and close <= r.latest_trade_at <= curb_end
    ]
    traded_premarket = [
        r for r in standard
        if r.latest_trade_at is not None and opens is not None
        and et_date(r.latest_trade_at) == session and r.latest_trade_at < opens
    ]
    sessions = nyse_sessions_between(session - timedelta(days=14), session)
    before = sessions[-2] if len(sessions) > 1 else None
    prev_semantics = Counter(
        "missing" if r.prev_session is None
        else "previous_calendar_session" if r.prev_session == before
        else "older_than_previous_session" if before is not None and r.prev_session < before
        else "not_before_dailyBar"
        for r in dated
    )
    pc = put_call(contract_volumes(rows), session)
    dated_volume = sum(r.daily_volume or 0 for r in dated)
    expiring_volume = sum(r.daily_volume or 0 for r in expiring_dated)
    return {
        "session": session.isoformat(),
        "contracts": len(rows),
        "adjusted_root_contracts": len(rows) - len(standard),
        "daily_bar_dates": histogram(r.daily_session for r in standard),
        "prev_daily_bar_dates": histogram(r.prev_session for r in standard),
        "dated_on_session": len(dated),
        "dated_on_session_volume": side_volumes(dated),
        "put_call_on_session": raw_text(pc),
        "put_call_unfiltered": ratio_text(**_ratio_args(side_volumes(standard))),
        "expiring_on_session": {
            "listed": len(expiring),
            "dailyBar_dated_session": len(expiring_dated),
            **side_volumes(expiring_dated),
            "share_of_session_volume": ratio_text(expiring_volume, dated_volume),
            "contracts": [
                [r.symbol, None if r.daily_session is None else r.daily_session.isoformat(),
                 r.daily_volume]
                for r in sorted(expiring, key=lambda r: (-(r.daily_volume or 0), r.symbol))[:PUBLIC_SAMPLE]
            ],
        },
        "latest_trade_in_curb_window": len(traded_curb),
        "latest_trade_before_open_on_session": len(traded_premarket),
        "latest_trade_max": max(
            (r.latest_trade_at for r in standard if r.latest_trade_at is not None), default=None
        ),
        "prev_daily_bar_of_session_dated_contracts": dict(prev_semantics),
        "previous_session": None if before is None else before.isoformat(),
    }


def _ratio_args(volumes: Mapping[str, int]) -> dict[str, int]:
    return {"numerator": volumes["put_volume"], "denominator": volumes["call_volume"]}


def compact_chain(rows: Sequence[ChainRow]) -> dict[str, list[Any]]:
    """The per-contract state a later run compares against (scratch only)."""
    return {
        r.symbol: [
            None if r.daily_session is None else r.daily_session.isoformat(),
            r.daily_volume,
            None if r.prev_session is None else r.prev_session.isoformat(),
            r.prev_volume,
        ]
        for r in rows
    }


def compare_preopen(evening: Mapping[str, Any] | None, rows: Sequence[ChainRow],
                    session: date) -> dict[str, Any]:
    """Item 3 and C4's catch-up: does the morning chain still describe ``session`` exactly?

    The catch-up is **safe** only if every contract that expired on
    ``session`` is still listed, the session-dated ratio is identical to the
    evening's, and it counts the same contracts. Anything else is unsafe,
    with each reason named.
    """
    morning_pc = put_call(contract_volumes(rows), session)
    expiring_now = {r.symbol for r in rows if r.root == UNDERLYING and r.expiration == session}
    out: dict[str, Any] = {
        "morning_put_call": raw_text(morning_pc),
        "expired_contracts_listed_now": len(expiring_now),
    }
    reasons: list[str] = []
    if not expiring_now:
        reasons.append(f"no contract expiring {session} is listed any more")
    if evening is None:
        out["evening"] = None
        out["verdict"] = "unsafe" if reasons else "no evening snapshot to compare"
        out["reasons"] = reasons
        return out
    contracts: Mapping[str, Sequence[Any]] = evening.get("contracts") or {}
    expiring_then = {s for s in contracts if _expiry_of(s) == session}
    gone = sorted(expiring_then - expiring_now)
    evening_pc = evening.get("put_call_on_session") or {}
    changed = []
    morning = {r.symbol: r for r in rows}
    for symbol, (d, v, _, _) in contracts.items():
        if d != session.isoformat():
            continue
        row = morning.get(symbol)
        now_v = None if row is None or row.daily_session != session else row.daily_volume
        if now_v != v:
            changed.append([symbol, v, now_v])
    out.update(
        evening_put_call=evening_pc,
        expired_contracts_listed_evening=len(expiring_then),
        expired_contracts_gone=len(gone),
        expired_contracts_gone_examples=gone[:10],
        session_volume_changed=len(changed),
        session_volume_changed_examples=changed[:10],
    )
    if gone:
        reasons.append(f"{len(gone)} of {len(expiring_then)} contracts expiring {session} were delisted overnight")
    if raw_text(morning_pc) != dict(evening_pc):
        reasons.append(f"the ratio moved: evening {evening_pc}, morning {raw_text(morning_pc)}")
    if changed:
        reasons.append(f"{len(changed)} contracts' {session} dailyBar volume differs from the evening")
    out["verdict"] = "unsafe" if reasons else "safe"
    out["reasons"] = reasons
    return out


def evening_chain(session: date) -> tuple[Any | None, str | None]:
    """The evening read of ``session`` a pre-open compares against: ``chain-close``'s,
    or after go-live ``chain-eth``'s, whichever ran (the close first)."""
    for kind in ("close", "eth"):
        found = load_scratch(f"chain_{session.isoformat()}_{kind}.json")
        if found is not None:
            return found, f"chain-{kind}"
    return None, None


def _expiry_of(symbol: str) -> date | None:
    try:
        return parse_occ_symbol(symbol).expiration
    except ValueError:
        return None


def window_of(instant: datetime, session: date) -> str:
    """Which part of ``session`` a minute bar belongs to."""
    opens = nyse_session_open(session)
    close = nyse_session_close(session)
    assert opens is not None and close is not None
    if instant < opens:
        return "before_open"
    if instant < close:
        return "regular"
    if instant < close + CURB:
        return "curb"
    return "after_curb"


def minute_split(bars: Sequence[Mapping[str, Any]], session: date) -> dict[str, int]:
    """A contract's minute volume by part of the session."""
    split = {"before_open": 0, "regular": 0, "curb": 0, "after_curb": 0}
    for bar in bars:
        stamp = parse_ts(bar.get("t"))
        volume = volume_of(bar.get("v"))
        if stamp is None or volume is None or et_date(stamp) != session:
            continue
        split[window_of(stamp, session)] += volume
    return split


def classify_inclusion(daily_volume: int | None, split: Mapping[str, int], part: str) -> str:
    """Whether a contract's ``dailyBar.v`` includes the minute volume traded in ``part``."""
    if daily_volume is None:
        return "no dailyBar volume"
    total = sum(split.values())
    if split.get(part, 0) == 0:
        return f"no {part} volume"
    if daily_volume == total:
        return "included"
    if daily_volume == total - split[part]:
        return "excluded"
    # The smoke run of 2026-11-29 found dailyBar.v a few contracts *above*
    # the minute sum (+1 to +90 against a curb of 557-832): some prints count
    # in the daily bar and in no minute bar. So the verdict is the nearer sum,
    # and the residual is reported, never hidden.
    if abs(daily_volume - total) < abs(daily_volume - (total - split[part])):
        return "included (dailyBar.v off the minute sum)"
    return "excluded (dailyBar.v off the minute sum)"


def first_last_minute(bars: Sequence[Mapping[str, Any]], session: date, part: str) -> list[str]:
    """The ET clock times of the first and last minute bar in ``part`` of ``session``."""
    stamps = sorted(
        t for b in bars
        if (t := parse_ts(b.get("t"))) is not None and et_date(t) == session
        and window_of(t, session) == part
    )
    return [f"{stamps[0].astimezone(ET):%H:%M}", f"{stamps[-1].astimezone(ET):%H:%M}"] if stamps else []


def verify_chain_volume(http: Http, run: Run, rows: Sequence[ChainRow], session: date) -> dict[str, Any]:
    """Item 1's two halves, plus item 4's when extended hours are live.

    * **Dated sample**: does a session-dated ``dailyBar`` equal the historical
      1Day bar? (The parent saw it equal on 5 of 5.)
    * **Undated sample**: does any contract whose ``dailyBar`` is *not* dated
      the session have a historical bar on it? Each one is a contract that
      traded and that C4's session filter would miss.
    * **Minute sample**: for contracts last traded in 16:00-16:15 (or before
      the open), is that volume inside ``dailyBar.v``?
    """
    headers = alpaca_headers()
    url = ALPACA_DATA + "/v1beta1/options/bars"
    day_start = at_et(session, time(0, 0))
    day_end = historical_end(at_et(session + timedelta(days=1), time(0, 0)), run.now)
    standard = [r for r in rows if r.root == UNDERLYING]
    dated = sorted(
        (r for r in standard if r.daily_session == session and r.daily_volume is not None),
        key=lambda r: (-(r.daily_volume or 0), r.symbol),
    )
    chosen: dict[str, ChainRow] = {r.symbol: r for r in dated[:DATED_SAMPLE]}
    for r in dated:
        if r.expiration == session and len(chosen) < 2 * DATED_SAMPLE:
            chosen.setdefault(r.symbol, r)
    rest = [r for r in dated if r.symbol not in chosen]
    step = max(1, len(rest) // DATED_SAMPLE)
    for r in rest[::step][:DATED_SAMPLE]:
        chosen.setdefault(r.symbol, r)
    undated = sorted(
        (r for r in standard if r.daily_session != session),
        key=lambda r: (r.daily_session or date.min, r.symbol),
        reverse=True,
    )[:UNDATED_SAMPLE]

    def daily_bars(symbols: Sequence[str], what: str) -> dict[str, list[Any]]:
        merged: dict[str, list[Any]] = {}
        for group in chunks(symbols, OPTION_SYMBOLS_PER_CALL):
            pages = get_pages(
                http, run, url,
                {"symbols": ",".join(group), "timeframe": "1Day", "start": rfc3339(day_start),
                 "end": rfc3339(day_end), "limit": BARS_PAGE_LIMIT, "sort": "asc"},
                headers, "bars", what, list_values=True,
            )
            merged.update(pages.merged)
        return merged

    dated_bars = daily_bars(sorted(chosen), "option 1Day bars, dated sample")
    equal = mismatch = absent = 0
    mismatches: list[list[Any]] = []
    for symbol, row in sorted(chosen.items()):
        bar = next((b for b in dated_bars.get(symbol, []) if bar_date(b) == session), None)
        if bar is None:
            absent += 1
            continue
        if volume_of(bar.get("v")) == row.daily_volume and decimal_of(bar.get("c")) == row.daily_close:
            equal += 1
        else:
            mismatch += 1
            mismatches.append([symbol, row.daily_volume, str(bar.get("v")), str(row.daily_close), str(bar.get("c"))])
    undated_bars = daily_bars([r.symbol for r in undated], "option 1Day bars, undated sample")
    missed = [
        [r.symbol, None if r.daily_session is None else r.daily_session.isoformat(), str(b.get("v"))]
        for r in undated
        for b in undated_bars.get(r.symbol, [])
        if bar_date(b) == session and (volume_of(b.get("v")) or 0) > 0
    ]

    close = nyse_session_close(session)
    opens = nyse_session_open(session)
    assert close is not None and opens is not None
    curb = [r for r in standard if r.latest_trade_at is not None
            and close <= r.latest_trade_at <= close + CURB][:MINUTE_SAMPLE]
    early = [r for r in standard if r.latest_trade_at is not None
             and et_date(r.latest_trade_at) == session and r.latest_trade_at < opens][:MINUTE_SAMPLE]
    if not curb:
        # Nothing last-traded after the close; sample the busiest instead, so
        # the windows are still measured (a zero curb is itself a finding).
        curb = dated[:10]
    minute_targets = {r.symbol: r for r in [*curb, *early]}
    minute: dict[str, list[Any]] = {}
    for group in chunks(sorted(minute_targets), OPTION_SYMBOLS_PER_CALL):
        pages = get_pages(
            http, run, url,
            {"symbols": ",".join(group), "timeframe": "1Min",
             "start": rfc3339(at_et(session, time(4, 0))),
             "end": rfc3339(historical_end(at_et(session, time(20, 0)), run.now)),
             "limit": BARS_PAGE_LIMIT, "sort": "asc"},
            headers, "bars", "option 1Min bars", list_values=True,
        )
        minute.update(pages.merged)
    curb_verdicts: Counter[str] = Counter()
    early_verdicts: Counter[str] = Counter()
    examples: list[dict[str, Any]] = []
    per_verdict: Counter[str] = Counter()
    residuals: list[int] = []
    for symbol, row in sorted(minute_targets.items()):
        bars = minute.get(symbol, [])
        split = minute_split(bars, session)
        if row.daily_volume is not None and row.daily_session != session:
            # An older session's bar says nothing about this session's minutes.
            # (The 2026-11-29 smoke run: pre-open-only contracts keep theirs.)
            curb = early_verdict = "dailyBar not dated the session"
        else:
            curb = classify_inclusion(row.daily_volume, split, "curb")
            early_verdict = classify_inclusion(row.daily_volume, split, "before_open")
        curb_verdicts[curb] += 1
        early_verdicts[early_verdict] += 1
        if row.daily_volume is not None and row.daily_session == session:
            residuals.append(row.daily_volume - sum(split.values()))
        # Up to five of every verdict: the odd ones are the evidence item 1 turns on.
        key = f"{curb} / before_open: {early_verdict}"
        if per_verdict[key] < 5:
            per_verdict[key] += 1
            examples.append({"symbol": symbol, "curb": curb, "before_open_verdict": early_verdict,
                             "dailyBar_v": row.daily_volume, "dailyBar_date": _iso(row.daily_session),
                             "latest_trade_at": _iso(row.latest_trade_at),
                             "before_open_minutes_et": first_last_minute(bars, session, "before_open"),
                             "minute_bars": len(bars), "volume_by_part": split})
    # Contracts whose only trades on the session were before the open: does
    # the historical daily bar count them, though the snapshot's dailyBar does not?
    early_only = [r for r in early if r.daily_session != session]
    early_daily = daily_bars([r.symbol for r in early_only], "option 1Day bars, pre-open-only sample")
    early_only_counted = [
        [r.symbol, str(b.get("v")), sum(minute_split(minute.get(r.symbol, []), session).values())]
        for r in early_only for b in early_daily.get(r.symbol, []) if bar_date(b) == session
    ]
    return {
        "dated_sample": len(chosen),
        "dated_equal_to_historical_1Day": equal,
        "dated_mismatched": mismatch,
        "dated_mismatch_examples": mismatches[:10],
        "dated_without_historical_bar": absent,
        "undated_sample": len(undated),
        "undated_with_a_bar_on_session": len(missed),
        "undated_with_a_bar_on_session_examples": missed[:10],
        "minute_sample": len(minute_targets),
        "curb_inclusion": dict(curb_verdicts),
        "before_open_inclusion": dict(early_verdicts),
        "dailyBar_minus_minute_sum": {
            "contracts": len(residuals),
            "zero": sum(1 for r in residuals if r == 0),
            "positive": sum(1 for r in residuals if r > 0),
            "negative": sum(1 for r in residuals if r < 0),
            "max": max(residuals, default=None),
            "min": min(residuals, default=None),
        },
        "pre_open_only_contracts": len(early_only),
        "pre_open_only_with_a_historical_1Day_bar": len(early_only_counted),
        "pre_open_only_examples": early_only_counted[:10],
        "minute_examples": examples,
    }


def fetch_chain(http: Http, run: Run, *, expiration: date | None = None,
                limit: int = CHAIN_PAGE_LIMIT, single_page: bool = False) -> Pages:
    params: dict[str, Any] = {"feed": env("ALPACA_OPTIONS_FEED"), "limit": limit,
                              "root_symbol": UNDERLYING}
    if expiration is not None:
        params["expiration_date"] = expiration.isoformat()
    url = ALPACA_DATA + f"/v1beta1/options/snapshots/{UNDERLYING}"
    if single_page:
        out = Pages()
        reply = http.get(url, params, alpaca_headers())
        if reply is None or reply.status != 200:
            run.vendor_error("chain, small verbatim page", reply)
        out.first = reply
        return out
    return get_pages(http, run, url, params, alpaca_headers(), "snapshots",
                     "SPY chain snapshot", list_values=False)


def probe_chain(http: Http, run: Run, session: date, kind: str) -> None:
    """``chain-close``, ``chain-preopen`` and ``chain-eth``: one whole-chain read and its checks."""
    chain = fetch_chain(http, run)
    rows, unparsed = chain_rows(chain.merged)
    summary: dict[str, Any] = {
        "kind": kind,
        "run_at_et": run.now.astimezone(ET).isoformat(timespec="seconds"),
        "feed": env("ALPACA_OPTIONS_FEED"),
        "pages": chain.pages,
        "pagination_finished": chain.finished,
        "page_cap": MAX_PAGES,
        "repeated_symbols_across_pages": chain.repeats,
        "unparsed_symbols": unparsed[:20],
        **analyse_chain(rows, session),
    }
    if kind == "chain-preopen":
        today = et_date(run.now)
        summary["dated_today_before_open"] = sum(1 for r in rows if r.daily_session == today)
        summary["in_gth_window"] = today >= ETH_GO_LIVE and run.now.astimezone(ET).time() >= GTH_START
        evening, evening_kind = evening_chain(session)
        summary["catch_up"] = {"evening_run": evening_kind, **compare_preopen(evening, rows, session)}
    else:
        summary["volume_checks"] = verify_chain_volume(http, run, rows, session)
    scratch = {**summary, "contracts": compact_chain(rows)}
    tag = kind.removeprefix("chain-")
    # The evening runs are one per session; a pre-open is re-run, so it carries its time.
    scratch_tag = f"preopen_{run.suffix}" if kind == "chain-preopen" else tag
    save_scratch(f"chain_{session.isoformat()}_{scratch_tag}.json", scratch)
    save_fixture("alpaca", run.fx(f"p8_option_chain_spy_{tag}"), summary_envelope(chain.first, summary),
                 overwrite=run.overwrite)
    small = fetch_chain(http, run, expiration=session, limit=PUBLIC_SAMPLE, single_page=True)
    if small.first is not None and small.first.status == 200:
        save_fixture("alpaca", run.fx(f"p8_option_chain_spy_{tag}_expiring_raw"),
                     raw_envelope(small.first, summary={"expiration_date": session.isoformat(),
                                                         "limit": PUBLIC_SAMPLE}),
                     overwrite=run.overwrite)
    run.results["chain"] = summary
    report_chain(run, summary, session, kind)


def report_chain(run: Run, s: Mapping[str, Any], session: date, kind: str) -> None:
    exp = s["expiring_on_session"]
    if kind in ("chain-close", "chain-eth"):
        vc = s["volume_checks"]
        run.result(
            "1" if kind == "chain-close" else "1 (eth re-run)",
            f"{s['contracts']} contracts in {s['pages']} pages of {CHAIN_PAGE_LIMIT} "
            f"(finished={s['pagination_finished']}); {s['dated_on_session']} carry a dailyBar dated "
            f"{session}; put/call {s['put_call_on_session']} (unfiltered {s['put_call_unfiltered']}). "
            f"Historical 1Day bar equal on {vc['dated_equal_to_historical_1Day']} of "
            f"{vc['dated_sample']} dated, mismatched {vc['dated_mismatched']}; "
            f"{vc['undated_with_a_bar_on_session']} of {vc['undated_sample']} undated contracts "
            f"traded on {session} anyway. After-close (curb) volume in dailyBar.v: {vc['curb_inclusion']}; "
            f"dailyBar.v minus the minute sum: {vc['dailyBar_minus_minute_sum']}. Pre-open volume: "
            f"{vc['before_open_inclusion']}; {vc['pre_open_only_contracts']} sampled contracts traded "
            f"only before the open, {vc['pre_open_only_with_a_historical_1Day_bar']} of them with a "
            f"historical 1Day bar on {session}",
        )
        if kind == "chain-eth":
            run.result("4", f"on {session}, pre-open (GTH) volume in dailyBar.v: {vc['before_open_inclusion']}; "
                            f"curb: {vc['curb_inclusion']}")
        run.result(
            "3 (close half)",
            f"{exp['listed']} contracts expiring {session} listed at "
            f"{run.now.astimezone(ET):%H:%M} ET, {exp['dailyBar_dated_session']} dated that day, "
            f"carrying {exp['share_of_session_volume']} of the session's volume",
        )
    else:
        cu = s["catch_up"]
        run.result(
            "3",
            f"at {run.now.astimezone(ET):%H:%M} ET, {cu['expired_contracts_listed_now']} contracts "
            f"expiring {session} still listed (evening: {cu.get('expired_contracts_listed_evening')}); "
            f"catch-up verdict: {cu['verdict']} {cu['reasons']}",
        )
        if s.get("dated_today_before_open") or s.get("in_gth_window"):
            say(f"  NOTE: {s['dated_today_before_open']} contracts already carry a dailyBar dated "
                f"today before the open (GTH window: {s['in_gth_window']}); a pre-open catch-up "
                "after extended hours go live reads a mixed chain")
    run.result(
        "2",
        f"prevDailyBar of the {s['dated_on_session']} session-dated contracts: "
        f"{s['prev_daily_bar_of_session_dated_contracts']} (previous session {s['previous_session']})",
    )


# --------------------------------------------------------------------------
# Bars (items 5, 6, 7, 10)
# --------------------------------------------------------------------------


def load_universe(run: Run) -> tuple[list[str], date]:
    """The accepted SPDR seed's symbols, from the app's SQLite file, read only."""
    from sqlalchemy.engine import make_url

    from corollary.data.seeds.nport import load_spdr_seed_from_db
    from corollary.db.session import create_db_engine, database_url, session_factory

    parsed = make_url(database_url())
    database = parsed.database
    if parsed.get_backend_name() != "sqlite" or not database or not Path(database).exists():
        refuse(UNIVERSE_RULE, {"check": run.check, "database": "missing or not a SQLite file",
                               "cwd": str(Path.cwd())}, at=run.now, exit_code=EXIT_NO_UNIVERSE)
    engine = create_db_engine(database_url())
    try:
        seed = load_spdr_seed_from_db(session_factory(engine))
    finally:
        engine.dispose()
    if seed is None:
        refuse(UNIVERSE_RULE, {"check": run.check, "seed": "no accepted SPDR snapshot"},
               at=run.now, exit_code=EXIT_NO_UNIVERSE)
    return sorted(seed.symbols()), seed.as_of


def series_from(bars: Sequence[Mapping[str, Any]], symbol: str, adjustment: Adjustment,
                anomalies: list[str]) -> BarSeries:
    """U1's input, from exactly parsed bars. A bar U1 would refuse is listed, not fed in."""
    out: list[DailyBar] = []
    for bar in bars:
        day = bar_date(bar)
        high, low, close = (decimal_of(bar.get(k)) for k in ("h", "l", "c"))
        volume = volume_of(bar.get("v"))
        if day is None or high is None or low is None or close is None or volume is None \
                or min(high, low, close) <= 0 or (out and out[-1].session >= day):
            anomalies.append(f"{symbol} {bar.get('t')}")
            continue
        out.append(DailyBar(session=day, high=high, low=low, close=close, volume=volume))
    return BarSeries(symbol=symbol, adjustment=adjustment, bars=tuple(out))


def fetch_daily(http: Http, run: Run, symbols: Sequence[str], start: date, end_session: date,
                adjustment: str, what: str) -> tuple[dict[str, list[Any]], Pages, bool]:
    """Every batch of :data:`BARS_BATCH` symbols, merged; ``True`` only if every batch finished.

    A failed batch drops its names silently from ``merged``, so the flag is
    what lets a RESULT line say the universe was partial.
    """
    merged: dict[str, list[Any]] = {}
    last = Pages()
    complete = True
    for group in chunks(symbols, BARS_BATCH):
        last = get_pages(
            http, run, ALPACA_DATA + "/v2/stocks/bars",
            {"symbols": ",".join(group), "timeframe": "1Day",
             "start": rfc3339(at_et(start, time(0, 0))),
             "end": rfc3339(historical_end(at_et(end_session + timedelta(days=1), time(0, 0)), run.now)),
             "feed": env("ALPACA_STOCK_FEED_HISTORICAL"), "adjustment": adjustment,
             "limit": BARS_PAGE_LIMIT, "sort": "asc"},
            alpaca_headers(), "bars", what, list_values=True,
        )
        merged.update(last.merged)
        complete = complete and last.finished
    return merged, last, complete


def probe_symbol_cap(http: Http, run: Run, universe: Sequence[str], session: date) -> dict[str, Any]:
    """Item 7: one 1Day request at 200 symbols and one at the whole universe."""
    out: dict[str, Any] = {}
    for label, symbols in (("200", universe[:200]), ("all", universe)):
        params = {"symbols": ",".join(symbols), "timeframe": "1Day",
                  "start": rfc3339(at_et(session, time(0, 0))),
                  "end": rfc3339(historical_end(at_et(session + timedelta(days=1), time(0, 0)), run.now)),
                  "feed": env("ALPACA_STOCK_FEED_HISTORICAL"), "adjustment": "split",
                  "limit": BARS_PAGE_LIMIT, "sort": "asc"}
        reply = http.get(ALPACA_DATA + "/v2/stocks/bars", params, alpaca_headers())
        summary: dict[str, Any] = {"symbols_sent": len(symbols), "symbols_param_chars": len(params["symbols"])}
        if reply is None:
            run.vendor_error(f"symbol cap at {label}", reply)
            out[label] = summary | {"status": "transport error"}
            continue
        summary["status"] = reply.status
        if reply.status == 200:
            body = exact(reply.text)
            summary["symbols_returned"] = len(body.get("bars") or {})
            summary["next_page_token"] = bool(body.get("next_page_token"))
        else:
            # A refusal here is the finding, not a failure of the probe.
            summary["body_head"] = head(reply.text, 300)
        out[label] = summary
        save_fixture("alpaca", run.fx(f"p8_stock_bars_symbol_cap_{label}"), summary_envelope(reply, summary),
                     overwrite=run.overwrite)
    return out


def probe_close_vs_minute(http: Http, run: Run, session: date) -> dict[str, Any]:
    """Item 5: SPY's daily close against its last regular-session minute bar."""
    close = nyse_session_close(session)
    assert close is not None
    reply = http.get(
        ALPACA_DATA + "/v2/stocks/bars",
        {"symbols": UNDERLYING, "timeframe": "1Min",
         "start": rfc3339(close - timedelta(minutes=5)),
         "end": rfc3339(historical_end(close + timedelta(minutes=20), run.now)),
         "feed": env("ALPACA_STOCK_FEED_HISTORICAL"), "adjustment": "split", "sort": "asc",
         "limit": 100},
        alpaca_headers(),
    )
    daily, _, _ = fetch_daily(http, run, [UNDERLYING], session, session, "split", "SPY daily for item 5")
    day_bar = next((b for b in daily.get(UNDERLYING, []) if bar_date(b) == session), None)
    if reply is None or reply.status != 200:
        run.vendor_error("SPY minute bars", reply)
        return {"status": None if reply is None else reply.status}
    minutes = exact(reply.text).get("bars", {}).get(UNDERLYING, [])
    regular = [b for b in minutes if (t := parse_ts(b.get("t"))) is not None and t < close]
    after = [b for b in minutes if (t := parse_ts(b.get("t"))) is not None and t >= close]
    out = close_vs_minute(day_bar, regular, after)
    out["prints_at_daily_close"] = prints_at_price(http, run, close, decimal_of((day_bar or {}).get("c")))
    save_fixture("alpaca", run.fx("p8_stock_bars_spy_minute_at_close"),
                 raw_envelope(reply, summary=out), overwrite=run.overwrite)
    return out


def prints_at_price(http: Http, run: Run, close: datetime, price: Decimal | None) -> dict[str, Any]:
    """Where the daily close came from: every SPY print at that price, close to close + 60 min.

    The 2026-11-29 smoke run found SPY's Nov 27 daily close (728.32) equal to
    no minute's close. An official closing print (the auction, or a ``9``
    corrected consolidated close, which per Alpaca's FAQ updates OHLC) means
    the daily close is the right price to use; an ordinary extended-hours
    trade means it is contaminated. The condition codes say which.
    """
    if price is None:
        return {"price": None}
    pages = get_pages(
        http, run, ALPACA_DATA + "/v2/stocks/trades",
        {"symbols": UNDERLYING, "start": rfc3339(close - timedelta(seconds=2)),
         "end": rfc3339(historical_end(close + timedelta(minutes=60), run.now)),
         "feed": env("ALPACA_STOCK_FEED_HISTORICAL"), "limit": BARS_PAGE_LIMIT, "sort": "asc"},
        alpaca_headers(), "trades", "SPY trades after the close", list_values=True,
    )
    trades = pages.merged.get(UNDERLYING, [])
    at_price = [t for t in trades if decimal_of(t.get("p")) == price]
    conditions = Counter(",".join(sorted(t.get("c") or [])) for t in at_price)
    return {
        "price": str(price),
        "trades_scanned": len(trades),
        "pagination_finished": pages.finished,
        "prints_at_price": len(at_price),
        "conditions_at_price": dict(conditions),
        "first_prints_at_price": [
            {"t_et": _iso(parse_ts(t.get("t")).astimezone(ET)) if parse_ts(t.get("t")) else None,
             "s": t.get("s"), "x": t.get("x"), "c": t.get("c")}
            for t in at_price[:10]
        ],
        "trades_at_the_close_second": [
            {"p": str(t.get("p")), "s": t.get("s"), "x": t.get("x"), "c": t.get("c")}
            for t in trades
            if (ts := parse_ts(t.get("t"))) is not None and close <= ts < close + timedelta(seconds=1)
        ][:20],
    }


def close_vs_minute(day_bar: Mapping[str, Any] | None, regular: Sequence[Mapping[str, Any]],
                    after: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Item 5's verdict: is the daily close the last regular-session minute's close?

    ``after_close_differs`` is the evidence that the comparison could have
    failed at all: an after-hours minute whose close differs from the daily
    close. Without one, "equal" proves less.
    """
    last = regular[-1] if regular else None
    daily_close = None if day_bar is None else decimal_of(day_bar.get("c"))
    last_close = None if last is None else decimal_of(last.get("c"))
    return {
        "daily_close": None if daily_close is None else str(daily_close),
        "last_regular_minute": None if last is None else {"t": last.get("t"), "c": str(last_close)},
        "after_close_minutes": [{"t": b.get("t"), "c": str(b.get("c")), "v": b.get("v")} for b in after[:20]],
        "daily_close_equals_last_regular_minute": daily_close is not None and daily_close == last_close,
        "after_close_differs": any(decimal_of(b.get("c")) != daily_close for b in after),
    }


def compute_raws(universe: Sequence[BarSeries], spy_split: BarSeries, spy_all: BarSeries,
                 tlt_all: BarSeries, sessions: Sequence[date]) -> dict[str, dict[str, Any]]:
    """The four bars components on each recheck session, with U1's own functions."""
    return {
        day.isoformat(): {
            "momentum": raw_text(momentum(spy_split, day)),
            "strength": raw_text(strength(universe, day)),
            "breadth": raw_text(breadth(universe, day)),
            "safe_haven": raw_text(safe_haven(spy_all, tlt_all, day)),
        }
        for day in sessions
    }


def depth_report(universe_bars: Mapping[str, Sequence[DailyBar]], symbols: Sequence[str],
                 window: Sequence[date]) -> dict[str, Any]:
    """Item 10: how many names lack the window, and their first bars."""
    counts = {s: len(universe_bars.get(s, ())) for s in symbols}
    short_strength = sorted(s for s, n in counts.items() if n < STRENGTH_WINDOW + 1)
    return {
        "names": len(symbols),
        "window_sessions": len(window),
        "full_window": sum(1 for n in counts.values() if n >= len(window)),
        "fewer_than_window": sum(1 for n in counts.values() if 0 < n < len(window)),
        "fewer_than_253_bars": len(short_strength),
        "no_bars": sorted(s for s, n in counts.items() if n == 0),
        "short_names": {
            s: {"bars": counts[s],
                "first": universe_bars[s][0].session.isoformat() if universe_bars.get(s) else None}
            for s in short_strength
        },
    }


def compact_bars(series: Iterable[BarSeries], sessions: Sequence[date]) -> dict[str, dict[str, list[Any]]]:
    wanted = set(sessions)
    return {
        s.symbol: {b.session.isoformat(): [str(b.close), b.volume] for b in s.bars if b.session in wanted}
        for s in series
    }


def compare_bars(evening: Mapping[str, Any], morning: Mapping[str, Any]) -> dict[str, Any]:
    """Item 6: the largest change between the evening and morning fetches."""
    old_bars: Mapping[str, Mapping[str, Sequence[Any]]] = evening.get("bars") or {}
    new_bars: Mapping[str, Mapping[str, Sequence[Any]]] = morning.get("bars") or {}
    close_moves: list[tuple[Decimal, str, str, str, str]] = []
    volume_moves: list[tuple[Decimal, str, str, int, int]] = []
    totals_old: Counter[str] = Counter()
    totals_new: Counter[str] = Counter()
    for symbol, days in old_bars.items():
        for day, (c_old, v_old) in days.items():
            totals_old[day] += int(v_old)
            new = (new_bars.get(symbol) or {}).get(day)
            if new is None:
                continue
            c_new, v_new = Decimal(str(new[0])), int(new[1])
            totals_new[day] += v_new
            c0 = Decimal(str(c_old))
            if c0 != c_new:
                close_moves.append((abs(c_new - c0) / c0, symbol, day, str(c0), str(c_new)))
            if int(v_old) != v_new:
                base = Decimal(max(int(v_old), 1))
                volume_moves.append((abs(Decimal(v_new - int(v_old))) / base, symbol, day, int(v_old), v_new))
    share_moves: list[tuple[Decimal, str, str]] = []
    for symbol, days in old_bars.items():
        for day, (_, v_old) in days.items():
            new = (new_bars.get(symbol) or {}).get(day)
            if new is None or not totals_old[day] or not totals_new[day]:
                continue
            delta = abs(Decimal(int(new[1])) / totals_new[day] - Decimal(int(v_old)) / totals_old[day])
            if delta:
                share_moves.append((delta, symbol, day))
    raw_moves: dict[str, Any] = {}
    for day, comps in (evening.get("raws") or {}).items():
        for key, old in comps.items():
            new = ((morning.get("raws") or {}).get(day) or {}).get(key)
            if new != old:
                raw_moves.setdefault(day, {})[key] = {"evening": old, "morning": new}
    close_moves.sort(reverse=True)
    volume_moves.sort(reverse=True)
    share_moves.sort(reverse=True)
    return {
        "bars_with_close_changed": len(close_moves),
        "largest_close_changes": [[str(m[0]), *m[1:]] for m in close_moves[:5]],
        "bars_with_volume_changed": len(volume_moves),
        "largest_volume_changes": [[str(m[0]), *m[1:]] for m in volume_moves[:5]],
        "largest_volume_share_changes": [[str(m[0]), *m[1:]] for m in share_moves[:5]],
        "raw_values_changed": raw_moves,
    }


def probe_bars(http: Http, run: Run, session: date, kind: str) -> None:
    """``bars-close`` and ``bars-morning``: the universe, two years, as the bars job will read it."""
    feed = env("ALPACA_STOCK_FEED_HISTORICAL")
    if feed != "sip":
        refuse(FEED_RULE, {"check": run.check, "ALPACA_STOCK_FEED_HISTORICAL": feed},
               at=run.now, exit_code=EXIT_NO_UNIVERSE)
    symbols, seed_as_of = load_universe(run)
    window = sessions_ending(session, UNIVERSE_SESSIONS)
    recheck = sessions_ending(session, RECHECK_SESSIONS + 1)
    summary: dict[str, Any] = {
        "kind": kind,
        "session": session.isoformat(),
        "run_at_et": run.now.astimezone(ET).isoformat(timespec="seconds"),
        "feed": feed,
        "seed_as_of": seed_as_of.isoformat(),
        "universe": len(symbols),
    }
    if kind == "bars-close":
        summary["symbol_cap"] = probe_symbol_cap(http, run, symbols, session)
        summary["close_vs_minute"] = probe_close_vs_minute(http, run, session)
    before = sum(http.requests.values())
    raw_universe, last, universe_complete = fetch_daily(http, run, symbols, window[0], session, "split", "universe daily bars")
    summary["universe_requests"] = sum(http.requests.values()) - before
    pair_split, _, pair_split_complete = fetch_daily(http, run, [UNDERLYING, BOND], window[0], session, "split", "SPY/TLT split")
    tlt_start = sessions_ending(session, TOTAL_RETURN_SESSIONS)[0]
    pair_all, _, pair_all_complete = fetch_daily(http, run, [UNDERLYING, BOND], tlt_start, session, "all", "SPY/TLT all")
    anomalies: list[str] = []
    universe = [series_from(raw_universe.get(s, []), s, Adjustment.SPLIT, anomalies) for s in symbols]
    spy_split = series_from(pair_split.get(UNDERLYING, []), UNDERLYING, Adjustment.SPLIT, anomalies)
    spy_all = series_from(pair_all.get(UNDERLYING, []), UNDERLYING, Adjustment.ALL, anomalies)
    tlt_all = series_from(pair_all.get(BOND, []), BOND, Adjustment.ALL, anomalies)
    raws = compute_raws(universe, spy_split, spy_all, tlt_all, recheck)
    summary.update(
        complete=universe_complete and pair_split_complete and pair_all_complete,
        points=sum(len(s.bars) for s in universe),
        anomalous_bars=anomalies[:20],
        anomalous_bar_count=len(anomalies),
        depth=depth_report({s.symbol: s.bars for s in universe}, symbols, window),
        raws=raws,
    )
    tag = "close" if kind == "bars-close" else "morning"
    state = {"bars": compact_bars([*universe, spy_split], recheck), "raws": raws}
    save_scratch(f"bars_{session.isoformat()}_{tag}.json", {**summary, **state})
    if kind == "bars-morning":
        evening = load_scratch(f"bars_{session.isoformat()}_close.json")
        summary["comparison"] = None if evening is None else compare_bars(evening, state)
    save_fixture("alpaca", run.fx(f"p8_stock_bars_universe_{tag}"), summary_envelope(last.first, summary, keep=3),
                 overwrite=run.overwrite)
    small = http.get(
        ALPACA_DATA + "/v2/stocks/bars",
        {"symbols": f"{UNDERLYING},{BOND}", "timeframe": "1Day",
         "start": rfc3339(at_et(recheck[0], time(0, 0))),
         "end": rfc3339(historical_end(at_et(session + timedelta(days=1), time(0, 0)), run.now)),
         "feed": feed, "adjustment": "split", "sort": "asc", "limit": 100},
        alpaca_headers(),
    )
    if small is not None and small.status == 200:
        save_fixture("alpaca", run.fx(f"p8_stock_bars_spy_tlt_{tag}_raw"), raw_envelope(small), overwrite=run.overwrite)
    else:
        run.vendor_error("SPY/TLT verbatim page", small)
    run.results["bars"] = summary
    report_bars(run, summary, kind)


def report_bars(run: Run, s: Mapping[str, Any], kind: str) -> None:
    run.partial = not s.get("complete", True)
    if kind == "bars-close":
        cap = s["symbol_cap"]
        run.result("7", f"200 symbols: {cap.get('200')}; all {s['universe']}: {cap.get('all')}")
        cm = s["close_vs_minute"]
        run.result("5", f"SPY {s['session']} daily close {cm.get('daily_close')} vs last regular "
                        f"minute {cm.get('last_regular_minute')}: equal="
                        f"{cm.get('daily_close_equals_last_regular_minute')}; prints at the daily close: "
                        f"{(cm.get('prints_at_daily_close') or {}).get('conditions_at_price')} "
                        f"first {(cm.get('prints_at_daily_close') or {}).get('first_prints_at_price', [])[:3]}")
        d = s["depth"]
        run.result("10", f"{d['names']} names over {d['window_sessions']} sessions: {d['full_window']} "
                         f"full, {d['fewer_than_window']} short, {d['fewer_than_253_bars']} under 253 bars "
                         f"(out of strength), no bars at all: {d['no_bars']}; "
                         f"{s['universe_requests']} requests")
        say(f"  raw values over the recheck window: {s['raws']}")
        return
    cmp_ = s.get("comparison")
    if cmp_ is None:
        run.result("6", f"no evening fetch for {s['session']} in {SCRATCH}; run bars-close first")
        return
    run.result("6", f"{cmp_['bars_with_close_changed']} closes and {cmp_['bars_with_volume_changed']} "
                    f"volumes moved overnight; largest close {cmp_['largest_close_changes'][:1]}, "
                    f"volume {cmp_['largest_volume_changes'][:1]}, share "
                    f"{cmp_['largest_volume_share_changes'][:1]}; raw values changed: "
                    f"{cmp_['raw_values_changed'] or 'none'}")


# --------------------------------------------------------------------------
# FRED (items 8, 9)
# --------------------------------------------------------------------------

_LAST_UPDATED = re.compile(r"^(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}:\d{2})([+-]\d{2})(\d{2})?$")


def parse_last_updated(value: Any) -> datetime | None:
    """FRED's ``last_updated`` (``"2026-11-17 08:37:13-06"``) as an aware instant."""
    if not isinstance(value, str):
        return None
    match = _LAST_UPDATED.match(value.strip())
    if match is None:
        return None
    day, clock, hours, minutes = match.groups()
    return datetime.fromisoformat(f"{day}T{clock}{hours}:{minutes or '00'}").astimezone(timezone.utc)


def fred_depth(observations: Sequence[Mapping[str, Any]], session: date) -> dict[str, Any]:
    """Item 9: non-missing observations, and how many of the 252 sessions ending the
    latest one carry a value. The window ends at the latest observation, not at
    ``session``: before FRED posts, today is not missing, it is not yet due."""
    present = {o.get("date") for o in observations if o.get("value") not in (None, ".")}
    dated = sorted(d for d in present if isinstance(d, str))
    end = min(session, date.fromisoformat(dated[-1])) if dated else session
    window = sessions_ending(end, STRENGTH_WINDOW)
    return {
        "observations": len(observations),
        "non_missing": len(present),
        "earliest": dated[0] if dated else None,
        "latest": dated[-1] if dated else None,
        "missing_dot": sum(1 for o in observations if o.get("value") == "."),
        "sessions_in_last_252_with_a_value": sum(1 for d in window if d.isoformat() in present),
    }


def probe_fred(http: Http, run: Run, session: date) -> None:
    key = env("FRED_API_KEY")
    now_et = run.now.astimezone(ET)
    record: dict[str, Any] = {"run_at_et": now_et.isoformat(timespec="seconds"), "series": {}}
    for series_id in FRED_SERIES:
        base = {"series_id": series_id, "api_key": key, "file_type": "json"}
        info = http.get(FRED + "/series", base)
        obs = http.get(FRED + "/series/observations", {**base, "sort_order": "desc", "limit": FRED_LIMIT})
        deep = http.get(FRED + "/series/observations", {
            **base, "sort_order": "asc",
            "observation_start": date(session.year - FRED_DEPTH_YEARS, session.month, 1).isoformat()})
        out: dict[str, Any] = {}
        if info is not None and info.status == 200:
            meta = (exact(info.text).get("seriess") or [{}])[0]
            updated = parse_last_updated(meta.get("last_updated"))
            out.update(last_updated=meta.get("last_updated"),
                       last_updated_et=None if updated is None else updated.astimezone(ET).isoformat(timespec="minutes"),
                       observation_end=meta.get("observation_end"))
            # The metadata only: ``notes`` carries the rights holder's own text.
            fields = {k: meta.get(k) for k in ("id", "title", "units", "frequency", "seasonal_adjustment",
                                               "observation_start", "observation_end", "last_updated")}
            save_fixture("fred", f"p8_series_{series_id.lower()}",
                         {"recorded_at": run.now.isoformat(timespec="seconds"), "request": info.url,
                          "status_code": info.status, "summary": out, "series_fields": fields},
                         overwrite=run.overwrite, keep_existing=True)
        else:
            run.vendor_error(f"FRED series {series_id}", info)
        if obs is not None and obs.status == 200:
            body = exact(obs.text)
            rows = body.get("observations") or []
            latest = next((o for o in rows if o.get("value") != "."), None)
            out.update(latest_date=None if latest is None else latest.get("date"),
                       latest_value=None if latest is None else latest.get("value"),
                       returned=len(rows), count_field=body.get("count"))
            # The fixture is a small request's verbatim text, not the 400 read above (PUBLIC_SAMPLE).
            sample = http.get(FRED + "/series/observations",
                              {**base, "sort_order": "desc", "limit": PUBLIC_SAMPLE})
            if sample is not None and sample.status == 200:
                save_fixture("fred", f"p8_observations_{series_id.lower()}",
                             raw_envelope(sample, summary=out, keep=PUBLIC_SAMPLE),
                             overwrite=run.overwrite, keep_existing=True)
            else:
                run.vendor_error(f"FRED observations sample {series_id}", sample)
        else:
            run.vendor_error(f"FRED observations {series_id}", obs)
        if deep is not None and deep.status == 200:
            out["depth"] = fred_depth(exact(deep.text).get("observations") or [], session)
        else:
            run.vendor_error(f"FRED depth {series_id}", deep)
        record["series"][series_id] = out
    history_path = SCRATCH / "fred_runs.jsonl"
    SCRATCH.mkdir(parents=True, exist_ok=True)
    line = redact(json.dumps(record, default=str, sort_keys=True))
    if leaked(line):
        raise SystemExit("ABORTED: the FRED run record holds a credential")
    with history_path.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")
    history = [json.loads(x) for x in history_path.read_text(encoding="utf-8").splitlines() if x.strip()]
    run.results["fred"] = record
    run.results["fred_history"] = history
    samples = "; ".join(
        f"{h['run_at_et'][:16]} ET: " + ", ".join(
            f"{sid} latest {v.get('latest_date')} (updated {v.get('last_updated_et')})"
            for sid, v in h["series"].items())
        for h in history[-6:]
    )
    run.result("8", samples)
    junk = record["series"].get("BAMLH0A0HYM2", {}).get("depth", {})
    vix = record["series"].get("VIXCLS", {}).get("depth", {})
    run.result("9", f"BAMLH0A0HYM2 {junk.get('non_missing')} non-missing since {junk.get('earliest')}, "
                    f"{junk.get('sessions_in_last_252_with_a_value')} of the last 252 sessions; VIXCLS "
                    f"{vix.get('sessions_in_last_252_with_a_value')} of 252; FRED 'count' with limit="
                    f"{FRED_LIMIT}: {record['series'].get('BAMLH0A0HYM2', {}).get('count_field')}")


# --------------------------------------------------------------------------
# Sectors (item 11)
# --------------------------------------------------------------------------


def snapshot_price(snap: Mapping[str, Any]) -> Decimal | None:
    """The Markets table's order: the quote's mid, then the last trade, then the daily close."""
    quote = snap.get("latestQuote") or {}
    bid, ask = decimal_of(quote.get("bp")), decimal_of(quote.get("ap"))
    if bid is not None and ask is not None and bid > 0 and ask > 0:
        return (bid + ask) / 2
    trade = decimal_of((snap.get("latestTrade") or {}).get("p"))
    if trade is not None:
        return trade
    return decimal_of((snap.get("dailyBar") or {}).get("c"))


def rank_sectors(body: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Each fund that answered, ranked by change (desc), ties by symbol (C11)."""
    rows = []
    for symbol in SPDR_FUNDS:
        snap = body.get(symbol)
        if not isinstance(snap, Mapping):
            continue
        price = snapshot_price(snap)
        previous = decimal_of((snap.get("prevDailyBar") or {}).get("c"))
        change = None
        if price is not None and previous:
            change = ((price - previous) / previous * 100).quantize(Decimal("0.01"), ROUND_HALF_EVEN)
        rows.append({
            "symbol": symbol,
            "price": None if price is None else str(price),
            "previous_close": None if previous is None else str(previous),
            "change_pct": None if change is None else str(change),
            "dailyBar_date": _iso(bar_date(snap.get("dailyBar"))),
            "prevDailyBar_date": _iso(bar_date(snap.get("prevDailyBar"))),
            "latestTrade_at": _iso(parse_ts((snap.get("latestTrade") or {}).get("t"))),
            "missing": [k for k in ("latestTrade", "latestQuote", "dailyBar", "prevDailyBar") if not snap.get(k)],
        })
    rows.sort(key=lambda r: r["symbol"])
    rows.sort(key=lambda r: Decimal(r["change_pct"]) if r["change_pct"] is not None else Decimal("-Infinity"),
              reverse=True)
    return rows


def _iso(value: date | datetime | None) -> str | None:
    return None if value is None else value.isoformat()


def probe_sectors(http: Http, run: Run) -> None:
    feed = env("ALPACA_STOCK_FEED_REALTIME")
    reply = http.get(ALPACA_DATA + "/v2/stocks/snapshots",
                     {"symbols": ",".join(SPDR_FUNDS), "feed": feed}, alpaca_headers())
    if reply is None or reply.status != 200:
        run.vendor_error("sector snapshots", reply)
        return
    ranked = rank_sectors(exact(reply.text))
    summary = {"feed": feed, "asked": len(SPDR_FUNDS), "answered": len(ranked),
               "run_at_et": run.now.astimezone(ET).isoformat(timespec="seconds"), "ranked": ranked}
    save_fixture("alpaca", run.fx("p8_stock_snapshots_sectors"), raw_envelope(reply, summary=summary, keep=11),
                 overwrite=run.overwrite)
    run.results["sectors"] = summary
    top = ranked[0] if ranked else None
    run.result("11", f"{len(ranked)} of {len(SPDR_FUNDS)} sector funds answered on {feed} at "
                     f"{run.now.astimezone(ET):%H:%M} ET; top {None if top is None else top['symbol']} "
                     f"{None if top is None else top['change_pct']}%; missing fields: "
                     f"{ {r['symbol']: r['missing'] for r in ranked if r['missing']} or 'none'}")


# --------------------------------------------------------------------------
# Entry point
# --------------------------------------------------------------------------


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def make_http() -> Http:
    return Http()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("check", choices=CHECKS)
    parser.add_argument("--overwrite", action="store_true",
                        help="replace existing tests/fixtures/*/p8_*.json (refused by default)")
    parser.add_argument("--ignore-clock", action="store_true",
                        help="run outside the check's window, against the latest session past close + 60 min")
    args = parser.parse_args(argv)
    now = utc_now()
    run = Run(check=args.check, now=now, overwrite=args.overwrite)

    require_app_stopped(run)
    window = check_window(args.check, now)
    if window.session is None:
        # The go-live gate is not a clock window: before it, chain-eth measures
        # a session with no extended hours and item 4's line would be false.
        if not args.ignore_clock or (args.check == "chain-eth" and et_date(now) < ETH_GO_LIVE):
            refuse(CLOCK_RULE, {"check": args.check, "now_et": now.astimezone(ET).isoformat(timespec="minutes"),
                                "reason": window.reason}, at=now, exit_code=EXIT_CLOCK)
        window = ignored_clock_window(args.check, now)
        run.clock_ignored = True
        say(f"--ignore-clock: probing {window.session}, though {CLOCK_RULE.split(';')[0]}")
    missing = missing_env(CHECK_ENV[args.check])
    if missing:
        refuse(KEYS_RULE, {"check": args.check, "missing": missing}, at=now, exit_code=EXIT_KEYS)
    session = window.session
    assert session is not None
    run.suffix = fixture_suffix(args.check, session, now)
    existing = [name for name in planned_fixtures(args.check, run.suffix)
                if (FIXTURES / f"{name}.json").exists()]
    if existing and not args.overwrite:
        refuse(FIXTURE_RULE, {"check": args.check, "existing": existing}, at=now,
               exit_code=EXIT_FIXTURE_EXISTS)
    say(f"{args.check}: session {session}, run at {now.astimezone(ET):%Y-%m-%d %H:%M} ET")

    http = make_http()
    try:
        if args.check.startswith("chain-"):
            probe_chain(http, run, session, args.check)
        elif args.check.startswith("bars-"):
            probe_bars(http, run, session, args.check)
        elif args.check == "fred":
            probe_fred(http, run, session)
        else:
            probe_sectors(http, run)
    finally:
        run.results["requests_by_host"] = dict(http.requests)
        run.results["throttled_by_host"] = dict(http.throttled)
        run.results["vendor_errors"] = run.vendor_errors
        stamp = now.astimezone(ET).strftime("%Y%m%dT%H%M")
        save_scratch(f"{args.check}_{stamp}.json", run.results)
        http.close()
    say(f"requests: {dict(http.requests)}; vendor errors: {run.vendor_errors}")
    return EXIT_VENDOR if run.vendor_errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
