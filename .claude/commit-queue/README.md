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

It writes the file as `<ISO-timestamp>-<slug>.json.tmp` and renames it once
complete. The drain reads only `*.json`, so it never sees a write half done.
If it does meet one anyway (a writer that skipped the rename, or a Windows
sharing lock), the entry is **left in place** and the drain stops with NO
VERDICT. That happens when the file is not valid UTF-8 JSON and changed
within two minutes of now. Invalid JSON further out than that is broken
rather than busy, and is rejected. A file that cannot be opened at all
stops every run until someone fixes or deletes it, and the line says so. A
`.json.tmp` older than two minutes was left by a writer that died before
its rename, and nothing reads it. Each run reports it as `STRANDED <name>`,
which blocks nothing.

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

An entry carrying `secret_scan_allow` (an allow list this queue used to
take) is refused. A secret-scan hit is fixed in the code, never allowed;
see below.

## What the drain does

`corollary-committer` runs one script, `scripts/drain_queue.py`, and relays
what it printed. The procedure below is that script, and its tests in
`tests/scripts/test_drain_queue.py` pin each step. It used to be prose that
an agent followed by hand. It is code now so the committer can run on a small
model, and so a detail that matters is a tested line, not a sentence.

1. **The drain lock.** `mkdir <git-dir>/corollary-drain.lock`. If that fails,
   another drain holds the queue: `DRAIN BUSY`, touching nothing. A lock older
   than 30 minutes is taken as left by a drain that died. It is refreshed
   before each entry, and only while it is still a directory, so a lock taken
   from under the drain is never re-created as a file. It is released in a
   `finally` on every exit. The lock lives under the worktree's own git dir,
   like the queue, so drains in other worktrees do not block each other.
2. **The entries.** `*.json` in filename order, which is timestamp order.
   `*.rejected.json` is **skipped**: a rejected entry is evidence, never a
   retry. Nothing waiting: `QUEUE EMPTY`.
3. **HEAD.** On `master` or a detached HEAD, the drain stops before
   touching anything (`NO VERDICT`).
