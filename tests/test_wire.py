"""``corollary.wire.vendor_detail`` -- what a vendor error body may write to a log.

The coercions in this module are exercised end to end by the two vendor
surfaces that use them (``tests/data/providers/`` and
``tests/engine/execution/``). The redaction is not: it exists precisely for a
response neither vendor has ever actually sent, so no recorded fixture can
reach it and no replay test can reach it by accident either. It gets direct
coverage here, at the only place that owns it.

Rule 6 is the whole subject: *"No keys in code, in tests, in fixtures, or in
log output."* An exception message **is** log output -- it reaches the
handler, every traceback holding the object that raised, and rule 9's watchdog
path.
"""

import json
import sys
import traceback
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

import msgpack
import pytest

from corollary.wire import (
    ERROR_BODY_MAX,
    QUOTED_VALUE_MAX,
    REDACTED,
    WireFormatError,
    as_date,
    as_datetime,
    as_decimal,
    MAX_INT_DIGITS,
    MAX_ADJUSTED_EXPONENT,
    as_int,
    bounded_decimal,
    decimal_to_int,
    decode_json,
    decode_msgpack,
    operator_text,
    url_secrets,
    vendor_detail,
)

#: Forty characters, the width Alpaca issues, and obviously not one of them.
#: The width is the point: a real secret fits inside :data:`ERROR_BODY_MAX`
#: five times over, so bounding an error body is no protection at all against
#: a credential arriving inside one. Registered by value in
#: ``tests/fixtures/test_record_alpaca.py``'s ``PLACEHOLDER_IDENTIFIERS``.
FAKE_SECRET_KEY = "WIREnotarealsecretWIREnotarealsecret0000"

#: A paper account number's shape. Deliberately a different invented value
#: from the ones the broker and provider tests use, so a test that passed
#: because some *other* file's constant happened to be redacted would still
#: fail here.
FAKE_ACCOUNT_NUMBER = "PA7WIREFAKE0"


def test_a_secret_in_a_body_is_replaced_rather_than_quoted() -> None:
    """The case the helper exists for, at the level that owns it.

    Alpaca echoes no credential in an error body. Nothing about that is a
    guarantee: anything in front of it that reflects request headers into an
    error page -- a WAF, a corporate proxy, a future error shape -- puts the
    value that actually authenticates into a body the caller then interpolates
    into an exception message.
    """
    body = f'{{"message": "rejected; APCA-API-SECRET-KEY: {FAKE_SECRET_KEY}"}}'
    assert len(body) <= ERROR_BODY_MAX, (
        "the whole body sits inside the bound, so truncation cannot be what "
        "removes anything below"
    )

    detail = vendor_detail(body, secrets=(FAKE_SECRET_KEY,))

    assert FAKE_SECRET_KEY not in detail
    # Replaced, not dropped: an error nobody can read is its own failure.
    assert detail.count(REDACTED) == 1
    assert "rejected" in detail


def test_both_halves_of_a_key_pair_are_replaced() -> None:
    """Two secrets in, two substitutions out -- the id is not the only one sent."""
    key_id = "PKWIREWIREWIREWIRE"
    body = (
        f'{{"message": "headers were APCA-API-KEY-ID: {key_id}, '
        f'APCA-API-SECRET-KEY: {FAKE_SECRET_KEY}"}}'
    )
    detail = vendor_detail(body, secrets=(key_id, FAKE_SECRET_KEY))
    assert key_id not in detail
    assert FAKE_SECRET_KEY not in detail
    assert detail.count(REDACTED) == 2


def test_an_empty_secret_does_not_blank_the_whole_body() -> None:
    """``"".replace`` splices between every character. The guard is load-bearing.

    A caller holding half a credential pair -- a provider built from a
    partially populated environment, say -- would otherwise turn a readable
    error into one ``<redacted>`` per character.
    """
    detail = vendor_detail('{"message": "nope"}', secrets=("", FAKE_SECRET_KEY))
    assert detail == '{"message": "nope"}'


def test_a_secret_holding_a_whitespace_run_is_collapsed_like_the_text() -> None:
    """The text's whitespace collapses before substitution, so a secret with a
    double space (an ``SEC_USER_AGENT`` typed with one) is collapsed the same
    way, or it could never match. A whitespace-only secret is skipped, as an
    empty one is, rather than redacting every space in the body."""
    agent = "Fake  Research\tfake@example.test"
    detail = vendor_detail(f"403 for agent {agent} today", secrets=(agent,))
    assert detail == f"403 for agent {REDACTED} today"
    assert vendor_detail("a b c", secrets=("  ",)) == "a b c"


def test_an_account_number_is_replaced_without_being_named() -> None:
    """The shape rule, for an identifier no caller can pass in as a literal.

    An account number is not a credential the caller holds, so it cannot go in
    ``secrets``. It is matched by form instead -- and the form is real: a
    ``FEE`` activity's ``description`` on this host reads *"CAT fee for
    proceed of N trades on <date> by PA..."*, where a rule written about field
    names cannot see it.
    """
    detail = vendor_detail(f'{{"message": "for account {FAKE_ACCOUNT_NUMBER}"}}')
    assert FAKE_ACCOUNT_NUMBER not in detail
    assert REDACTED in detail
    assert "for account" in detail


def test_an_occ_symbol_survives() -> None:
    """The redaction is not allowed to eat the error.

    ``PANW251219C00150000`` opens with the same two letters as a paper account
    number and is the single most useful token in a 404 about a contract. The
    pattern is anchored on the exact twelve-character width for this reason:
    the shortest possible OCC symbol is sixteen characters, so no contract can
    be mistaken for an account number.
    """
    detail = vendor_detail('{"message": "contract PANW251219C00150000 not found"}')
    assert "PANW251219C00150000" in detail
    assert REDACTED not in detail


