"""Will uvicorn get past ``--log-config``? Asked before an unattended launch.

uvicorn applies ``--log-config`` before it imports the app. If the config
cannot load -- ``corollary/logconfig.json`` unparseable, ``corollary.logsetup``
failing to import -- uvicorn exits during start-up, and under the unattended
launchers (``scripts/weekday_session.py``, ``scripts/weekly_audit.py``) that is
a trading day with no server: no managed exits, no dead-man's switch. A
broken *log* config must not cost the session, so the launchers ask this
first and, on a definite **no**, launch without ``--log-config`` and record
that in their own log. The app's records are then not captured that day --
exactly the behaviour before the app log existed -- and the next launch, once
the config loads again, captures them again. Nothing needs a human.

The check runs ``logging.config.dictConfig`` on the file **in a child
interpreter**, never in the launcher: configuring the launcher's own process
would route its records (and httpx's) into ``app.log``, and importing
``corollary.logsetup`` here would make a broken logsetup crash the launcher
too, which is the outcome this exists to avoid. So this module imports only
the standard library.

The child's streams go to ``DEVNULL``: a failing import's traceback is
unscrubbed (rule 6). Only its exit code is read. A check that cannot run or
does not finish (``OSError``, timeout) is **not** a no: the launch keeps
``--log-config``, because dropping the app log on a slow start would trade a
real record for a guess.
"""

from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Final

__all__ = ["PREFLIGHT_TIMEOUT_SECONDS", "LogConfigVerdict", "check_log_config"]

#: Generous: a cold interpreter importing ``corollary.logsetup`` on a loaded
#: machine. A timeout keeps ``--log-config`` (see the module docstring).
PREFLIGHT_TIMEOUT_SECONDS: Final = 120.0

#: What the child runs: exactly what uvicorn does with ``--log-config``
#: for a ``.json`` file.
_CHILD: Final = (
    "import json, logging.config, sys\n"
    "with open(sys.argv[1], encoding='utf-8') as config:\n"
    "    logging.config.dictConfig(json.load(config))\n"
)


@dataclass(frozen=True, slots=True)
class LogConfigVerdict:
    """``loads`` is True, False (definitely not), or None (could not tell)."""

    loads: bool | None
    #: The child's exit code when it ran to completion, else ``None``.
    exit_code: int | None
    #: The exception type name when the check could not run or finish.
    error_type: str | None = None


def check_log_config(
    config: Path,
    *,
    cwd: Path,
    python: str = sys.executable,
    timeout: float = PREFLIGHT_TIMEOUT_SECONDS,
) -> LogConfigVerdict:
    """Load ``config`` with ``dictConfig`` in a child interpreter run from ``cwd``."""
    try:
        completed = subprocess.run(
            [python, "-c", _CHILD, str(config)],
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return LogConfigVerdict(loads=None, exit_code=None, error_type=type(exc).__name__)
    return LogConfigVerdict(loads=completed.returncode == 0, exit_code=completed.returncode)