4. **Per entry**, in this order. Any failure stops that entry:
   1. The fields are well formed. The subject is `type(scope): summary` or
      `type: summary`, with `type` one of `feat`, `fix`, `refactor`, `docs`,
      `style`, `test` or `chore`, and is at most 72 characters. The body
      carries no attribution line (`Co-Authored-By:`, "Generated with
      [Claude Code]", `noreply@anthropic.com`). These are checked first,
      because they cost nothing and the gate costs minutes.
   2. `branch` is the current branch. If it is not, the drain stops and
      leaves the entry as it is. HEAD being somewhere else is not the
      entry's fault.
   3. Every path in `files` is pending per
      `git status --porcelain -z -uall`. **The `-uall` is load-bearing**:
      plain `--porcelain` collapses an untracked directory into one line,
      so a check can pass against `?? .claude/agents/` without confirming
      that each named file is really pending. A listed file with nothing
      pending means the approval is stale, and the entry is rejected.
   4. No listed path is `.env*` (`.env.example` aside), `*.pem` or `*.key`.
   5. The index holds nothing else. A path someone else staged stops the
      drain, and is left staged, because it is not this entry's to unstage.
   6. **Only** the listed paths are staged, never `git add -A` or
      `git add .`. Then the index must hold exactly them.
   7. **The secret scan** covers the added lines of
      `git diff --cached --no-renames --text`, binary files included. It
      walks each hunk by its line counts, so an added line that begins
      `++ ` cannot pass for a file header. It looks for:
      - any variable in `corollary.secret_env.SECRET_ENV_VARS` given a
        key-like value, in any form: `NAME=v`, `NAME: v`, `"NAME": "v"`,
        `setenv("NAME", "v")`, `environ["NAME"] = "v"`. Key-like means one
        token with a digit in it, or one of the vendor shapes below. A value
        that is an env-var name, a description with spaces, or a
        hyphenated fake such as `"not-a-real-secret"` does not count;
      - the vendor shapes in `corollary.wire.CREDENTIAL_SHAPES` (a Discord
        webhook URL, `sk-ant-…`, an Alpaca `PK…`/`AK…`/`CK…` key id)
        anywhere on the line, without its catch-all 32-character run;
      - a 40-plus character base64-looking run that mixes upper case, lower
        case and digits. Pure hex, such as a commit SHA or a fingerprint,
        does not count, and neither does a run that is a `sha512-…`
        integrity hash or a `page_token` or `cursor`. Inside a URL a run is
        split on `/`, so a key in the path, before `@` or after `;` still
        counts, while a segment over 150 characters (a news article id) is
        an id;
      - `sk-[A-Za-z0-9_-]{20,}`, **anchored** so that "risk-free" does not
        match;
      - a URL query value of 16 or more characters whose parameter is named
        like a credential (`apiKey=`, `token=`), but not `page_token=`.

      **A match that is plainly invented does not count.** Real keys are
      random, and the repo's fakes are not: one carries a word (`TEST`,
      `fake`, `dummy`, `not-a-real`, `sentinel`, …), repeats a 5-character
      chunk (`PKWIREWIREWIREWIRE`), counts six steps in a row (`abcdef`,
      `0123456789`), or is too short for its vendor (a Discord token under
      60 characters, an `sk-` key under 40). These read how the value is
      written, so no entry field can widen them.

      Removed lines are not scanned, because rejecting the removal of a
      secret would keep it in the tree. Each hit prints its path, its line
      and that line's text, with every match masked to its first four
      characters and length, plus the **sha256 of the match**. The full
      secret is never printed.
   8. `uv run python scripts/gate.py <files>`. A receipt for this exact
      tree answers in about a second, and otherwise the checks really run.
      - Exit 1 (a check failed) or 4 (a path not in the repo): reject.
      - Exit 6: the tree changed while the gate ran. Unstage, leave the
        entry, stop: `TREE BUSY`.
      - Exit 7: another full test run has the machine, and nothing ran.
        Unstage, leave the entry, stop: `GATE BUSY`. The drain never waits
        for that run, because the next interval tries again.
      - Any other exit: no verdict. Unstage, leave the entry, stop.
   9. The index still holds exactly the listed paths. Then
      `git commit -F <message>`, with no `--no-verify` and no amend, then
      `gate.py --record-commit <entry>`, which logs the commit as reviewed
      only if it holds exactly the reviewed content. Then the entry is
      deleted.
5. **The push.** If anything committed, the branch goes to `origin`, with
   `-u` when it has no upstream yet. It is never forced and never `master`.
   It runs after a `TREE BUSY`, `GATE BUSY` or `NO VERDICT` stop too, because the work
   that already landed should not wait on the next unit. A refused push is
   `PUSH FAILED`, and is never pulled, rebased or merged to make it fit.
6. **The PR.** Only when an entry committed in this run carries `open_pr`,
   and only once the push succeeded. If `gh pr list --head <branch> --state
   open` finds a PR, that is `PR EXISTS`. Otherwise
   `gh pr create --base master --head <branch>` runs with the entry's title
   and body: `PR OPENED: <url> -- needs pr-reviewer`.

**A time budget.** The committer runs the script in one shell call that times
out at 10 minutes, and a kill there skips the `finally` that releases the
lock. So once another gate without a receipt (~4 min) might not fit, the
drain stops starting entries: `MORE QUEUED`. That is not a failure. What it
committed is still pushed, and the next interval carries on.

**A rejection** renames the entry `<name>.rejected.json`, beside a
`<name>.rejected.txt` that holds the exact failing output, and unstages the
entry's paths with `git restore --staged`. That touches only the index,
never the files on disk. Without the unstage, the next entry's commit
would take the rejected files along, and the push would put them on origin,
where nothing can take them back because force-push is forbidden. A
rejection does not stop the drain; the next entry is tried.

**A false positive in the secret scan is fixed in the code.** There is no
allow list, because an agent that can mark a hit "not a secret" is an
agent that can commit one. A fake test key is built from parts at runtime
(`"sk-" + "…"`), and a full 40-hex SHA is abbreviated. That is the remedy
`tests/fixtures/test_record_alpaca.py` already requires for its repo-wide
sweep. Then the unit is gated and queued again. A real credential is
reported to the owner and never committed.

