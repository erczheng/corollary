"""``corollary.logpreflight``: will uvicorn get past ``--log-config``?

Run against real child interpreters: the shipped config must load, a broken
one must be a definite no, and a check that cannot run must be "unknown",
never a no (the launchers keep ``--log-config`` on unknown).
"""

from __future__ import annotations

import ast
import json
import sys
from pathlib import Path

from corollary import logpreflight
from corollary.logpreflight import LogConfigVerdict, check_log_config

REPO_ROOT = Path(__file__).resolve().parents[1]
LOG_CONFIG = REPO_ROOT / "corollary" / "logconfig.json"


def test_the_shipped_config_loads() -> None:
    verdict = check_log_config(LOG_CONFIG, cwd=REPO_ROOT)
    assert verdict == LogConfigVerdict(loads=True, exit_code=0)


def test_an_unparseable_config_is_a_definite_no(tmp_path: Path) -> None:
    broken = tmp_path / "logconfig.json"
    broken.write_text("{ not json", encoding="utf-8")
    verdict = check_log_config(broken, cwd=REPO_ROOT)
    assert verdict.loads is False and verdict.exit_code not in (None, 0)


def test_a_config_naming_a_handler_that_cannot_import_is_a_definite_no(tmp_path: Path) -> None:
    """What a broken ``corollary.logsetup`` looks like to uvicorn."""
    config = json.loads(LOG_CONFIG.read_text(encoding="utf-8"))
    config["handlers"]["app_file"]["class"] = "corollary.no_such_module.Handler"
    broken = tmp_path / "logconfig.json"
    broken.write_text(json.dumps(config), encoding="utf-8")
    assert check_log_config(broken, cwd=REPO_ROOT).loads is False


def test_a_check_that_cannot_run_is_unknown_not_a_no(tmp_path: Path) -> None:
    verdict = check_log_config(LOG_CONFIG, cwd=REPO_ROOT, python=str(tmp_path / "no-python"))
    assert verdict.loads is None and verdict.exit_code is None
    assert verdict.error_type is not None


def test_a_check_that_does_not_finish_is_unknown_not_a_no() -> None:
    verdict = check_log_config(LOG_CONFIG, cwd=REPO_ROOT, timeout=0.001)
    assert verdict.loads is None and verdict.error_type == "TimeoutExpired"


def test_it_imports_only_the_standard_library() -> None:
    """A broken ``corollary.logsetup`` must not crash the launcher that asks:
    this module never imports it, or anything else of the project's."""
    tree = ast.parse(Path(logpreflight.__file__).read_text(encoding="utf-8"))
    imported = {
        alias.name.split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    } | {
        (node.module or "").split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
    }
    assert imported <= set(sys.stdlib_module_names) | {"__future__"}
