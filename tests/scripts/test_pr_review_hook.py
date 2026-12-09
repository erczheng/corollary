"""The PR-review hook: which calls count as opening a PR, and who is told what.

The hook's job is a nudge, so the failures that matter are a missed PR (no
review), a nudge on a call that opened nothing (a review of a PR that does
not exist), and a hook that breaks the tool call it rides on.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "pr_review_hook.py"
URL = "https://github.com/erczheng/corollary/pull/52"


@pytest.fixture()
def hook() -> ModuleType:
    spec = importlib.util.spec_from_file_location("pr_review_hook", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _bash(command: str, stdout: str, **extra: Any) -> dict[str, Any]:
    return {
        "hook_event_name": "PostToolUse",
        "tool_name": "Bash",
        "tool_input": {"command": command},
        "tool_response": {"stdout": stdout, "stderr": "", "interrupted": False},
        **extra,
    }


def _run(payload: Any) -> str:
    """The script as the hook runs it: a separate process, stdin to stdout."""
    raw = payload if isinstance(payload, str) else json.dumps(payload)
    done = subprocess.run(
        [sys.executable, "-I", str(SCRIPT)], input=raw, capture_output=True, text=True, check=False
    )
    assert done.returncode == 0, done.stderr
    return done.stdout


@pytest.mark.parametrize(
    "command",
    [
        "gh pr create --base master --head b --title t --body-file f",
        "cd repo && gh  pr create --fill",
        "gh pr create --title 'x' 2>&1 | tail -3",
    ],
)
def test_a_bash_gh_pr_create_that_printed_a_url_is_an_opened_pr(hook: ModuleType, command: str) -> None:
    assert hook.opened_pr(_bash(command, f"{URL}\n")) == URL


@pytest.mark.parametrize(
    ("command", "stdout"),
    [
        # A failed create prints no URL: nudging would review a PR that is not there.
        ("gh pr create --fill", "a pull request for branch \"b\" into \"master\" already exists:\n"),
        # Viewing or listing a PR prints its URL but opens nothing.
        ("gh pr view 52 --json url", f'{{"url":"{URL}"}}'),
        ("gh pr list --head b", f"52\tfix\tb\tOPEN\t{URL}"),
        ("echo gh-pr-create", URL),
    ],
)
def test_a_call_that_opened_no_pr_is_ignored(hook: ModuleType, command: str, stdout: str) -> None:
    assert hook.opened_pr(_bash(command, stdout)) is None


def test_the_t3_create_tool_counts_wherever_its_result_carries_the_url(hook: ModuleType) -> None:
    payload = {
        "tool_name": "mcp__t3-code__pull_request_create",
        "tool_input": {"title": "t"},
        "tool_response": [{"type": "text", "text": json.dumps({"url": URL, "number": 52})}],
    }
    assert hook.opened_pr(payload) == URL


def test_another_mcp_tool_with_a_pr_url_is_ignored(hook: ModuleType) -> None:
    payload = {"tool_name": "mcp__t3-code__pull_request_read", "tool_response": {"url": URL}}
    assert hook.opened_pr(payload) is None


def test_a_top_level_session_is_told_to_run_the_review_itself() -> None:
    out = json.loads(_run(_bash("gh pr create --fill", URL)))["hookSpecificOutput"]
    assert out["hookEventName"] == "PostToolUse"
    assert "PR #52" in out["additionalContext"]
    assert "dispatch pr-reviewer" in out["additionalContext"]
    assert "PR OPENED" not in out["additionalContext"]


def test_an_agent_is_told_to_hand_the_review_up_in_its_report() -> None:
    """The committer cannot dispatch agents, so telling it to would be a
    nudge nobody can act on. The line it reports is what the /loop session
    acts on."""
    payload = _bash("gh pr create --fill", URL, agent_type="corollary-committer", agent_id="a1")
    context = json.loads(_run(payload))["hookSpecificOutput"]["additionalContext"]
    assert f"PR OPENED: {URL} -- needs pr-reviewer" in context


@pytest.mark.parametrize("raw", ["", "{not json", "[]", json.dumps({"tool_name": "Bash"})])
def test_bad_input_prints_nothing_and_never_fails_the_call(raw: str) -> None:
    assert _run(raw) == ""
