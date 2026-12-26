"""PostToolUse hook: a newly opened pull request gets a pr-reviewer pass.

Wired in ``.claude/settings.json`` for ``gh pr create`` through Bash, for
``scripts/drain_queue.py`` through Bash (the committer's drain opens the PR
an entry asks for, and says so in a ``PR OPENED: <url> -- needs
pr-reviewer`` line), and for T3 Code's ``pull_request_create`` tool. It
reads the hook input on stdin and, when the call opened a PR, prints the JSON that puts a note next to the tool
result. A hook cannot start an agent, so the note goes to whoever ran the
call:

* a top-level session, which can dispatch agents, is told to run the
  orchestrator's PR-review section on the new PR now;
* an agent (the committer, in practice) cannot dispatch one, so it is told
  to put a ``PR OPENED`` line in its report, and the session that dispatched
  it runs the review.

It prints nothing when no PR URL is in the tool's output, which is what a
failed create looks like. An error in here prints nothing on stdout and
exits 1 with one line on stderr. For PostToolUse that is a non-blocking
error: the tool call has already run and stands, and the line is visible
rather than looking exactly like "no PR opened".

A PR opened through Claude Code's PowerShell tool gets no note: the hook isn't
wired for that tool.

Run with ``python -I`` (no ``uv run``): it uses only the standard library,
and it runs after every matching call, so startup time is the cost.
"""

from __future__ import annotations

import json
import re
import sys
from typing import Any

# `gh pr create` as a command: at the start of the script, of a line, or
# after a shell operator. Mentioned mid-argument (a review body, a commit
# message, an echo) it opened nothing.
CREATE_COMMAND = re.compile(r"(?:^|[;&|(]|\n)\s*gh\s+pr\s+create\b")
PR_URL = re.compile(r"https://github\.com/[\w.-]+/[\w.-]+/pull/(\d+)")
# gh prints the new PR's URL alone on a line. A JSON or table output that
# merely contains a PR URL is some other command's.
PR_URL_LINE = re.compile(r"^\s*(" + PR_URL.pattern + r")\s*$", re.MULTILINE)
# When a PR is already open, gh's error ends with that PR's URL on its own
# line, and a `2>&1 | tail` leaves the call looking successful.
ALREADY_OPEN = re.compile(r"a pull request for branch .* already exists")
# The drain script run as a command (``uv run python scripts/drain_queue.py``,
# ``python -I scripts\drain_queue.py``), and the line it prints when it
# opened a PR. Both must hold: a drain that found one open prints
# ``PR EXISTS`` instead, and naming the script in an echo runs nothing.
DRAIN_COMMAND = re.compile(
    r"(?:^|[;&|(]|\n)\s*(?:uv\s+run\s+)?(?:python[\d.]*|py)(?:\.exe)?\s+(?:-[A-Za-z]+\s+)*"
    r"[\w./\\:-]*drain_queue\.py\b"
)
DRAIN_OPENED = re.compile(r"^PR OPENED: (" + PR_URL.pattern + r") -- needs pr-reviewer\s*$", re.MULTILINE)
MCP_CREATE_TOOLS = frozenset({"mcp__t3-code__pull_request_create"})
REVIEW_SECTION = '"When the branch is a PR" in .claude/agents/corollary-orchestrator.md'


def _bash_output(response: Any) -> str:
    if isinstance(response, dict):
        return "\n".join(str(response.get(key) or "") for key in ("stdout", "stderr"))
    return response if isinstance(response, str) else json.dumps(response, ensure_ascii=False)


def opened_pr(payload: dict[str, Any]) -> str | None:
    """The URL of the PR this tool call opened, or None if it opened none."""
    tool = payload.get("tool_name")
    if tool == "Bash":
        command = (payload.get("tool_input") or {}).get("command")
        if not isinstance(command, str):
            return None
        output = _bash_output(payload.get("tool_response"))
        if DRAIN_COMMAND.search(command):
            drained = DRAIN_OPENED.search(output)
            return drained.group(1) if drained else None
        if not CREATE_COMMAND.search(command):
            return None
        if ALREADY_OPEN.search(output):
            return None
        line = PR_URL_LINE.search(output)
        return line.group(1) if line else None
    if tool not in MCP_CREATE_TOOLS:
        return None
    # An MCP result's shape is the server's (content blocks, a JSON object),
    # so search all of it rather than one field.
    found = PR_URL.search(json.dumps(payload.get("tool_response"), ensure_ascii=False))
    return found.group(0) if found else None


def note(url: str, in_subagent: bool) -> str:
    number = url.rsplit("/", 1)[1]
    if in_subagent:
        return (
            f"This call opened PR #{number} ({url}). Every new PR in this repo gets a "
            "pr-reviewer pass, and you cannot dispatch one from inside an agent. End your "
            f"report with this line, verbatim, so the session that dispatched you runs it: "
            f"PR OPENED: {url} -- needs pr-reviewer"
        )
    return (
        f"This call opened PR #{number} ({url}). Every new PR in this repo gets a "
        f"pr-reviewer pass. Run it now, as step 2 of {REVIEW_SECTION} says: classify "
        f"the PR's commits with `uv run python scripts/gate.py --pr {number}`, then dispatch pr-reviewer with "
        "scope: interactions, risk_counted: true, gated and floor. Report its findings; "
        "whether to start a fix round on them is a separate decision, and nits alone "
        "don't get one unless the owner asks (step 4 of the loop in that file says what "
        "counts as a nit). Skip this if a pr-reviewer pass for this PR is already running or "
        "done in this session, or if this call did not in fact open a PR."
    )


def main() -> int:
    try:
        # Bytes, decoded as UTF-8: under `python -I` on Windows the text
        # stream is cp1252, which cannot decode some characters a PR body
        # can carry (an arrow, Cyrillic).
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8"))
        url = opened_pr(payload) if isinstance(payload, dict) else None
        if url is None:
            return 0
        # agent_id, not agent_type: a top-level `--agent` session carries
        # agent_type too, and it has no parent to hand a review up to.
        in_subagent = bool(payload.get("agent_id"))
        out = {
            "hookSpecificOutput": {
                "hookEventName": "PostToolUse",
                "additionalContext": note(url, in_subagent),
            }
        }
        sys.stdout.write(json.dumps(out))
    except Exception as exc:  # noqa: BLE001 - report any failure the same way; see the docstring
        sys.stderr.write(f"pr_review_hook: {type(exc).__name__}: {exc}\n")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
