"""The stored Fear & Greed composite, read and shaped for the API (step 8, U7).

Spec ``docs/superpowers/specs/2026-11-17-phase-3-step-8-composite.md``,
*Design -> API* and C8-C10, C14, C15.

**One function feeds two routes (C10).** ``GET /api/news/composite`` serves
:func:`composite_response`; ``GET /api/markets/pulse`` embeds
:func:`composite_summary`. The first is built *from* the second -- the head of
the News response is literally the summary's fields -- so Pulse and the gauge
cannot disagree about ``asOf``, ``composite`` or ``componentsAveraged``. Each
route calls :func:`read_stored_composite` in its own request; nothing here
caches a composite.

Here rather than in either route module because ``routes/news.py`` already
imports ``routes/markets.py``, so the helper both need lives beside them.

What this module adds to U2's reading, and nothing more
-------------------------------------------------------

* **The load.** U2's contract: load from ``load_start(expected_as_of(now))``,
  and on :class:`IncompleteLoad` reload **once** from ``needed_from``.
* **Display text.** Each component's ``name``, ``proxy``, ``description`` and
  ``rawLabel``. C2 gives the *proxy of* column (U1 carries it as
  ``ComponentSpec.proxy_of``, reused here); the rest is wording.
* **Seven rows when there is no as-of session.** U2 returns no component
  readings when no Alpaca row exists (``no_rows``); the spec serves seven
  rows always, so each is served as ``no_value`` with U2's own wording.
* **z rounded for display.** U2 computes z to 40 digits; a 40-digit decimal
  cannot round-trip a JSON number, and :data:`~corollary.api.schemas.JsonMoney`
  would log a lossy serialization on every request. The score was computed
  from the unrounded value, and nothing reads the served z back.

Nothing here derives a number U2 does not: no score, no composite, no change.
"""

import logging
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal
from typing import Final

from sqlalchemy.orm import Session

from corollary.api.schemas import (
    Composite,
    CompositeComponent,
    CompositeExclusion,
    CompositeOrientation,
    CompositePrevious,
    CompositeSummary,
    CompositeUnavailableCode,
)
from corollary.data.macro.components import COMPONENT_SPECS, ComponentKey, Orientation
from corollary.data.macro.composite import (
    FORMING_NEEDS,
    CompositeReading,
    ComponentReading,
    ExclusionReason,
    IncompleteLoad,
    UnavailableReason,
    expected_as_of,
    load_start,
    read_composite,
)
from corollary.data.macro.store import load_window

__all__ = [
    "COMPONENT_DISPLAY",
    "Z_DISPLAY_QUANTUM",
    "ComponentDisplay",
    "StoredComposite",
    "composite_response",
    "composite_summary",
    "raw_label",
    "read_stored_composite",
]

logger = logging.getLogger(__name__)

#: z as served: four places, half-even. Display only -- see the module docstring.
Z_DISPLAY_QUANTUM: Final = Decimal("0.0001")

_TENTH: Final = Decimal("0.1")
_HUNDREDTH: Final = Decimal("0.01")
_HUNDRED: Final = Decimal(100)


@dataclass(frozen=True)
class ComponentDisplay:
    """The words for one component. ``proxy_of`` comes from U1's table (C2)."""

    name: str
    proxy: str

    def description(self, key: ComponentKey) -> str:
        return f"{self.proxy}, a proxy of {COMPONENT_SPECS[key].proxy_of}."


#: C2's seven rows in words. Names match the News page's existing labels.
COMPONENT_DISPLAY: Final[dict[ComponentKey, ComponentDisplay]] = {
    ComponentKey.MOMENTUM: ComponentDisplay(
        "Momentum", "SPY vs its 125-session MA"
    ),
    ComponentKey.STRENGTH: ComponentDisplay(
        "Strength", "52-week highs vs lows across the sector funds' holdings"
    ),
    ComponentKey.BREADTH: ComponentDisplay(
        "Breadth", "advancing vs declining volume across the sector funds' holdings"
    ),
    ComponentKey.PUT_CALL: ComponentDisplay(
        "Put/call ratio", "SPY options put volume vs call volume"
    ),
    ComponentKey.VOLATILITY: ComponentDisplay(
        "Volatility", "VIX close vs its 50-observation mean"
    ),
    ComponentKey.SAFE_HAVEN: ComponentDisplay(
        "Safe-haven demand", "SPY vs TLT 20-session total return"
    ),
    ComponentKey.JUNK_BOND: ComponentDisplay(
        "Junk bond demand", "ICE BofA US High Yield OAS (FRED BAMLH0A0HYM2)"
    ),
}

