"""``corollary/secret_env.py``: the one list of credential-valued variables.

What is pinned: the list is the one ``corollary.api.app`` re-exports, not a
copy; every name the owning modules declare is in it (the literals here are
held so that importing this module pulls in neither ``corollary.api`` nor the
``alpaca`` SDK); every key ``.env.example`` documents is classified, and every
credential-named one is a secret; and values are read at call time, never
captured.
"""

from __future__ import annotations

import importlib
import re
import subprocess
import sys
from pathlib import Path

import pytest

from corollary.secret_env import SECRET_ENV_VARS, secret_env_values

REPO_ROOT = Path(__file__).resolve().parents[1]
ENV_EXAMPLE = REPO_ROOT / ".env.example"

#: Keys ``.env.example`` documents whose values are **not** credentials, each
#: with why. A key in neither this set nor :data:`SECRET_ENV_VARS` fails
#: :func:`test_every_env_example_key_is_classified`, so a new variable forces a
#: decision rather than defaulting to "not a secret".
NOT_SECRETS = {
    # Feed names and the plan are configuration, and the error text that
    # names them is useful precisely because it names them.
    "ALPACA_OPTIONS_FEED",
    "ALPACA_STOCK_FEED_HISTORICAL",
    "ALPACA_STOCK_FEED_REALTIME",
    "ALPACA_DATA_PLAN",
    # A SQLite path. Redacting it would turn "no such file" into <redacted>.
    "COROLLARY_DATABASE_URL",
}

#: What makes a variable's name say it holds a credential.
_CREDENTIAL_NAME = re.compile(r"(KEY|SECRET|TOKEN|PASSWORD|WEBHOOK)")


def _env_example_keys() -> set[str]:
    """Every ``NAME=`` line, commented-out ones included: ``# ALPACA_LIVE_API_KEY=``
    is a documented variable that is merely blank until Phase 7."""
    keys: set[str] = set()
    for line in ENV_EXAMPLE.read_text(encoding="utf-8").splitlines():
        match = re.match(r"^#?\s*([A-Z][A-Z0-9_]*)=", line)
        if match:
            keys.add(match.group(1))
    return keys


def test_the_api_re_exports_this_list_rather_than_a_copy() -> None:
    # The module, not ``corollary.api.app`` the attribute: the package binds
    # that name to the FastAPI instance.
    app_module = importlib.import_module("corollary.api.app")
    assert app_module.SECRET_ENV_VARS is SECRET_ENV_VARS
    assert "SECRET_ENV_VARS" in app_module.__all__


def test_every_owning_modules_name_is_in_the_list() -> None:
    """The literals here must equal the constants their owners declare: a name
    renamed in a provider and not here would silently stop being redacted."""
    from corollary.data.providers.alpaca import (
        ALPACA_LIVE_KEY_ENV,
        ALPACA_LIVE_SECRET_ENV,
        ALPACA_PAPER_KEY_ENV,
        ALPACA_PAPER_SECRET_ENV,
    )
    from corollary.data.providers.finnhub import FINNHUB_API_KEY_ENV
    from corollary.data.providers.fred import FRED_API_KEY_ENV
    from corollary.data.providers.massive import MASSIVE_API_KEY_ENV
    from corollary.data.providers.openfigi import OPENFIGI_API_KEY_ENV
    from corollary.data.providers.sec import SEC_USER_AGENT_ENV
    from corollary.engine.runtime import DISCORD_WEBHOOK_ENV

    owned = {
        ALPACA_PAPER_KEY_ENV,
        ALPACA_PAPER_SECRET_ENV,
        ALPACA_LIVE_KEY_ENV,
        ALPACA_LIVE_SECRET_ENV,
        FINNHUB_API_KEY_ENV,
        FRED_API_KEY_ENV,
        MASSIVE_API_KEY_ENV,
        OPENFIGI_API_KEY_ENV,
        SEC_USER_AGENT_ENV,
        DISCORD_WEBHOOK_ENV,
    }
    assert owned <= set(SECRET_ENV_VARS)


def test_every_env_example_key_is_classified() -> None:
    keys = _env_example_keys()
    assert keys, ".env.example parsed to nothing"
    unclassified = keys - set(SECRET_ENV_VARS) - NOT_SECRETS
    assert not unclassified, f"decide whether these are secrets: {sorted(unclassified)}"
    assert not (NOT_SECRETS & set(SECRET_ENV_VARS))


def test_every_credential_named_env_example_key_is_a_secret() -> None:
    credential_named = {key for key in _env_example_keys() if _CREDENTIAL_NAME.search(key)}
    # The parse must actually see the keys this test exists for.
    assert {"ALPACA_PAPER_API_KEY", "FRED_API_KEY", "OPENFIGI_API_KEY"} <= credential_named
    assert credential_named <= set(SECRET_ENV_VARS)


def test_the_sec_user_agent_is_a_secret_though_not_credential_named() -> None:
    """Rule 6 treats it as one: it carries the owner's name and email."""
    assert "SEC_USER_AGENT" in SECRET_ENV_VARS


def test_the_list_has_no_duplicates() -> None:
    assert len(set(SECRET_ENV_VARS)) == len(SECRET_ENV_VARS)


def test_values_are_read_at_call_time_and_blank_ones_skipped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in SECRET_ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    assert secret_env_values() == ()
    monkeypatch.setenv("FRED_API_KEY", "  fakefredkeyfortestsx  ")
    monkeypatch.setenv("FINNHUB_API_KEY", "   ")
    assert secret_env_values() == ("fakefredkeyfortestsx",)


def test_importing_it_pulls_in_neither_the_api_nor_the_vendor_sdk() -> None:
    """``corollary.logsetup`` imports this at uvicorn's ``--log-config`` time,
    before the app; it must stay a leaf. A fresh interpreter, because this
    one has long since imported both."""
    probe = (
        "import sys, corollary.secret_env, corollary.logsetup; "
        "bad = sorted(m for m in sys.modules "
        "if m == 'alpaca' or m.startswith('alpaca.') or m.startswith('corollary.api')); "
        "print(bad)"
    )
    result = subprocess.run(
        [sys.executable, "-c", probe],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "[]"