Commits carry **no `Co-Authored-By:` trailer** and no other AI attribution
line. CLAUDE.md's Conventions say so, and the owner removed Claude as a
co-author from this history on 2026-09-23. The drain refuses an entry whose
body carries one, rather than stripping it silently.

## Status lines and exit codes

The script ends each event with one fixed line, so a small model can relay
it without interpreting it:

| Line | Meaning |
|---|---|
| `QUEUE EMPTY` | nothing waiting: a success, and the common case |
| `DRAIN BUSY` | another drain holds the queue: a success, retried next interval |
| `TREE BUSY` | the tree moved during the gate; the entry is untouched |
| `GATE BUSY -- <entry>: <holder>` | another full test run has the machine; the entry is untouched, retried next interval. It names that run and when it started, because one that hung blocks every drain until someone stops it |
| `COMMITTED <sha12> <subject>` | one entry committed |
| `RECORDED <gate's line>` | that commit is in the gated-commits log, reviewed or `UNREVIEWED` |
| `REJECTED <entry> -- <reason>` | kept as `*.rejected.json` + `.rejected.txt` |
| `PUSHED <branch>` | pushed to origin |
| `PUSH FAILED -- <reason>` | committed, not pushed |
| `PR EXISTS: <url>` | an open PR already covers the branch |
| `PR OPENED: <url> -- needs pr-reviewer` | a new PR, waiting for its review |
| `PR FAILED -- <reason>` | the requested PR was not opened |
| `MORE QUEUED -- <n> entries left for the next run` | the time budget ran out; not a failure |
| `STRANDED <name>.json.tmp -- <reason>` | a writer died before its rename; nothing reads the file until someone finishes or deletes it. Blocks nothing, exit 0 |
| `NO VERDICT -- <reason>` | stopped without a verdict; the entry is untouched |

Exit codes: 0 done, 3 drain or gate busy, 4 usage error, 5 at least one entry
rejected, 6 tree busy, 7 no verdict, 8 push failed, 9 PR failed. When a run
has several outcomes, the most urgent wins: 7, 6, 8, 9, 5, 3, then 0.

## What the drain never does

It never force-pushes, never pushes `master`, and never merges, closes or
edits a PR. It never runs `reset --hard`, `checkout -- <path>`, `clean`,
`rebase`, `commit --amend` or `stash`. Its entire write surface is:

- `git add` of named paths;
- `git restore --staged` of those paths, when their entry does not commit;
- `git commit`, then `gate.py --record-commit <entry>`, which logs the
  commit in `<git-common-dir>/corollary-gate/gated-commits.jsonl` as
  reviewed only if it holds exactly the content `review.tree` names. A
  later PR review relies on that line to know the commit was gated;
- `git push origin <feature-branch>`;
- `gh pr create`, when an entry asks for it;
- renaming a rejected entry and writing its `.rejected.txt`, and deleting
  a committed one;
- the drain lock's `mkdir`, mtime refresh and `rmdir`.

## Running it in the background

Check for a pending entry with a shell one-liner before dispatching anything.
An empty queue is the common case, and the check costs one command instead of
an agent:

```
/loop 10m With the Bash tool, run `ls .claude/commit-queue/*.json 2>/dev/null | grep -v '[.]rejected[.]json$'`. If it prints nothing, reply "queue empty" and stop. Otherwise drain the commit queue with the corollary-committer agent. If its report has a "PR OPENED: <url>" line, run pr-reviewer on that PR as "When the branch is a PR" in .claude/agents/corollary-orchestrator.md says.
```

The check reads the same directory the drain reads, and excludes the same
`*.rejected.json` files, so it skips exactly the runs that would have
printed `QUEUE EMPTY`. An entry written just after the check is drained on
the next interval, as it would have been anyway if it had landed just
after a drain.

The last sentence of the loop prompt is what reviews a PR the drain opens.
The committer cannot start an agent, so it hands the review up in that line,
and the session running the loop starts it. The PR-review hook
(`scripts/pr_review_hook.py`) prompts for the same thing whenever a Bash call
running `drain_queue.py` prints a `PR OPENED` line.

## This directory is not committed

`.gitignore` excludes everything here except this README. Queue entries are
scaffolding for a commit, not part of the repository. A rejected entry can
also quote failing test output verbatim, which has no business in history.
