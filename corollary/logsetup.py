"""Durable, redacted application logging, opted into at the launcher.

Nothing under ``corollary/`` configures logging on import or in the lifespan.
This module only supplies the pieces; ``corollary/logconfig.json`` wires them,
and uvicorn applies that file when it is started with
``--log-config corollary/logconfig.json`` -- before the app is imported, the
same way ``--env-file`` keeps ``.env`` loading at the launcher. So tests and
``caplog`` are unaffected by construction, and records emitted at app import
and during uvicorn's own startup are kept as well. The design is
``docs/superpowers/specs/2026-12-08-app-logging.md`` (D1-D4).

**Destination.** ``<repo>/logs/app.log`` (:data:`DEFAULT_LOG_FILE`), resolved
from this file rather than the process cwd, its directory created if missing.
One JSON object per line, INFO and above. Size rotation, 10 MB x 5 backups
(``app.log.1`` .. ``app.log.5``), so in a **single-process** run -- both
launchers -- the total stays near 60 MB however hard a runaway loop writes.
**Not under** ``--reload``: the reloader parent logs too, so it holds
``app.log`` open all session, Windows refuses the rename, and the live file
grows until the server is restarted (see the failed-rollover paragraph
below). Every line carries a UTC ``ts``, so "today" is a filter.

A destination that cannot be written -- ``logs`` a regular file, a read-only
``app.log``, one another process holds exclusively, a full disk -- never stops
the server starting (the directory is created best-effort, the file opened
lazily) and **never loses a record silently**: the handler holds records in a
fallback file outside the repository, or in memory, and writes them back into
``app.log`` by itself once it can -- within the run, or at the next start.
See :class:`AppLogFileHandler`. Nobody is notified, by design: the remedy is
the handler's own, and the outage is written into ``app.log`` itself.

**Redaction (rule 6) is the wire scrubber, not a second one.** Every string
that reaches a line -- the rendered message, every key and value anywhere in
the extras, the exception and stack text, even a number whose *text* the
scrubber would change -- goes through :func:`corollary.wire.operator_text`:

1. literal substitution of the **current** values of
   :data:`corollary.secret_env.SECRET_ENV_VARS`, read at *format* time,
   because uvicorn configures logging before it loads ``--env-file`` and a
   value captured at construction would be empty. URL-valued secrets are
   expanded through :func:`corollary.wire.url_secrets`, so a Discord token
   echoed on its own goes too;
2. the paper account-number shape;
3. :data:`QUERY_SECRET_SHAPES` -- the value of a credential-named URL query
   parameter (``?api_key=...``, ``&token=...``, ``&amp;``- or
   percent-encoded), a quoted body or repr field (``"api_key": "..."``), a
   credential header (``X-Finnhub-Token: ...``) or a ``Bearer`` token, which
   catches a FRED- or Finnhub-style key of ~20 lowercase characters that no
   credential shape is short enough for and that, rotated or from another
   machine, has no literal to match;
4. :data:`corollary.wire.CREDENTIAL_SHAPES`.

That scrubber collapses whitespace, so a traceback is scrubbed **line by
line** (leading indentation kept) and written as a list. A secret split
across two lines of one exception message is the one shape that defeats
this; no producer here writes one.

**Field-scoped exemptions from the shapes (steps 3-4), never from 1-2.**
``CREDENTIAL_SHAPES`` takes any unbroken 32+ run, which is every canonical
UUID, every sha256 digest and every long snake_case name. So, matched against
the **whole** value, and by the **name** of the field it sits under:

* the id fields that carry minted or Alpaca-issued UUIDs -- every key ending
  ``correlation_id`` or ``correlation_ids``, and the named few in
  :data:`UUID_ID_FIELDS` (``order_id``, ``activity_id``, ...), at any depth,
  their list and tuple elements included; not any ``*_id``, since a vendor
  key can be a UUID: a canonical UUID (lowercase 8-4-4-4-12 hex) or
  Alpaca's ``<17 digits>::<uuid>`` activity id, either with a
  ``#replan-<n>`` suffix (:data:`ID_VALUE`). A notification's ``String(32)``
  id is ``uuid4().hex``, so its log lines write it through
  :func:`corollary.engine.runtime.notification_log_id`, hyphenated: there is
  no unhyphenated-hex exemption anywhere, because a FRED key is 32 lowercase
  hex;
* ``fingerprint`` -- exactly that key -- 64 lowercase hex, a sha256 digest
  (:data:`SHA256_HEX`);
* the top-level ``event`` and ``rule`` values, and every extra name and
  mapping key at any depth: lowercase snake_case, at least one underscore,
  every segment 1-19 characters (:data:`SNAKE_CASE_NAME`). The underscore
  because a FRED key is 32 lowercase hex and has none; the bound because 20
  characters is the shortest key shape in play, so ``key_<32 hex>`` is not a
  name;
* free text -- the message, each traceback and stack line: after the literal
  pass over the whole text, a maximal 32+ run that is wholly snake_case and
  that no other shape touches (a query value, a webhook URL's tail) is left
  alone, so a constraint name in an ``IntegrityError`` survives
  (:func:`_scrub_text`).

An exempt-shaped value that holds a current secret literal gets the full
scrub, so the literal pass applies everywhere. Anything else in those fields
-- unhyphenated hex, an uppercase UUID, a key --
gets the full scrub too, and nothing outside them is exempt: a UUID under
``detail``, ``id`` or ``symbol`` still reads ``<redacted>``.

**Not captured here** (no excepthook is installed, by design for this unit):
an uncaught exception in a non-asyncio thread (``threading.excepthook``),
anything printed through ``sys.excepthook``, and Python warnings (nothing
calls ``logging.captureWarnings``) go to stderr, raw, and under the
unattended launchers stderr is ``DEVNULL``. An exception the event loop or a
logged ``except`` handles is captured as normal.

**Nothing here may crash the app or leak raw text.** A record that fails to
format becomes :func:`_fallback_line` -- ``ts``, ``level``, ``logger``,
``event: "log_format_failed"`` and the failure's type name, nothing from the
message or its arguments. Both handlers override ``handleError``, whose
stdlib default prints the raw message and arguments to stderr. And a failed
rollover -- Windows refuses to rename a file another process holds, which
under ``--reload`` is all session -- keeps appending to the current file and
retries without walking the backups again, once the file has grown by
:data:`ROLLOVER_RETRY_BYTES` (1 MB) more, not on every record. Nothing is
lost, but the size bound is: that file grows past 10 MB until the holder
lets go. **A reader holding** ``app.log`` **without share-delete defers
rotation the same way** -- Python's own ``open()``, most editors, a script
tailing it -- for as long as it holds the file.

uvicorn's ``color_message`` record attribute (an ANSI copy of the message
for its own console) is not an extra and is not written.

**Must not import** ``corollary.api`` (it builds apps at import) or either
vendor file (the ``alpaca`` SDK): uvicorn imports this before the app.
``tests/test_secret_env.py`` pins that in a fresh interpreter.
"""

