"""The FastAPI application: lifespan, routers, and one error envelope.

``uv run uvicorn corollary.api:app`` is the whole app -- design spec decision
1, *One process*. The lifespan builds the service registry, bootstraps the
database, and constructs the one :class:`~corollary.engine.runtime.EngineRuntime`
-- which writes ``t0``, supervises rule 9's watchdog, and never clears a halt
-- then tears all three down.

**The connection half of that watchdog now runs.** The lifespan builds a
:class:`~corollary.engine.sockets.SocketSupervisor`, which holds the three
Alpaca sockets open through a market session and reports every message, open
and close into rule 9's per-socket liveness. That is the producer this file
spent two steps without: the condition was implemented, tested and unreachable
because nothing in the running process ever opened a socket.

**The heartbeat half still has no producer.** ``RiskManager`` has no body, so
that condition ships unarmed -- deliberately, since armed with nothing
heartbeating it would halt every engine ninety seconds after boot.

Two things about the sockets are worth knowing here rather than one file
away. They are held open **in session only**, from the market calendar, because
per-socket staleness cannot tell a legitimately quiet socket from a dead one
and the option feed is quiet all night. And the ``trade_updates`` socket is
never judged on silence at all, because a day with no fills is silent by
definition; losing it is detected by its close. Both decisions live in
``engine/sockets.py``, with the reasoning.

``api/routes/ws.py`` is the *browser* socket and attaches **no** wire, on
purpose: a browser tab opening says nothing about whether Alpaca is
connected, and recording activity from it would arm the switch to the wrong
signal -- a halt fired by a closed laptop lid, or a dead feed masked by a
healthy tab. The vendor sockets attach the connection condition; a
``RiskManager`` with a body attaches the heartbeat one. Wiring the supervisor
now is deliberate -- it is the part that would otherwise be written under time
pressure on the day the transport lands -- but "supervised" must not be read
as "armed".

Two things about this module are constraints rather than choices.

**``corollary.api:app`` must never stop being importable or stop answering
``GET /api/health``.** A ``uvicorn --reload`` server runs against that exact
string and a Vite dev proxy forwards ``/api`` to it, so a startup that raises
takes the whole terminal offline -- including the pages that need no broker
and no database. The lifespan therefore *states* its failures instead of
dying of them: an unmigrated database logs what to run and leaves the three
routes that need it answering 503, rather than preventing the process from
starting at all.

**Every failure comes back in one shape.** ``ApiErrorResponse`` wraps our own
stated conditions, the vendor's failures, FastAPI's 404 and 422, and an
unhandled bug. A client that has to guess between two shapes guesses wrong on
the day it matters, and the days that matter here are the ones where the
broker is down.

Rule 6 governs what may appear in that envelope. Vendor error text is scrubbed
through :func:`corollary.wire.vendor_detail` before it is rendered -- both
halves of the key pair by literal substitution, the account number by shape --
and an unhandled exception renders **no** detail at all. Alpaca echoes no
credential in an error body today; nothing about that is a guarantee, and a
WAF or proxy in front of it that reflects request headers would write one
into a body this layer quotes.
"""

import asyncio
import contextlib
import functools
import logging
import os
import uuid
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Final, cast, get_args

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel
from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException as StarletteHTTPException

from corollary.api.deps import (
    AccountMode,
    ApiError,
    CashPositionsRefresher,
    PaperPositionsRefresher,
    PositionUnderlyings,
    ServiceRegistry,
)
from corollary.api.fanout import Fanout, quote_sink, trade_update_sink
from corollary.api.ledger_ingest import LedgerIngester
from corollary.api.operator import deliver_notice
from corollary.api.routes import (
    account_router,
    activity_router,
    calendar_router,
    engine_router,
    markets_router,
    news_router,
    notifications_router,
    positions_router,
    sentiment_router,
    settings_router,
    ws_router,
)
from corollary.api.schemas import ApiErrorBody, ApiErrorResponse
from corollary.api.routes.markets import (
    FEED_VARIABLES,
    UNIVERSE_FUND_SYMBOLS,
    UNIVERSE_SYMBOLS,
)
from corollary.data.news.assets import AssetDirectoryHolder
from corollary.data.news.pollers import NewsStore, news_name_books
from corollary.data.news.social_walk import SocialUnknownSymbols
from corollary.data.seeds.nport import CusipResolver, DatabaseSeedLoader
from corollary.data.providers.alpaca import (
    ALPACA_PAPER_KEY_ENV,
    ALPACA_OPTIONS_FEED_ENV,
    ALPACA_PAPER_SECRET_ENV,
    ALPACA_STOCK_FEED_HISTORICAL_ENV,
    ALPACA_STOCK_FEED_REALTIME_ENV,
    OPTION_FEEDS,
    STOCK_HISTORICAL_FEEDS,
    STOCK_REALTIME_FEEDS,
    CredentialsError,
    FeedConfigError,
)
from corollary.data.providers.interface import (
    FeedAccessError,
    ProviderError,
    RateLimitedError,
)
from corollary.data.macro.risk_free import seed_rate_source
from corollary.db.seed import seed
from corollary.db.session import get_engine
from corollary.engine.cash_session import CashSessionHolder, CashSessionReader
from corollary.engine.execution.interface import (
    BrokerAuthError,
    BrokerError,
    BrokerRateLimitedError,
)
from corollary.engine.notify import DbNotifier, DiscordNotifier, FanoutNotifier
from corollary.engine.runtime import (
    DISCORD_WEBHOOK_ENV,
    EngineRuntime,
    LoggingNotifier,
    OperatorNotice,
)
from corollary.data.calendar_dividends import CashDividendSource
from corollary.data.calendar_releases import ReleaseDatesSource
from corollary.data.consensus_store import ConsensusRefusal, RecommendationSource
from corollary.data.econ_first_prints import VintageSource
from corollary.engine.scheduler import (
    CASH_SESSION_WAKE_JOBS,
    AlpacaContextSource,
    CashPositionUnderlyings,
    ContextNotices,
    ContextServices,
    ContextSessions,
    FinnhubCalendarSource,
    HeldCashUnderlyings,
    HeldPositionUnderlyings,
    FinnhubNewsSource,
    MacroPricesSource,
    Scheduler,
    SchedulerFactory,
    await_cancelled_audit,
    build_context_scheduler,
    no_scheduler,
)
from corollary.engine.sockets import SocketSupervisor
from corollary.secret_env import SECRET_ENV_VARS, secret_env_values
from corollary.wire import vendor_detail

__all__ = [
    "SECRET_ENV_VARS",
    "SocketSupervisorFactory",
    "app",
    "build_socket_supervisor",
    "create_app",
    "no_socket_supervisor",
]

logger = logging.getLogger(__name__)

# ``SECRET_ENV_VARS`` -- every environment variable whose value must never
# appear in a response body -- lives in ``corollary/secret_env.py`` and is
# re-exported from here (``__all__``). It moved so ``corollary.logsetup`` can
# scrub log records with the same list without importing this module, which
# builds apps at import. One list, not two.

#: ``(exception, status, code)``. Registered in this order, though order does
#: not decide the outcome: Starlette resolves a handler by walking the raised
#: exception's MRO, so ``BrokerRateLimitedError`` finds its own handler rather
#: than ``BrokerError``'s. Listed most-specific-first anyway, because the
#: reader's expectation should match the runtime's.
_VENDOR_FAILURES: Final[tuple[tuple[type[Exception], int, str], ...]] = (
    # 502 rather than 401: the *upstream* rejected our credentials. A 401 to
    # the browser would say the person at the keyboard is unauthenticated,
    # which is a different problem with a different remedy.
    (BrokerAuthError, 502, "broker_auth"),
    (BrokerRateLimitedError, 429, "broker_rate_limited"),
    (BrokerError, 502, "broker_unavailable"),
    # A feed the plan does not entitle. Alpaca answers 403 "OPRA agreement is
    # not signed"; that is the upstream saying no, not the client asking
    # wrongly.
    (FeedAccessError, 502, "feed_unavailable"),
    (RateLimitedError, 429, "provider_rate_limited"),
    (ProviderError, 502, "provider_unavailable"),
    # Server-side configuration, not a client error: only the server can see
    # the environment.
    (CredentialsError, 503, "credentials_missing"),
)

