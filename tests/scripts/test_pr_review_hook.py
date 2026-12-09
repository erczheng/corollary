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


def _call(payload: Any) -> subprocess.CompletedProcess[bytes]:
    """The script as the hook runs it: a separate process, UTF-8 bytes on
    stdin, as Claude Code sends them."""
    raw = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
    return subprocess.run(
        [sys.executable, "-I", str(SCRIPT)], input=raw.encode("utf-8"), capture_output=True, check=False
    )


def _run(payload: Any) -> str:
    done = _call(payload)
    assert done.returncode == 0, done.stderr
    return done.stdout.decode("utf-8")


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
        # A create that failed because a PR is already open still ends with
        # that PR's URL on its own line; under `2>&1 | tail` it exits 0.
        (
            "gh pr create --fill 2>&1 | tail -3",
            f'a pull request for branch "b" into branch "master" already exists:\n{URL}\n',
        ),
        ("gh pr create --fill", "could not create pull request: GraphQL error\n"),
        # Viewing or listing a PR prints its URL but opens nothing.
        ("gh pr view 52 --json url", f'{{"url":"{URL}"}}'),
        ("gh pr list --head b", f"52\tfix\tb\tOPEN\t{URL}"),
        ("echo gh-pr-create", URL),
        # The live false positive: a review POST whose body mentions the
        # command, answered with JSON that holds the PR's URL.
        (
            "gh api repos/o/r/pulls/52/reviews --input - <<'EOF'\n"
            '{"body": "the hook runs after `gh pr create` opens a PR"}\nEOF',
            f'{{"pull_request_url":"{URL}","state":"COMMENTED"}}',
        ),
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


def test_a_top_level_agent_session_is_not_mistaken_for_a_subagent() -> None:
    """`claude --agent X` puts agent_type on every hook input with no
    agent_id; told to hand the review up, it would have no one to hand to."""
    payload = _bash("gh pr create --fill", URL, agent_type="corollary-orchestrator")
    context = json.loads(_run(payload))["hookSpecificOutput"]["additionalContext"]
    assert "dispatch pr-reviewer" in context and "PR OPENED" not in context


def test_a_body_with_non_cp1252_characters_still_reaches_the_review() -> None:
    """Read as Windows' cp1252 text stream, the arrow's UTF-8 bytes raised
    UnicodeDecodeError and the review was skipped."""
    command = "gh pr create --title t --body 'reader ← writer, Привет'"
    assert "PR #52" in json.loads(_run(_bash(command, URL)))["hookSpecificOutput"]["additionalContext"]


@pytest.mark.parametrize("raw", ["[]", json.dumps({"tool_name": "Bash"})])
def test_input_that_is_not_a_create_prints_nothing(raw: str) -> None:
    assert _run(raw) == ""


@pytest.mark.parametrize("raw", ["", "{not json"])
def test_a_failure_inside_the_hook_is_a_visible_non_blocking_error(raw: str) -> None:
    """Exit 1, not 2: for PostToolUse a code other than 0 or 2 is a
    non-blocking error whose stderr is shown. Exit 0 would hide it, and the
    hook failing the same way every time would look like "no PR opened"."""
    done = _call(raw)
    assert done.returncode == 1 and done.stdout == b""
    assert done.stderr.decode("utf-8").startswith("pr_review_hook: JSONDecodeError")