import hashlib
import io
import json
import logging
import logging.handlers
import math
import os
import re
import shutil
import sys
import tempfile
import time
import traceback
from collections import deque
from collections.abc import Mapping, Sequence
from contextlib import suppress
from datetime import date, datetime, timezone
from datetime import time as clock_time
from decimal import Decimal
from pathlib import Path
from typing import Any, Final, TextIO

from corollary.secret_env import secret_env_values
from corollary.wire import CREDENTIAL_SHAPES, operator_text, secret_literals, vendor_detail

__all__ = [
    "AppLogFileHandler",
    "BACKUP_COUNT",
    "BUFFER_MAX_BYTES",
    "DEFAULT_FALLBACK_DIR",
    "DEFAULT_LOG_FILE",
    "FALLBACK_MAX_BYTES",
    "RECOVERY_RETRY_SECONDS",
    "ID_VALUE",
    "MAX_BYTES",
    "QUERY_SECRET_SHAPES",
    "ROLLOVER_RETRY_BYTES",
    "RedactedStderrHandler",
    "RedactingJsonFormatter",
    "SHA256_HEX",
    "SNAKE_CASE_NAME",
    "UUID_ID_FIELDS",
]

#: The repository root: this file is ``<repo>/corollary/logsetup.py``.
REPO_ROOT: Final = Path(__file__).resolve().parents[1]

#: Where :class:`AppLogFileHandler` writes when given no filename -- which is
#: how ``logconfig.json`` builds it, so the launcher's cwd cannot move it.
#: ``logs/`` is gitignored.
DEFAULT_LOG_FILE: Final = REPO_ROOT / "logs" / "app.log"

#: Per-file size bound, and how many rotated files are kept beside the live
#: one: ``app.log.1`` (newest) .. ``app.log.5``.
MAX_BYTES: Final = 10 * 1024 * 1024
BACKUP_COUNT: Final = 5

#: After a rollover fails, how much further the live file must grow before
#: the next attempt. Growth rather than time, because the size is already
#: read on every record and a test can drive it without a clock.
ROLLOVER_RETRY_BYTES: Final = 1024 * 1024


def _default_fallback_dir() -> Path:
    """Outside the repository, so whatever broke ``logs/`` does not break it too.

    ``%LOCALAPPDATA%\\Corollary\\log-fallback`` on Windows, else
    ``~/.local/state/corollary/log-fallback``; the temp directory if even the
    home directory cannot be found. Never raises: this runs at import, and
    uvicorn imports this module before the app.
    """
    try:
        local = os.environ.get("LOCALAPPDATA")
        if local:
            return Path(local) / "Corollary" / "log-fallback"
        return Path.home() / ".local" / "state" / "corollary" / "log-fallback"
    except Exception:
        return Path(tempfile.gettempdir()) / "corollary-log-fallback"


#: Where :class:`AppLogFileHandler` keeps records while its own file cannot be
#: written. Read at construction, so a test can move it. Each primary log
#: gets its own subdirectory (a hash of its path), so a worktree's -- or a
#: test's -- held records only ever merge back into the log they were meant
#: for; each process its own file in it, so a merge never races a writer.
DEFAULT_FALLBACK_DIR: Final = _default_fallback_dir()

#: While degraded, how often the handler tries its own file again. Checked
#: on the next record, never by a timer: nothing runs while nothing logs.
RECOVERY_RETRY_SECONDS: Final = 30.0

#: The bound on one process's fallback file -- the same total the rotated
#: primary keeps -- and on the in-memory buffer that holds records when the
#: fallback cannot be written either (a full disk takes both). Past the
#: buffer's bound the oldest held record is dropped, and counted.
FALLBACK_MAX_BYTES: Final = MAX_BYTES * (BACKUP_COUNT + 1)
BUFFER_MAX_BYTES: Final = 16 * 1024 * 1024

#: The bound on any one string in a line, applied *after* redaction (the
#: scrubber's own ordering). Wide enough for the longest prose a call site
#: writes -- a stored refusal runs to ~500 characters -- and a bound on a
#: surprising ``repr``.
FIELD_MAX: Final = 8192

#: How deep :func:`_jsonable` follows nested containers before writing
#: :data:`TOO_DEEP` instead. Bounds a self-referential extra.
MAX_DEPTH: Final = 8
TOO_DEEP: Final = "<nested too deep>"

#: Written in the fallback line for a core field that itself cannot render.
UNAVAILABLE: Final = "<unavailable>"

#: Query-parameter names whose values are credentials, matched
#: case-insensitively. Generous on purpose: over-redacting a parameter value
#: costs readability, and a key on disk is an incident.
_QUERY_SECRET_NAMES: Final[tuple[str, ...]] = (
    "api_key",
    "apikey",
    "api-key",
    "key",
    "token",
    "access_token",
    "auth_token",
    "refresh_token",
    "id_token",
    "secret",
    "client_secret",
    "password",
    "passwd",
    "signature",
    "sig",
)