#: A feed variable unset or not an accepted value. Not in
#: :data:`_VENDOR_FAILURES`, because that handler puts the exception's message
#: in the body and the log, and this one's message carries the variable's
#: *value* (``NAME='raw'``) -- see :func:`_feed_config_handler`.
_FEED_CONFIG_STATUS: Final = 503
_FEED_CONFIG_CODE: Final = "feed_config_invalid"
_FEED_CONFIG_RULE: Final = (
    "an invalid Alpaca feed configuration is a stated server-side condition "
    "naming the variable, never its value, and never a 500"
)
#: Each feed variable's accepted values: the same sets ``FeedConfig.from_env``
#: validates against, so the 503 can name them without printing the bad value.
_ACCEPTED_FEEDS: Final[dict[str, frozenset[str]]] = {
    ALPACA_OPTIONS_FEED_ENV: OPTION_FEEDS,
    ALPACA_STOCK_FEED_HISTORICAL_ENV: STOCK_HISTORICAL_FEEDS,
    ALPACA_STOCK_FEED_REALTIME_ENV: STOCK_REALTIME_FEEDS,
}

_HTTP_CODES: Final[dict[int, str]] = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    429: "rate_limited",
    500: "internal_error",
    503: "unavailable",
}

_DATABASE_MESSAGE: Final = (
    "The database is unavailable. If this is a fresh checkout, run "
    "`uv run alembic upgrade head`; otherwise check that nothing else holds "
    "the SQLite file."
)


# --------------------------------------------------------------------------
# Redaction
# --------------------------------------------------------------------------


def _scrub(request: Request, text: str) -> str:
    """Bound and de-identify text before it becomes a response body.

    The same treatment both vendor files give an error body, for the same
    reason and with the same helper: literal substitution of every credential
    in the environment, then the account-number shape, then a length bound.
    """
    secrets: Sequence[str] = request.app.state.secret_values()
    return vendor_detail(text, secrets=secrets)


def _envelope(
    status_code: int, code: str, message: str, headers: Mapping[str, str] | None = None
) -> JSONResponse:
    body = ApiErrorResponse(error=ApiErrorBody(code=code, message=message))
    return JSONResponse(
        status_code=status_code,
        content=body.model_dump(mode="json"),
        headers=dict(headers) if headers else None,
    )


# --------------------------------------------------------------------------
# Handlers
# --------------------------------------------------------------------------


def _vendor_handler(
    status_code: int, code: str
) -> Callable[[Request, Exception], Response]:
    def handle(request: Request, exc: Exception) -> Response:
        message = _scrub(request, str(exc))
        logger.warning(
            "%s answering %d: %s",
            type(exc).__name__,
            status_code,
            message,
            extra={
                "event": "api_vendor_failure",
                "rule": "a vendor failure is a stated condition, never a traceback",
                "code": code,
                "status": status_code,
                "path": request.url.path,
            },
        )
        return _envelope(status_code, code, message)

    return handle


def _feed_config_handler(request: Request, exc: Exception) -> Response:
    """A bad feed variable is a 503 naming the variable -- never its value.

    Server-side configuration, like :class:`CredentialsError`: only the
    server can see the environment, so 503 rather than a 4xx. It differs
    from the credentials handler in one way that matters. ``FeedConfigError``'s
    message carries the variable's value (``NAME='raw'``), and rule 6 cannot
    trust :func:`_scrub` with it: a key pasted into the wrong variable need
    not match any credential shape the redactor knows -- a 20-character
    lowercase Finnhub key does not -- nor be a value of
    :data:`SECRET_ENV_VARS`. So the message reaches neither the body nor the
    log. The names are read off it against :data:`FEED_VARIABLES`, the same
    list Pulse's ``optional_market_data`` uses, and those names, the rule and
    the time are rule 8's inputs.

    ERROR, not WARNING: this is a misconfiguration, not a transient, and it
    is deliberately fatal -- a wrong feed produces plausible numbers rather
    than an error. Logged without ``exc_info``, because a traceback would
    print the message this handler exists to keep out of the log.
    """
    assert isinstance(exc, FeedConfigError)
    message = str(exc)
    named = [name for name in FEED_VARIABLES if name in message]
    logger.error(
        "FeedConfigError answering %d: %s is unset or not an accepted value",
        _FEED_CONFIG_STATUS,
        ", ".join(named) or "an Alpaca feed variable",
        extra={
            "event": "api_feed_config_invalid",
            "rule": _FEED_CONFIG_RULE,
            "code": _FEED_CONFIG_CODE,
            "status": _FEED_CONFIG_STATUS,
            "variables": named,
            "cause": type(exc).__name__,
            "path": request.url.path,
            "at": datetime.now(timezone.utc).isoformat(),
        },
    )
    subject = " and ".join(named) if named else "an Alpaca feed variable"
    # The accepted values are constants, not configuration, so they are safe
    # to show; the operator's value is what stays out (see above).
    accepted = "; ".join(
        f"{name} accepts {', '.join(sorted(_ACCEPTED_FEEDS[name]))}" for name in named
    )
    return _envelope(
        _FEED_CONFIG_STATUS,
        _FEED_CONFIG_CODE,
        f"The Alpaca feed configuration is invalid: {subject} is unset or not "
        "an accepted value. Fix it in the environment the server was started "
        "with (.env, passed with --env-file)."
        + (f" {accepted}." if accepted else ""),
    )


def _api_error_handler(request: Request, exc: Exception) -> Response:
    assert isinstance(exc, ApiError)
    return _envelope(exc.status_code, exc.code, _scrub(request, exc.message), exc.headers)


def _end_cash_session(app: FastAPI, cause: str) -> None:
    """End the in-memory Cash session, if any, at a lifespan edge. Never raises.

    No audit row and no notice: a process start or stop is not an operator's
    end, and at startup the runtime that delivers notices does not exist yet.
    The log line is the record. At startup there is normally nothing to end
    -- ``create_app`` built the holder empty -- so a line there means an app
    object re-entered its lifespan with a session still held.
    """
    holder = getattr(app.state, "cash_session", None)
    if not isinstance(holder, CashSessionHolder):
        return
    ended = holder.end()
    if ended is not None:
        logger.info(
            "cash session ended for %s at a lifespan edge",
            ended.account_number_masked,
            extra={
                "event": "cash_session_ended",
                "cause": cause,
                "account": ended.account_number_masked,
                "confirmed_at": ended.confirmed_at.isoformat(),
                "correlation_id": ended.correlation_id,
            },
        )


def _database_handler(request: Request, exc: Exception) -> Response:
    """A database failure says what to run, and keeps the SQL in the log.

    ``str(SQLAlchemyError)`` carries the statement and its bound parameters.
    Those are not credentials, but they are not something anyone asked to see
    in a browser either, and the useful half fits in one sentence.
    """
    logger.exception(
        "database failure answering %s",
        request.url.path,
        extra={
            "event": "api_database_failure",
            "rule": "the database is a stated condition, never a traceback",
            "path": request.url.path,
        },
    )
    return _envelope(503, "database_unavailable", _DATABASE_MESSAGE)


_VALIDATION_RULE: Final = (
    "rule 4: every request is validated server-side; a body, query or path "
    "that fails its schema is refused before any handler runs"
)


def _route_template(request: Request) -> str:
    """The matched route's template (``/api/calendar/manual/{event_id}``).

    The template, not the raw path: a path parameter is client input, and
    this is logged.
    """
    route = request.scope.get("route")
    template = getattr(route, "path", None)
    return template if isinstance(template, str) else "(unmatched route)"


#: What a ``loc`` segment becomes in the log when it is not a name the
#: route declared. With ``extra="forbid"`` an unknown key reaches ``loc``
#: exactly as the client sent it -- a credential-shaped key name, or a 1 MB
#: one, would otherwise be written verbatim (rule 6).
UNDECLARED_SEGMENT: Final = "<undeclared>"

#: The longest any client-reachable string in a refusal's log line may be.
#: Declared names and Pydantic's error types are far shorter; this bounds
#: whatever is not.
_LOGGED_TEXT_MAX: Final = 120

#: ``loc``'s first segment names where the error was: these are FastAPI's own.
_LOCATIONS: Final = frozenset({"body", "query", "path", "header", "cookie"})


def _capped(text: str) -> str:
    """``text``, truncated to :data:`_LOGGED_TEXT_MAX` characters."""
    if len(text) <= _LOGGED_TEXT_MAX:
        return text
    return text[: _LOGGED_TEXT_MAX - 3] + "..."


def _model_names(annotation: object, seen: set[type[BaseModel]], into: set[str]) -> None:
    """Every field name and string alias of each Pydantic model in ``annotation``.

    Walks ``list[Model]``, ``Model | None`` and ``Annotated[...]`` through
    their arguments, and each model's own fields, so a nested model's names
    count as declared too.
    """
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        if annotation in seen:
            return
        seen.add(annotation)
        for name, field in annotation.model_fields.items():
            into.add(name)
            if isinstance(field.alias, str):
                into.add(field.alias)
            if isinstance(field.validation_alias, str):
                into.add(field.validation_alias)
            _model_names(field.annotation, seen, into)
        return
    for argument in get_args(annotation):
        _model_names(argument, seen, into)