def test_a_long_body_is_truncated_and_says_so() -> None:
    """An HTML error page from a proxy is not a reason to write 40kB to a log.

    Truncation that does not announce itself is indistinguishable from a
    vendor that sent exactly that much.
    """
    detail = vendor_detail("x" * 40_000)
    assert len(detail) < ERROR_BODY_MAX + 100
    assert "truncated" in detail
    assert "39700" in detail


def test_a_short_body_is_quoted_whole() -> None:
    """The bound is for surprises. A real Alpaca 4xx is tens of characters."""
    body = '{"code": 40110000, "message": "request is not authorized"}'
    assert vendor_detail(body) == body


def test_whitespace_collapses_to_one_line() -> None:
    """One response, one log record -- a stray HTML page cannot fake records."""
    detail = vendor_detail('{\n  "code": 40110000,\n\t"message": "nope"\n}')
    assert "\n" not in detail
    assert "\t" not in detail
    assert "nope" in detail


def test_redaction_runs_before_truncation() -> None:
    """The other order cuts an identifier in half and keeps the half.

    The body is built so the account number **straddles** the cap: it starts
    six characters short of it, so truncating first would drop the tail and
    leave ``PA7WIR`` in the log -- worth no less to whoever is reading it than
    the whole thing.
    """
    prefix = "rejected for account "
    filler = "x" * (ERROR_BODY_MAX - 6 - len(prefix) - 1) + " "
    body = f"{prefix}{filler}{FAKE_ACCOUNT_NUMBER} while placing nothing"
    assert body.index(FAKE_ACCOUNT_NUMBER) == ERROR_BODY_MAX - 6, "straddles the cap"

    detail = vendor_detail(body)
    assert FAKE_ACCOUNT_NUMBER[:6] not in detail


def test_a_straddling_secret_is_redacted_before_the_cap_too() -> None:
    """Same ordering claim, for the half that actually authenticates."""
    prefix = "gateway rejected; APCA-API-SECRET-KEY: "
    filler = "x" * (ERROR_BODY_MAX - 10 - len(prefix) - 1) + " "
    body = f"{prefix}{filler}{FAKE_SECRET_KEY} end"
    assert body.index(FAKE_SECRET_KEY) == ERROR_BODY_MAX - 10, "straddles the cap"

    detail = vendor_detail(body, secrets=(FAKE_SECRET_KEY,))
    assert FAKE_SECRET_KEY[:10] not in detail
    assert REDACTED in detail


# --------------------------------------------------------------------------
# msgpack, which is the option stream's only format
# --------------------------------------------------------------------------


def test_msgpack_floats_never_reach_the_decimal_boundary_as_floats() -> None:
    """A price off the option stream is a ``Decimal``, not a ``float``.

    The option stream is msgpack-only, and msgpack carries a price as an IEEE
    binary float64 -- there is no text to parse the way ``decode_json`` parses
    ``4.15``. So the decoder converts at the boundary, and the rest of the
    codebase never sees the float.
    """
    frame = msgpack.packb([{"T": "q", "bp": 1.24, "ap": 1.34, "bs": 4}])
    assert frame is not None
    decoded = decode_msgpack(frame)
    quote = decoded[0]
    assert isinstance(quote["bp"], Decimal)
    assert quote["bp"] == Decimal("1.24")
    assert quote["ap"] == Decimal("1.34")
    # A count stays a count: msgpack sends it as an integer and it is not money.
    assert quote["bs"] == 4
    assert isinstance(quote["bs"], int)


def test_msgpack_decimals_come_from_the_shortest_repr_not_the_binary_expansion() -> None:
    """``Decimal(1.24)`` is ``1.2399999...``; ``Decimal(str(1.24))`` is ``1.24``.

    The float64 nearest ``1.24`` has exactly one shortest decimal repr that
    round-trips to it, and that repr is the literal the vendor serialised. The
    binary expansion is the same number and the wrong *answer*: it makes every
    price comparison and every log line unreadable.
    """
    frame = msgpack.packb({"bp": 1.24})
    assert frame is not None
    assert decode_msgpack(frame)["bp"] == Decimal("1.24")
    assert Decimal(1.24) != Decimal("1.24")


def test_msgpack_conversion_reaches_nested_lists_and_maps() -> None:
    frame = msgpack.packb({"a": [{"b": [2.5]}]})
    assert frame is not None
    assert decode_msgpack(frame) == {"a": [{"b": [Decimal("2.5")]}]}


def test_msgpack_that_is_not_msgpack_raises_a_wire_error() -> None:
    with pytest.raises(WireFormatError):
        decode_msgpack(b"\xc1not msgpack at all")


# --------------------------------------------------------------------------
# Non-finite numbers, which only the binary path can manufacture
# --------------------------------------------------------------------------
#
# `Decimal('Infinity')` and `Decimal('NaN')` are *successful* conversions of a
# value that is not a number, and what they do downstream diverges by member
# of the same exception family: `int(Decimal('NaN'))` raises `ValueError` and
# `int(Decimal('Infinity'))` raises `OverflowError`. The first was contained
# by every catch on the stream path and the second by none of them, so one
# `{"bs": inf}` frame escaped `_publish`, `_handle`, `run_session` and `run`
# -- all of which catch only `SocketClosed` -- and killed the socket with rule
# 9's close condition never recorded. Refused here instead, at the one place
# a non-finite `Decimal` can be manufactured from a wire value.

#: Every non-finite a float64 can carry. `nan` is in the list because it is
#: the case that *looked* covered, and covering one member of the family is
#: how the other got through.
NON_FINITE = (float("inf"), float("-inf"), float("nan"))