#: The request headers that carry a credential, lowercase: Alpaca's pair,
#: Finnhub's, OpenFIGI's and the common ``x-api-key``. ``Authorization`` is
#: not here: its value starts with a scheme word, and ``Bearer`` is its own
#: shape below.
_HEADER_SECRET_NAMES: Final[tuple[str, ...]] = (
    "apca-api-key-id",
    "apca-api-secret-key",
    "x-finnhub-token",
    "x-openfigi-apikey",
    "x-api-key",
)

#: A credential value's characters: a superset of the 32-run class in
#: ``CREDENTIAL_SHAPES``, so no run can straddle the end of a redacted value,
#: and without ``<``, so an earlier ``<redacted>`` is never matched again.
_SECRET_VALUE: Final = r"[A-Za-z0-9._~+/=%-]+"


def _after_any(last: str, prefixes: Sequence[str], value: str = _SECRET_VALUE) -> str:
    """A pattern for ``value`` right after any of ``prefixes`` (regex source),
    each of which ends in the character class ``last``.

    One fixed-width lookbehind per prefix, so only the value is replaced and
    ``&api_key=<redacted>`` stays readable. ``last`` is tested first: a scan
    tries the pattern at every position, and one character rejects nearly all
    of them before dozens of lookbehinds would.
    """
    alternatives = "|".join(f"(?<={prefix})" for prefix in prefixes)
    return f"(?<={last})(?:{alternatives}){value}"


def _spellings(name: str) -> tuple[str, ...]:
    """``name`` as regex source, and with its ``_`` or ``-`` percent-encoded."""
    encoded = name.replace("_", "%5F").replace("-", "%2D")
    return tuple(dict.fromkeys(re.escape(each) for each in (name, encoded)))


#: The value of a credential-named parameter or field, in each form a URL,
#: a request body or a header dump writes it, case-insensitively:
#:
#: * a query parameter after ``?``, ``&`` or ``;`` -- ``;`` also covers an
#:   HTML-escaped ``&amp;`` -- and, URL-encoded inside another URL's query,
#:   after ``%3F`` or ``%26`` and before ``%3D``; the name may itself have its
#:   ``_`` or ``-`` encoded. Never after a space: prose that says
#:   ``cache key=AAPL`` is not a query string;
#: * a quoted key in JSON or a Python repr, ``"api_key": "..."`` or
#:   ``'X-Finnhub-Token':'...'``, query names and header names alike;
#: * a header line, ``X-Finnhub-Token: ...``, header names only;
#: * a ``Bearer`` token of 8 or more characters, whatever the header or text
#:   around it -- the length so that "bearer of bad news" is prose.
#:
#: Over-redaction is the accepted cost: ``"key": "AAPL"`` in a logged body
#: reads ``<redacted>``.
QUERY_SECRET_SHAPES: Final[tuple[re.Pattern[str], ...]] = tuple(
    re.compile(source, re.IGNORECASE)
    for source in (
        _after_any(
            "=",
            [
                f"[?&;]{spelling}="
                for name in _QUERY_SECRET_NAMES
                for spelling in _spellings(name)
            ]
        ),
        _after_any(
            "D",
            [
                f"(?:%3F|%26){spelling}%3D"
                for name in _QUERY_SECRET_NAMES
                for spelling in _spellings(name)
            ]
        ),
        _after_any(
            "[\"']",
            [
                f"[\"']{re.escape(name)}[\"']:{space}[\"']"
                for name in (*_QUERY_SECRET_NAMES, *_HEADER_SECRET_NAMES)
                for space in ("", " ")
            ]
        ),
        _after_any(" ", [f"{re.escape(name)}: " for name in _HEADER_SECRET_NAMES]),
        _after_any(" ", ["bearer "], value=r"[A-Za-z0-9._~+/=%-]{8,}"),
    )
)

#: Every attribute a bare ``LogRecord`` carries, plus the two ``Formatter``
#: adds. Anything else on a record arrived through ``extra``.
_STANDARD_ATTRS: Final = frozenset(logging.makeLogRecord({}).__dict__) | {
    "message",
    "asctime",
}

#: Keys this formatter writes itself. An extra spelled the same is kept as
#: ``extra_<key>`` rather than replacing it.
_CORE_KEYS: Final = frozenset(
    {"ts", "level", "logger", "message", "exc_type", "exc_traceback", "stack_info"}
)

#: Record attributes that are not the call site's extras and are not written:
#: uvicorn attaches an ANSI-coloured copy of some messages as
#: ``color_message``, a rendering hint for its own console formatter.
_SKIPPED_ATTRS: Final = frozenset({"color_message"})

# Field-scoped exemptions from the credential *shapes* -- never from the
# literal pass. ``CREDENTIAL_SHAPES``' 32+ run takes any canonical UUID (36
# characters, ``-`` included), any sha256 digest and any long snake_case name,
# which made every correlation id and every long ``event`` read
# ``<redacted>``. Each pattern is matched against the **whole** value, and an
# exempt value is still written whole only if it carries no current secret
# literal (:func:`_scrub_exempt`).

#: A canonical UUID: 8-4-4-4-12 lowercase hex, as ``str(uuid4())`` writes it.
_UUID: Final = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
#: What a field named like an id (``*_id``, ``*_ids``) may hold: a canonical
#: UUID, or Alpaca's activity id (17 digits, ``::``, a canonical UUID), either
#: with the ``#replan-N`` suffix ``AlpacaProvider`` mints for a re-planned
#: subscription. The counter is bounded at nine digits: it counts re-plans.
ID_VALUE: Final = re.compile(rf"(?:[0-9]{{17}}::)?{_UUID}(?:#replan-[0-9]{{1,9}})?")
#: A sha256 ``hexdigest()``: a refusal's ``fingerprint``. **Only** under the
#: exact key ``fingerprint``.
SHA256_HEX: Final = re.compile(r"[0-9a-f]{64}")
#: A lowercase snake_case name: at least one underscore, and **every segment 1
#: to 19 characters**. The underscore is required because a FRED key is 32
#: lowercase hex and has none; the segment bound because 20 characters is the
#: shortest key shape in play, so ``key_<32 hex>`` -- a key glued to a word --
#: is not a name.
SNAKE_CASE_NAME: Final = re.compile(r"[a-z][a-z0-9]{0,18}(?:_[a-z0-9]{1,19})+")