def _declared_names(request: Request) -> frozenset[str]:
    """The parameter and body-field names the matched route declares.

    Built from the route's own signature -- its path, query, header, cookie
    and body parameters, those of its dependencies, and the fields of any
    Pydantic body model -- never from the request.
    """
    route = request.scope.get("route")
    if not isinstance(route, APIRoute):
        return frozenset()
    names: set[str] = set()
    models: set[type[BaseModel]] = set()
    pending: list[Any] = [route.dependant]
    while pending:
        dependant = pending.pop()
        for param in (
            *dependant.path_params,
            *dependant.query_params,
            *dependant.header_params,
            *dependant.cookie_params,
            *dependant.body_params,
        ):
            names.add(param.name)
            names.add(param.alias)
            _model_names(param.field_info.annotation, models, names)
        pending.extend(dependant.dependencies)
    return frozenset(names)


def logged_location(loc: Sequence[object], declared: frozenset[str]) -> str:
    """``loc`` as the log may carry it: declared names and indices only.

    The first segment is kept if it is one of FastAPI's locations (``body``,
    ``query``, ...). Any segment that is an integer -- a list index or a JSON
    decode position -- is kept, and so is a name in ``declared``. Anything
    else is client-chosen and becomes :data:`UNDECLARED_SEGMENT`; so does a
    name over :data:`_LOGGED_TEXT_MAX`, declared or not.
    """
    parts: list[str] = []
    for index, part in enumerate(loc):
        if isinstance(part, int) and not isinstance(part, bool):
            parts.append(str(part))
        elif (
            isinstance(part, str)
            and len(part) <= _LOGGED_TEXT_MAX
            and (part in declared or (index == 0 and part in _LOCATIONS))
        ):
            parts.append(part)
        else:
            parts.append(UNDECLARED_SEGMENT)
    return ".".join(parts)


def _log_validation_refusal(request: Request, exc: RequestValidationError) -> None:
    """Rule 8 for a refusal FastAPI raised: the rule, where, and when -- never a value.

    Each error is logged by its location and Pydantic error type only; the
    ``input`` and ``msg`` are left out (a message can quote the input). A
    location carries only names the route declared (:func:`logged_location`):
    an unknown key's *name* is client input as much as its value is, so an
    ``extra_forbidden`` error is not listed, only counted. A body's ``title``
    is free text bound for Discord, so only its *length* is recorded. Every
    string is capped. The response body is built separately and unchanged.
    **Never raises**: a refusal must not become a 500 because its log line
    could not be built.
    """
    try:
        body = exc.body
        title = body.get("title") if isinstance(body, dict) else None
        declared = _declared_names(request)
        errors: list[dict[str, str]] = []
        extra_forbidden = 0
        for error in exc.errors():
            kind = _capped(str(error.get("type", "")))
            if kind == "extra_forbidden":
                extra_forbidden += 1
                continue
            errors.append(
                {"loc": logged_location(error.get("loc", ()), declared), "type": kind}
            )
        method = _capped(request.method)
        route = _capped(_route_template(request))
        logger.warning(
            "request refused by validation: %s %s",
            method,
            route,
            extra={
                "event": "api_request_refused",
                "rule": _VALIDATION_RULE,
                "method": method,
                "route": route,
                "errors": errors,
                "extra_forbidden": extra_forbidden,
                "title_length": len(title) if isinstance(title, str) else None,
                "at": datetime.now(timezone.utc).isoformat(),
                "correlation_id": str(uuid.uuid4()),
            },
        )
    except Exception:
        logger.exception(
            "a validation refusal could not be logged in full",
            extra={"event": "api_request_refused_unlogged", "rule": _VALIDATION_RULE},
        )


def _validation_handler(request: Request, exc: Exception) -> Response:
    """422, built from field locations and messages -- never from the input.

    ``exc.errors()`` carries the offending ``input`` alongside each error.
    Echoing it back is how a mistyped request that happened to contain a
    credential ends up quoted in a response. Every such refusal is logged
    (:func:`_log_validation_refusal`); the body is unchanged by that.
    """
    assert isinstance(exc, RequestValidationError)
    _log_validation_refusal(request, exc)
    detail = "; ".join(
        f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
        for error in exc.errors()
    )
    return _envelope(422, "invalid_request", detail or "the request did not validate")


def _http_handler(request: Request, exc: Exception) -> Response:
    assert isinstance(exc, StarletteHTTPException)
    code = _HTTP_CODES.get(exc.status_code, "http_error")
    return _envelope(exc.status_code, code, _scrub(request, str(exc.detail)))


def _unhandled_handler(request: Request, exc: Exception) -> Response:
    """A bug gets the envelope and nothing else.

    No exception type, no message, no traceback. All three go to the log,
    where rule 6 already governs what may appear; a body is a surface nobody
    audited.
    """
    logger.exception(
        "unhandled exception answering %s",
        request.url.path,
        extra={
            "event": "api_unhandled_exception",
            "path": request.url.path,
        },
    )
    return _envelope(
        500,
        "internal_error",
        "The request failed. The reason is in the server log.",
    )


# --------------------------------------------------------------------------
# Startup
# --------------------------------------------------------------------------


def _bootstrap_database(db_engine: Engine) -> None:
    """Seed the default rows. ``t0`` belongs to ``EngineRuntime.start``.

    ``seed`` is idempotent by design -- Settings is server-backed and
    re-seeding must never undo a change a human made -- so running it on every
    startup is the intended use.

    A failure here is logged and swallowed **deliberately**. The most likely
    cause is a database that has never been migrated, and the right outcome is
    a terminal that boots, answers ``/api/health``, and says 503 on the three
    routes that need a table. Raising instead would mean a missing Alembic run
    takes down the dev server for every page.
    """
    try:
        with Session(db_engine) as session:
            inserted = seed(session)
            session.commit()
        if inserted:
            logger.info(
                "seeded %d default rows",
                inserted,
                extra={"event": "db_seeded", "rows": inserted},
            )
    except SQLAlchemyError:
        logger.exception(
            "could not bootstrap the database; run `uv run alembic upgrade head`",
            extra={
                "event": "db_bootstrap_failed",
                "rule": (
                    "a missing migration degrades three routes, it does not "
                    "stop the process"
                ),
            },
        )


def _seed_risk_free_rate(app: FastAPI, db_engine: Engine) -> None:
    """Adopt the stored ``DGS3MO`` rate at startup. **Never raises.**

    The likely failure is the one ``_bootstrap_database`` names: a database
    not yet migrated to 0007, so ``fred_observation`` does not exist. That is
    not self-healing -- every daily FRED job would fetch and then fail at the
    upsert -- so the log names the migration rather than promising a refresh,
    and carries a scrubbed detail so "no such table" is visible in it.
    """
    try:
        seed_rate_source(lambda: Session(db_engine), app.state.registry.rates)
    except Exception as exc:
        try:
            detail = vendor_detail(str(exc), secrets=app.state.secret_values())
        except Exception:
            detail = "(the error could not be rendered)"
        logger.error(
            "the stored risk-free rate could not be read; derived greeks use the "
            "quoted 4.25 percent default (0.0422764153 continuous), labelled, and FRED "
            "refreshes cannot be stored until "
            "this is fixed -- if the database is not migrated, run "
            "`uv run alembic upgrade head`",
            extra={
                "event": "risk_free_rate_seed_failed",
                "rule": (
                    "an unreadable rate table degrades the greeks to the "
                    "labelled default, it does not stop the process"
                ),
                "error_type": type(exc).__name__,
                "detail": detail,
            },
        )


#: How the lifespan gets its vendor sockets. A factory rather than an object,
#: because the supervisor needs the :class:`EngineRuntime` the lifespan
#: builds, and a factory rather than a boolean because a test has to be able
#: to hand in a scripted connection and a wound clock.
SocketSupervisorFactory = Callable[
    [EngineRuntime, Fanout, ServiceRegistry], SocketSupervisor | None
]


