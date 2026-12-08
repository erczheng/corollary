"""No producer under ``corollary/`` mints a bare ``uuid4().hex`` but one.

Bare 32 lowercase hex is a FRED key's shape, so the app log
(``corollary.logsetup``) redacts it under every field: a correlation id minted
that way reads ``<redacted>`` in ``logs/app.log`` and the trace it exists for
is lost. Correlation ids are ``str(uuid4())``. The one exception is
``Notification.id`` in ``engine/runtime.py``, a ``String(32)`` database key,
which its log lines write hyphenated through ``notification_log_id``.

U5's ``composite_prices`` minted hex ids after the switch and were caught only
by reading the live log on 2026-12-08; this keeps the next one out.
"""

from __future__ import annotations

import re
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1] / "corollary"
HEX_MINT = re.compile(r"uuid4\(\)\.hex")
ALLOWED = {("engine/runtime.py", "id: str = field(default_factory=lambda: uuid.uuid4().hex)")}


def test_only_the_notification_id_is_minted_as_bare_hex() -> None:
    found = set()
    for path in PACKAGE.rglob("*.py"):
        for line in path.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if HEX_MINT.search(stripped) and not stripped.startswith(("#", "``", ":")):
                if "``" in stripped:
                    continue  # prose in a docstring
                found.add((path.relative_to(PACKAGE).as_posix(), stripped))
    assert found == ALLOWED