#: Top-level extras whose **string** value may be a snake_case name. Nothing
#: nested: ``inputs`` holds whatever the call site was looking at.
_NAME_VALUED: Final = frozenset({"event", "rule"})

#: The bare 32+ run in ``CREDENTIAL_SHAPES``: the one shape free text is spared
#: for a snake_case name. Matched by its source text, so a change to it in
#: ``wire.py`` leaves it in :data:`_OTHER_SHAPES` and spares nothing.
_LONG_RUN_PATTERN: Final = r"[A-Za-z0-9+/=_\-]{32,}"
_LONG_RUN: Final = re.compile(_LONG_RUN_PATTERN)
#: Every other shape the scrubber applies. A snake_case run any of these
#: touches -- a credential-named query value, the tail of a webhook URL -- is
#: never spared.
_OTHER_SHAPES: Final[tuple[re.Pattern[str], ...]] = tuple(
    shape
    for shape in (*QUERY_SECRET_SHAPES, *CREDENTIAL_SHAPES)
    if shape.pattern != _LONG_RUN_PATTERN
)
#: Holds a spared name's place while the rest of the text is scrubbed: a
#: private-use character, not whitespace, and in no shape's class but the
#: webhook URL's ``\S``. Free text that already holds one is not spared.
_HOLD: Final = "\ue000"


#: The id fields whose values are UUIDs this codebase mints or Alpaca issues:
#: the order, its client id, the activity, the logical position and the ledger
#: group (both an mleg order id), and the notification (hyphenated by
#: :func:`corollary.engine.runtime.notification_log_id`). Each also as a list.
#: Any key **ending** ``correlation_id`` or ``correlation_ids`` joins them.
#: Deliberately a list rather than "any ``*_id``": some vendors issue API keys
#: as UUIDs, and a UUID under ``vendor_id`` is a credential until shown not to
#: be. A field added here is a producer that mints UUIDs, and nothing else.
UUID_ID_FIELDS: Final = frozenset(
    name + suffix
    for name in (
        "order_id",
        "client_order_id",
        "activity_id",
        "position_id",
        "group_id",
        "notification_id",
    )
    for suffix in ("", "s")
)


def _value_shapes(key: object) -> tuple[re.Pattern[str], ...]:
    """The shapes a value under extra name or mapping key ``key`` may take.

    By name, at any depth, and inherited by list and tuple elements: a key in
    :data:`UUID_ID_FIELDS` or ending ``correlation_id``/``correlation_ids``
    takes :data:`ID_VALUE`; ``fingerprint`` only :data:`SHA256_HEX`. Any
    other key, and a non-string one, takes none.
    """
    if not isinstance(key, str):
        return ()
    if key == "fingerprint":
        return (SHA256_HEX,)
    if key in UUID_ID_FIELDS or key.endswith(("correlation_id", "correlation_ids")):
        return (ID_VALUE,)
    return ()


# --------------------------------------------------------------------------
# Scrubbing
# --------------------------------------------------------------------------


def _scrub(text: str, secrets: Sequence[str]) -> str:
    """One string, through the one scrubber."""
    return operator_text(
        text, secrets=secrets, limit=FIELD_MAX, patterns=QUERY_SECRET_SHAPES
    )


def _scrub_exempt(
    text: str, secrets: Sequence[str], shapes: Sequence[re.Pattern[str]]
) -> str:
    """``text`` whole if it is wholly one of ``shapes`` and holds no secret.

    The literal pass is :func:`corollary.wire.vendor_detail` over
    :func:`corollary.wire.secret_literals`, the same substitution
    :func:`_scrub` runs (and the account-number shape), with no other shapes.
    If it changes anything -- a current secret is in the value -- the value
    gets the full scrub instead, so an
    exemption can only ever lift the shapes from a value that is clean.
    Anything that is not wholly an exempt shape gets the full scrub too.
    """
    if any(shape.fullmatch(text) for shape in shapes):
        literal = vendor_detail(text, secrets=secret_literals(secrets), limit=FIELD_MAX)
        if literal == text:
            return text
    return _scrub(text, secrets)


def _scrub_name(key: object, secrets: Sequence[str]) -> str:
    """A mapping key or extra name: exempt from the shapes as snake_case."""
    return _scrub_exempt(key if isinstance(key, str) else str(key), secrets, (SNAKE_CASE_NAME,))


def _scrub_text(text: str, secrets: Sequence[str]) -> str:
    """Free text -- the message, one traceback or stack line -- through
    :func:`_scrub`, sparing a long snake_case name (a constraint, an event).

    The literal pass runs first, over the **whole** text, so a secret is gone
    before any run is looked at, and one that straddles a name goes with it.
    Then each maximal 32+ run that is wholly :data:`SNAKE_CASE_NAME` and that
    no other shape touches (:data:`_OTHER_SHAPES`) is held by :data:`_HOLD`
    while the rest goes through :func:`_scrub` -- the one scrubber, unchanged
    -- and put back after. Anything unexpected -- text already holding
    :data:`_HOLD`, a hold the scrub ate or cut off, a result past
    :data:`FIELD_MAX` once the names are back -- gets the plain full scrub.
    """
    if not _LONG_RUN.search(text):
        # Nothing to spare: neither pass below can make a 32+ run, because
        # each replacement it makes is bounded by REDACTED's ``<`` and ``>``.
        return _scrub(text, secrets)
    literal = vendor_detail(text, secrets=secret_literals(secrets), limit=sys.maxsize)
    names = [run for run in _LONG_RUN.finditer(literal) if SNAKE_CASE_NAME.fullmatch(run.group())]
    if not names or _HOLD in literal:
        return _scrub(text, secrets)
    touched = [match.span() for shape in _OTHER_SHAPES for match in shape.finditer(literal)]
    kept = [
        run
        for run in names
        if not any(start < run.end() and run.start() < end for start, end in touched)
    ]
    if not kept:
        return _scrub(text, secrets)
    held: list[str] = []
    cursor = 0
    for run in kept:
        held.extend((literal[cursor : run.start()], _HOLD))
        cursor = run.end()
    held.append(literal[cursor:])
    pieces = _scrub("".join(held), secrets).split(_HOLD)
    if len(pieces) != len(kept) + 1:
        return _scrub(text, secrets)
    restored = pieces[0] + "".join(run.group() + piece for run, piece in zip(kept, pieces[1:]))
    if len(restored) > FIELD_MAX:
        return _scrub(text, secrets)
    return restored