def build_socket_supervisor(
    runtime: EngineRuntime, fanout: Fanout, registry: ServiceRegistry
) -> SocketSupervisor:
    """The shipped wiring: three Alpaca sockets, the Paper book, one fan-out.

    This is the composition itself, and the three lines of it are the three
    decisions:

    **The Paper book, always** (rule 5). Every cold start comes up in Paper,
    and a socket that read whichever account the UI happened to have selected
    would stream one book's positions under the other's name. Switching to
    Cash is an explicit, confirmed act and it does not happen here.

    **The fan-out's sinks, not a second hub.** One quote reaches every
    connected browser through the one :class:`Fanout` this app owns; a second
    would let two tabs disagree about a price.

    **The runtime as the activity recorder.** The sockets report their
    messages, opens and closes straight into rule 9's watchdog, per socket.
    Nothing in this call can halt or resume anything -- the supervisor's whole
    authority over the switch is to say which feeds it is holding open.
    """
    return SocketSupervisor(
        runtime=runtime,
        broker=lambda: registry.broker(AccountMode.PAPER),
        on_quote=quote_sink(fanout),
        on_update=trade_update_sink(fanout),
    )


def no_socket_supervisor(
    runtime: EngineRuntime, fanout: Fanout, registry: ServiceRegistry
) -> None:
    """No vendor sockets at all. What a route test's app is built with.

    Explicit rather than a flag, and explicit rather than relying on the
    environment: a fixture that opens a websocket to Alpaca whenever the
    developer happens to have exported their keys is not a fixture. Route
    suites take this; the composition root has its own suite.
    """
    return None



# --------------------------------------------------------------------------
# The context jobs' services (Phase 3 step 4 wiring)
# --------------------------------------------------------------------------

#: What the context jobs call on Alpaca and on Finnhub. Checked by name at
#: boot, because the registry's provider is typed as ``MarketDataProvider``
#: (which declares none of them) and a test registry's double may offer none.
_ALPACA_CONTEXT_METHODS: Final = ("news", "active_equities", "has_standard_root", "adv_daily_bars")
_FINNHUB_NEWS_METHODS: Final = ("company_news", "market_news", "ipo_date")
#: What the step 7 calendar jobs call, checked the same way.
_FINNHUB_CALENDAR_METHODS: Final = ("earnings_calendar", "ipo_calendar")
#: What the step 9 ``analyst_consensus`` job calls, checked the same way.
_FINNHUB_RECOMMENDATION_METHODS: Final = ("recommendations",)
_DIVIDEND_METHODS: Final = ("cash_dividends",)
#: What the composite's price jobs call (step 8, U5; ``option_snapshots`` for U6).
_MACRO_PRICES_METHODS: Final = ("stock_bars", "option_snapshots")
_MACRO_PRICES_SOURCE_RULE: Final = (
    "composite_prices reads daily bars, option snapshots and the historical "
    "feed's name off the one market-data provider (C13); a provider lacking "
    "any of them is no source, and the job skips its prices part"
)
_RELEASE_DATES_METHODS: Final = ("release_dates",)
_VINTAGE_METHODS: Final = ("vintage_window",)


def _offers(service: object, methods: Sequence[str]) -> bool:
    return all(callable(getattr(service, name, None)) for name in methods)


def _alpaca_context_source(registry: ServiceRegistry) -> AlpacaContextSource | None:
    """The registry's one market-data provider, as the context jobs use it -- or ``None``.

    The same instance the routes use, so the ``data.alpaca.markets`` budget is
    counted once. **Never raises**: missing paper keys make the Alpaca news,
    asset-directory and tradeability jobs skip, never stop the app. Logged by
    class name only (rule 6).
    """
    try:
        provider = registry.provider
    except Exception as exc:
        logger.warning(
            "Alpaca market data is unavailable to the context jobs; the Alpaca "
            "news, asset-directory, tradeability and composite-prices jobs will skip",
            extra={
                "event": "context_alpaca_unavailable",
                "error_type": type(exc).__name__,
                "variables": [ALPACA_PAPER_KEY_ENV, ALPACA_PAPER_SECRET_ENV],
            },
        )
        return None
    if not _offers(provider, _ALPACA_CONTEXT_METHODS):
        logger.info(
            "the market-data provider offers no news or asset list; the Alpaca "
            "news, asset-directory, tradeability and composite-prices jobs will skip",
            extra={
                "event": "context_alpaca_unavailable",
                "provider": type(provider).__name__,
            },
        )
        return None
    return cast(AlpacaContextSource, provider)


def _finnhub_news_source(registry: ServiceRegistry) -> FinnhubNewsSource | None:
    """The registry's one Finnhub client, as the news jobs use it -- or ``None``.

    The same instance the market-cap column reads, so the Finnhub budget is
    counted once. Without ``FINNHUB_API_KEY`` the registry holds an
    ``UnavailableFundamentals`` instead, which offers no news: the watch tier
    and market-news jobs skip, and tradeability fails a partial ADV window
    closed (no IPO date source, owner decision Q12). Never raises.
    """
    try:
        fundamentals = registry.fundamentals
    except Exception as exc:
        logger.warning(
            "Finnhub is unavailable to the news jobs",
            extra={"event": "context_finnhub_unavailable", "error_type": type(exc).__name__},
        )
        return None
    if not _offers(fundamentals, _FINNHUB_NEWS_METHODS):
        logger.warning(
            "Finnhub is unavailable to the news jobs (is FINNHUB_API_KEY set?): "
            "the watch tier and market news will skip, and a partial ADV "
            "window fails closed with no IPO date",
            extra={
                "event": "context_finnhub_unavailable",
                "provider": type(fundamentals).__name__,
                "variable": "FINNHUB_API_KEY",
            },
        )
        return None
    return cast(FinnhubNewsSource, fundamentals)


def _finnhub_calendar_source(registry: ServiceRegistry) -> FinnhubCalendarSource | None:
    """The registry's one Finnhub client, as the calendar jobs use it -- or ``None``.

    The same instance :func:`_finnhub_news_source` hands the news jobs, so
    ``finnhub.io``'s 60/min is counted once. Without ``FINNHUB_API_KEY`` the
    registry holds ``UnavailableFundamentals``, which offers no calendar, and
    the earnings and IPO jobs skip. Never raises; that case was already
    logged by :func:`_finnhub_news_source`.
    """
    try:
        fundamentals = registry.fundamentals
    except Exception:
        return None
    if not _offers(fundamentals, _FINNHUB_CALENDAR_METHODS):
        return None
    return cast(FinnhubCalendarSource, fundamentals)


def _finnhub_recommendation_source(registry: ServiceRegistry) -> RecommendationSource | None:
    """The registry's one Finnhub client, as the consensus job uses it -- or ``None``.

    Step 9, S13. The same instance :func:`_finnhub_news_source` and
    :func:`_finnhub_calendar_source` hand their jobs, so ``finnhub.io``'s
    60/min is counted once. Without ``FINNHUB_API_KEY`` the registry holds
    ``UnavailableFundamentals``, which offers no recommendations, and the
    ``analyst_consensus`` job skips. Never raises; that case was already
    logged by :func:`_finnhub_news_source`.
    """
    try:
        fundamentals = registry.fundamentals
    except Exception:
        return None
    if not _offers(fundamentals, _FINNHUB_RECOMMENDATION_METHODS):
        return None
    return cast(RecommendationSource, fundamentals)


def _dividend_source(provider: AlpacaContextSource | None) -> CashDividendSource | None:
    """The market-data provider's corporate-actions read, for the dividends job -- or ``None``.

    The same provider object the other Alpaca jobs hold, so ``data.``'s
    bucket is counted once. Market data, never the broker.
    """
    if provider is None or not _offers(provider, _DIVIDEND_METHODS):
        return None
    return cast(CashDividendSource, provider)


def _macro_prices_source(provider: AlpacaContextSource | None) -> MacroPricesSource | None:
    """The market-data provider as the composite's price jobs read it -- or ``None``.

    The same provider object the other Alpaca jobs hold, so ``data.``'s bucket
    is counted once: daily bars, the configured historical feed's name
    (``feeds.stock_historical``, read from the provider, never the
    environment) and option snapshots. Market data, never the broker.
    ``None`` -- without the paper keys, or from a provider lacking any of
    those (logged once, as ``composite_prices_source_unusable``) -- makes
    ``composite_prices`` skip its prices part and still run ``fred_macro``'s
    fetch.
    """
    if provider is None:
        return None
    missing = [name for name in _MACRO_PRICES_METHODS if not _offers(provider, (name,))]
    feeds = getattr(provider, "feeds", None)
    if getattr(feeds, "stock_historical", None) is None:
        missing.append("feeds.stock_historical")
    if missing:
        # A provider is configured, so this is not the paper keys: say what
        # it lacks (attribute names only -- never a key, never a URL).
        logger.warning(
            "the market-data provider cannot serve the composite's daily bars; "
            "composite_prices will skip its prices part",
            extra={
                "event": "composite_prices_source_unusable",
                "rule": _MACRO_PRICES_SOURCE_RULE,
                "provider_type": type(provider).__name__,
                "missing": missing,
            },
        )
        return None
    return cast(MacroPricesSource, provider)