@pytest.mark.parametrize("value", NON_FINITE)
@pytest.mark.parametrize("field", ["bp", "ap", "bs", "as"])
def test_a_non_finite_is_refused_wherever_a_vendor_can_put_one(
    field: str, value: float
) -> None:
    """Prices *and* sizes, which is the half that was missing.

    ``_price_or_none`` refused a non-finite bid; ``bs`` and ``as`` went
    through ``as_int``, where an infinity is an ``OverflowError`` nothing on
    the stream path caught.
    """
    frame = msgpack.packb([{"T": "q", "S": "AAPL241220C00150000", field: value}])
    assert frame is not None
    with pytest.raises(WireFormatError, match="not a finite number"):
        decode_msgpack(frame)


@pytest.mark.parametrize("value", NON_FINITE)
def test_a_non_finite_nested_in_a_frame_is_refused_too(value: float) -> None:
    """The walk is recursive, so the refusal has to be."""
    frame = msgpack.packb({"a": [{"b": [value]}]})
    assert frame is not None
    with pytest.raises(WireFormatError, match="not a finite number"):
        decode_msgpack(frame)


def test_the_refusal_names_where_the_non_finite_was() -> None:
    """Rule 8's standard applied to a decode: the rule, and the inputs."""
    frame = msgpack.packb([{"S": "AAPL241220C00150000", "bs": float("inf")}])
    assert frame is not None
    with pytest.raises(WireFormatError) as caught:
        decode_msgpack(frame)
    assert "bs" in str(caught.value)


def test_no_decoded_frame_can_reach_int_of_infinity() -> None:
    """The escape itself, pinned. ``OverflowError`` is an ``ArithmeticError``.

    The first two lines are the hazard -- an infinity survives the conversion
    to ``Decimal`` and then raises out of the family the stream path did not
    catch. The last is that no frame can hand one to ``as_int`` any more.
    """
    with pytest.raises(OverflowError):
        int(Decimal("Infinity"))
    assert isinstance(Decimal("Infinity"), Decimal)

    frame = msgpack.packb({"S": "AAPL241220C00150000", "bs": float("inf")})
    assert frame is not None
    with pytest.raises(WireFormatError):
        decode_msgpack(frame)


def test_a_finite_frame_still_decodes() -> None:
    """The permit beside the refusal: a guard that refuses everything passes
    every test above and stops the feed working."""
    frame = msgpack.packb([{"T": "q", "bp": 1.24, "bs": 4, "ap": 1.34, "as": 5}])
    assert frame is not None
    quote = decode_msgpack(frame)[0]
    assert quote["bp"] == Decimal("1.24")
    assert as_int(quote["bs"]) == 4


@pytest.mark.parametrize("text", ["Infinity", "-Infinity", "NaN", "nan", "inf"])
def test_a_non_finite_money_string_is_refused_as_well(text: str) -> None:
    """The other door, and it is on the REST path rather than the socket.

    Alpaca returns money as strings, and ``Decimal('Infinity')`` parses from
    one as happily as from a float64. Refusing only at
    :func:`decode_msgpack` would leave ``"avg_entry_price": "NaN"`` able to
    manufacture the same value.
    """
    with pytest.raises(WireFormatError, match="not a finite number"):
        as_decimal(text)


def test_a_non_finite_decimal_is_not_a_count() -> None:
    """``as_int`` answers the family rather than letting it out.

    Reached only by a caller holding a ``Decimal`` from somewhere other than a
    decode; the refusal costs nothing and the ``OverflowError`` cost a socket.
    """
    with pytest.raises(WireFormatError, match="not a finite number"):
        as_int(Decimal("Infinity"))
    with pytest.raises(WireFormatError, match="not a finite number"):
        as_int(Decimal("NaN"))


def test_json_non_finite_arrives_as_a_float_and_is_refused_by_type() -> None:
    """Why fix A is msgpack-specific, stated as a test rather than as prose.

    ``json.loads`` routes ``NaN`` and ``Infinity`` through ``parse_constant``,
    not ``parse_float``, so the JSON path hands back a **float** -- and a
    float at the money boundary is the deliberately-untranslated ``TypeError``
    that every stream catch already contains. The binary path is the only one
    that can manufacture a non-finite ``Decimal``.
    """
    decoded = decode_json('{"qty": NaN, "price": Infinity}')
    assert isinstance(decoded["qty"], float)
    assert isinstance(decoded["price"], float)
    with pytest.raises(TypeError):
        as_decimal(decoded["price"])
    with pytest.raises(TypeError):
        as_int(decoded["qty"])


# --------------------------------------------------------------------------
# decode_json -- every way the decoder refuses a body is a WireFormatError
# --------------------------------------------------------------------------

#: Bodies ``json.loads`` refuses with something other than ``JSONDecodeError``,
#: each with the exception it raises. ``decode_json`` must convert all three,
#: or every caller that catches ``WireFormatError`` lets them escape untyped.
_REFUSED_OUTRIGHT: dict[str, tuple[str, type[BaseException]]] = {
    # Past Python's 4,300-digit int conversion limit: a plain ValueError.
    "5000-digit-integer": ('{"n": ' + "9" * 5_000 + "}", ValueError),
    # Past the recursion limit: RecursionError.
    "nested-100000-deep": ("[" * 100_000 + "]" * 100_000, RecursionError),
    # Every JSON float is parsed as a Decimal, and an exponent past what a
    # Decimal can hold raises decimal.InvalidOperation, an ArithmeticError.
    # ``1e999999999999`` is *not* past it: on a 64-bit build a Decimal holds an
    # exponent of up to 18 digits, so that body decodes to
    # ``Decimal('1E+999999999999')``.
    "overflowing-exponent": ('{"n": 1e999999999999999999999}', InvalidOperation),
}