def _scrub_lines(text: str, secrets: Sequence[str]) -> list[str]:
    """Multi-line text, scrubbed one line at a time with its indentation kept.

    Per line because :func:`_scrub` collapses whitespace, which would fold a
    traceback into one unreadable string. Indentation carries no secret. Each
    line is free text (:func:`_scrub_text`).
    """
    lines: list[str] = []
    for line in text.splitlines():
        body = line.lstrip()
        if not body:
            continue
        lines.append(line[: len(line) - len(body)] + _scrub_text(body, secrets))
    return lines


def _number(value: int | float, secrets: Sequence[str]) -> int | float | str:
    """A number as itself, unless its text is something the scrubber changes.

    So no value reaches the file unscrubbed for not being a string: a key that
    happens to be all digits, logged as an ``int``, is redacted like any other.
    A non-finite float has no JSON form and is written as text.
    """
    text = str(value)
    scrubbed = _scrub(text, secrets)
    if scrubbed != text:
        return scrubbed
    if isinstance(value, float) and not math.isfinite(value):
        return text
    return value


def _jsonable(
    value: Any,
    secrets: Sequence[str],
    depth: int = 0,
    shapes: Sequence[re.Pattern[str]] = (),
) -> Any:
    """An extra's value as JSON-native data, every string in it scrubbed.

    ``Decimal`` and anything unrecognised become their ``str``; dates and
    times their ``isoformat``; mappings, lists, tuples and sets recurse, to
    :data:`MAX_DEPTH`. A ``__str__`` that raises propagates, and the caller
    turns the whole record into the fallback line.

    ``shapes`` are what a string here may be written whole as
    (:func:`_scrub_exempt`): the caller's, from the key it sits under
    (:func:`_value_shapes`), inherited by list and tuple elements. A mapping
    takes each value's from its own key; a set's elements take none.

    Keys that collide once scrubbed -- two secrets both reading
    :data:`~corollary.wire.REDACTED`, or ``7`` beside ``"7"`` -- keep every
    value: a later one is prefixed ``extra_`` until it is free, as a top-level
    extra named like a core field is.
    """
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return _number(value, secrets)
    if isinstance(value, str):
        return _scrub_exempt(value, secrets, shapes)
    if isinstance(value, (datetime, date, clock_time)):
        return _scrub(value.isoformat(), secrets)
    if isinstance(value, Decimal):
        return _scrub(str(value), secrets)
    if isinstance(value, (Mapping, list, tuple, set, frozenset)):
        if depth >= MAX_DEPTH:
            return TOO_DEEP
        if isinstance(value, Mapping):
            written: dict[str, Any] = {}
            for key, item in value.items():
                name = _scrub_name(key, secrets)
                while name in written:
                    name = f"extra_{name}"
                written[name] = _jsonable(item, secrets, depth + 1, _value_shapes(key))
            return written
        if isinstance(value, (list, tuple)):
            return [_jsonable(item, secrets, depth + 1, shapes) for item in value]
        return [_jsonable(item, secrets, depth + 1) for item in value]
    return _scrub(str(value), secrets)


def _type_name(kind: type[BaseException]) -> str:
    module = kind.__module__
    if module in ("builtins", "__main__"):
        return kind.__qualname__
    return f"{module}.{kind.__qualname__}"


def _utc_timestamp(created: float) -> str:
    """``2026-12-01T15:00:00.250Z``: UTC, millisecond precision."""
    moment = datetime.fromtimestamp(created, tz=timezone.utc)
    return moment.isoformat(timespec="milliseconds").replace("+00:00", "Z")


# --------------------------------------------------------------------------
# The formatter
# --------------------------------------------------------------------------


class RedactingJsonFormatter(logging.Formatter):
    """One scrubbed JSON object per record. Never raises.

    ``ts``, ``level``, ``logger`` and ``message`` first; then every extra the
    call site passed (``event``, ``rule``, ``inputs``, ``correlation_id``,
    ...); then, for a record carrying one, ``exc_type`` and ``exc_traceback``
    (a list of lines), and ``stack_info`` likewise.
    """

    def format(self, record: logging.LogRecord) -> str:
        try:
            return self._render(record)
        except Exception as failure:
            return _fallback_line(record, failure)

    def _render(self, record: logging.LogRecord) -> str:
        secrets = secret_env_values()
        line: dict[str, Any] = {
            "ts": _utc_timestamp(record.created),
            "level": _scrub(str(record.levelname), secrets),
            "logger": _scrub(str(record.name), secrets),
            "message": _scrub_text(record.getMessage(), secrets),
        }
        for key, value in record.__dict__.items():
            if key in _STANDARD_ATTRS or key in _SKIPPED_ATTRS:
                continue
            name = _scrub_name(key, secrets)
            while name in _CORE_KEYS or name in line:
                name = f"extra_{name}"
            if key in _NAME_VALUED and isinstance(value, str):
                line[name] = _scrub_exempt(value, secrets, (SNAKE_CASE_NAME,))
            else:
                line[name] = _jsonable(value, secrets, shapes=_value_shapes(key))
        exc_info = record.exc_info
        if exc_info and exc_info[0] is not None:
            kind, error, trace = exc_info
            line["exc_type"] = _scrub(_type_name(kind), secrets)
            line["exc_traceback"] = _scrub_lines(
                "".join(traceback.format_exception(kind, error, trace)), secrets
            )
        elif record.exc_text:
            # Pre-rendered by some other formatter; scrubbed the same way.
            line["exc_traceback"] = _scrub_lines(record.exc_text, secrets)
        if record.stack_info:
            line["stack_info"] = _scrub_lines(record.stack_info, secrets)
        return json.dumps(line, allow_nan=False)