if TYPE_CHECKING:
    # Type-only: mypy's proof that the production provider satisfies the
    # protocol the ``cast`` above names, which the cast alone would hide.
    from corollary.data.providers.alpaca import AlpacaProvider

    def _alpaca_is_a_macro_prices_source(provider: AlpacaProvider) -> MacroPricesSource:
        return provider


def _release_dates_source(fred: object | None) -> ReleaseDatesSource | None:
    """FRED's release calendar, for the releases job -- the one ``FredProvider``, or ``None``."""
    if fred is None or not _offers(fred, _RELEASE_DATES_METHODS):
        return None
    return cast(ReleaseDatesSource, fred)


def _vintage_source(fred: object | None) -> VintageSource | None:
    """FRED's vintages, for ``econ_first_prints`` (spec R8) -- the one ``FredProvider``, or ``None``.

    The same object as :attr:`ContextServices.fred`, so the FRED bucket is
    counted once (decision 15).
    """
    if fred is None or not _offers(fred, _VINTAGE_METHODS):
        return None
    return cast(VintageSource, fred)


def _cusip_source(provider: AlpacaContextSource | None) -> CusipResolver | None:
    """The market-data provider's CUSIP lookup, for the ``spdr_holdings`` job -- or ``None``.

    The same provider object the other Alpaca jobs hold, so its budgets are
    counted once. Reference-data reads only: assets on ``paper-api.``, and
    ``name_change`` corporate actions on the data host; never the broker.
    """
    if provider is None or not _offers(provider, ("asset_by_cusip",)):
        return None
    return cast(CusipResolver, provider)


#: How often the lifespan hands the context jobs' queued notices to the
#: runtime. The only producer is the weekly ``spdr_holdings`` job, so a
#: second's latency costs nothing, and polling keeps every awaitable out of
#: the outbox a job holds (a waiting future would hang the drainer's task --
#: and through it the runtime -- off an object the isolation walk follows).
CONTEXT_NOTICE_INTERVAL_SECONDS: Final = 1.0


def flush_context_notices(notices: ContextNotices, runtime: EngineRuntime | None) -> int:
    """Hand every queued context notice to the one notification path. **Never raises.**

    Each becomes an :class:`~corollary.engine.runtime.OperatorNotice` for
    :func:`~corollary.api.operator.deliver_notice`, which calls
    ``EngineRuntime.notify_operator_action`` -- the same ``_channels_for``
    routing gate and the same fan-out (bell row and Discord) as every other
    notice, decision 14's one path. A missing runtime is a log line there.
    Returns how many were handed on.
    """
    handed = 0
    for queued in notices.drain():
        try:
            deliver_notice(
                runtime,
                OperatorNotice(
                    event=queued.event,
                    severity=queued.severity,
                    title=queued.title,
                    body=queued.body,
                    at=queued.at,
                    correlation_id=queued.correlation_id,
                    account=queued.account,
                ),
            )
            handed += 1
        except Exception as exc:
            logger.error(
                "a context notice could not be handed to the runtime",
                extra={
                    "event": "context_notice_not_delivered",
                    "notification_event": queued.event,
                    "correlation_id": queued.correlation_id,
                    "error_type": type(exc).__name__,
                },
            )
    return handed


async def deliver_context_notices(
    notices: ContextNotices,
    runtime: EngineRuntime | None,
    *,
    interval: float = CONTEXT_NOTICE_INTERVAL_SECONDS,
) -> None:
    """The lifespan's loop over :func:`flush_context_notices`, until cancelled.

    Owned by the lifespan and never handed to a job: it holds the runtime,
    which is exactly what :class:`ContextServices` must not reach.
    """
    while True:
        await asyncio.sleep(interval)
        flush_context_notices(notices, runtime)


def _context_services(
    app: FastAPI, sessions: ContextSessions, notices: ContextNotices
) -> ContextServices:
    """Everything the context jobs are built from, out of this app's own state.

    **Shared, never copied:** the asset directory is ``app.state.asset_directory``
    and the position underlyings are read from ``app.state.position_underlyings``,
    so what a news route reports is what the jobs used. One ``NewsStore`` per
    app -- its lock is what serialises every news write. ``sessions`` is the
    lifespan's :class:`ContextSessions`, which shutdown drains.

    **Nothing here can reach a broker or the registry** (rule 1 stays
    structural, unit 4B2 audit): the watch universe's positions arrive as
    :class:`HeldPositionUnderlyings`, an in-memory read of the holder. The
    paper-account read that fills the holder is :func:`_position_refresher`'s,
    which the lifespan owns and no job holds. The vendors handed over are the
    registry's *providers*, never the registry. Every vendor that is not
    configured is ``None``, and its jobs skip.
    """
    registry: ServiceRegistry = app.state.registry
    holder: AssetDirectoryHolder = app.state.asset_directory
    alpaca = _alpaca_context_source(registry)
    positions = HeldPositionUnderlyings(app.state.position_underlyings)
    # The rules tier's name book reads the same watch universe the watch
    # tier polls -- the same markets, positions, sessions and seed -- and the
    # funds off the curated universe's ``fund`` flag (unit 5.2).
    books = news_name_books(
        markets=UNIVERSE_SYMBOLS,
        position_underlyings=positions,
        session_factory=sessions,
        seed_loader=app.state.spdr_seed_loader,
        assets=holder,
        funds=UNIVERSE_FUND_SYMBOLS,
    )
    # ``None`` when FRED_API_KEY is unset -- said once, inside.
    fred = registry.fred_provider()
    return ContextServices(
        session_factory=sessions,
        fred=fred,
        rates=registry.rates,
        assets=holder,
        news_store=NewsStore(session_factory=sessions, assets=holder, books=books),
        alpaca=alpaca,
        finnhub=_finnhub_news_source(registry),
        # ``None`` when MASSIVE_API_KEY is unset -- said once, inside.
        massive=registry.massive_provider(),
        markets=UNIVERSE_SYMBOLS,
        funds=UNIVERSE_FUND_SYMBOLS,
        position_underlyings=positions,
        # The confirmed Cash book's underlyings, for the earnings and
        # dividends scope only -- a holder read gated on the Cash session on
        # every read (rule 5). The Cash read that fills the holder is
        # :func:`_cash_position_refresher`'s, which no job holds.
        cash_underlyings=HeldCashUnderlyings(
            holder=app.state.cash_positions,
            session=CashSessionReader(app.state.cash_session),
        ),
        seed_loader=app.state.spdr_seed_loader,
        # ``None`` when SEC_USER_AGENT is unset -- said once, inside -- and
        # the ``spdr_holdings`` job skips.
        sec=registry.sec_provider(),
        cusips=_cusip_source(alpaca),
        # OpenFIGI for the ISIN-only N-PORT lines (spec Q17); keyless when
        # OPENFIGI_API_KEY is unset. Closed by ``registry.aclose()``.
        openfigi=registry.openfigi_provider(),
        # The outbox the lifespan drains into the runtime's notification
        # path; the jobs hold only this, never the runtime (decision 1).
        notices=notices,
        # The step 7 calendar jobs: the same Finnhub, Alpaca and FRED
        # instances as above, so every host's budget is counted once. Each is
        # ``None`` when its vendor is unconfigured, and its job skips.
        finnhub_calendar=_finnhub_calendar_source(registry),
        dividends=_dividend_source(alpaca),
        # Step 8, U5: the composite's daily bars (and U6's option snapshots),
        # off the same provider; ``None`` without the paper keys, and the
        # ``composite_prices`` job skips its prices part.
        macro_prices=_macro_prices_source(alpaca),
        fred_releases=_release_dates_source(fred),
        fred_vintages=_vintage_source(fred),
        # Step 9, U4: the keyless StockTwits stream, ``None`` from a registry
        # built without it (every test's), and the job then skips. Closed by
        # ``registry.aclose()``. The unknown-symbol holder is the one the
        # social route reads (``app.state.social_unknown_symbols``).
        stocktwits=registry.stocktwits_provider(),
        social_unknown=app.state.social_unknown_symbols,
        # Step 9, U8: the consensus job's ``/stock/recommendation``, off the
        # same Finnhub instance as the news and calendar jobs; ``None``
        # without FINNHUB_API_KEY, and the job skips. The refusal holder is the
        # one the consensus route reads (``app.state.consensus_refusal``).
        finnhub_recommendations=_finnhub_recommendation_source(registry),
        consensus_refusal=app.state.consensus_refusal,
    )