@pytest.mark.parametrize("kind", list(_REFUSED_OUTRIGHT))
def test_a_body_the_decoder_cannot_hold_is_a_wire_error_that_quotes_none_of_it(
    kind: str,
) -> None:
    body, raised = _REFUSED_OUTRIGHT[kind]
    with pytest.raises(WireFormatError) as caught:
        decode_json(body)
    # The original is chained, not lost: a log keyed on the cause still tells
    # the three apart.
    cause = caught.value.__cause__
    assert isinstance(cause, raised)
    assert not isinstance(cause, json.JSONDecodeError)
    # Rule 6: the message names the failure, and quotes no part of the body.
    message = str(caught.value)
    assert type(cause).__name__ in message
    quoted = {body[i : i + 4] for i in range(len(body) - 3)} & {
        message[i : i + 4] for i in range(len(message) - 3)
    }
    assert not quoted, f"{kind}: the message quotes {sorted(quoted)!r} from the body"


def test_a_body_that_is_not_json_is_still_a_wire_error() -> None:
    """The one failure ``decode_json`` always converted, as the control."""
    with pytest.raises(WireFormatError, match="not JSON") as caught:
        decode_json("<html>")
    assert isinstance(caught.value.__cause__, json.JSONDecodeError)


def test_wire_format_error_is_a_value_error() -> None:
    """Why a caller's ``except ValueError`` still catches every conversion."""
    assert issubclass(WireFormatError, ValueError)


# --------------------------------------------------------------------------
# operator_text -- the boundary for owner-typed free text (rule 6)
# --------------------------------------------------------------------------
#
# Every value below is an obviously fake dummy. The key-shaped ones are
# assembled from halves so the repository's credential sweep
# (tests/fixtures/test_record_alpaca.py) does not have to excuse them.

#: Deliberately **shorter than 32 characters**, so the long-run shape cannot
#: catch it: redacting it proves the configured-URL derivation, not the shape.
_FAKE_HOOK_TOKEN = "fake-hook-token-xyz0"
_FAKE_HOOK_ID = "123456789012345678"
_FAKE_HOOK = f"https://discord.com/api/webhooks/{_FAKE_HOOK_ID}/{_FAKE_HOOK_TOKEN}"


def test_operator_text_leaves_plain_prose_untouched() -> None:
    reason = "checking the AAPL241220C00150000 fill by hand; back after lunch"
    assert operator_text(reason) == reason


def test_operator_text_keeps_an_occ_symbol_that_starts_like_a_key_id() -> None:
    # AKAM is an optionable root and ``AK`` is a live key-id prefix. Naming the
    # contract is the point of such a reason, so the key-id shape excludes OCC.
    reason = "halting: AKAM251219C00150000 printed at zero"
    assert operator_text(reason) == reason


def test_operator_text_redacts_a_configured_secret() -> None:
    out = operator_text(
        "pasted dummy-secret-xyz by mistake", secrets=("dummy-secret-xyz",)
    )
    assert out == f"pasted {REDACTED} by mistake"


@pytest.mark.parametrize(
    "fragment",
    [
        _FAKE_HOOK,
        f"/api/webhooks/{_FAKE_HOOK_ID}/{_FAKE_HOOK_TOKEN}",
        f"{_FAKE_HOOK_ID}/{_FAKE_HOOK_TOKEN}",
        _FAKE_HOOK_TOKEN,
    ],
)
def test_operator_text_redacts_every_part_of_a_configured_webhook(
    fragment: str,
) -> None:
    out = operator_text(f"see {fragment} now", secrets=(_FAKE_HOOK,))
    assert _FAKE_HOOK_TOKEN not in out
    assert REDACTED in out


@pytest.mark.parametrize(
    "credential",
    [
        # Unconfigured webhook URLs, on every host Discord serves them from.
        "https://discord.com/api/webhooks/1/short",
        "https://canary.discord.com/api/webhooks/1/short",
        "https://ptb.discordapp.com/api/v10/webhooks/1/short",
        # Anthropic-shaped key.
        "sk-ant-api03-filler",
        # Alpaca key-id shape, paper and live.
        "PK" + "PLANTEDPLANTED00",
        "AK" + "PLANTEDPLANTED00",
        # Long unbroken base64/hex-ish runs.
        "0123456789abcdef" * 2,
        "ZmFrZS1ub3Qt" + "YS1zZWNyZXQ+" + "anVzdC1maWxs/ZXI=",
    ],
)
def test_operator_text_redacts_unconfigured_credential_shapes(credential: str) -> None:
    out = operator_text(f"oops {credential} pasted")
    assert out == f"oops {REDACTED} pasted"


def test_operator_text_fits_its_limit_even_when_redaction_lengthens_it() -> None:
    # A three-character secret becomes ten characters, so a 255-character
    # reason grows past the column. The bound holds *after* redaction.
    reason = " ".join(["abc"] * 64)
    assert len(reason) == 255
    out = operator_text(reason, secrets=("abc",), limit=256)
    assert len(out) <= 256
    assert "abc" not in out


def test_operator_text_applies_extra_patterns_before_the_credential_shapes() -> None:
    """The log formatter's keyword. Before, so a query value redacted by the
    extra shape leaves its parameter name readable rather than being taken,
    name and all, by the 32-run (``_`` and ``=`` are inside that class)."""
    import re

    value = "z" * 40
    text = f"GET /x?a=1&api_key={value}"
    extra = re.compile(r"(?<=[?&]api_key=)[A-Za-z0-9]+")
    assert operator_text(text, patterns=(extra,)) == f"GET /x?a=1&api_key={REDACTED}"
    # Without it, the shapes alone still redact -- the name goes too.
    assert operator_text(text) == f"GET /x?a=1&{REDACTED}"


def test_operator_text_without_extra_patterns_is_unchanged() -> None:
    reason = "halting: AKAM261218C00100000 printed at zero, PKWIREWIREWIREWIRE"
    assert operator_text(reason, patterns=()) == operator_text(reason)


