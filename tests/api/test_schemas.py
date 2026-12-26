"""The money serializer and the camelCase wire form.

These two are the whole of the API contract that a route cannot get wrong by
itself: a lossy money serializer is wrong on every endpoint at once, and a
mis-generated alias is a column that renders empty with nothing raising.
"""

import importlib
import json
import logging
import pkgutil
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Annotated, Any, get_args

import pytest
from fastapi import APIRouter
from fastapi.routing import APIRoute
from pydantic import BaseModel, TypeAdapter

from corollary.api import routes, schemas
from corollary.api.schemas import (
    AccountMode,
    ActivityItem,
    ApiModel,
    EngineStateResponse,
    JsonMoney,
    Page,
    PricePoint,
    WsMarketsVisibleRequest,
)
from corollary.db.models import ACCOUNT_MODES


class MoneyProbe(ApiModel):
    """A one-field model, so the serializer is measured and not the schema."""

    amount: JsonMoney


#: The figures on the real paper account, and the one realized round trip:
#: cash 96886.08, equity 99728.08, options buying power 69886.08, and the IWM
#: 280P bought at 8.21 and sold at 8.14 for -7.00 at a 100 multiplier. If the
#: serializer is ever lossy these are the numbers it will be lossy about.
ACCOUNT_FIGURES = ["96886.08", "99728.08", "69886.08", "-7.00", "8.21", "8.14"]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("96886.08", '{"amount":96886.08}'),
        ("99728.08", '{"amount":99728.08}'),
        ("69886.08", '{"amount":69886.08}'),
        ("8.21", '{"amount":8.21}'),
        ("8.14", '{"amount":8.14}'),
        # -7.00 loses its trailing zero, which is a *display* difference and
        # not a value one. Pinned so the shortening is a decision on the
        # record rather than something noticed in a screenshot.
        ("-7.00", '{"amount":-7.0}'),
    ],
)
def test_money_emits_the_shortest_exact_representation(raw: str, expected: str) -> None:
    assert MoneyProbe(amount=Decimal(raw)).model_dump_json() == expected


def test_python_mode_keeps_the_decimal() -> None:
    """Only the wire is a float. A server-side reader still gets the Decimal."""
    dumped = MoneyProbe(amount=Decimal("96886.08")).model_dump()

    assert dumped == {"amount": Decimal("96886.08")}
    assert isinstance(dumped["amount"], Decimal)


def test_a_lossy_conversion_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    """Nineteen significant digits do not fit a double, and must not be silent."""
    lossy = Decimal("1234567890123456789.01")

    with caplog.at_level(logging.WARNING, logger=schemas.__name__):
        MoneyProbe(amount=lossy).model_dump_json()

    assert any(
        record.__dict__.get("event") == "money_serialization_lossy"
        for record in caplog.records
    ), caplog.records


def test_an_exact_conversion_is_not_logged(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger=schemas.__name__):
        for raw in ACCOUNT_FIGURES:
            MoneyProbe(amount=Decimal(raw)).model_dump_json()

    assert caplog.records == []


def _request_models() -> set[type[BaseModel]]:
    """Every model a request body is parsed into, nested ones included."""
    routers = [
        value
        for module in pkgutil.iter_modules(routes.__path__, f"{routes.__name__}.")
        for value in vars(importlib.import_module(module.name)).values()
        if isinstance(value, APIRouter)
    ]
    pending: list[Any] = [WsMarketsVisibleRequest] + [
        route.body_field.field_info.annotation
        for router in routers
        for route in router.routes
        if isinstance(route, APIRoute) and route.body_field is not None
    ]
    found: set[type[BaseModel]] = set()
    while pending:
        annotation = pending.pop()
        pending.extend(get_args(annotation))
        if not isinstance(annotation, type) or not issubclass(annotation, BaseModel):
            continue
        if annotation not in found:
            found.add(annotation)
            pending.extend(f.annotation for f in annotation.model_fields.values())
    return found


def test_no_request_model_accepts_a_float_as_money() -> None:
    """The float exists on the way out and has no way back in.

    ``JsonMoney`` only serializes: on its own it turns a float in a request
    body into a ``Decimal``, so a request's money field has to refuse one.
    """
    assert MoneyProbe.model_validate({"amount": 0.1}).amount == Decimal("0.1")

    money = {
        f"{model.__name__}.{name}": field
        for model in _request_models()
        for name, field in model.model_fields.items()
        if Decimal in (field.annotation, *get_args(field.annotation))
    }
    assert money, "no request model carries money, so this proves nothing"
    for where, field in money.items():
        adapter: TypeAdapter[Any] = TypeAdapter(
            Annotated[field.annotation, *field.metadata]
        )
        with pytest.raises(ValueError):
            adapter.validate_python(0.1)
            pytest.fail(f"{where} accepts a float")


# --------------------------------------------------------------------------
# Aliasing
# --------------------------------------------------------------------------


def test_snake_case_fields_go_out_as_camel_case() -> None:
    state = EngineStateResponse(
        halted=True,
        halted_reason="opening snapshot has not succeeded",
        halted_at=datetime(2026, 9, 11, 13, 37, tzinfo=timezone.utc),
        t0=datetime(2026, 9, 10, 12, 0, tzinfo=timezone.utc),
    )

    payload = json.loads(state.model_dump_json())

    assert set(payload) == {"halted", "haltedReason", "haltedAt", "t0"}


def test_construction_still_uses_python_names() -> None:
    """``populate_by_name`` -- routes build these in snake_case."""
    point = PricePoint(date=date(2026, 9, 11), value=Decimal("99728.08"))

    assert json.loads(point.model_dump_json()) == {
        "date": "2026-09-11",
        "value": 99728.08,
    }


def test_page_is_generic_over_its_items() -> None:
    page: Page[PricePoint] = Page(
        items=[PricePoint(date=date(2026, 9, 11), value=Decimal("1.50"))],
        total=41,
        page=0,
        page_size=1,
        has_more=True,
    )

    assert json.loads(page.model_dump_json()) == {
        "items": [{"date": "2026-09-11", "value": 1.5}],
        "total": 41,
        "page": 0,
        "pageSize": 1,
        "hasMore": True,
    }


def test_account_mode_matches_the_database_spelling() -> None:
    """One vocabulary. ``fill.account`` stores exactly what the query says."""
    assert tuple(mode.value for mode in AccountMode) == ACCOUNT_MODES


def test_rejection_reason_defaults_to_none() -> None:
    """``types.ts`` has it optional; this model always emits the key."""
    item = ActivityItem(
        id="20260910131125598::68cda3e9",
        time=datetime(2026, 9, 10, 17, 11, 25, tzinfo=timezone.utc),
        contract="IWM 280P",
        action="BTO",
        price=Decimal("8.21"),
        quantity=1,
        pnl=None,
        pnl_pct=None,
        amount=None,
        status="filled",
    )

    assert json.loads(item.model_dump_json())["rejectionReason"] is None