def _position_refresher(app: FastAPI) -> PaperPositionsRefresher:
    """The one reader of the paper positions, into ``app.state.position_underlyings``.

    The lambda closes over the registry -- which is why this object is the
    lifespan's and is never put in :class:`ContextServices`. ``PAPER`` is a
    literal here on purpose: rule 5, and a news cycle never reads Cash.
    """
    registry: ServiceRegistry = app.state.registry
    return PaperPositionsRefresher(
        broker=lambda: registry.broker(AccountMode.PAPER),
        holder=app.state.position_underlyings,
    )


def _cash_position_refresher(app: FastAPI, scheduler: Scheduler) -> CashPositionsRefresher:
    """The one reader of the Cash positions, into ``app.state.cash_positions``.

    Holds the registry -- which is why this object is the lifespan's and is
    never put in :class:`ContextServices`. It reads only while a confirmed
    Cash session is active (``confirmed_cash_broker``, checked per read) and
    clears the holder whenever one is not (rule 5).

    Handed a :class:`JobWake` bound to :data:`CASH_SESSION_WAKE_JOBS` -- the
    earnings and dividends jobs -- and **not** ``scheduler``, which is read
    here only to build that wake (cash-session unit 2b).
    """
    return CashPositionsRefresher(
        registry=app.state.registry,
        session=CashSessionReader(app.state.cash_session),
        holder=app.state.cash_positions,
        wake=scheduler.waker(CASH_SESSION_WAKE_JOBS),
    )


