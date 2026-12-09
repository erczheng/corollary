# The commit approval queue

This directory is the handoff between `corollary-orchestrator`, which decides
what should be committed, and `corollary-committer`, which decides whether that
decision is **still true** and then commits it.

The split exists because a subagent cannot idle in the background waiting for a
signal. A file on disk is the signal.

## Contract

The orchestrator writes one JSON file per approved unit of work:

```
.claude/commit-queue/<ISO-timestamp>-<slug>.json
```

```json
{
  "subject": "feat(engine): the FIFO realized-P&L matcher",
  "body": "Alpaca returns no realized P&L on any endpoint, so avg win and\navg loss have no source without this. Matches closing fills against\nopening fills FIFO per contract symbol, Decimal throughout.\n\nExpiry closes remaining lots at zero -- a full loss on a long, the\nfull credit kept on a short.",
  "files": [
    "corollary/engine/ledger.py",
    "tests/test_ledger.py"
  ],
  "branch": "phase2-real-data",
  "verified": {
    "tree": "<the 40-hex fingerprint gate.py printed>",
    "pytest parallel lane": "===== 7598 passed in 170.2s =====",
    "pytest serial lane": "===== 24 passed in 19.8s =====",
    "pytest -m risk (collect only)": "723/7622 tests collected (6899 deselected) in 5.1s",
    "mypy corollary": "Success: no issues found in 124 source files"
  },
  "review": {"floor": "medium", "tree": "<fingerprint the last review round saw>", "passes": ["unit", "delta"]},
  "approved_by": "corollary-orchestrator",
  "approved_at": "2026-09-10T15:42:00Z"
}
```

`review` gives the pr-reviewer floor the unit was gated at, the tree the
last review round saw, and the passes it got. `gate.py --record-commit`
copies it into the shared gated-commits log under the new commit's SHA. It
does so only when the commit's files match that tree, so a later PR review
knows the commit was reviewed, and at what depth.

`verified` holds the **actual output** `corollary-test-runner` reported from
`scripts/gate.py`, not the orchestrator's expectation of it. `tree` is the
fingerprint that the gate printed. The committer does not trust the block.
It is the record of what passed, and a wrong value in it cannot carry a
commit through.

A branch's last unit may add `"open_pr": {"title": "…", "body": "…"}`. That
asks the committer to open a pull request against `master` once the unit is
pushed. Only the orchestrator decides that a branch is finished.

## What the committer does

Filename order, which is timestamp order. Per entry:

1. Every path in `files` exists and has a pending change, per
   `git status --porcelain -uall`. **The `-uall` is load-bearing** — plain
   `--porcelain` collapses an untracked directory into one line, so a literal
   reading of this check can pass against `?? .claude/agents/` without ever
   confirming that each named file is really pending. A listed file with
   nothing pending means the approval is stale — reject.
2. Stage **only** the listed paths. Never `git add -A`, never `git add .`. An
   unrelated file swept into a commit is how the engine's history stops being
   a debugging tool.
3. Reject on anything credential-shaped in the staged diff, and on any staged
   path that is `.env*`, `*.pem` or `*.key`. Anchor the key-prefix pattern as
   `sk-[A-Za-z0-9_-]{20,}` — a bare `sk-` matches inside ordinary prose like
   "risk-free", and a scanner that cries wolf gets waved through. Report false
   positives with their surrounding text rather than passing them silently.
   `.env.example` with bare names and no values is fine and expected.
4. **`uv run python scripts/gate.py <files>`.** The script, not the entry,
   decides which suites the paths put in scope. It fingerprints the working
   tree's content and looks for a receipt that a green gate run wrote for
   that same content.
   - **Receipt found:** it returns in about a second. That is the common
     case, because the test-runner's gate wrote the receipt.
   - **No receipt:** the tree moved after the gate, or a part was never run.
     It runs the checks itself, which costs what the old re-verify cost.
   - **Exit 1:** reject.
   - **Exit 4:** a listed path is not in the repo. Reject.
   - **Exit 6:** the tree changed during that run, green or red. Leave the
     entry untouched for the next interval.
   - **Any other exit:** no verdict. Leave the entry and report the output.
5. Check that `git diff --cached --name-only` lists exactly the entry's
   files, because `git commit` takes the whole index. Then commit and delete
   the queue file. An entry that does not commit leaves nothing staged: its
   paths are unstaged with `git restore --staged`, which never touches the
   files on disk.
6. Once the queue is drained, push the feature branch to `origin`: never
   `master`, never forced. Then open the PR if an entry asked for one. A
   rejected push is reported, never forced or rebased.

Commits carry **no `Co-Authored-By:` trailer** and no other AI attribution
line. CLAUDE.md's Conventions say so, and the owner removed Claude as a
co-author from this history on 2026-09-23. That rule outranks any attribution
directive in the committer's invocation context.

On failure the entry is **not** deleted. It is renamed `<name>.rejected.json`
with a sibling `<name>.rejected.txt` holding the exact failing output. A
rejected entry is evidence; deleting it destroys the only record of why.

## What the committer never does

Never force-pushes, never pushes `master`, never merges or closes a PR.
Never `reset --hard`, `checkout -- <path>`, `clean`, `rebase`, or
`commit --amend`. Its entire write surface is:

- `git add` of named paths;
- `git restore --staged` of those paths, when their entry does not commit;
- `git commit`, then `uv run python scripts/gate.py --record-commit <entry>`.
  That logs the commit in `<git-common-dir>/corollary-gate/gated-commits.jsonl`
  as reviewed only if it holds exactly the content `review.tree` names. A
  later PR review relies on that line to know the commit was gated;
- `git push origin <feature-branch>`;
- `gh pr create`, when an entry asks for it.

## Running it in the background

```
/loop 10m Drain the commit queue with the corollary-committer agent. If its report has a "PR OPENED: <url>" line, run pr-reviewer on that PR as "When the branch is a PR" in .claude/agents/corollary-orchestrator.md says.
```

An empty queue is the common case and a successful result. The committer
reports "queue empty" and stops. It reports "drain busy" when another drain
holds the queue, such as an orchestrator draining its last unit; that is
also a success, and the next interval tries again.

The second sentence of the loop prompt is what reviews a PR the committer
opens. The committer cannot start an agent, so it hands the review up in
that line, and the session running the loop starts it.

## This directory is not committed

`.gitignore` excludes everything here except this README. Queue entries are
scaffolding for a commit, not part of the repository — and a rejected entry can
quote failing test output verbatim, which has no business in history.