def _fallback_line(record: logging.LogRecord, failure: BaseException) -> str:
    """The line written in place of a record that could not be formatted.

    Nothing from the message or its arguments, by construction: only the
    instant, two fields a logger call cannot put a secret into (and which are
    scrubbed anyway, or replaced by :data:`UNAVAILABLE` if even that fails),
    and the failure's *type* -- never its message, which can quote the args.

    And, so that a broken line still says which decision it belonged to (rule
    8), the call site's ``event`` (as ``original_event``), ``rule`` and
    ``correlation_id`` when each is a string, through the same exempt scrub
    ``_render`` gives them; each on its own, and left out if it fails. Never
    ``inputs`` or any other extra, which carry the values.
    """
    try:
        created = float(record.created)
        ts = _utc_timestamp(created)
    except Exception:
        ts = _utc_timestamp(time.time())
    try:
        secrets = secret_env_values()
    except Exception:
        secrets = ()
    fields: dict[str, str] = {"ts": ts}
    for key, attribute in (("level", "levelname"), ("logger", "name")):
        try:
            fields[key] = _scrub(str(getattr(record, attribute)), secrets)
        except Exception:
            fields[key] = UNAVAILABLE
    fields["event"] = "log_format_failed"
    fields["error_type"] = type(failure).__name__
    for name, attribute, shapes in _FALLBACK_CONTEXT:
        try:
            value = record.__dict__.get(attribute)
            if isinstance(value, str):
                fields[name] = _scrub_exempt(value, secrets, shapes)
        except Exception:
            pass
    return json.dumps(fields)


#: What :func:`_fallback_line` keeps of the call site's extras: written name,
#: record attribute, and the shapes ``_render`` exempts it under.
_FALLBACK_CONTEXT: Final = (
    ("original_event", "event", (SNAKE_CASE_NAME,)),
    ("rule", "rule", (SNAKE_CASE_NAME,)),
    ("correlation_id", "correlation_id", (ID_VALUE,)),
)


# --------------------------------------------------------------------------
# The handlers
# --------------------------------------------------------------------------


def _report_write_failure() -> None:
    """``handleError`` for both handlers: say that a record was lost, never what.

    The stdlib default prints the record's raw message and arguments, and a
    traceback whose last line can quote them. This writes the failure's type
    and nothing else. It honours ``logging.raiseExceptions`` as the default
    does, and cannot itself raise: stderr may be closed, or absent.
    """
    if not logging.raiseExceptions:
        return
    try:
        kind = sys.exc_info()[0]
        name = kind.__name__ if kind is not None else UNAVAILABLE
        sys.stderr.write(
            json.dumps({"event": "log_write_failed", "error_type": name}) + "\n"
        )
        sys.stderr.flush()
    except Exception:
        pass


def _marker(event: str, message: str, *, ts: str | None = None, **fields: object) -> str:
    """A line the handler writes about itself, shaped like a formatted record.

    Built here rather than through the formatter, because it is written on
    the paths where formatting or writing has just failed. Its fields are
    fixed by this module: an event name, counts, instants, exception *type*
    names and file paths -- nothing a logger call supplied.
    """
    return json.dumps(
        {
            "ts": ts if ts is not None else _utc_timestamp(time.time()),
            "level": "WARNING",
            "logger": __name__,
            "message": message,
            "event": event,
            **fields,
        }
    )


def _destination_key(path: str) -> str:
    """The fallback subdirectory for one primary log: a hash of its path."""
    try:
        resolved = str(Path(path).resolve())
    except Exception:
        resolved = str(path)
    return hashlib.sha256(os.path.normcase(resolved).encode("utf-8")).hexdigest()[:16]