def create_app(
    *,
    registry: ServiceRegistry | None = None,
    db_engine: Engine | None = None,
    secrets: Sequence[str] | None = None,
    streams: SocketSupervisorFactory = no_socket_supervisor,
    discord: bool = False,
    scheduler: SchedulerFactory = no_scheduler,
    ledger: bool = False,
) -> FastAPI:
    """Build the application.

    Every argument exists so a test can supply its own: a registry holding a
    fake ``BrokerAccount``, a SQLite file under ``tmp_path``, and a known
    secret to prove redaction. Left to their defaults, the registry is built
    from the process environment and the engine is the process-wide one.

    ``secrets`` overrides which values are scrubbed out of error bodies. The
    default reads :data:`SECRET_ENV_VARS` from the environment on every
    failure.

    ``streams`` decides which vendor sockets the lifespan runs, and it
    **defaults to none**. The shipped app opts in --
    ``app = create_app(streams=build_socket_supervisor)`` at the bottom of
    this module -- so production behaviour is unchanged and every other caller
    is safe by construction rather than by timing.

    It was the other way round, and the safety of the fifteen test apps built
    from this rested on three coincidences: the supervisor's loop sleeps
    before its first tick, no test holds a lifespan open for five seconds, and
    no ``tests/conftest.py`` scrubs the environment. Break any one of them --
    ``pytest --pdb`` sitting at a breakpoint is enough -- and a test run reads
    the real paper credentials out of ``os.environ`` and opens
    ``wss://paper-api.alpaca.markets/stream``. Alpaca permits **one** trading
    stream per account, so a suite run during market hours would take the slot
    from the running engine, whose client then records a close and halts
    itself correctly, caused by a test.

    ``discord`` decides whether notifications routed to Discord are
    **posted**, and it defaults to no for the same reason ``streams`` does:
    the webhook URL is in the developer's environment, and a test app -- or a
    ``--reload`` loop halting on every save -- must not page the owner's
    channel by forgetting an argument. Off does not mean silent: the Discord
    sink is still installed, disabled, and records a ``dropped``
    ``notification_delivery`` row naming why for every alert routed to it, so
    "routed to Discord" and "never sent" are both on the record. The bell's
    database sink is installed either way.

    ``scheduler`` decides which context jobs the lifespan runs (Phase 3
    decision 1), and it **defaults to none** for the reason ``streams`` does:
    the jobs call Finnhub, FRED, Massive and StockTwits with keys from the
    developer's environment, and a test app must not do that by forgetting an
    argument. Both shipped apps opt in. The factory is handed a
    :class:`ContextServices` and the redaction callable -- never the
    :class:`EngineRuntime` -- so no job can reach rule 9's switch.

    ``ledger`` decides whether the lifespan runs :class:`LedgerIngester`, the
    only thing that fills the tables Activity reads. It **defaults to no** for
    the same reason: a test app must not read the developer's paper account
    and write what it finds. Every shipped app opts in.
    """

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # Rule 5: a lifespan is a start, even on an app object that has run
        # one before, so no Cash session may carry into it. ``create_app``
        # builds the holder empty; this covers re-entry (audit L4).
        _end_cash_session(app, "lifespan_startup")
        if getattr(app.state, "registry", None) is None:
            app.state.registry = ServiceRegistry.from_env()
        if getattr(app.state, "db_engine", None) is None:
            app.state.db_engine = get_engine()
        _bootstrap_database(app.state.db_engine)
        # Design spec decision 1: one process. The engine runtime is a member
        # of this app rather than a service beside it, so rule 9's switch runs
        # wherever the API runs and there is one answer to "is it halted".
        # ``start`` writes ``t0`` on the first ever start and never touches
        # ``halted``; ``supervise`` puts the watchdog on its own task.
        #
        # The watchdog's producers are the three vendor sockets, started
        # below: every message, stream open and stream close they see is
        # recorded against it per socket. An app built with
        # ``streams=no_socket_supervisor`` -- which is the default, and what
        # every route test takes -- has none of them, so its watchdog ticks,
        # evaluates and finds nothing. That is rule 9 with nothing to judge,
        # not rule 9 disarmed: the conditions are the same code either way.
        db_engine = app.state.db_engine
        # The SPDR seed is the accepted N-PORT snapshot in *this* database
        # (unit 4SEC-B2). An app built without an engine learns it here; a
        # test's own loader (any other callable) is left alone.
        seed_loader = app.state.spdr_seed_loader
        if isinstance(seed_loader, DatabaseSeedLoader) and not seed_loader.bound:
            seed_loader.bind(functools.partial(Session, db_engine))
        # Decision 19: the risk-free rate derived greeks are solved at starts
        # as the latest stored FRED DGS3MO observation, or the labelled
        # default when none was ever stored. One indexed read. A failure here
        # is stated and leaves the default in place; it never stops the app.
        _seed_risk_free_rate(app, db_engine)
        # Rule 9's voice (Phase 3 decision 14): a log line, the bell's row,
        # and the Discord webhook, fanned out so no one sink can silence the
        # others. The URL is read from the process environment -- never from
        # `.env`, which the launcher loads -- and handed to the one class that
        # uses it. The runtime separately reads it for *presence* only.
        # Started before the watchdog, so the first halt it could raise finds
        # a running delivery task.
        #
        # Discord is optional; the engine is not. Construction is guarded as
        # well as ``start()``: the sink already treats a malformed or
        # non-https URL as unavailable without raising, and this catches
        # whatever else a constructor might raise, so no setting of an
        # optional channel can abort the lifespan that carries rule 9. The
        # fallback is a disabled sink with no URL -- it still records a
        # ``dropped`` row naming why for every alert routed to Discord.
        try:
            discord_sink = DiscordNotifier(
                webhook_url=os.environ.get(DISCORD_WEBHOOK_ENV),
                session_factory=lambda: Session(db_engine),
                disabled_reason=(
                    None
                    if discord
                    else (
                        "this app was built without Discord delivery "
                        "(create_app(discord=False), e.g. dev_app)"
                    )
                ),
            )
        except Exception as exc:
            # Class name only: the message may quote the URL (rule 6).
            logger.error(
                "the Discord sink could not be built; alerts routed there "
                "will be recorded as dropped",
                extra={
                    "event": "notification_discord_not_built",
                    "variable": DISCORD_WEBHOOK_ENV,
                    "error_type": type(exc).__name__,
                },
            )
            discord_sink = DiscordNotifier(
                webhook_url=None,
                session_factory=lambda: Session(db_engine),
                disabled_reason=(
                    f"the Discord sink could not be built ({type(exc).__name__}); "
                    f"check {DISCORD_WEBHOOK_ENV}"
                ),
            )
        try:
            discord_sink.start()
        except Exception as exc:
            # Stated, never fatal: the sink then records every alert routed
            # to it as dropped, which is the trace this failure leaves.
            logger.error(
                "the Discord delivery task did not start; alerts routed there "
                "will be recorded as dropped",
                extra={
                    "event": "notification_discord_not_started",
                    "error_type": type(exc).__name__,
                },
            )
        runtime = EngineRuntime(
            session_factory=lambda: Session(db_engine),
            notifier=FanoutNotifier(
                [
                    LoggingNotifier(),
                    DbNotifier(session_factory=lambda: Session(db_engine)),
                    discord_sink,
                ]
            ),
        )
        app.state.engine_runtime = runtime
        runtime.start()
        runtime.supervise()
        # Rule 9's producers. Started after the watchdog is already
        # supervising, so the first socket to open reports into a running
        # switch rather than into one that starts a moment later.
        #
        # A failure here is stated, never fatal -- the same standing the
        # database bootstrap has, for the same reason: `corollary.api:app`
        # must never stop answering `GET /api/health`, and a vendor socket
        # that cannot be built is not a reason for the terminal to be offline.
        supervisor: SocketSupervisor | None = None
        try:
            supervisor = streams(runtime, app.state.fanout, app.state.registry)
            if supervisor is not None:
                supervisor.start()
        except Exception:
            logger.exception(
                "the vendor sockets did not start; the app keeps serving",
                extra={
                    "event": "sockets_not_started",
                    "rule": (
                        "a vendor socket that cannot start leaves the API "
                        "answering; rule 9 then halts on the silence"
                    ),
                },
            )
            supervisor = None
        app.state.socket_supervisor = supervisor
        # The context jobs (Phase 3 decision 1). Built from ContextServices,
        # which has no runtime in it: news, calendar and macro feeds are not
        # rule 9 producers, and a job cannot feed a switch it was never
        # handed. Stated-never-fatal like the sockets above -- and never a
        # halt either, since a feed that cannot be scheduled is a stale page,
        # not a lost connection.
        #
        # ``no_scheduler`` -- every route test's app -- needs no services, and
        # building them would construct vendor clients for an app that runs
        # no jobs, so it is handed none.
        #
        # The paper-positions refresher runs beside it, only when it does
        # (nothing else reads the holder's positions but the watch route,
        # which says "never read"): owned here, never handed to a job, and
        # handed no runtime either -- it calls ``positions()`` and
        # ``holder.replace`` and nothing else, and catches its own failures.
        context_scheduler: Scheduler | None = None
        context_sessions = ContextSessions(db_engine)
        context_notices = ContextNotices()
        app.state.context_notices = context_notices
        notice_task: asyncio.Task[None] | None = None
        refresher: PaperPositionsRefresher | None = None
        # Its Cash twin, beside it and on the same terms: started only with
        # the scheduler (the calendar jobs are its only readers), reading
        # nothing until a Cash session is confirmed.
        cash_refresher: CashPositionsRefresher | None = None
        try:
            if scheduler is not no_scheduler:
                services = _context_services(app, context_sessions, context_notices)
                context_scheduler = scheduler(services, app.state.secret_values)
            if context_scheduler is not None:
                refresher = _position_refresher(app)
                refresher.start()
                cash_refresher = _cash_position_refresher(app, context_scheduler)
                cash_refresher.start()
                notice_task = asyncio.create_task(
                    deliver_context_notices(context_notices, runtime)
                )
                context_scheduler.start()
                # The manual sentiment audit (``routes/sentiment.py``) runs on
                # these same services, so its notices reach the drain above.
                # Published only once the scheduler is running: without the
                # drain, a run's transition notices would wait for shutdown.
                app.state.context_services = services
        except Exception as exc:
            logger.error(
                "the context scheduler did not start; the app keeps serving "
                "and every context feed will read stale",
                extra={
                    "event": "context_scheduler_not_started",
                    "rule": (
                        "a context scheduler that cannot start leaves the API "
                        "answering and the engine's halt state untouched"
                    ),
                    "error_type": type(exc).__name__,
                },
            )
            context_scheduler = None
            app.state.context_services = None
        app.state.scheduler = context_scheduler
        app.state.position_refresher = refresher
        app.state.cash_position_refresher = cash_refresher
        # Not a context job, because it holds a broker. Handed no runtime, so a
        # pass that fails can leave the Activity page behind and nothing else.
        ledger_ingester: LedgerIngester | None = None
        if ledger:
            ledger_ingester = LedgerIngester(
                registry=app.state.registry,
                engine=db_engine,
                cash=CashSessionReader(app.state.cash_session),
                secrets=app.state.secret_values,
            )
            ledger_ingester.start()
        app.state.ledger_ingester = ledger_ingester
        try:
            yield
        finally:
            # Cash off before anything else stops: nothing reads Cash past
            # this lifespan, and the next one starts in Paper (rule 5).
            _end_cash_session(app, "lifespan_shutdown")
            # The context jobs first: they write through the database and,
            # from later steps, the registry's providers, both closed below.
            # ``aclose`` never raises -- a job task that died was logged when
            # it died -- so it cannot skip the steps after it, and the rule 9
            # alerts still queued in the Discord sink keep their grace period.
            if refresher is not None:
                await refresher.aclose()
            if cash_refresher is not None:
                # Stops the loop and clears the holder: the session ended above.
                await cash_refresher.aclose()
            if ledger_ingester is not None:
                # Waits for a write already on its worker thread.
                await ledger_ingester.aclose()
            if context_scheduler is not None:
                # No new manual run from here on: the route refuses without
                # context services, so none can start while the jobs stop.
                app.state.context_services = None
                await context_scheduler.aclose()
                # A manual audit run in flight is stopped like the audit job,
                # bound included (owner decision Q26): the runner waits for its
                # worker step and closes its row ``failed`` on the cancel. Still
                # running after ``AUDIT_SHUTDOWN_GRACE``, it is cancelled again
                # and logged, and its row is left as the abandoned step leaves
                # it -- ``running``, as is one whose commit the runner never
                # saw, for the next run to close as abandoned past
                # ``ABANDONED_RUN_AFTER``. If the step had just ended and the
                # runner is writing the failure, that write is waited for
                # (``await_cancelled_audit``).
                manual: asyncio.Task[object] | None = app.state.sentiment_audit_task
                if manual is not None and not manual.done():
                    manual.cancel()
                    with contextlib.suppress(asyncio.CancelledError, Exception):
                        await await_cancelled_audit(manual, job="sentiment_audit_manual")
                # A job task cancelled mid-``to_thread`` leaves its worker
                # thread running; wait (bounded) for its session to close, so
                # no commit lands after this lifespan has returned. Never
                # raises, so the rule 9 alerts below keep their grace.
                await context_sessions.drain()
            # Then the notices those jobs queued: the loop stops, and one
            # last flush hands on anything a job put before it finished --
            # while the runtime and the Discord sink are still open.
            if notice_task is not None:
                notice_task.cancel()
                # Suppress any exception, not only the cancellation: a drain
                # task that had died would otherwise re-raise here and skip
                # the final flush, the sockets and runtime.aclose() -- rule 9's
                # shutdown order must not rest on the drain never failing.
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await notice_task
            flush_context_notices(context_notices, runtime)
            # Then the sockets, ahead of the runtime: they report into the
            # watchdog, and a socket
            # still reading while the supervisor it reports to is gone is a
            # message recorded against a switch nobody is watching.
            if supervisor is not None:
                await supervisor.aclose()
            await runtime.aclose()
            # After the runtime, which is what emits: nothing can enqueue a
            # new alert once the watchdog has stopped, and whatever is still
            # queued gets a bounded grace and then a `dropped` row.
            await discord_sink.aclose()
            await app.state.registry.aclose()

    app = FastAPI(
        title="Corollary",
        summary="Single-user equity options trading terminal.",
        lifespan=lifespan,
    )
    app.state.registry = registry
    app.state.db_engine = db_engine
    # Which socket wiring this app was built with, recorded so that the
    # *shipped* choice is assertable without starting a socket. The default
    # is the safe one, which means the production opt-in is the line that can
    # go missing -- and an app serving every route with rule 9's producers
    # quietly absent is exactly the failure this records.
    app.state.socket_factory = streams
    # Recorded for the same reason: the shipped opt-in to posting on Discord
    # is the line that can go missing, and a rule 9 alert that quietly stops
    # reaching the phone is exactly what the delivery table exists to catch.
    app.state.discord_delivery = discord
    # And for the same reason again: the shipped opt-in to the context jobs
    # is the line that can go missing, and a page whose every feed reads
    # *stale* because nothing ever polled it is the failure this records.
    app.state.scheduler_factory = scheduler
    # The same again: this one did go missing, and Activity stayed empty.
    app.state.ledger = ledger
    app.state.ledger_ingester = None
    # Replaced in the lifespan; ``None`` until then, and ``None`` there too
    # when the app was built with no scheduler or it could not start. A later
    # step's routes read ``status()`` off it for *stale since HH:MM ET*.
    app.state.scheduler = None
    # The ContextServices the lifespan builds, published once its scheduler
    # runs -- what ``POST /api/settings/sentiment/audit`` starts a run on --
    # and that run's task. ``None`` until then, and with no scheduler.
    app.state.context_services = None
    app.state.sentiment_audit_task = None
    # Replaced in the lifespan. Present so that a route reading it outside a
    # running app gets ``None`` rather than an AttributeError from Starlette's
    # State, which is a confusing way to learn the app was never started.
    app.state.engine_runtime = None
    # Replaced in the lifespan, for the same reason, and ``None`` there too
    # when the app was built with no sockets or when they could not start.
    app.state.socket_supervisor = None
    # One fan-out per app, built here rather than in the lifespan so that it
    # exists for an app nobody started -- and per app rather than per module,
    # so two tests cannot share one hub. It is the single place a quote
    # reaches every connected browser: a second one would let two clients
    # disagree about a price, which is the invariant CLAUDE.md protects on the
    # frontend's ``underlyings`` map. The vendor sockets publish into it;
    # ``api/routes/ws.py`` reads it and nothing else writes.
    app.state.fanout = Fanout()
    # Read per request rather than captured at startup, so a key added to the
    # environment of a reloaded process is redacted from the first response
    # after it, not from the next restart.
    app.state.secret_values = (
        secret_env_values if secrets is None else (lambda: tuple(secrets))
    )
    # Phase 3 step 4's news state. The news routes *read* these and never
    # fetch: the asset list is refreshed daily by the scheduler (and is
    # ``None`` until its first success, which the watch routes refuse on
    # with a 503 rather than accept an unvalidated ticker), and the position
    # underlyings are replaced by the news cycle after it reads positions --
    # so no news route depends on a broker. The seed loader serves the latest
    # accepted N-PORT snapshot from the database (bound in the lifespan when
    # the engine is not known yet), and is a callable so a test can supply a
    # seed directly.
    app.state.asset_directory = AssetDirectoryHolder()
    app.state.position_underlyings = PositionUnderlyings()
    # Step 9: the symbols StockTwits answered 404 for. The social job adds to
    # it and the social route reads it (S1); empty until the job runs.
    app.state.social_unknown_symbols = SocialUnknownSymbols()
    # Step 9, U9: the latest Finnhub 401/403 refusal on /stock/recommendation.
    # The consensus job records/clears it and the consensus route reads it.
    app.state.consensus_refusal = ConsensusRefusal()
    # Rule 5: a fresh app -- a cold start -- has no Cash session. The holder
    # is in memory only and nothing restores it; see corollary.engine.cash_session.
    app.state.cash_session = CashSessionHolder()
    # The Cash book's underlyings for the calendar scope (unit 2): empty, and
    # filled only by the lifespan's Cash refresher while a session is active.
    app.state.cash_positions = CashPositionUnderlyings()
    app.state.spdr_seed_loader = DatabaseSeedLoader(
        None if db_engine is None else functools.partial(Session, db_engine)
    )

    for exception, status_code, code in _VENDOR_FAILURES:
        app.add_exception_handler(exception, _vendor_handler(status_code, code))
    app.add_exception_handler(FeedConfigError, _feed_config_handler)
    app.add_exception_handler(ApiError, _api_error_handler)
    app.add_exception_handler(SQLAlchemyError, _database_handler)
    app.add_exception_handler(RequestValidationError, _validation_handler)
    app.add_exception_handler(StarletteHTTPException, _http_handler)
    app.add_exception_handler(Exception, _unhandled_handler)

    @app.get("/api/health", summary="Liveness")
    def health() -> dict[str, str]:
        """Unchanged since Phase 1, and it must stay that way.

        No dependencies: not the registry, not the database, not the broker.
        Whatever else is broken, this answers.
        """
        return {"status": "ok"}

    # Every router carries its own ``/api/...`` prefix, so order here does
    # not decide a path. Listed alphabetically for the reader's sake.
    app.include_router(account_router)
    app.include_router(activity_router)
    app.include_router(calendar_router)
    app.include_router(engine_router)
    app.include_router(markets_router)
    app.include_router(news_router)
    app.include_router(notifications_router)
    app.include_router(positions_router)
    app.include_router(settings_router)
    app.include_router(sentiment_router)
    app.include_router(ws_router)

    return app