def test_url_secrets_splits_a_webhook_into_its_authenticating_parts() -> None:
    parts = url_secrets(_FAKE_HOOK)
    assert parts[0] == _FAKE_HOOK
    assert _FAKE_HOOK_TOKEN in parts
    assert _FAKE_HOOK_ID in parts
    assert url_secrets("") == ()


#: An unbalanced IPv6 bracket: ``urllib.parse.urlsplit`` raises ``ValueError``
#: on it. A dummy value, like every URL in this file.
_MALFORMED_HOOK_TOKEN = "dummy-token-not-real"
_MALFORMED_HOOK = f"https://[::1/api/webhooks/1/{_MALFORMED_HOOK_TOKEN}"


@pytest.mark.risk
def test_url_secrets_never_raises_on_a_malformed_url() -> None:
    """The Discord sink's constructor calls this; a raise aborted the lifespan."""
    parts = url_secrets(_MALFORMED_HOOK)
    assert parts[0] == _MALFORMED_HOOK
    assert _MALFORMED_HOOK_TOKEN in parts
    # Longest first, so the whole value is replaced before any part of it.
    assert list(parts) == sorted(parts, key=len, reverse=True)


@pytest.mark.risk
def test_url_secrets_on_a_malformed_url_splits_query_and_fragment_too() -> None:
    parts = url_secrets(f"{_MALFORMED_HOOK}?wait=true")
    assert _MALFORMED_HOOK_TOKEN in parts


@pytest.mark.risk
def test_operator_text_redacts_a_malformed_webhooks_token_on_its_own() -> None:
    # The token is 20 characters: under the 32-character shape, and the host
    # is not Discord's, so only expansion of the configured value catches it.
    out = operator_text(
        f"halting, see {_MALFORMED_HOOK_TOKEN}", secrets=(_MALFORMED_HOOK,)
    )
    assert _MALFORMED_HOOK_TOKEN not in out
    assert "halting" in out


# --------------------------------------------------------------------------
# as_datetime: the msgpack Timestamp ext the option stream sends as ``t``
# --------------------------------------------------------------------------
#
# Found live on 2026-09-29: every option-stream quote was refused with
# *"expected an RFC-3339 timestamp, got Timestamp(seconds=1790707644,
# nanoseconds=970813166)"*. The option stream is msgpack and stamps ``t`` as
# the Timestamp extension (type -1), not a string; the test frames had packed
# ``t`` as a string, so the suite never saw the shape the vendor sends.

_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def test_a_msgpack_timestamp_is_the_exact_instant_truncated_to_microseconds() -> None:
    stamp = msgpack.Timestamp(seconds=1790707644, nanoseconds=970813166)
    got = as_datetime(stamp)
    assert got == datetime(2026, 9, 29, 18, 47, 24, 970813, tzinfo=timezone.utc)
    assert got.utcoffset() == timedelta(0)


@pytest.mark.parametrize(
    ("nanoseconds", "microseconds"),
    [(0, 0), (999, 0), (1000, 1), (1999, 1), (999_999_999, 999_999)],
)
def test_the_nanosecond_tail_is_truncated_never_rounded(
    nanoseconds: int, microseconds: int
) -> None:
    """Truncated, like the RFC-3339 path: 999ns is 0us, and 999_999_999ns
    never rounds up into the next second."""
    got = as_datetime(msgpack.Timestamp(seconds=0, nanoseconds=nanoseconds))
    assert got == _EPOCH + timedelta(microseconds=microseconds)


def test_a_timestamp_before_the_epoch_is_read_exactly() -> None:
    got = as_datetime(msgpack.Timestamp(seconds=-1, nanoseconds=500_000_000))
    assert got == datetime(1969, 12, 31, 23, 59, 59, 500000, tzinfo=timezone.utc)


@pytest.mark.parametrize(
    "stamp",
    [
        msgpack.Timestamp(seconds=1790707644, nanoseconds=970813166),  # ts64
        msgpack.Timestamp(seconds=1790707644, nanoseconds=0),  # ts32
        msgpack.Timestamp(seconds=2**34 + 5, nanoseconds=1000),  # ts96
    ],
    ids=["ts64", "ts32", "ts96"],
)
def test_every_timestamp_width_survives_the_msgpack_decoder(
    stamp: msgpack.Timestamp,
) -> None:
    frame = msgpack.packb([{"T": "q", "t": stamp}], use_bin_type=True)
    decoded = decode_msgpack(frame)
    assert decoded[0]["t"] == stamp
    assert as_datetime(decoded[0]["t"]) == _EPOCH + timedelta(
        seconds=stamp.seconds, microseconds=stamp.nanoseconds // 1000
    )


def test_a_timestamp_past_the_datetime_range_is_a_wire_error() -> None:
    with pytest.raises(WireFormatError):
        as_datetime(msgpack.Timestamp(seconds=2**40, nanoseconds=0))


@pytest.mark.parametrize(
    "value",
    [
        1790707644,
        1790707644.97,
        Decimal("1790707644.970813166"),
        True,
        None,
        b"2026-09-29T18:47:24Z",
        msgpack.ExtType(5, bytes([0, 1])),
        datetime(2026, 9, 29, 18, 47, 24, tzinfo=timezone.utc),
    ],
    ids=["int", "float", "decimal", "bool", "none", "bytes", "other-ext", "datetime"],
)
def test_anything_but_a_string_or_a_msgpack_timestamp_is_refused(value: object) -> None:
    """An epoch number is refused rather than guessed at (seconds? ms? ns?),
    and a ready-made ``datetime`` is not a wire value: nothing decoded
    produces one, so accepting it would only widen the boundary."""
    with pytest.raises(WireFormatError):
        as_datetime(value)


