"""The environment variables whose values are credentials: one list, every scrubber.

Rule 6: no key in a response body, a stored row, Discord, or a log line. The
scrubbers at those boundaries substitute the **current values** of these
variables literally, so a key too short or too plain for any shape in
:data:`corollary.wire.CREDENTIAL_SHAPES` -- a ~20-character Finnhub or FRED
token -- is still caught while the process holds it.

**A leaf, on purpose.** ``corollary.api.app`` re-exports :data:`SECRET_ENV_VARS`
for the error envelope, and ``corollary.logsetup`` reads it to scrub log
records. ``logsetup`` is imported by uvicorn's ``--log-config`` *before* the
app, so this module must not import ``corollary.api`` (which builds apps at
import) or either vendor file (which import the ``alpaca`` SDK). That is why
the names are literals here rather than the constants their owners declare;
``tests/test_secret_env.py`` pins that the two agree, and that every
credential-named key in ``.env.example`` is listed.
"""

import os
from typing import Final

__all__ = ["SECRET_ENV_VARS", "secret_env_values"]

#: Every environment variable whose **value** must never appear in a response
#: body or a log line. Taken from ``.env.example``; ``COROLLARY_DATABASE_URL``
#: is absent on purpose, since it is a SQLite path rather than a credential,
#: and redacting it would turn a useful "no such file" into ``<redacted>``.
SECRET_ENV_VARS: Final[tuple[str, ...]] = (
    # corollary.data.providers.alpaca: ALPACA_{PAPER,LIVE}_{KEY,SECRET}_ENV.
    "ALPACA_PAPER_API_KEY",
    "ALPACA_PAPER_SECRET_KEY",
    "ALPACA_LIVE_API_KEY",
    "ALPACA_LIVE_SECRET_KEY",
    "ANTHROPIC_API_KEY",
    "MASSIVE_API_KEY",
    "FINNHUB_API_KEY",
    "FRED_API_KEY",
    # corollary.data.providers.openfigi: OPENFIGI_API_KEY_ENV. Optional (unset
    # is the keyless limits), but a value, once set, is a key.
    "OPENFIGI_API_KEY",
    # corollary.engine.runtime: DISCORD_WEBHOOK_ENV. A URL: scrubbers expand it
    # through corollary.wire.url_secrets, so its token goes on its own too.
    "DISCORD_WEBHOOK_URL",
    # corollary.data.providers.sec: SEC_USER_AGENT_ENV. Not a credential, but
    # rule 6 treats it as one: it carries the owner's name and email, and SEC
    # sees it on every request. sec.py scrubs it from its own errors; the
    # envelope and the log scrub it everywhere else.
    "SEC_USER_AGENT",
)


def secret_env_values() -> tuple[str, ...]:
    """The values of :data:`SECRET_ENV_VARS` that are set, read **now**.

    Per call rather than captured, for two callers with the same reason: the
    error envelope, so a key added to a reloaded process's environment is
    redacted from the first response after it; and the log formatter, which
    uvicorn builds at ``configure_logging()`` *before* it loads ``--env-file``,
    so a value captured at construction would be empty. Blank values are
    skipped -- substituting ``""`` would splice between every character.
    """
    return tuple(
        value
        for name in SECRET_ENV_VARS
        if (value := (os.environ.get(name) or "").strip())
    )