#: The shipped app. ``uv run python -m uvicorn corollary.api:app`` starts
#: this one, and the opt-in to the vendor sockets is here rather than in
#: :func:`create_app`'s default so that nothing built for a test can open a
#: real connection by forgetting an argument.
app = create_app(
    streams=build_socket_supervisor,
    discord=True,
    scheduler=build_context_scheduler,
    ledger=True,
)

#: The same app with **no vendor sockets**, for ``--reload``.
#:
#: Not a convenience either. Uvicorn's reloader starts a fresh child on every
#: save while the old one is still holding three websockets, and Alpaca
#: answers the surplus trading-stream connection with **406** -- which is in
#: ``FATAL_STREAM_CODES``, so it surfaces as a ``StreamProtocolError``, and
#: the next watchdog tick halts the engine. On Windows the reloader
#: terminates the child rather than letting the lifespan's ``aclose()`` run,
#: so the old connection is reaped on the vendor's schedule and the new child
#: races it.
#:
#: The halt is the safe direction and the right outcome for a 406 --
#: rule 9's condition genuinely fired. The cost is the one CLAUDE.md names: a
#: halt log full of self-inflicted entries is a log nobody reads on the
#: morning that matters, and a developer resuming reflexively fifteen times
#: an afternoon is precisely the trained reflex rule 9 depends on not
#: existing. So the *editing* loop runs without the producers rather than the
#: producers learning to forgive a close, which is the one fix that must not
#: be made: "a close within N seconds of a start is ours" is a window in
#: which a genuine close is discarded.
#:
#: Use ``uv run python -m uvicorn corollary.api:dev_app --reload --env-file
#: .env`` for frontend and route work, and ``corollary.api:app`` -- no
#: ``--reload`` -- whenever the sockets or rule 9 are what is being worked
#: on. ``--env-file`` is still not optional: nothing under ``corollary/``
#: reads ``.env``, so without it every broker route answers 503.
#:
#: **No Discord either** (``discord=False``, the default). The bell works --
#: its database sink is installed -- so frontend work against the bell is
#: real. But ``--reload`` is exactly the loop that produces self-inflicted
#: halts, and each one routed to Discord would page the owner's channel: the
#: alert-fatigue version of the resume reflex above. The disabled sink
#: records a ``dropped`` delivery row per alert naming why, so the choice is
#: visible in the data rather than a silent gap.
#:
#: **The context scheduler, though, runs here** (Phase 3 decision 1). The
#: sockets are out because a reload's surplus connection earns a 406 and a
#: halt; context jobs are REST polls that by construction cannot halt
#: anything, so that argument does not reach them -- and without them every
#: News, calendar and macro panel would read *stale* for the whole of the
#: frontend work those panels need real data for. The reload loop's cost is
#: bounded by the scheduler itself: a job's first run is its first slot
#: *after* startup, never an immediate one, so saving a file does not re-fire
#: every poll. What a save does do is hand the new process a fresh
#: :func:`~corollary.ratelimit.default_limiter`, which is why no job may rely
#: on its bucket alone to stay under a vendor's ceiling across restarts.
dev_app = create_app(scheduler=build_context_scheduler, ledger=True)

#: The same app with **no vendor sockets and Discord on**, for an unattended
#: run: ``scripts/weekly_audit.py`` launches it from Windows Task Scheduler
#: on Saturday morning so the weekly sentiment self-audit happens without the
#: owner. **Never run it with ``--reload``**: Discord is on, so a reload loop
#: would page the owner's channel once per save -- that is ``dev_app``'s job,
#: with Discord off.
#:
#: No sockets, for two reasons. A second Corollary's trading stream earns
#: Alpaca's **406** (``FATAL_STREAM_CODES``), and a laptop dropping back to
#: sleep mid-run would look like a lost connection; either one halts the
#: engine (rule 9) and leaves a self-inflicted entry in the halt log nobody
#: reads on the morning it matters. Without the producers the watchdog has
#: nothing to judge, so this app cannot halt itself that way.
#:
#: **Discord on** (``discord=True``), which is where it differs from
#: ``dev_app``: a source demoted by an audit nobody was watching must still
#: reach the owner, and Discord is the only route that leaves the machine.
#:
#: The context scheduler runs, as in both other apps -- the Saturday 10:00 ET
#: ``sentiment_audit`` slot, or its start-up catch-up for a missed one, is the
#: run the script waits on; the script never POSTs a manual run.
#:
#: ``--env-file .env`` is still the launcher's job (``uv run python -m
#: uvicorn corollary.api:headless_app --env-file .env``): nothing under
#: ``corollary/`` reads ``.env``.
headless_app = create_app(
    scheduler=build_context_scheduler, discord=True, ledger=True
)