def test_the_rfc3339_path_is_unchanged() -> None:
    assert as_datetime("2026-09-14T13:30:01.123456789Z") == datetime(
        2026, 9, 14, 13, 30, 1, 123456, tzinfo=timezone.utc
    )
    with pytest.raises(WireFormatError):
        as_datetime("not a timestamp")


# --------------------------------------------------------------------------
# mask_account_number -- the cash-session confirm's one identifier
# --------------------------------------------------------------------------


def test_an_account_number_masks_to_its_last_four() -> None:
    from corollary.wire import mask_account_number

    assert mask_account_number("PA3ABCD1234") == "••••1234"
    assert mask_account_number("  612345678 ") == "••••5678"


@pytest.mark.parametrize("raw", [None, "", "   ", "1234", "123", 12345678])
def test_an_account_number_too_short_or_absent_has_no_mask(raw: object) -> None:
    """Four characters or fewer would *be* the number, so there is no mask."""
    from corollary.wire import mask_account_number

    assert mask_account_number(raw) is None


# -- a decoded number too large to be an int ---------------------------------
#
# `decode_json` parses every JSON float as a Decimal, and a Decimal holds an
# exponent near 10**18, so `1e999999999999` decodes. Turning it into an int is
# what fails: `int()` of it raised a raw MemoryError, and a smaller exponent is
# worse -- `int(Decimal("1e99999999"))` ran past 20 s without finishing, on the
# loop that serves the socket it arrived on.


def test_the_int_digit_bound_is_the_decoders_own_integer_limit() -> None:
    """A JSON integer literal past this many digits is already refused whole
    by `decode_json` (Python's own str-to-int limit), so the same number
    spelled with an exponent is held to the same ceiling."""
    assert MAX_INT_DIGITS == sys.int_info.default_max_str_digits == 4_300


@pytest.mark.parametrize(
    "value, expected",
    [
        pytest.param(Decimal("1e4299"), 10**4299, id="4300-digits-exactly"),
        pytest.param(Decimal("-1e4299"), -(10**4299), id="negative-4300-digits"),
        pytest.param(Decimal("9" * 4_300), int("9" * 4_300), id="largest-4300-digit"),
        pytest.param(Decimal("1786492800"), 1786492800, id="an-epoch-second"),
        pytest.param(Decimal("1.7864928E+18"), 1786492800000000000, id="an-epoch-ns"),
        pytest.param(Decimal("12.9"), 12, id="truncates-as-before"),
        pytest.param(Decimal("0E+999999999999"), 0, id="zero-at-any-exponent"),
        pytest.param(Decimal("1E-999999999999"), 0, id="a-tiny-fraction"),
    ],
)
def test_a_decimal_inside_the_bound_converts_exactly_as_int_did(
    value: Decimal, expected: int
) -> None:
    assert decimal_to_int(value) == expected
    assert as_int(value) == expected


@pytest.mark.parametrize(
    "value",
    [
        pytest.param(Decimal("1e4300"), id="4301-digits"),
        pytest.param(Decimal("-1e4300"), id="negative-4301-digits"),
        pytest.param(Decimal("1e999999999999"), id="memoryerror-before"),
        # Before the bound this one did not fail at all: it hung in int().
        pytest.param(Decimal("1e99999999"), id="hung-before"),
    ],
)
def test_a_decimal_past_the_bound_is_refused_typed_and_quotes_no_digits(
    value: Decimal,
) -> None:
    for convert in (decimal_to_int, as_int):
        with pytest.raises(WireFormatError) as raised:
            convert(value)
        message = str(raised.value)
        # The digit count, never the digits: the value is the sender's.
        assert str(MAX_INT_DIGITS) in message.replace(",", "")
        assert len(message) < ERROR_BODY_MAX


def test_a_body_with_a_huge_exponent_no_longer_reaches_as_int() -> None:
    """The reported path end to end. It used to decode, leaving the count to be
    refused in ``as_int``; the exponent bound now refuses it at the decoder, so
    ``decimal_to_int`` is the second line rather than the only one."""
    with pytest.raises(WireFormatError):
        decode_json('{"volume": 1e999999999999}')


@pytest.mark.parametrize("value", [Decimal("NaN"), Decimal("Infinity"), Decimal("-Infinity")])
def test_a_non_finite_decimal_is_still_refused_by_the_shared_conversion(
    value: Decimal,
) -> None:
    with pytest.raises(WireFormatError, match="not a finite number"):
        decimal_to_int(value)


# -- the exponent bound, where numbers enter ---------------------------------
#
# A Decimal with a huge exponent is a valid number to `json.loads` and to
# `Decimal`, and ruinous downstream: `int(Decimal("1e99999999"))` hangs for many
# seconds and `format(Decimal("1e-99999999"), "f")` exhausts memory, on the one
# event loop rule 9's watchdog shares. So every number is held, where it enters,
# to `-MAX_ADJUSTED_EXPONENT <= adjusted() <= MAX_ADJUSTED_EXPONENT`. Nothing in
# this section can hang: each refusal is asserted on the decode or the
# coercion, which build a Decimal and never convert it.

#: Values a vendor or a client really sends, each as the literal text it
#: arrives as. Every one must be admitted, by the decoder and by as_decimal.
REALISTIC_NUMBERS: list[str] = [
    "4.15",  # a price
    "99728.08",  # the largest figure on this account
    "100.0",  # a quantity written as a float
    "1.7864928E+18",  # an epoch in ns, written as a float
    "1786492800000000000.0",  # the same, spelled out
    "1e-12",  # a tiny rate
    "1E-10",  # the composite's raw quantum
    "0E+2",  # a zero carrying an exponent, as Decimal arithmetic writes one
    "0E-8",
    "0.00000000",
    "-0.0",
    "5e-324",  # the smallest float64 a serializer can print
    "2.2250738585072014e-308",  # the smallest normal float64
    "1.7976931348623157e+308",  # the largest float64
    "-1.7976931348623157e+308",
]

