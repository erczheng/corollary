"""PostToolUse hook: a newly opened pull request gets a pr-reviewer pass.

Wired in ``.claude/settings.json`` for ``gh pr create`` through Bash and for
T3 Code's ``pull_request_create`` tool. It reads the hook input on stdin and,
when the call opened a PR, prints the JSON that puts a note next to the tool
result. A hook cannot start an agent, so the note goes to whoever ran the
call:

* a top-level session, which can dispatch agents, is told to run the
  orchestrator's PR-review section on the new PR now;
* an agent (the committer, in practice) cannot dispatch one, so it is told
  to put a ``PR OPENED`` line in its report, and the session that dispatched
  it runs the review.

It prints nothing when no PR URL is in the tool's output, which is what a
failed create looks like, and it never fails the tool call: any error in
here exits 0 with no output. A hook that breaks ``gh`` would cost more than
a missed nudge, and the orchestrator's own PR step is the primary path.

Run with ``python -I`` (no ``uv run``): it uses only the standard library,
and it runs after every matching call, so startup time is the cost.
"""

from __future__ import annotations

import json
import re
import sys
from typing import Any

CREATE_COMMAND = re.compile(r"\bgh\s+pr\s+create\b")
PR_URL = re.compile(r"https://github\.com/[\w.-]+/[\w.-]+/pull/(\d+)")
MCP_CREATE_TOOLS = frozenset({"mcp__t3-code__pull_request_create"})
REVIEW_SECTION = '"When the branch is a PR" in .claude/agents/corollary-orchestrator.md'


def opened_pr(payload: dict[str, Any]) -> str | None:
    """The URL of the PR this tool call opened, or None if it opened none."""
    tool = payload.get("tool_name")
    if tool == "Bash":
        command = (payload.get("tool_input") or {}).get("command")
        if not isinstance(command, str) or not CREATE_COMMAND.search(command):
            return None
    elif tool not in MCP_CREATE_TOOLS:
        return None
    # The response shape differs by tool (Bash's stdout, an MCP result's
    # content blocks), so search all of it rather than one field.
    found = PR_URL.search(json.dumps(payload.get("tool_response"), ensure_ascii=False))
    return found.group(0) if found else None


def note(url: str, agent_type: str | None) -> str:
    number = url.rsplit("/", 1)[1]
    if agent_type:
        return (
            f"This call opened PR #{number} ({url}). Every new PR in this repo gets a "
            "pr-reviewer pass, and you cannot dispatch one from inside an agent. End your "
            f"report with this line, verbatim, so the session that dispatched you runs it: "
            f"PR OPENED: {url} -- needs pr-reviewer"
        )
    return (
        f"This call opened PR #{number} ({url}). Every new PR in this repo gets a "
        f"pr-reviewer pass. Run it now, following steps 2-4 of {REVIEW_SECTION}: classify "
        "the PR's commits with `scripts/gate.py --gated`, then dispatch pr-reviewer with "
        "scope: interactions, risk_counted: true, gated and floor. Skip this only if a "
        "pr-reviewer pass for this PR is already running or done in this session."
    )


def main() -> int:
    try:
        payload = json.load(sys.stdin)
        url = opened_pr(payload) if isinstance(payload, dict) else None
        if url is None:
            return 0
        agent_type = payload.get("agent_type")
        out = {
            "hookSpecificOutput": {
                "hookEventName": "PostToolUse",
                "additionalContext": note(url, agent_type if isinstance(agent_type, str) else None),
            }
        }
        sys.stdout.write(json.dumps(out))
    except Exception:  # noqa: BLE001 - never fail the tool call; see the docstring
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