class AppLogFileHandler(logging.handlers.RotatingFileHandler):
    """``logs/app.log``, size-rotated, and self-healing when it cannot be written.

    Given no ``filename`` -- as ``logconfig.json`` builds it -- it writes to
    :data:`DEFAULT_LOG_FILE`, read at construction so a test can move it.
    UTF-8, append, and the directory is created if missing.

    **Constructing it never raises on a bad destination**, because
    ``dictConfig`` turns a handler that raises into a ``ValueError`` and
    uvicorn then never starts -- and under the unattended launchers a log
    file nobody can write must not be the reason the server is down. The
    directory is created best-effort, and the file is opened lazily
    (``delay=True``).

    **A record that cannot be written is held, not lost, and goes back into
    the log on its own.** The first ``OSError`` writing the live file (a
    held, read-only or vanished file, a ``logs`` that is a regular file, a
    full disk) puts the handler in a *degraded* state:

    * The record, and every one after it, goes to this process's fallback
      file under :data:`DEFAULT_FALLBACK_DIR` (outside the repository, keyed
      by the primary's path), headed by an ``app_log_unwritable`` line. If
      that cannot be written either, records wait in memory, up to
      :data:`BUFFER_MAX_BYTES`; past that the oldest is dropped and counted.
      Held records are already formatted, so already redacted (rule 6).
    * Every :data:`RECOVERY_RETRY_SECONDS`, on the next record, it tries its
      own file again -- recreating the directory if it went -- and, when that
      works, copies the fallback file and then the buffer into it, in order,
      ends with an ``app_log_recovered`` line counting what was held and what
      was dropped, deletes the fallback file, and carries on. ``app.log`` is
      then whole again, with the outage written into it.
    * A process that ends while degraded leaves its fallback file behind. The
      next handler for the same log to open it successfully merges any such
      file first, under an ``app_log_recovered_from_earlier_run`` line, so a
      full day spent degraded reaches ``app.log`` at the next start. A file
      another live process still holds is skipped: Windows refuses to rename
      it, and its own process will merge it.

    Nothing here reports to a human, by design: stderr under the launchers is
    ``DEVNULL``, and the remedy is the handler's own. A line that fails to
    copy back stays in the fallback file and is copied again later, so a
    failure mid-merge can duplicate lines; it never loses them.

    **A failed rollover backs off.** The next attempt waits until the live
    file has grown by ``retryBytes`` (:data:`ROLLOVER_RETRY_BYTES`) past where
    it stood when the last one failed, so a held file costs one failed rename
    per megabyte rather than one per record.
    """

    def __init__(
        self,
        filename: str | os.PathLike[str] | None = None,
        maxBytes: int = MAX_BYTES,
        backupCount: int = BACKUP_COUNT,
        encoding: str = "utf-8",
        retryBytes: int = ROLLOVER_RETRY_BYTES,
        fallbackDir: str | os.PathLike[str] | None = None,
        recoverySeconds: float = RECOVERY_RETRY_SECONDS,
        fallbackMaxBytes: int = FALLBACK_MAX_BYTES,
        bufferMaxBytes: int = BUFFER_MAX_BYTES,
    ) -> None:
        path = Path(filename) if filename is not None else DEFAULT_LOG_FILE
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
        except OSError:
            # Surfaces on the first record instead, when the open fails.
            pass
        super().__init__(
            path,
            mode="a",
            maxBytes=maxBytes,
            backupCount=backupCount,
            encoding=encoding,
            delay=True,
        )
        self.retryBytes = retryBytes
        #: The size the live file must reach before a failed rollover is
        #: tried again; ``None`` until one fails, and again after a success.
        self._retry_at: int | None = None
        #: The record ``format`` last rendered, and its line: the stdlib's
        #: ``shouldRollover`` formats a record to measure it and ``emit``
        #: formats it again, and each pass is a full redaction. One record,
        #: dropped when ``emit`` returns.
        self._formatted: tuple[logging.LogRecord, str] | None = None
        base = Path(fallbackDir) if fallbackDir is not None else DEFAULT_FALLBACK_DIR
        self._fallback_dir = base / _destination_key(self.baseFilename)
        self._fallback_path = self._fallback_dir / f"app.{os.getpid()}.log"
        self.recoverySeconds = recoverySeconds
        self.fallbackMaxBytes = fallbackMaxBytes
        self.bufferMaxBytes = bufferMaxBytes
        #: The monotonic clock the recovery interval is judged by; a test
        #: replaces it.
        self.clock = time.monotonic
        #: UTC timestamp of the first failure while degraded, else ``None``.
        self._degraded_since: str | None = None
        self._failure_type: str | None = None
        self._next_attempt = 0.0
        self._fallback_stream: TextIO | None = None
        self._fallback_bytes = 0
        self._buffer: deque[str] = deque()
        self._buffer_bytes = 0
        self._held = 0
        self._dropped = 0
        #: Whether earlier runs' fallback files have been merged yet.
        self._swept = False

    # ------------------------------------------------------------ degraded

    @property
    def degraded(self) -> bool:
        """Whether records are being held rather than written to the live file."""
        return self._degraded_since is not None

    @property
    def fallback_path(self) -> Path:
        """This process's fallback file (it exists only while records are held)."""
        return self._fallback_path

    def emit(self, record: logging.LogRecord) -> None:
        try:
            if self._degraded_since is not None:
                if self.clock() < self._next_attempt or not self._recover():
                    self._hold(self._line(record))
                    return
            super().emit(record)
        finally:
            self._formatted = None

    def format(self, record: logging.LogRecord) -> str:
        """Formatted once per record, however many times it is asked for."""
        done = self._formatted
        if done is not None and done[0] is record:
            return done[1]
        line = super().format(record)
        self._formatted = (record, line)
        return line

    def handleError(self, record: logging.LogRecord) -> None:
        """A write that failed with ``OSError`` degrades; anything else is reported.

        Called by ``emit`` inside its ``except``, so the failure is
        ``sys.exc_info()``.
        """
        failure = sys.exc_info()[1]
        if isinstance(failure, OSError):
            try:
                self._degrade(failure)
                self._hold(self._line(record))
                return
            except Exception:
                pass
        _report_write_failure()

    def _line(self, record: logging.LogRecord) -> str:
        try:
            return self.format(record) + self.terminator
        except Exception as failure:
            return _fallback_line(record, failure) + self.terminator

    def _degrade(self, failure: BaseException) -> None:
        self._close_quietly("stream")
        self._next_attempt = self.clock() + self.recoverySeconds
        if self._degraded_since is not None:
            return
        self._degraded_since = _utc_timestamp(time.time())
        self._failure_type = type(failure).__name__
        self._hold(
            _marker(
                "app_log_unwritable",
                "the app log could not be written; records are held here and go "
                "back into it when it can be",
                ts=self._degraded_since,
                path=self.baseFilename,
                error_type=self._failure_type,
            )
            + self.terminator,
            count=False,
        )

    def _hold(self, line: str, *, count: bool = True) -> None:
        """Keep ``line`` for the live file: the fallback file, else memory.
        ``count`` is False for the handler's own marker line."""
        if count:
            self._held += 1
        if not self._write_fallback(line):
            self._buffer.append(line)
            self._buffer_bytes += len(line)
            while self._buffer_bytes > self.bufferMaxBytes and len(self._buffer) > 1:
                self._buffer_bytes -= len(self._buffer.popleft())
                self._dropped += 1

    def _write_fallback(self, line: str) -> bool:
        """Append ``line`` to the fallback file, after anything buffered.

        Buffered lines are always newer than everything already in the file
        (they were buffered because the file could not be written), so they
        go first and the file stays in order.
        """
        chunk = "".join(self._buffer) + line
        if self._fallback_bytes + len(chunk) > self.fallbackMaxBytes:
            return False
        try:
            if self._fallback_stream is None:
                self._fallback_dir.mkdir(parents=True, exist_ok=True)
                self._fallback_stream = open(  # noqa: SIM115 -- held open while degraded
                    self._fallback_path, "a", encoding=self.encoding
                )
                self._fallback_bytes = self._fallback_stream.tell()
            self._fallback_stream.write(chunk)
            self._fallback_stream.flush()
        except OSError:
            self._close_quietly("_fallback_stream")
            return False
        self._fallback_bytes += len(chunk)
        self._buffer.clear()
        self._buffer_bytes = 0
        return True

    def _recover(self) -> bool:
        """Try the live file; on success write everything held into it."""
        self._next_attempt = self.clock() + self.recoverySeconds
        try:
            Path(self.baseFilename).parent.mkdir(parents=True, exist_ok=True)
            if self.stream is None:
                self.stream = self._open()
            self._close_quietly("_fallback_stream")
            if self._fallback_path.exists():
                with open(self._fallback_path, encoding=self.encoding) as held:
                    shutil.copyfileobj(held, self.stream)
            self.stream.write("".join(self._buffer))
            self.stream.write(
                _marker(
                    "app_log_recovered",
                    "the app log can be written again; the records held while it "
                    "could not are above, in order",
                    unwritable_since=self._degraded_since,
                    error_type=self._failure_type,
                    records_held=self._held,
                    records_dropped=self._dropped,
                )
                + self.terminator
            )
            self.stream.flush()
        except OSError:
            self._close_quietly("stream")
            return False
        self._forget(self._fallback_path)
        self._degraded_since = None
        self._failure_type = None
        self._fallback_bytes = 0
        self._buffer.clear()
        self._buffer_bytes = 0
        self._held = 0
        self._dropped = 0
        return True

    def _open(self) -> io.TextIOWrapper:
        """The live file, after merging earlier runs' held records into it, once."""
        stream = super()._open()
        if not self._swept:
            self._swept = True
            self._merge_earlier_runs(stream)
        return stream

    def _merge_earlier_runs(self, stream: io.TextIOWrapper) -> None:
        """Copy fallback files left by processes that ended while degraded.

        Each is claimed by renaming it first; a file another live process
        holds cannot be renamed on Windows and is skipped -- that process
        merges its own. A ``.merging`` file is one a run claimed and did not
        finish copying, and is copied again. An ``OSError`` writing ``stream``
        propagates: the live file is failing, which ``emit`` handles.
        """
        try:
            candidates = sorted(self._fallback_dir.glob("app.*.log*"))
        except OSError:
            return
        for path in candidates:
            if path == self._fallback_path and self._degraded_since is not None:
                continue  # this process's own, merged by _recover
            if path.name.endswith(".merging"):
                claimed = path
            elif path.name.endswith(".log"):
                claimed = path.with_name(path.name + ".merging")
                try:
                    os.replace(path, claimed)
                except OSError:
                    continue
            else:
                continue
            try:
                with open(claimed, encoding=self.encoding) as held:
                    shutil.copyfileobj(held, stream)
            except UnicodeDecodeError:
                # Not this module's writing: set aside, never re-copied.
                with suppress(OSError):
                    os.replace(claimed, claimed.with_name(claimed.name + ".unreadable"))
                continue
            stream.write(
                _marker(
                    "app_log_recovered_from_earlier_run",
                    "records an earlier process held while the app log could not be "
                    "written are above",
                    source=claimed.name,
                )
                + self.terminator
            )
            stream.flush()
            self._forget(claimed)

    def _forget(self, path: Path) -> None:
        """Delete a merged fallback file; empty it if it cannot be deleted."""
        try:
            path.unlink(missing_ok=True)
        except OSError:
            with suppress(OSError):
                path.write_text("", encoding=self.encoding)

    def _close_quietly(self, attribute: str) -> None:
        stream = getattr(self, attribute)
        setattr(self, attribute, None)
        if stream is not None:
            with suppress(Exception):
                stream.close()

    def close(self) -> None:
        """Close both files. A fallback file still holding records is kept,
        for the next run to merge."""
        self.acquire()
        try:
            self._close_quietly("_fallback_stream")
        finally:
            self.release()
        super().close()

    # ------------------------------------------------------------ rotation

    def shouldRollover(self, record: logging.LogRecord) -> int:
        """The stdlib's size test, unless a failed rollover is backing off."""
        if (
            self._retry_at is not None
            and self.stream is not None
            and self.stream.tell() < self._retry_at
        ):
            return False
        return super().shouldRollover(record)

    def _slot(self, index: int) -> str:
        return self.rotation_filename(f"{self.baseFilename}.{index}")

    def doRollover(self) -> None:
        """Rotate if the files allow it; otherwise keep appending.

        The stdlib order -- shift every backup, then rename the live file --
        raises out of ``emit`` when that last rename fails, so the record is
        dropped; and since the live file is still over size, the next record
        tries again and shifts every backup one place further, until a held
        file has eaten them all. Here a failure leaves the stream reopened on
        the live file (the record is then written to it), and making room at
        ``.1`` moves files only up to the **first free slot**, so a retry
        after a failure finds ``.1`` free and moves nothing. One failed
        rotation drops exactly the oldest backup a successful one would have.
        """
        if self.stream:
            self.stream.close()
            self.stream = None
        failed = False
        try:
            if self.backupCount > 0:
                self._make_room_at_first_slot()
                os.replace(self.baseFilename, self._slot(1))
        except OSError:
            # Retried once the live file has grown by retryBytes more.
            failed = True
        if self.stream is None:
            self.stream = self._open()
        self._retry_at = self.stream.tell() + self.retryBytes if failed else None

    def _make_room_at_first_slot(self) -> None:
        """Shift ``.1`` .. up to the first free slot by one, oldest last.

        No free slot means the chain is full: ``.N`` is overwritten, which is
        the oldest backup dropped -- the rotation's whole point.
        """
        gap = next(
            (
                index
                for index in range(1, self.backupCount + 1)
                if not os.path.exists(self._slot(index))
            ),
            self.backupCount,
        )
        for index in range(gap - 1, 0, -1):
            os.replace(self._slot(index), self._slot(index + 1))


class RedactedStderrHandler(logging.StreamHandler[TextIO]):
    """A ``StreamHandler`` whose ``handleError`` writes nothing from the record.

    ``logconfig.json`` sets it to WARNING on ``sys.stderr`` with the same
    formatter as the file, so an interactive run still shows its warnings,
    scrubbed. Under the unattended launchers that stream is ``DEVNULL``.
    """

    def handleError(self, record: logging.LogRecord) -> None:
        _report_write_failure()