#: The bound's own edge, admitted: a leading digit exactly 4,299 places out.
AT_THE_BOUND: list[str] = [
    "1e4299",
    "-1e4299",
    "9.999e4299",
    "1e-4299",
    "-1e-4299",
    "0E+4299",
    "0E-4299",
]

#: One place past it, and the values that hung or exhausted memory before.
PAST_THE_BOUND: list[str] = [
    "1e4300",
    "-1e4300",
    "1e-4300",
    "-1e-4300",
    "0E+4300",
    "0E-4300",
    "1e99999999",  # int() hung on it
    "1e-99999999",  # format(..., "f") exhausts memory on it
    "0E-99999999",  # and on this zero
    "0E+99999999",
    "1e999999999999",  # int() raised a raw MemoryError on it
]


def _quotes_any_of(message: str, literal: str) -> set[str]:
    """Every four-character run of ``literal`` that also appears in ``message``."""
    return {literal[i : i + 4] for i in range(len(literal) - 3)} & {
        message[i : i + 4] for i in range(len(message) - 3)
    }


def test_the_exponent_bound_is_the_int_digit_bound() -> None:
    """A leading digit 4,299 places up is a 4,300-digit integer: the most
    ``decimal_to_int`` converts and the most a JSON integer literal may have.
    The bound and the conversion agree, so a decoded number never reaches the
    second line of defence."""
    assert MAX_ADJUSTED_EXPONENT == MAX_INT_DIGITS - 1 == 4_299
    assert decimal_to_int(Decimal("9" * MAX_INT_DIGITS)) == int("9" * MAX_INT_DIGITS)


@pytest.mark.risk
@pytest.mark.parametrize("literal", REALISTIC_NUMBERS + AT_THE_BOUND)
def test_a_realistic_number_is_admitted_by_the_decoder_exactly(literal: str) -> None:
    decoded = decode_json('{"n": ' + literal + "}")["n"]
    assert isinstance(decoded, Decimal)
    assert decoded == Decimal(literal)
    assert str(decoded) == str(Decimal(literal))


@pytest.mark.risk
@pytest.mark.parametrize("literal", REALISTIC_NUMBERS + AT_THE_BOUND)
def test_a_realistic_number_is_admitted_by_as_decimal_in_every_shape(
    literal: str,
) -> None:
    exact = Decimal(literal)
    assert str(as_decimal(literal)) == str(exact)
    assert str(as_decimal(exact)) == str(exact)
    assert bounded_decimal(exact) is exact


@pytest.mark.risk
@pytest.mark.parametrize("literal", PAST_THE_BOUND)
def test_a_number_past_the_bound_is_refused_by_the_decoder_quoting_none_of_it(
    literal: str,
) -> None:
    with pytest.raises(WireFormatError) as caught:
        decode_json('{"n": ' + literal + "}")
    message = str(caught.value)
    assert f"{MAX_ADJUSTED_EXPONENT:,}" in message
    assert not _quotes_any_of(message, literal), message


@pytest.mark.risk
@pytest.mark.parametrize("literal", PAST_THE_BOUND)
def test_a_number_past_the_bound_is_refused_by_as_decimal_in_every_shape(
    literal: str,
) -> None:
    for shape in (literal, f"  {literal} ", Decimal(literal)):
        with pytest.raises(WireFormatError) as caught:
            as_decimal(shape)
        message = str(caught.value)
        assert f"{MAX_ADJUSTED_EXPONENT:,}" in message
        assert not _quotes_any_of(message, literal), message


@pytest.mark.risk
def test_an_integer_is_held_to_the_same_bound() -> None:
    """A JSON integer past 4,300 digits never decodes (Python's own limit), so
    as_decimal sees one only if a process raised that limit. The bound does
    not depend on the process setting."""
    assert as_decimal(10**MAX_ADJUSTED_EXPONENT) == Decimal(10**MAX_ADJUSTED_EXPONENT)
    with pytest.raises(WireFormatError):
        as_decimal(10 ** (MAX_ADJUSTED_EXPONENT + 1))


def test_a_json_integer_past_the_digit_limit_is_typed_and_a_4300_digit_one_decodes() -> None:
    """``parse_int`` is left to Python's own 4,300-digit limit; its refusal is
    already a WireFormatError (see ``_REFUSED_OUTRIGHT``). The largest integer
    it admits is exactly the largest as_decimal admits."""
    largest = "9" * MAX_INT_DIGITS
    decoded = decode_json('{"n": ' + largest + "}")["n"]
    assert decoded == int(largest)
    assert as_decimal(decoded) == Decimal(largest)
    with pytest.raises(WireFormatError):
        decode_json('{"n": ' + largest + "9}")


@pytest.mark.risk
@pytest.mark.parametrize("value", [Decimal("NaN"), Decimal("sNaN"), Decimal("Infinity")])
def test_a_non_finite_decimal_is_refused_by_the_bound_too(value: Decimal) -> None:
    """``adjusted()`` of a NaN is 0, so finiteness is checked first: a value
    that is not a number is never "inside" the bound."""
    with pytest.raises(WireFormatError, match="not finite"):
        bounded_decimal(value)
    with pytest.raises(WireFormatError):
        as_decimal(value)


def test_json_non_finite_still_arrives_as_a_float_past_the_bound() -> None:
    """``NaN`` and ``Infinity`` go through ``parse_constant``, not
    ``parse_float``, so the bound does not see them; as_decimal's TypeError
    still does (``test_json_non_finite_arrives_as_a_float_and_is_refused_by_type``)."""
    assert isinstance(decode_json("[NaN]")[0], float)