_ORIENTATION: Final[dict[Orientation, CompositeOrientation]] = {
    Orientation.POSITIVE: "greed_up",
    Orientation.NEGATIVE: "fear_up",
}

_EXCLUSION: Final[dict[ExclusionReason, CompositeExclusion]] = {
    ExclusionReason.FORMING: "forming",
    ExclusionReason.STALE: "stale",
    ExclusionReason.NO_VARIANCE: "no_variance",
    ExclusionReason.NO_VALUE: "no_value",
}

_UNAVAILABLE: Final[dict[UnavailableReason, CompositeUnavailableCode]] = {
    UnavailableReason.NO_ROWS: "no_rows",
    UnavailableReason.NO_USABLE_COMPONENTS: "no_usable_components",
}


# --------------------------------------------------------------------------
# The load (U2's contract)
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class StoredComposite:
    """U2's reading, and the first session the rows behind it were loaded from."""

    reading: CompositeReading
    loaded_from: date


def read_stored_composite(session: Session, *, now: datetime) -> StoredComposite:
    """Load from ``load_start(expected_as_of(now))``; on a short load, reload once.

    The reload cannot raise again unless rows are deleted between the two
    loads (``composite.py``'s module docstring). If it does, it propagates:
    a window computed short would silently move z, and a 500 is the honest
    answer to a store changing underneath one request.
    """
    loaded_from = load_start(expected_as_of(now))
    try:
        reading = read_composite(
            load_window(session, ComponentKey, loaded_from=loaded_from),
            now=now,
            loaded_from=loaded_from,
        )
    except IncompleteLoad as short:
        logger.info(
            "composite reload: as of %s the windows start %s, before the first load's %s",
            short.as_of,
            short.needed_from,
            short.loaded_from,
            extra={
                "event": "composite_reload",
                "rule": "read_composite never scores a short window; reload once from needed_from",
                "as_of": short.as_of.isoformat(),
                "loaded_from": short.loaded_from.isoformat(),
                "needed_from": short.needed_from.isoformat(),
                "at": datetime.now(timezone.utc).isoformat(),
            },
        )
        loaded_from = short.needed_from
        reading = read_composite(
            load_window(session, ComponentKey, loaded_from=loaded_from),
            now=now,
            loaded_from=loaded_from,
        )
    return StoredComposite(reading=reading, loaded_from=loaded_from)


# --------------------------------------------------------------------------
# Words
# --------------------------------------------------------------------------


def _places(value: Decimal, quantum: Decimal) -> str:
    return f"{value.quantize(quantum, rounding=ROUND_HALF_UP):f}"


def _pct(fraction: Decimal) -> str:
    """A fraction as a percent magnitude, one place: ``0.0213`` -> ``2.1``."""
    return _places(abs(fraction) * _HUNDRED, _TENTH)


def raw_label(key: ComponentKey, raw: Decimal, members: int | None) -> str:
    """The latest raw value in words (C15: display only). Exact decimals, half-up."""
    if key is ComponentKey.MOMENTUM:
        if raw == 0:
            return "SPY at its 125-session MA"
        side = "above" if raw > 0 else "below"
        return f"SPY {_pct(raw)}% {side} its 125-session MA"
    if key is ComponentKey.STRENGTH:
        names = f"{members} names" if members is not None else "the universe"
        if raw == 0:
            return f"52-week highs equal lows across {names}"
        lead, trail = ("highs", "lows") if raw > 0 else ("lows", "highs")
        return f"52-week {lead} exceed {trail} by {_pct(raw)}% of {names}"
    if key is ComponentKey.BREADTH:
        if raw == 0:
            return "advancing volume equals declining volume"
        lead, trail = ("advancing", "declining") if raw > 0 else ("declining", "advancing")
        return f"{lead.capitalize()} volume exceeds {trail} by {_pct(raw)}% of the total"
    if key is ComponentKey.PUT_CALL:
        return f"SPY put/call volume ratio {_places(raw, _HUNDREDTH)}"
    if key is ComponentKey.VOLATILITY:
        if raw == 0:
            return "VIX at its 50-observation mean"
        side = "above" if raw > 0 else "below"
        return f"VIX {_pct(raw)}% {side} its 50-observation mean"
    if key is ComponentKey.SAFE_HAVEN:
        if raw == 0:
            return "SPY's 20-session return equals TLT's"
        side = "leads" if raw > 0 else "trails"
        return f"SPY's 20-session return {side} TLT's by {_pct(raw)} points"
    # JUNK_BOND: the OAS as published, in percent.
    return f"High-yield OAS {_places(raw, _HUNDREDTH)}%"