@pytest.mark.parametrize(
    "value", [5e-324, -5e-324, 2.2250738585072014e-308, 1.7976931348623157e308]
)
def test_a_msgpack_float_cannot_carry_an_exponent_past_the_bound(value: float) -> None:
    """A float64's leading digit sits within 324 places of the point, so
    ``_decimalise`` never builds a Decimal near the bound: its extremes decode,
    and pass as_decimal unchanged."""
    decoded = decode_msgpack(msgpack.packb({"p": value}))["p"]
    assert decoded == Decimal(repr(value))
    assert abs(decoded.adjusted()) <= 324
    assert as_decimal(decoded) is decoded


@pytest.mark.risk
def test_a_msgpack_string_past_the_bound_is_refused_where_it_is_read() -> None:
    """msgpack leaves a string a string; the bound reaches it in as_decimal."""
    decoded = decode_msgpack(msgpack.packb({"p": "1e99999999"}))
    with pytest.raises(WireFormatError):
        as_decimal(decoded["p"])


# --------------------------------------------------------------------------
# Refusal wording (PR #77's owner follow-ups): a bound refusal is its own
# type, and a quoted vendor string is bounded.
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "value", ["1e5000", "-1e-5000", Decimal("1e5000"), Decimal("-1e-4300")]
)
def test_an_exponent_bound_refusal_is_its_own_wire_format_error(value: object) -> None:
    """Told apart by type, never by message text, and still caught as before.

    Every existing ``except WireFormatError`` / ``except ValueError`` must keep
    catching it, so it is a subclass of both.
    """
    from corollary.wire import NumberPastBound

    with pytest.raises(NumberPastBound) as caught:
        as_decimal(value)
    assert isinstance(caught.value, WireFormatError)
    assert isinstance(caught.value, ValueError)
    message = str(caught.value)
    assert f"{MAX_ADJUSTED_EXPONENT:,}" in message
    assert "5000" not in message and "4300" not in message


@pytest.mark.parametrize("value", ["abc", "NaN", "Infinity", Decimal("NaN")])
def test_a_value_that_is_not_a_finite_number_is_not_a_bound_refusal(value: object) -> None:
    from corollary.wire import NumberPastBound

    with pytest.raises(WireFormatError) as caught:
        as_decimal(value)
    assert not isinstance(caught.value, NumberPastBound)


def test_the_decoders_bound_refusal_is_the_same_type() -> None:
    from corollary.wire import NumberPastBound

    with pytest.raises(NumberPastBound):
        decode_json('{"eps": 1e5000}')


def test_bounded_repr_quotes_a_short_value_exactly_as_repr_does() -> None:
    from corollary.wire import bounded_repr

    assert bounded_repr("abc") == repr("abc")
    assert bounded_repr("") == "''"


def test_bounded_repr_truncates_a_long_value_and_states_its_length() -> None:
    from corollary.wire import QUOTED_VALUE_MAX, bounded_repr

    text = bounded_repr("7" * 3_000_000)
    assert text.startswith(repr("7" * QUOTED_VALUE_MAX))
    assert "3,000,000 characters" in text
    assert len(text) < QUOTED_VALUE_MAX + 64
    # Exactly at the cap is quoted whole; one past it is cut.
    assert bounded_repr("7" * QUOTED_VALUE_MAX) == repr("7" * QUOTED_VALUE_MAX)
    assert "characters" in bounded_repr("7" * (QUOTED_VALUE_MAX + 1))


@pytest.mark.parametrize(
    "value",
    ["x" * 2_000_000, "NaN" + "1" * 2_000_000],
    ids=["not a number", "not finite (NaN with a payload)"],
)
def test_a_long_vendor_string_is_quoted_bounded_by_as_decimal(value: str) -> None:
    with pytest.raises(WireFormatError) as caught:
        as_decimal(value)
    message = str(caught.value)
    assert len(message) < 200
    assert f"{len(value):,} characters" in message
    assert value[:16] in message


def test_a_long_vendor_string_is_quoted_bounded_by_the_date_readers() -> None:
    from corollary.wire import as_date

    value = "2026-" + "9" * 2_000_000
    for read in (as_datetime, as_date):
        with pytest.raises(WireFormatError) as caught:
            read(value)
        message = str(caught.value)
        assert len(message) < 200
        assert f"{len(value):,} characters" in message


def _linked(error: BaseException) -> list[BaseException]:
    """``error`` and everything reachable from it by ``__cause__`` or ``__context__``."""
    seen: list[BaseException] = []
    pending: list[BaseException] = [error]
    while pending:
        current = pending.pop()
        if any(current is known for known in seen):
            continue
        seen.append(current)
        pending.extend(e for e in (current.__cause__, current.__context__) if e is not None)
    return seen


@pytest.mark.parametrize(
    "read", [as_datetime, as_date, as_decimal], ids=["as_datetime", "as_date", "as_decimal"]
)
def test_a_refusals_chained_errors_do_not_carry_the_long_string(read: Any) -> None:
    """Bounding the message is not enough if the chain still holds the whole string.

    ``fromisoformat`` quotes its entire argument in its own ``ValueError``, so a
    refusal chained to it carried the vendor's string, whole, into any logged
    traceback. ``as_decimal``'s chained ``InvalidOperation`` (the C
    implementation's) quotes nothing, and this pins that it stays so.
    """
    value = "x" * 2_000_000
    unbounded = value[: QUOTED_VALUE_MAX + 1]
    with pytest.raises(WireFormatError) as caught:
        read(value)
    for linked in _linked(caught.value):
        assert unbounded not in str(linked), type(linked).__name__
    printed = "".join(traceback.format_exception(caught.value))
    assert unbounded not in printed