# --------------------------------------------------------------------------
# Shaping
# --------------------------------------------------------------------------


def composite_summary(reading: CompositeReading) -> CompositeSummary:
    """C10: the four fields News and Pulse both print. The only place they are built."""
    return CompositeSummary(
        as_of=reading.as_of,
        composite=reading.composite,
        components_averaged=reading.components_averaged,
        components_total=reading.components_total,
    )


def _component(reading: ComponentReading) -> CompositeComponent:
    display = COMPONENT_DISPLAY[reading.key]
    raw = reading.raw_value
    return CompositeComponent(
        key=reading.key.value,
        name=display.name,
        description=display.description(reading.key),
        proxy_of=COMPONENT_SPECS[reading.key].proxy_of,
        proxy=display.proxy,
        source=reading.source,
        raw_value=raw,
        raw_label=None if raw is None else raw_label(reading.key, raw, reading.members),
        value_date=reading.value_date,
        lag_sessions=reading.lag_sessions,
        observations=reading.observations,
        forming_needs=reading.forming_needs,
        forming=reading.forming,
        z=None
        if reading.z is None
        else reading.z.quantize(Z_DISPLAY_QUANTUM, rounding=ROUND_HALF_EVEN),
        score=reading.score,
        orientation=_ORIENTATION[reading.orientation],
        excluded_reason=None
        if reading.excluded_reason is None
        else _EXCLUSION[reading.excluded_reason],
        excluded_detail=reading.excluded_detail,
        members=reading.members,
        universe_as_of=reading.universe_as_of,
    )


def _no_value(key: ComponentKey, expected: date, loaded_from: date) -> CompositeComponent:
    """A row for a reading with no as-of session at all (U2's ``no_rows``).

    Worded as U2 words its own ``no_value``; ``forming`` follows U2's rule
    (fewer than :data:`FORMING_NEEDS` observations), which zero is.
    """
    display = COMPONENT_DISPLAY[key]
    return CompositeComponent(
        key=key.value,
        name=display.name,
        description=display.description(key),
        proxy_of=COMPONENT_SPECS[key].proxy_of,
        proxy=display.proxy,
        source=None,
        raw_value=None,
        raw_label=None,
        value_date=None,
        lag_sessions=None,
        observations=0,
        forming_needs=FORMING_NEEDS,
        forming=True,
        z=None,
        score=None,
        orientation=_ORIENTATION[COMPONENT_SPECS[key].orientation],
        excluded_reason="no_value",
        excluded_detail=(
            f"{key.value} has no stored value on or before {expected} in the rows "
            f"loaded from {loaded_from}"
        ),
        members=None,
        universe_as_of=None,
    )


def composite_response(stored: StoredComposite) -> Composite:
    """``GET /api/news/composite``. The head is :func:`composite_summary`'s, field for field."""
    reading = stored.reading
    if reading.components:
        components = [_component(r) for r in reading.components]
    else:
        components = [
            _no_value(key, reading.expected_as_of, stored.loaded_from) for key in ComponentKey
        ]
    previous = reading.previous
    head = composite_summary(reading)
    return Composite(
        **{name: getattr(head, name) for name in CompositeSummary.model_fields},
        expected_as_of=reading.expected_as_of,
        stale=reading.stale,
        provisional=reading.provisional,
        provisional_note=reading.provisional_note,
        unavailable_reason=reading.unavailable_detail,
        unavailable_code=None
        if reading.unavailable_reason is None
        else _UNAVAILABLE[reading.unavailable_reason],
        previous=None
        if previous is None
        else CompositePrevious(
            as_of=previous.as_of,
            composite=previous.composite,
            components_averaged=previous.components_averaged,
        ),
        change=reading.change,
        change_note=reading.change_note,
        computed_at=reading.computed_at,
        components=components,
    )
