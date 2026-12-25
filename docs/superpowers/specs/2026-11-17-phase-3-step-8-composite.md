# Phase 3, step 8: the composite and Market Pulse

**Date:** 2026-11-17
**Status:** Draft, **blocked on two owner questions**, Q27 and Q28, listed
directly below. Planning was authorised by the owner's request for this scope.
Implementation was not: Q20 still pauses step 8, and only the owner can lift
it (Q27). No unit below starts until Q27 is answered. The units that Q28
reaches are marked.
*Amended 2026-11-17:* **both questions are answered** (see *Owner decisions —
2026-11-17 (Q27, Q28)* below). Q27 releases U10 now, ahead of the rest, and
the rest of step 8 after it. Q28 takes option (b), with a *provisional*
marker added. Nothing is blocked on a question.
*Amended 2026-11-30:* **in implementation.** The spec, U10, U1, U2 and U3 are
merged, and U0 is in progress. See *Where it stands* directly below.
*Amended 2026-12-08:* U0 is **done**, U4 is merged and ran live, and U5 is
in review (#42).
*Amended 2026-12-11:* U0 item 8 is recorded and answered (the 11:15 slot
stays), and U0's spent tasks are deleted. U6 is merged (#53) and ~~**live from
Mon 12-14**: the main checkout the Weekday Session runs from was still at
#50 until 2026-12-11, so U6 wrote no row on Dec 9–11~~ (superseded by the
next amendment: U6 wrote Dec 11 at 19:59 ET). Item 1 closes with U6's first
live **17:00** row.
*Amended 2026-12-11, 20:15 ET:* U8 and U9 are **merged (#58)** and checked
side by side on the live app by the owner. Starting that app wrote U6's
first row, for Dec 11, at 19:59 ET (see U6).
*Amended 2026-12-11, later:* **U11 is in progress** on
`docs/u11-start-and-docs-sync`: every item under *Doc amendments* is
applied or struck. Its pull request opens once U6's three 17:00 rows
(Dec 14–16) and U0 item 1's comparison are recorded under U6.
*Amended 2026-12-18, 19:30 ET:* **step 8 is done.** U6's three consecutive
17:00 rows are Dec 16, 17 and 18. Dec 14 and 15 were lost to the laptop
(Modern Standby, then crashes), not the code, so under U6's rule the three
moved two sessions later. U0 item 1 closed on Dec 16: the 17:00 row equals
the evening chain exactly, value and `members`, and Dec 18 matched again.
U0, U6 and U11 are done.
**Parent spec:** `2026-09-23-phase-3-context-design.md`. This spec carries its
step 8: decision 5 (the composite), decision 16 (the real halt), decision 19's
FRED client, owner decision Q2 (the seven proxies), and the PRD §8.3 and §8.5
doc amendments. It amends none of the parent's decisions. It corrects three
figures in the parent's *Feeds and budgets* and one stale dependency (see
*Doc amendments*).
**Branch:** every unit branches from, and its pull request targets,
**`master`** (`d320bab` when this was written).
**Phase:** 3, context. **No order reaches a broker, and nothing built here is
an input to anything that could place one.** No consumer of the composite as
an input is built here. That is Phase 4's scanner, and it is not this spec's
job.

---

## Where it stands — 2026-12-18, 19:30 ET: done

*A snapshot, rewritten in place each time it is updated. Each unit's own
**Status** under *Order of work* holds the detail and the evidence.* `master`
is at `9fe4a27` (#59, docs only). The main checkout the Weekday Session runs
from is at `dd55bda` (#58), which carries every line of step 8's code.

| Unit | State | Where |
|---|---|---|
| Spec | **Merged** 2026-11-21 | #25 |
| U10 real halt | **Merged** 2026-11-21 | #26 |
| U1 components | **Merged** 2026-11-23 | #29 |
| U2 composite | **Merged** 2026-11-24 | #30 |
| U3 store, migration 0021 | **Merged** 2026-11-29 (22:03 ET) | #31 |
| U0 probes | **Done 2026-12-18.** **Item 1 closed on Dec 16:** U6's 17:00 row equals task 8's 18:15 ET `chain-eth` read exactly (1.1503503953 over 5,860 members), so 17:00 holds the whole session; Dec 18 matched again. Task 8, the `\Corollary\U0\` folder and the probes worktree are deleted. ~~**Done 2026-12-11, apart from item 1.**~~ Tasks 1–7 ran and are recorded, and were deleted 2026-12-11. Item 3: **no pre-open catch-up** for put/call. Item 6: `RECHECK_SESSIONS` stays 5. **Item 8: the 11:15 slot stays** (junk posted after it on 2 of 9 full sessions). ~~Item 1's 17:00 read waits on U6's first live 17:00 run (not Dec 11's 19:59 start-up read), with task 8 (`chain-eth`, Dec 14–16 at 18:15 ET) as the probe's half~~ (closed on Dec 16, above) | #32, #46 |
| U4 FRED job | **Merged** 2026-12-07 (#38, INFO follow-up #41). **First live run Tue 12-08 at 11:15 ET:** 253 `volatility` rows through Dec 7 and 252 `junk_bond` through Dec 4. Dec 7's junk had not posted by 11:15 (it posted at 12:19); U5's after-close refetch stored it at 17:00. ~~The 11:15 run's own check waits on Wed 12-09's run~~ **Met Wed 12-09:** the 11:15 run stored Dec 8's junk (posted 10:38). *Recorded under U4 (U11):* the Dec 9 after-close FRED refetch failed (`composite_prices_part_failed`), Dec 10's 11:15 slot never ran (the session launched at 15:08), and Dec 11's ran late, at 13:44 ET, and failed with `database is locked`. *Cause (2026-12-11):* the machine, not the code. The lid was closed on battery at 02:40 ET, and Modern Standby froze the app. Windows woke it for six seconds at 12:34:54 to hibernate ("Standby Battery Budget Exceeded"). The news prune, due since 03:00, opened its write transaction in that window and was frozen holding the lock until the power button resumed the machine at 13:44:43. Every writer queued behind it timed out at the 5 s `busy_timeout`. It is the only `database is locked` in `logs/app.log` (from Dec 8) | #38, #41 |
| U5 prices job | **Merged 2026-12-08 (#42; correlation ids #48).** Live the same day: 253 sessions of each of the four, then the 17:00 run wrote Dec 8 and rechecked six, and its FRED refetch stored Dec 7's junk. Live Done-when met | #42, #48 |
| U6 put/call job | **Merged 2026-12-09** (21:13 ET, #53). No pre-open catch-up (C4). A read counts only before **midnight ET ending the session's date**, and until then the job retries a *failed* read every 15 min and reads at start-up; an empty chain or zero call volume is final for the session, while no contract dated on the session retries quietly; a session the window closes on with no row is logged as a gap once (C4, C13, amended 2026-12-09). The Weekday Session's checkout did not carry #53 until 2026-12-11, after that day's run, so Dec 9 and 10 are gaps with no log line. **First row: Dec 11, read at 19:59 ET** by a `dev_app` started for U8/U9's live check (start-up read, inside C4's midnight window), not by the 17:00 slot, so it is no sample for item 1. ~~Live *Done when* pending: three consecutive 17:00 rows (Dec 14–16), and item 1's 17:00 check against task 8's `chain-eth`~~ **Done 2026-12-18.** Three consecutive 17:00 rows: **Dec 16, 17 and 18**, each written at 22:00:05–07Z. Item 1 closed on Dec 16 (an exact match). Dec 14 and 15 were lost to the laptop, not the code: Modern Standby through 17:00 on Dec 14, and crashes and a Windows Update restart on Dec 15 | #53 |
| U7 routes | **Merged** 2026-11-30 (#33–#36). ~~Live check waits on U4–U6 writing rows~~ **Live *Done when* met 2026-12-11:** both routes served the stored composite in U8/U9's live check | #36 |
| U8 News gauge, U9 Market Pulse | **Merged 2026-12-11** (#58), after one review round (one Important finding, fixed). **Live check done** 2026-12-11 ~20:10 ET: the owner checked News and Research side by side; both read 12, 6 of 7, provisional on `volatility` and `junk_bond` | #58 |
| U11 doc amendments | **Done 2026-12-18** on `docs/u11-start-and-docs-sync`. Doc amendments applied (PRD §8.3, §8.5 and §7's row; the parent's budget rows, step 8 and step 10; CLAUDE.md; the two docstrings). U6's three 17:00 rows and item 1 are recorded, and the parent's step 8 reads done | #60 |

*Not a step 8 unit, but it changes where U4–U6 leave a record:* #44 (merged
2026-12-08) gives the app a durable, redacted log (`logs/app.log`). Before it,
the Weekday Session discarded every INFO and WARNING these jobs wrote, and
the only trace of a run was the rows it stored.

**U0's runs.** Task 2 was meant for 08:00 on Tue 12-01 and fired at 14:37 ET,
most likely because the machine was asleep at 08:00 (the task is
`WakeToRun`, but that did not hold). By then the Weekday Session held port
8000, and all 32 attempts, 16 per check, refused with exit 5. Task 3's Dec 3
run likewise fired at 19:51, not 18:15. **A scheduled time here is a
request, not a guarantee.** Read the log's timestamp, never the schedule.

| Task (`\Corollary\U0\`) | When (ET) | Checks | State |
|---|---|---|---|
| — (by hand) | Sun 11-29, ~23:00 | all but the pre-open pair, `--ignore-clock`, Nov 27 half-day | **Done.** Items 2, 5, 7, 9, 10, 11 answered; 1, 3, 4, 8 partly |
| 1 | Mon 11-30 18:10 | `chain-close` `bars-close` `fred` `sectors` | **Done** (18:11–18:13). Items 1, 2, 5, 7, 10, 11 re-read on a full session; 3's close half; 8 |
| 2 | Tue 12-01 08:00 | `chain-preopen` `bars-morning` | **Lost.** Fired at 14:37 ET; every attempt refused (port 8000). Items 3 and 6 unanswered |
| 3 | Dec 1–4, 18:15 | `fred` | **Done** (Dec 3 at 19:51). Item 8's samples |
| 4 | Mon 12-07 18:10 | `chain-eth` `fred` `bars-close` | **Done** (18:11–18:13). Items 1, 2, 4, 5, 7, 8, 9, 10 re-read; item 3's close half; **item 6's evening fetch** |
| 5 | Tue 12-08 07:15 | `chain-preopen` `bars-morning` | **Done** (07:15–07:17). **Item 3 answered** (unsafe), **item 6 answered** |
| 6 | Tue 12-08 07:50 | `chain-preopen` | **Done** (07:50). Item 3 again, after GTH opened: same verdict, 0 contracts dated today |
| 7 | Dec 8–9, 18:15 | `fred` | **Done** (Dec 8 at 18:15, Dec 9 at 18:24). Item 8: Dec 7's junk posted 12:19, Dec 8's 10:38 |
| — (by hand) | Fri 12-11, 18:39 | `fred` | **Done.** Item 8: Dec 10's junk posted 09:09 |
| 8 | Dec 14–18, 18:15 (Dec 17 trigger added 12-14, Dec 18 added 12-15, for the lost sessions) | `chain-eth` | **Done, deleted 2026-12-18.** Item 1 closed. Dec 14 (ran 20:55): 1.3726464983 over 5,926, with no 17:00 row beside it. Dec 15 (ran 19:01): 1.4383601755 over 6,115, with no row either. **Dec 16 (18:16): 1.1503503953 over 5,860, 12,904 contracts in 13 pages, equal to the 17:00 row.** Dec 17: ran 20:15, out of Modern Standby (17:34–20:13), and failed on DNS with no read; not needed. **Dec 18 (18:16): 0.7466422725 over 5,992, 12,672 contracts in 13 pages, equal to the 17:00 row** |

The tasks write logs to the worktree's
`.claude/scratch/phase3_step8_probe/runs/`. No session watches that folder,
because the background watcher was stopped for low memory on 2026-11-30. So
**each batch's results go into this spec when someone processes them**, not
on their own. ~~**U0's *Done when* is met after tasks 4 and 5 are recorded**
(items 3 and 6, in place of the lost task 2), apart from item 4's
follow-up.~~ **Met 2026-12-08:** tasks 4–6 are recorded below. ~~Delete
the tasks after 2026-12-08, and keep the worktree until then.~~ Tasks 1–7
were **deleted 2026-12-11**, after task 7 was recorded. Task 8 runs the same
runner, so ~~**keep the `phase3-step8-u0-probes` worktree until task 8's
three runs are recorded under U6**, then delete task 8 and the
`\Corollary\U0\` folder~~ **task 8 is recorded under U6, and task 8, the
`\Corollary\U0\` folder and the `phase3-step8-u0-probes` worktree were
deleted 2026-12-18**, in that order. Before that, the runner's `runs/` logs, its chain summaries and the uncommitted `p8_*` fixtures were copied to an archive on the owner's machine, outside the repository, since they are the raw record behind item 1.

---

## Owner decisions — 2026-11-17 (Q27, Q28) and 2026-11-23 (Q29)

*Heading amended 2026-11-17; it read "Open questions: blocking".* These were
not put to the owner during planning, because no question tool was available
to the planning session. Each one was written for the owner to answer. No
answer was assumed. Q27 and Q28 were answered on 2026-11-17, and Q29 on
2026-11-23. Each answer is recorded at the top of its question, with the owner's words quoted. The
question text below each answer is kept as it was asked.

**Q27: Does this spec release step 8 for implementation?**
- **Answer:** *"for the code issues we can fix those right now before
  starting on step 8"*. The "code issues" are this spec's *Problem* item 3,
  the three surfaces that read the fixture halt, which is unit U10.
  - **U10 is released now** and is built first, on its own branch, ahead of
    the rest. That is option (b)'s scope, taken first.
  - **The rest of step 8 follows U10.** This is a parent-session reading of
    *"before starting on step 8"*: the owner expects step 8 to start once
    the halt fix is in. U0–U9 and U11 are therefore released to begin after
    U10. *The owner should confirm this reading before U0's probes run*,
    since U0 is the first unit that needs the owner at the keyboard.
  - **Step 9 stays paused under Q20.** Nothing here touches it.

*As asked:* Q20 (2026-09-30)
paused step 5 and everything after it. Q22 (2026-10-10) released steps 5, 6
and 7 only. Asking for this scope authorised the planning, not the build.

- **(a) Release all of step 8** (U0–U11).
- **(b) Release only U10, the real-halt swap, now, and hold the rest.**
  U10 is small, touches no backend and no vendor, and closes PRD §11's
  Phase 4 carry-forward. That carry-forward is harmless while Execute is a
  fixture and a real hazard once Execute submits anything.
- **(c) Hold everything.** Step 8 stays paused under Q20.

*Trade-off:* the composite adds three context jobs and costs about 27
data-bucket requests once (the history load) and about 25 a day after the
close (*Feeds and budgets*). It builds nothing that any other code reads as an
input. U0's probes are keyed reads, run by the owner's launcher, and they need
two sittings: one after a close and one before the next open. Step 9 stays
paused under Q20 whatever the answer.
*Blocks:* every unit.

**Q28: On a morning before FRED has posted, which close does the composite
describe?**
- **Answer:** *"whatever makes the most sense and will cause the least
  amount of confusion"*. The owner delegated the choice. It was made in the
  parent session as **option (b), with a *provisional* marker added**, and C8
  carries it.
  - **Why (b).** Under (a), at 08:00 the gauge is two closes old while every
    other surface in the terminal (positions, Markets, the calendar) is on
    yesterday's close. Then at about 11:15 ET it jumps forward a session.
    Under (b) the gauge is on the same close as everything else, and only
    the two FRED rows carry an older date. (b) also meets the parent's *Done
    when* item 3 as written.
  - **Why the marker.** (b) has one surprise of its own. When FRED posts
    mid-morning, the composite for the same close *D* is recomputed with the
    newer VIX and junk values, so a figure labelled "as of Nov 16" can move a
    point with no market event to explain it. So **while any component lags
    *D*, the composite says it is provisional and names what it is waiting
    for** (for example, *"Provisional: VIX and junk from Nov 13; FRED posts
    mid-morning"*). The marker clears by itself once all included components
    are dated *D*. A move while the marker is showing is then expected, not
    unexplained.
  - **Rejected:** (a), for the reasons above. Also rejected is (b) without
    the marker, because a same-dated number that changes mid-morning is the
    exact confusion the owner asked to avoid.

*As asked:* FRED posts each close the next morning. On 2026-11-17 (*Constraints*),
`VIXCLS` for Nov 16 was posted at **09:37 ET** and `BAMLH0A0HYM2` for Nov 16
at **10:44 ET**. The five Alpaca components for a session are in hand by
17:00 ET that day. So from 17:00 ET on day D until about 11:00 ET on D+1, the
store holds D for five components and only D−1 for volatility and junk.
Bond-market holidays the NYSE trades through (Columbus Day, Veterans Day) give
junk no value for that session at all.

- **(a) One date for every component.** The composite is as of the latest
  session for which every non-forming component has a value dated that
  session. At 08:00 it is **two closes old** (D−1), until the FRED job lands
  around 11:15 ET. On a bond holiday, junk is excluded for that session and
  the composite says "6 of 7".
- **(b) The latest close, with stated lags.** The composite is as of the
  latest session D for which the five Alpaca components have values. Each
  component uses its newest value dated D or earlier, **at most one session
  older than D**. Each lagged component prints its own date ("VIX: Nov 13
  close"). Anything older than that is excluded as stale, and the count drops.
  At 08:00 the composite is as of yesterday's close, with VIX and junk from
  the session before.

*Trade-off:* (a) never mixes dates, which is the parent's *"as of that
session"* read literally. But at the hour the owner reads it, it is a session
behind. That would fail the parent's *Done when* item 3 (*"prints as of
yesterday's close"*) every morning before 11:15 ET. (b) meets item 3. It is a
different claim, a composite partly from yesterday, and it has to print that
on every lagged row. The code differs only in the read rule in U2 and in the
lag fields U7 serves. The stored data is the same either way. *Planner
recommendation:* (b), since it is the only option that meets *Done when* item
3 as written. This is a recommendation, not an assumption. U2 is not built on
it until the owner answers.
*Blocks:* U2's as-of rule, and through it U7, U8 and U9. The other units do
not depend on the answer.

**Q29: What is *D* when some, but not all, of the five Alpaca components have
no row?** *Added 2026-11-23. This question was raised while U2 was being
built, not during planning. It was asked and answered the same way as Q27
and Q28.*
- **Answer, 2026-11-23:** *"ii for the decision"*. Option (ii) is taken, and
  it is read as below. The reading is the parent session's, and it applies
  uniformly to every case where a component has no rows or its rows have
  stopped.
  - ***D* is the newest session among the five Alpaca components' newest
    rows.** It is still subject to C8's fixed rule that *D* is never a
    session whose close + 60 minutes has not passed. A row dated after that
    session is not a candidate: *D* is always a session with an Alpaca row,
    never a capped date that has none.
  - Every component, Alpaca or FRED, uses its newest value dated *D* or
    earlier, at most one session older than *D*. This is Q28's lag rule,
    unchanged.
  - A component with **no rows at all** is excluded as `no_value`. One whose
    newest row is **more than one session older than *D*** is excluded as
    `stale`. The count ("N of 7") drops in both cases.
  - **A one-session lag on an Alpaca component** is included as a lag and
    sets the provisional marker, naming the component, exactly as VIX and
    junk do. An example is a put/call gap on *D*. This means a put/call
    outage no longer holds *D* back for the other six, which matches C13's
    reason for running separate jobs.
  - **No Alpaca rows at all** means no *D* and no composite. The result
    states the reason, and the code does not raise.
  - `previous` is derived by the same rule as of the session before *D*
    (C9). Like-with-like (C9) and stale (C14) are unchanged.

*As asked:* C8 read literally (*"D is the latest session for which the five
Alpaca components have values"*) conflicts with U5's *"No seed, no row ...
The other five are unaffected"*. It also conflicts with put/call before its
first run, because put/call has no history to load. Read literally, C8 gives
no *D*, and so no composite, until all five have rows. A component whose rows
*stopped* would also freeze *D* for all seven.
- **(i) C8 read literally.** There is no composite until every Alpaca
  component has a row, and *D* freezes at the last session all five share.
- **(ii) *D* comes from the components that have rows.** Absent components
  are excluded as `no_value` and stopped ones as `stale`, and the count
  drops.
*Blocked:* U7, whose route would otherwise have raised on every fresh
install until put/call's first write.

**3. a: What does `members` store for breadth?** *Added 2026-11-24, raised
while U3 was being built.*
- **Answer, 2026-11-24: option (a).** For breadth, `members` is the number
  of names counted, the names behind the volume totals. That matches the
  *Database* table ("eligible names") and U1's `breadth()`. C3's
  "`members` stores the denominator" read wrongly for breadth, whose
  denominator is a volume, and is amended there.
- *Also 2026-11-24, recorded in C1:* a `breadth` recomputed inside the
  recheck window after a split can differ from the stored one, because
  split adjustment rescales earlier volume. Accepted and documented, with
  no code change.

---

## Problem

Step 8 is the last step of Phase 3 that puts numbers on two pages that are
still fixtures. Read on 2026-11-17 at `master` `d320bab`, four things stand
between the tree and the parent's step 8 *Done when*.

**1. Nothing computes the composite.** `corollary/data/macro/` holds a stub
docstring (*"Not implemented yet"*) and `risk_free.py` (step 3's `DGS3MO`
rate). `fred_observation` (migration 0007) stores `DGS3MO` only. No job
fetches `VIXCLS` or `BAMLH0A0HYM2`. There is no `composite_component_value`
table, and neither `/api/news/composite` nor `/api/markets/pulse` exists.

**2. Both pages derive the composite on the client, from fixtures.**
`SentimentGauge.tsx` and `Research.tsx` each call `compositeScore`
(`web/src/lib/news.ts`) over `SENTIMENT_COMPONENTS`. That is `Math.round` of a
mean of integer fixture scores. The day's change subtracts a stored
`SENTIMENT_PREVIOUS = 51`. Pulse's VIX and top sector are `MARKET_PULSE`
constants. The fixture's put/call row reads *"CBOE equity put/call, 5-day
average"*, which is not the owner's proxy (Q2: SPY's chain).

**3. Three surfaces still read the fixture halt.** Decision 16 named two of
them, and a third has the same problem:

- `ChainOrderTicket.tsx:102` reads `useUIStore((s) => s.isHalted)`.
- `Research.tsx:45` reads the same store, and gates Execute on
  **`executionMode === 'auto' && isHalted`**. So in Manual mode no halt
  disables Execute at all, against PRD §8.5 (*"Execute is disabled while the
  engine is halted"*). The Dashboard gates on `engine?.halted` in both modes.
- `CommandPalette.tsx:219` reads the real halt, but ORs in the fixture halt,
  and reads the real one as `engineQuery.data?.halted ?? false`. Its own
  comment says *"Both sides of this move to the API together"*.

`useUIStore.isHalted` has no production writer: `store.halt()` is called only
from tests, and `store.flatten()` has no production caller (PRD §11). So in
practice the fixture halt is always false, and the two surfaces that read it
offer to open a position while the engine is halted.

**4. The parent's arithmetic for this step is out of date.** Its step 8 entry
waits on *"the holdings seed... until Q17's guard decision lands"*. That was
resolved on 2026-10-01: the 2026-06-30 N-PORT snapshot is accepted, and the
loader serves all eleven funds. *Feeds and budgets* gives the composite "~1–2
pages/day", but strength needs a 252-session lookback for every name on every
recomputed day. It says the top sector "shares the Markets request", but the
Markets universe carries only one sector fund (XLE). It also puts the FRED
fetch at 10:00 ET, before junk posts. See *Feeds and budgets*.

---

## Constraints verified against the vendors

**Read** means read on 2026-11-17 from the vendor's public page or docs, with
no key. **Probed** means observed against the live service, and every probe
cited here is the parent's step 0 of 2026-09-24. The planning session cannot
read `.env`, so it made no keyed call. U0 turns the open items into probes.

### FRED: `VIXCLS` and `BAMLH0A0HYM2`

**Read, 2026-11-17**, from `fred.stlouisfed.org/series/VIXCLS` and
`/series/BAMLH0A0HYM2`:

| | `VIXCLS` | `BAMLH0A0HYM2` |
|---|---|---|
| Title | CBOE Volatility Index: VIX | ICE BofA US High Yield Index Option-Adjusted Spread |
| Units | Index, NSA | Percent, NSA |
| Frequency | Daily, Close | Daily, Close |
| Latest observation | 2026-11-16, 22.91 | 2026-11-16, 3.34 |
| Page "Updated" | **Nov 17, 2026 8:37 AM CST (09:37 ET)** | **Nov 17, 2026 9:44 AM CST (10:44 ET)** |
| Source | Chicago Board Options Exchange | ICE Data Indices, LLC |
| Rights | *"Copyright, 2016, Chicago Board Options Exchange, Inc. Reprinted with permission."* | *"Reproduction of this data in any form is prohibited except with the prior written permission of ICE Data Indices."* Distribution of top-level data to third parties is restricted. |
| History | not stated on the page | *"Starting in April 2026, this series will only include 3 years of observations"* |

Consequences:

- **Junk posts after the existing 10:00 ET FRED slot** (`FRED_DAILY_AT`,
  `engine/scheduler.py`). A 10:00 fetch on 2026-11-17 would have had junk only
  through Nov 13. That is one sample (*Not verified*). It is why U4's job runs
  at 11:15 ET, and why the close-hour job fetches FRED again.
- **Three years of junk** is enough for a 252-session window with room
  (the parent made this point as well).
- **Rights.** Both series stay as the parent left them: displayed locally,
  never exported (decision C15).

**Probed, 2026-09-24 (parent).** All three series answer 200. Values are
strings. `"."` means no observation and is handled before `Decimal()`.
`tests/fixtures/fred/p3_observations_{vixcls,bamlh0a0hym2}.json` exist.
`FredProvider.observations(series_id, limit=)` returns the newest `limit`
observations, sorted by the provider, not by the vendor.

### Alpaca historical stock bars

**Read, 2026-11-17**, `docs.alpaca.markets/us/reference/stockbars.md`:

- `GET /v2/stocks/bars`. `limit` defaults to 1000, max **10000**, and counts
  **total data points across all symbols**, not per symbol. Results are sorted
  by symbol, then time. A page can hold only one symbol.
- **No maximum symbol count is stated.** The provider caps the ADV path at
  `ADV_MAX_SYMBOLS = 200` (`data/providers/alpaca.py`), and step 8 batches at
  that ceiling.
- `adjustment` takes `raw` (the vendor default), `split` (price and volume),
  `dividend`, `spin-off` or `all`. The provider sends `split` unless asked
  otherwise, and the sentiment audit already asks for `all`.
- `asof` defaults to today. It *"identifies the underlying entity"*, so a
  query spanning a rename returns the old ticker's bars under the new one.
- `feed` defaults to `sip`. The provider always sends
  `ALPACA_STOCK_FEED_HISTORICAL`.

### Alpaca daily bars are built from trades, and extended hours move only volume

**Read, 2026-11-17**, `docs.alpaca.markets/us/docs/market-data-faq.md`:

- *"Minute and daily bars are aggregated from trades."* A trade's SIP
  timestamp is *"truncated... to the day (in New York) for daily bars"*.
- Per the FAQ's condition table, **extended-hours trades (`T`, `U`) update
  daily volume but not daily open, high, low or close**. Official-close
  prints (`M`) update nothing. Corrected consolidated closes (`9`) update
  OHLC but not volume.
- **Consequence.** A daily bar's close and range are regular-session figures.
  Its volume includes pre- and post-market volume, which keeps changing until
  20:00 ET, and a late `9` correction can move the close. A bar fetched at
  17:00 ET is provisional, which is why decision C1 rechecks a window.

### Alpaca option chain snapshots

**Read, 2026-11-17**, `docs.alpaca.markets/us/reference/optionchain.md`:

- `GET /v1beta1/options/snapshots/{underlying_symbol}`. `limit` max
  **1000** in total per response, paginated by `next_page_token`. Filters:
  `type` (`call`/`put`), strikes, expiries, `root_symbol` and
  `updated_since`.
- `dailyBar` and `prevDailyBar` are both `option_bar` objects (`t, o, h, l,
  c, v, n, vw`). **Neither is described**: the reference does not say which
  day either covers.
- Changelog 2026-11-10: the `feed` **default** is `opra` only with a
  real-time subscription and a signed OPRA agreement, otherwise `indicative`.
  The provider always sends `ALPACA_OPTIONS_FEED`, so the change does not
  reach it.

**Probed, 2026-09-24 (parent).** SPY at ≤10 DTE was one page of 1,000 that
paginated. **`dailyBar` is the contract's last *traded* session, not
today's**: 697 of 896 were dated the last session, and the rest were dated
anywhere back to six weeks. **`prevDailyBar.v` equalled the historical
1Day bar exactly on 5 of 5 active contracts**, so indicative volume is real
session volume. The fixture `tests/fixtures/alpaca/p3_option_snapshots_spy_indicative.json`
was re-serialised from parsed JSON, so its numbers have been through a float.

### Equity options extended hours start on 2026-12-04, and SPY is on the list

**Read, 2026-11-17**, `docs.alpaca.markets/us/docs/equity-options-eth.md`
(page updated that day):

- Sessions: a morning **07:30–09:25 ET** ("GTH") and an after-hours
  **16:00–16:15 ET** ("Curb"). Production go-live is targeted for
  **Dec 4, 2026**.
- 29 designated underlyings, **SPY among them**, with QQQ, IWM, GLD and XLF.
- *"Market data, including quotes and trades, will be available during both
  the Morning and After-Hours sessions."* Nothing is said about bars or
  volume.
- **Consequence.** The put/call series may change definition partway through
  its first 60 sessions, if GTH trades start counting in `dailyBar.v`
  (*Not verified*, re-probed after Dec 4).

### No index on this plan

Carried from the parent. Alpaca serves no index (VIX, SPX), and nothing in
`llms.txt` covers one. Finnhub's free `/quote` refuses `^VIX` (*"subscription
required for CFD indices"*) and answers `VIX` with an all-zero quote
(**probed 2026-09-24**). So **VIX is FRED's daily close** on Pulse and in the
composite, and never intraday.

### The code, at `master` `d320bab`

**Read:**

- **Migration head `0020`** (`0020_unverdicted_skip.py`). Step 8's one
  migration is `0021`, assigned at merge (Q22's rule).
- `AlpacaProvider.stock_bars(symbols, timeframe, start, end, limit,
  adjustment="split")` always sends the historical feed and clamps `end` to
  the 15-minute embargo. `option_snapshots(underlying, ...)` sends
  `root_symbol=underlying` and pages at 1,000. Every paginated request is
  capped at `_MAX_PAGES = 50` and refuses beyond that. `stock_snapshots`
  uses the realtime feed (`iex`).
- `Bar` carries `Decimal` OHLC, an `int` volume, and `at` (the opening
  stamp). Alpaca stamps a daily bar at midnight New York.
- The Markets `UNIVERSE` (`api/routes/markets.py`) holds SPY, QQQ, IWM,
  **XLE** and ARKK among its funds. **Ten of the eleven sector funds are not
  in the Markets poll.**
- The scheduler's schedule types are `EveryWhileOpen`, `AtTime`,
  `EveryInterval`, `TwoRate`, `WatchTierCadence` and the econ cadence. **None
  is "the calendar's close plus an offset".**
- `api/schemas.py`: *"Money is `JsonMoney`, and that is **the only float in
  the codebase**."* `JsonMoney` already serialises non-money exact values,
  such as the chain's `riskFreeRate`.
- `GET /api/settings/sources`'s FRED row says *"The macro series are a later
  step."*
- `FredObservationRecord`'s docstring says the table is *"Not exported...
  no route serves this table as CSV or in bulk; derived figures only."*

### Not reached

`cnn.com/markets/fear-and-greed` answered **HTTP 451**, so CNN's exact
component formulas were not read. Step 8 mirrors CNN's **list of seven**,
which is what PRD §8.3 and Q2 name. It does not claim to mirror the formulas.
Every proxy is labelled as one (C2).

### Not verified

Each item is a check at implementation time, and most are U0's. Each one
states what its answer changes.

*Results (2026-11-29).* The first live runs were made on Sunday Nov 29, with
`--ignore-clock`, against the **Nov 27 half-day** (close 13:00 ET). Each one
is marked below. That reading answers every question that does not depend
on the hour of the read. Items 1, 3, 6 and 8 still need the scheduled runs
(U0, *Run schedule*). Fixtures: `tests/fixtures/{alpaca,fred}/p8_*_20261127*`,
plus the FRED and sectors fixtures.

1. ~~**The SPY chain at the close.** The whole-chain snapshot's size and page
   count (the parent guessed ~9 pages), and whether at 17:00 ET every
   contract that traded that day carries a `dailyBar` dated that day,
   16:00–16:15 trades included. *Changes:* the put/call slot (C4) and the
   budget row.~~
   **Answered 2026-12-16 (recorded 2026-12-18): 17:00 ET holds the whole
   session, and the slot stays.** U6's 17:00 row for Dec 16 (written
   22:00:05Z, correlation `b9374de1-5a1f-4aad-9721-6f20720af685`) is
   1.1503503953 over 5,860 members, from 12,904 contracts. Task 8's
   `chain-eth` of the same session at 18:15 ET read 1.1503503953 over 5,860,
   from 12,904 contracts in 13 pages: equal in value, `members` and contract
   count. Dec 18 matched again (0.7466422725 over 5,992, 12,672 contracts).
   Dec 14 and 15 had no 17:00 row to compare (see U6). The budget row is ~13
   pages a day (U11).
   ~~**Open for 17:00 ET only (reopened 2026-12-08, owner).**~~ Everything but
   the hour is answered below, at 18:10 ET. ~~Answered for 18:10 ET
   (2026-12-08, struck); 17:00 ET is an inference.~~ The probe cannot read
   17:00 itself: it refuses while the Weekday Session answers on port 8000
   (Alpaca's 200 a minute is per account), and the owner kept the session
   running (2026-11-29). So **U6's first live 17:00 run closes this item**
   (not the Dec 11 start-up read at 19:59 ET; see U6): on
   that day the probe's evening `chain-eth` (after 18:05 ET) reads the same
   session, and U6's 17:00 row must equal it, value and `members` both. If
   it does, 17:00 holds the whole session. If not, U6's slot moves later
   and the item records by how much the 17:00 read was short (U6, *Done
   when*).
   *Moved to Mon 12-14 (2026-12-11).* U6 merged on Dec 9 (#53), but the
   checkout the Weekday Session runs from stayed at #50 until Dec 11, so
   no 17:00 row exists for Dec 9–11. Task 8 runs `chain-eth` at 18:15 ET
   on Dec 14, 15 and 16, so each of U6's first three 17:00 rows has a
   probe read of the same session beside it. (Its first row of all is
   Dec 11's, read at 19:59 ET with no probe beside it; it is not one of
   the three.) The comparison is the probe's
   `chain_<session>_eth.json` fixture against the stored `put_call` row,
   `raw_value` and `members`.
   *Partly answered (2026-11-29, Nov 27 read two days late):*
   - The chain is **12,288 contracts in 13 pages** of 1,000, not ~9, so the
     budget row is ~13 a day. That is still far under `_MAX_PAGES = 50`.
   - 5,296 contracts carry a `dailyBar` dated the session. Put/call is
     0.944 filtered and 0.820 unfiltered, so the filter matters.
   - **The session filter is sound.** All 200 of 200 sampled session-dated
     `dailyBar`s equal the historical 1Day bar exactly. **0 of 200**
     contracts whose `dailyBar` is dated earlier have a historical bar on
     the session.
   - **Trades after the close are included.** On the half-day, the
     13:00–13:15 minute volume is inside `dailyBar.v` on all 50 sampled
     contracts that traded after the close.
   - `dailyBar.v` exceeds the minute-bar sum on 12 of those 50, by +1 to
     +90 contracts (never below it). So some prints count in the daily bar
     and in no minute bar.
   - Whether all of this already holds at **17:00 ET**, rather than two days
     later, is the Mon Nov 30 `chain-close`.

   *Answered for 18:10 ET (2026-11-30, a full session, read 70 minutes after
   the close):*
   - **12,776 contracts in 13 pages.** 6,139 carry a `dailyBar` dated the
     session. Put/call is **0.9296** filtered (6,139 members) and 0.9167
     unfiltered.
   - The filter holds again. **300 of 300** session-dated `dailyBar`s equal
     the historical 1Day bar, and **0 of 200** earlier-dated contracts have a
     bar on the session.
   - Curb trades (16:00–16:15) are inside `dailyBar.v` on all 50 sampled.
     **`dailyBar.v` equals the minute-bar sum on all 50.** The half-day's +1
     to +90 excess did not recur on a full session.
   - Pre-open-only contracts again have no bar for the session: **0 of 50**.
   - Not read: **17:00 ET itself.** The Weekday Session holds port 8000 until
     18:05, so the probe cannot run at 17:00. If U6's slot is earlier than
     18:10, that slot is still an inference from this read.
   *Re-read Mon 12-07 at 18:10 ET (`chain-eth`), after GTH go-live:* 12,838
     contracts in 13 pages; 5,843 dated the session; put/call **1.2669**
     filtered (1.2457 unfiltered). 300 of 300 dated `dailyBar`s equal the
     historical bar, 0 of 200 undated traded anyway, and `dailyBar.v` equals
     the minute sum on all 50 curb-traded contracts. Nothing changes.
2. ~~**What `prevDailyBar` is.** Is it the contract's previous *traded*
   session, or the previous calendar session? *Changes:* nothing in the
   design, which reads `dailyBar` only. It is recorded because the
   alternative design in C4 depends on it.~~
   **Answered (2026-11-29): the previous *traded* session.** Of the 5,296
   contracts dated Nov 27, `prevDailyBar` is:
   - Nov 25 (the previous NYSE session, since Nov 26 was a holiday) on
     4,369;
   - **older than that on 585**;
   - missing on 342.

   Nothing in the design changes. *Confirmed on Nov 30:* of 6,139, 4,428 on
   Nov 27, **1,305 older**, 406 missing. *And on Dec 7:* of 5,843, 4,628 on
   Dec 4, 871 older, 344 missing.
3. ~~**Whether a contract that expired today is still in the chain snapshot
   after the close, and still there before the next open.**~~ SPY lists daily
   expiries, so 0DTE contracts carry much of the day's volume. *Changes:* if
   they remain until the next open, a start-up catch-up before the open may
   record a missed session's put/call (C4). If they vanish at the close or
   overnight, a missed session is a gap.
   *Partly answered (2026-11-29):* **no Nov 27 expiry was still listed on
   Sunday**, so over a weekend they are gone. The overnight case decides C4.
   That is the Mon Nov 30 `chain-close` against the Tue Dec 1
   `chain-preopen`.
   *Close half (2026-11-30, 18:10 ET):* **576 contracts expiring that day
   were still listed**, 416 of them dated the session, and they carried
   **70.2% of the session's volume**. So 0DTE is most of the ratio, and a
   catch-up that loses them loses most of the session.
   ~~*Overnight half: not answered.* Tue 12-01's `chain-preopen` was lost (see
   *U0's runs*). It moves to Mon 12-07's `chain-eth` (which `evening_chain`
   reads when no `chain-close` ran) against Tue 12-08's tasks 5 and 6.~~
   **Answered (2026-12-08): they are gone overnight, so a missed session is
   a gap and there is no pre-open catch-up.**
   - *Close half again, Mon 12-07 at 18:10 ET:* 346 contracts expiring that
     day still listed, 229 dated the session, carrying **69.5%** of its
     volume. Put/call 1.2669 over 5,843 contracts.
   - *Tue 12-08 at 07:15 and again at 07:50 ET:* **0 of the 346 still
     listed.** The same chain then gives Dec 7 a put/call of **1.1193** over
     5,614 contracts, and 229 contracts' Dec 7 `dailyBar` volume differs from
     the evening. The probe's verdict at both times: unsafe.
   - So a morning read of a missed session would leave out most of its
     volume and print a different ratio with nothing to show it. That is
     the series C4's rejected "re-derive from `prevDailyBar`" warned of, now
     measured. C4's catch-up is therefore **not built** (C4, U6).
4. ~~**Whether extended-hours option trades (from Dec 4) count in
   `dailyBar.v`.** *Changes:* nothing in the code. If they do, the put/call
   row's description gains a dated note that the series includes GTH volume
   from that date. Re-probed in the first week after go-live.~~
   **Answered, and its dated note applied in C4 (2026-12-16, U11):** GTH and
   curb volume count from 2026-11-27 at the latest, except for contracts
   that traded only before the open. The evidence follows.
   *Re-probe owner (2026-11-29):* **the owner**, `chain-eth` on **Mon
   2026-12-07** after 18:05 ET. The script refuses `chain-eth` before
   2026-12-04. If go-live slips, the date moves with it. *Scheduled* as
   Task Scheduler `\Corollary\U0\4`, with `chain-preopen` at 07:15 and 07:50
   ET on Dec 8 (tasks 5 and 6).
   *Partly answered, and the premise is out of date (2026-11-29):*
   - **SPY options already traded before the open on Nov 27**, from 07:30
     to 09:24 ET, a week before the Dec 4 date this item assumes.
   - **A contract that also trades in the regular session carries its
     pre-open volume in `dailyBar.v`.** One call's 914 includes 102 contracts
     traded between 07:31 and 09:18.
   - **A contract that trades *only* before the open has no bar for the
     session at all.** Its `dailyBar` stays on an older session, or is
     absent, and the historical 1Day bar is absent too: **0 of 47 sampled**.
     This mirrors the FAQ's equity rule that extended-hours trades update a
     daily bar's volume but never open one.
   - So the put/call series already includes most GTH volume. It excludes
     only contracts whose sole trades were pre-open.
   - **For the owner:** the dated note this item calls for should be dated
     **no later than 2026-11-27**, not Dec 4. Dec 7's run re-checks this
     after the official go-live.
   *Re-checked Mon 12-07, after go-live:* GTH volume is inside `dailyBar.v`
     on **46 of 50** sampled contracts that traded before the open (4 had no
     pre-open volume; the other 18 sampled were dated earlier or had no
     volume). Curb volume is inside on all 50. 18 sampled contracts traded
     only before the open, and **0** of them have a historical bar on the
     session. Nothing changes: the finding of Nov 27 holds after go-live.
     *Tue 12-08 at 07:50 ET,* after GTH opened, **0** contracts carried a
     `dailyBar` dated that day, which settles C4's GTH note: a pre-open
     trade does not re-date `dailyBar` before the regular open.
5. ~~**That a daily bar's close excludes extended hours,** as the FAQ table
   says. U0 compares SPY's daily close with its last regular-session minute
   bar on one day. *Changes:* if it does not hold, momentum, strength and
   safe haven take the 15:59 minute bar's close instead, a bigger fetch.~~
   **Answered (2026-11-29): the daily close is the official closing auction
   price.** It is not the last minute's close, and it is not an
   extended-hours trade. *Confirmed on Nov 30, a full session:* daily close
   732.92, last regular minute 732.12, and Arca's closing print (`6`,
   4,380,376 shares) at 16:00:00.26 ET. *Again on Dec 7:* daily close 721.14,
   last regular minute 721.05.
   - SPY's Nov 27 daily close was **728.32**. The last regular minute
     (12:59) closed at 728.72, and no minute closed at 728.32.
   - The trades show where 728.32 came from. At **13:00:00.18 ET, NYSE
     Arca printed 1,371,056 shares at 728.32 with condition `6`** (closing
     print). The same price then prints as `M` (official close) and `9`
     (corrected consolidated close).
   - So the "does not hold" branch here must **not** be taken. Switching to
     the 15:59 minute's close would replace the official close with a worse
     figure. The daily bar stays. **For the owner:** the item's premise
     ("close = last regular minute") was wrong, but its intent ("no
     extended-hours price") holds.
6. ~~**How much a provisional 17:00 ET daily bar moves by the next day.**~~ U0
   fetches the universe at 17:00 and again the next morning, and reports the
   largest change in close, in volume share, and in each raw value. *Changes:*
   `RECHECK_SESSIONS` (C1), if a value still moves after five sessions.
   *Not answered (2026-12-07).* Nov 30's `bars-close` ran, but Tue 12-01's
   `bars-morning` was lost (see *U0's runs*). Re-probed as Mon 12-07
   `bars-close` (added to task 4) against Tue 12-08 `bars-morning` (task 5,
   07:15). **U5 builds with `RECHECK_SESSIONS = 5`** (owner, 2026-12-07) and
   tunes the constant only if this answer says a value still moves.
   **Answered (2026-12-08): closes are final by the evening; volumes are
   not. `RECHECK_SESSIONS` stays 5.** Mon 12-07's `bars-close` (18:11 ET)
   against Tue 12-08's `bars-morning` (07:15 ET), the whole universe:
   - **0 closes moved.** Momentum, strength and safe haven read closes
     only, and none of their raw values changed.
   - **Every volume moved: 500 bars.** The largest change was EQT, 9,858,852
     in the evening and 8,395,002 by morning, **−14.8%**. The largest change
     in any name's share of the day's total volume was 0.12 percentage
     points (NVDA).
   - **Breadth moved**, because it weights by volume: Dec 7's raw value
     went from −0.4324557691 to −0.4346450024 (499 members both times).
     Nothing else moved.
   - What this does and does not show. It measures one night. It shows a
     value written at the close is revised by the next morning, which the
     next run's recheck rewrites (C1). It does not show anything still
     moving after five sessions, which is the only finding that would
     change the constant. So the constant stays, and breadth's evening
     value should be read as provisional for a day.
7. ~~**The real symbol cap on `/v2/stocks/bars`.** U0 tries 200 and 503.
   *Changes:* only the batch size.~~
   **Answered (2026-11-29): no cap was reached at 499.**
   - The seed holds 499 names, not 503.
   - One 1Day request with all 499 (a 2,095-character `symbols` parameter)
     answered 200 with all 499 back. So did 200.
   - The batch size can stay at 200 (`ADV_MAX_SYMBOLS`). A larger batch
     would only save a few of the ~27 history-load requests.
   - *Confirmed on Nov 30:* all **501** in one request (2,102 characters)
     answered 200 with all 501 back.
   - *Dec 7:* the 501-name request answered 200 with **499** back, and the
     200-name one with 199. Two names had no bar for that range, not a cap:
     neither request paginated or failed.
8. ~~**FRED's posting times**, beyond the one sample above. *Changes:* the
   11:15 ET slot, if junk often posts later. The close-hour refetch bounds the
   damage either way.~~
   **Answered (2026-12-11): the 11:15 slot stays, and the after-close
   refetch is load-bearing.** Nine full-session junk times are recorded
   (table below): seven between **09:09 and 10:38 ET**, two late, at
   **11:28** (Nov 30's) and **12:19** (Dec 7's). With the half-day's 12:46,
   that is 3 late of 10. Late posts are the exception, so by the rule set
   when the item was reopened the slot does not move. A slot that caught
   both late ones would be 12:20, an hour later on every morning to win
   two days in nine, and those two days are already filled by U5's
   after-close refetch (live: Dec 7's junk was stored at 17:00 on Dec 8).
   `VIXCLS` posted at 09:37–09:38 on every one. U4's own log agrees: its
   Dec 9 11:15 run stored Dec 8's junk (posted 10:38). Dec 9's posting time
   is the one not recorded: no probe ran on Dec 10, and the app's only FRED
   read that day (U5's after-close refetch, which stored Dec 9's value)
   keeps no `last_updated`. By Dec 11 Dec 10's value had replaced it as
   the latest.
   ~~**Open (reopened 2026-12-08, owner).**~~ ~~Answered (2026-12-08, eight
   samples): the slot stays, and the refetch is load-bearing.~~ The Dec 8
   sample is a miss with no time: U4's 11:15 run found Dec 7's junk absent,
   but nothing read when it did post. Task 7 (`fred` at 18:15 ET on Dec 8
   and Dec 9) reads FRED's `last_updated` for Dec 7's and Dec 8's values.
   With those, the junk record is eight full-session times plus the
   half-day, and the item is decided on that: the slot stays at 11:15 if
   late posts stay the exception, and moves to the latest time that catches
   most of them if not.
   *Partly answered (2026-11-29):* the probe reads FRED's own `last_updated`,
   so each run records the series' real posting time.
   - First sample, **Fri Nov 27 (a half-day):** `VIXCLS` was updated at
     **09:38 ET** and `BAMLH0A0HYM2` at **12:46 ET**, after the 11:15 slot.
     The close-hour refetch would have caught it.
   - Two quirks:
     - Both series carry a value for **Nov 26, Thanksgiving** (VIX 26.8).
       That is C5's "a date that is not an NYSE session", seen live.
     - Over a weekend FRED stays a session behind: Nov 27's value had not
       posted by Sunday night.
   - More samples come from the evening `fred` runs, Nov 30–Dec 4 (tasks 1
     and 3).

   *Full-session samples, each for the previous session* (five,
   2026-11-30 to 12-04, extended to 12-11 on 2026-12-11; the bullets just
   below the table are as written at each date, and the answer above
   supersedes them):

   | Read | Session | `VIXCLS` updated (ET) | `BAMLH0A0HYM2` updated (ET) |
   |---|---|---|---|
   | Mon 11-30 | Fri 11-27 | 11-30 09:38 | 11-30 10:21 |
   | Tue 12-01 | Mon 11-30 | 12-01 09:37 | **12-01 11:28** |
   | Wed 12-02 | Tue 12-01 | 12-02 09:38 | 12-02 10:20 |
   | Thu 12-03 | Wed 12-02 | 12-03 09:38 | 12-03 10:28 |
   | Fri 12-04 | Thu 12-03 | 12-04 09:37 | 12-04 10:21 |
   | Mon 12-07 | Fri 12-04 | 12-07 09:38 | 12-07 10:15 |
   | Tue 12-08 | Mon 12-07 | 12-08 09:37 | **12-08 12:19** (task 7, Dec 8; U4's 11:15 run found it absent) |
   | Wed 12-09 | Tue 12-08 | 12-09 09:37 | 12-09 10:38 (task 7, Dec 9) |
   | Thu 12-10 | Wed 12-09 | not read | not read |
   | Fri 12-11 | Thu 12-10 | 12-11 09:37 | 12-11 09:09 (by hand, 18:39 ET) |

   - **VIX posts at 09:37–09:38 ET**, every time.
   - *(2026-12-04, five samples)* **Junk posts at 10:20–10:28 ET, once at 11:28.** So the 11:15 slot
     catches it on four of five full sessions, and the close-hour refetch
     catches the fifth. With the half-day's 12:46, that is two late samples
     out of six. The slot stays; the refetch is load-bearing, not a
     nicety.
   - *Dec 7–8 (task 4 and U4's first live run):* Dec 4's junk posted at
     10:15. Dec 7's had **not** posted when U4 ran at 11:15 on Dec 8, so
     that is three late samples out of eight, one of them with no time
     yet. U5's after-close refetch (#42) is what fills such a day's junk
     before the next morning.
   - *(2026-12-11, nine samples)* That missing time is 12:19, Dec 8's is
     10:38 and Dec 10's 09:09: 2 late of 9 full sessions, 3 of 10 with the
     half-day. See the answer above.
   - Each series is one session behind at any read on the next day before
     it posts. Nov 27's half-day value posted on Mon 11-30, not over the
     weekend.
9. ~~**`BAMLH0A0HYM2`'s real depth on FRED.** U0 counts it. *Changes:*
   nothing, unless it is under 252 sessions.~~
   **Answered (2026-11-29): deep enough.**
   - 786 non-missing observations since 2023-11-28.
   - **252 of the last 252** NYSE sessions carry a value, and so do
     `VIXCLS`'s.
   - FRED's `count` is the series total (794), not the rows returned under
     `limit=400`. C5's "fewer than 320 stored" test must count stored rows,
     not read `count`.
10. ~~**How many of the ~503 seed members lack two years of bars,** whether
    from recent listings, spin-offs, or renames `asof` does not map. The
    history load reports this. *Changes:* nothing. Those names drop out of
    strength (C3) until they have 252 sessions.~~
    **Answered (2026-11-29).** The seed is the 2026-06-30 snapshot, 499 names.
    - 494 have all 504 sessions and 5 are short.
    - **2 have fewer than 253 bars**, both 2026 spin-offs: `FDXF` (126 bars,
      first 2026-06-01) and `HONA` (116, first 2026-06-15). They drop out of
      strength as C3 says.
    - No name had no bars, and no bar was malformed.
    - The history load took **27 requests**, as *Feeds and budgets* says.
    - All four bars components computed for every recheck session.
    - *Re-read on Nov 30:* the seed reads **501** names now. 496 full, 5
      short, the same 2 under 253 bars, none empty, in **28 requests**.
    - *Dec 7:* 494 full, **7 short**, the same 2 under 253 bars, none empty,
      28 requests.
11. ~~**Whether all eleven sector-fund snapshots come back on `iex`.** The
    parent's probe saw lists come back short. *Changes:* nothing. Pulse ranks
    whatever returns and says how many (C11).~~
    **Answered (2026-11-29): 11 of 11 answered on `iex`**, with no missing
    field (latest trade, quote, daily and previous daily bar), in one
    request. That read was taken on a Sunday night. A live in-session read
    comes with Monday's `sectors`.
    *Re-read Mon 11-30 at 18:13 ET:* 11 of 11 again, none missing, top XLK
    +1.80%. That is after the close, not in session; the Weekday Session
    holds the port until 18:05.
12. **CNN's formulas** (above). *Changes:* nothing. Step 8 does not claim
    them.

---

## Decisions

Each one records what it rules out. "Parent" means
`2026-09-23-phase-3-context-design.md`.

### C1. Raw values are dimensionless, one per session, rechecked for five sessions and then frozen

`composite_component_value` holds one raw value per (session, component), as
parent decision 5 requires. Step 8 adds three rules.

- **Ratios, not prices.** Each raw value is a ratio, a difference of returns,
  a fraction, or (for the two FRED series) the published level. A later split
  or dividend adjustment rescales every earlier price by one factor, which
  leaves a ratio unchanged. So a stored value ~~never goes stale against
  re-adjusted bars~~ built from prices never goes stale against re-adjusted
  bars. *Amended 2026-11-24 (owner decision, accept and document, no code
  change):* volume is the exception. A split rescales a name's earlier
  split-adjusted volume, so a `breadth` recomputed inside the five-session
  recheck window after a split can differ from the stored one. Frozen rows
  never change. This is accepted because:
  - split adjustment is required, or a split reads as a crash;
  - the up/down classification uses adjusted prices and is unaffected;
  - it touches about 1 of 503 names for at most five sessions;
  - the recheck window exists for revisions;
  - fetching raw volume as well would double the job's requests.
- **A rolling recheck.** Every run recomputes, and upserts, each session from
  `RECHECK_SESSIONS = 5` sessions before the newest stored row through the
  latest completed session. Older rows are never rewritten. A 17:00 ET bar is
  provisional (extended-hours volume until 20:00, late corrections), and the
  next day's run settles it.
- **Quantized on the way in.** Each value is quantized to `RAW_QUANTUM =
  1E-10` (`ROUND_HALF_EVEN`), so the stored text is deterministic. Every
  input is `Decimal` and stays `Decimal`.

*Rejected:*
- **Storing prices or bars.** A dividend adjustment would rewrite them.
  Phase 5's Parquet store is where bars live.
- **Write-once with no recheck.** It freezes a provisional bar as fact.
- **Recomputing all history on every run.** A new SPDR snapshot would
  silently rewrite a year of strength readings computed over the previous
  universe.
- **Storing z, scores or the composite.** Parent decision 5.

### C2. The seven components, and what each one is a proxy of

Owner decision Q2 names the sources. This table is how each raw value is
computed. The definitions are this spec's, so the owner can override any of
them. Higher z means greed after orientation.

| Key | Raw value for session *t* | Bars and source | Orientation | Proxy of |
|---|---|---|---|---|
| `momentum` | close(SPY, *t*) ÷ mean of SPY's 125 closes ending *t*, − 1 | daily, `split` | + | S&P 500 vs its 125-day MA |
| `strength` | (names at a 52-week high − names at a 52-week low) ÷ eligible names (C3) | daily, `split` | + | NYSE 52-week highs vs lows |
| `breadth` | (advancing volume − declining volume) ÷ total volume, over the universe | daily, `split` | + | advance/decline volume (CNN uses a summation index) |
| `put_call` | Σ put `dailyBar.v` ÷ Σ call `dailyBar.v`, SPY chain, contracts whose `dailyBar` is dated *t* (C4) | option snapshot | − | CBOE put/call ratio |
| `volatility` | VIX(*t*) ÷ mean of the 50 VIX observations ending *t*, − 1 | FRED `VIXCLS` | − | VIX vs its 50-day MA |
| `safe_haven` | 20-session SPY return − 20-session TLT return, ending *t* | daily, **`all`** | + | stock vs Treasury returns |
| `junk_bond` | the OAS as published, percent | FRED `BAMLH0A0HYM2` | − | junk vs investment-grade spread |

- **Windows count sessions or observations, never calendar days.** "125
  closes" means 125 NYSE sessions with a bar. "50 VIX observations" means 50
  non-missing ones.
- **`safe_haven` uses total-return bars (`adjustment=all`).** TLT's coupon is
  most of its return over 20 sessions, and a price-only return would score
  every ex-date as stocks beating bonds. `momentum` uses `split` bars,
  because the thing it stands in for is a price index.
- **No smoothing.** Breadth and put/call are daily figures, so they are
  noisier than CNN's 5-day and summation forms. *This is an assumption the
  owner can override:* a smoothing window is one constant per component, and
  it would change no table.
- **A raw value is missing, not zero, when its inputs are missing.** No SPY
  bar on *t*, zero call volume, fewer than 125 closes, or a FRED `"."` means
  no row for *t*. Each case is logged with its rule (rule 8 below).

*Rejected:*
- **CNN's exact formulas.** They were not read (HTTP 451), and a McClellan
  summation index needs a cumulative history this plan does not have.
- **`raw` bars.** A split would read as a 52-week low.
- **IEX for anything.** CLAUDE.md's `min_avg_volume` warning applies to
  breadth word for word. The bars job refuses to compute `breadth` or
  `strength` unless `ALPACA_STOCK_FEED_HISTORICAL` is `sip`, and logs the
  rule. The feed name is recorded in `source`.

### C3. Strength and breadth run over the current accepted seed, survivorship and all

The universe is every symbol in the latest accepted SPDR snapshot
(`load_spdr_seed_from_db`), about 503 names. History uses the same universe.

- **Eligibility for strength on *t*:** a bar on *t*, and a first bar on or
  before the first session of the 252-session window ending *t*. Interior
  gaps are allowed, and the high and low are taken over the bars that exist.
  A 52-week high is `high(t) ≥` the maximum high over that window, so a tie
  counts as a high, and a 52-week low is the mirror of that.
- **Breadth on *t*:** names with bars on *t* and on the session before.
  Advancing means close above the previous close, declining means below, and
  unchanged counts only toward the total.
- **A fraction, not a count,** so a 497-name day and a 503-name day are
  comparable. ~~`members` stores the denominator,~~ `members` stores the
  names counted: the denominator for strength, and the names behind the
  volume totals for breadth *(amended 2026-11-24, owner decision 3a)*. And
  `universe_as_of` stores the seed's report date.
- **No seed, no row.** Without an accepted snapshot the two components are
  not computed, and the run logs why. The other five are unaffected.
- **A new snapshot applies from the next run on.** Rows already stored keep
  the universe they were computed over (C1).

**Known bias, recorded rather than corrected:** history is computed over
today's members, and that is survivorship. Names dropped from the index in
the past two years, which were likelier to be making lows, are absent from
the history. The z window is a year, so the effect on a z-score is a bias in
the mean, not a sign error.

*Rejected:*
- **A point-in-time universe** from earlier N-PORT filings. About eight
  quarters × 11 funds of filings, plus CUSIP and ISIN resolution for every
  name that left, for a display figure. It is the owner's to ask for.
- **A raw count.** It drifts with universe size.
- **Closes for highs and lows.** "Hitting a 52-week high" is an intraday
  event, and the bar's high is its regular-session high (FAQ above).

### C4. Put/call is accumulated forward from one snapshot after each close

- **What is read.** The whole SPY chain (`option_snapshots("SPY")`, no expiry
  or strike filter, `root_symbol=SPY` as the provider already sends). Put or
  call is taken from the OCC symbol, and adjusted roots are dropped as the
  chain already drops them.
- **The session filter.** A contract counts toward session *t* only if its
  `dailyBar` is dated *t*. That is the parent's finding: an unfiltered sum
  mixes in contracts last traded weeks ago.
- **When.** At the calendar close + 60 minutes (17:00 ET, or 14:00 on a
  half-day). SPY options trade to 16:15 and the indicative feed runs 15
  minutes late, so this is the earliest slot that holds the whole session.
- **Written once** per session. A session with no snapshot taken in time is
  a **gap**: the forming count does not include it, and nothing invents it.
- ~~**A start-up catch-up before the open is allowed only if U0 proves it
  safe** (*Not verified* 3).~~ **No catch-up (U0, 2026-12-08).** Every
  contract expiring on the session was gone from the chain by 07:15 the next
  morning, and the ratio read then differs (1.1193 against the evening's
  1.2669 for Dec 7). A session with no snapshot by the next open is a gap.
  *Amended 2026-12-08 (U6's gate):* **the read window ends at midnight
  America/New_York ending the session's date**, not at the next open. An
  overdue slot (a machine asleep through 17:00 that wakes at 08:00) would
  otherwise read the depleted morning chain, and written-once means the
  row is never replaced. U0 vouches for 18:10 ET and against 07:15 ET, and
  nothing between, so the bound is the session's own date, fail-closed. Both
  the run's start and the fetch's return must fall before it; outside it is
  a logged gap. `put_call.read_window_end` is the one place to move it, and
  the owner may.
  *Amended 2026-12-09 (owner: "fix all issues in the simplest and most
  effective way possible"):* **inside the window, the job tries again.**
  While the session's after-close slot has passed, `read_window_end` has
  not, and the session has no row, a start-up reads the chain, and the job
  retries every 15 min until the window's end. One failed page, a
  `database is locked`, or a restart at 17:03 no longer loses the session.
  The retries last only while the process is up: the unattended weekday
  session stops at 18:05 ET, so an ordinary day gets about five tries.
  This is a **same-evening read inside the window U0 measured as sound**
  (18:10 ET), not the pre-open catch-up this bullet rules out: after the
  window's end nothing reads, at start-up or on a slot, and a missed
  session is still a gap. The write stays once only, so a retry after a
  row lands fetches nothing and cannot double-write.
  *Amended again 2026-12-09 (owner: "continue fixing until all leftover
  problems related to u6 are done"):* **only a transient failure retries**:
  an exception (network, a failed page, a 429 or 5xx, `database is
  locked`). An empty chain or zero call volume is **final** for the
  session: it is logged once, and the evening's later slots fetch nothing
  and log at DEBUG. **No contract dated on the session retries**, because
  at 17:00 it can mean the feed has not re-dated the session's bars yet
  (U0 item 1's open question). Its first sight logs at WARNING and repeats
  at DEBUG, and if the window closes without a row the closing slot logs
  the gap. A read that raises at or after the window's end (a 23:45 read
  still running at midnight, so the closing slot is skipped) logs the gap
  itself before re-raising, but only once the written-once check has found
  no row: a raise from that check's own read (`database is locked`) says
  nothing about the session and is the scheduler's failure record alone. The record
  of settled sessions is per process, so a restart inside the window,
  `--reload` included, reads once more. **The window's close is logged:**
  the schedule's last slot is at `read_window_end` itself, and a session
  with no row and nothing already logged gets one `GAP_RULE` record there.
  A process down at midnight logs it through the start-up gap check at its
  next start, as before. A restart before the next row is written logs a
  standing gap again; that is a log line, never a fetch. Under the
  unattended weekday session (stopped at 18:05 ET) the process is down at
  midnight, so the gap is logged at the next start.
  The original condition, kept for the record: If the session that just closed has no row, no
  later session has opened, and U0 showed expired contracts stay listed
  until the next open, the catch-up reads it. Otherwise it records the gap
  and logs why.
  *Note added 2026-11-29, while U0 was built. For the owner; not decided
  here.* From 2026-12-04, SPY options trade 07:30–09:25 ET (GTH). If GTH
  trades update `dailyBar` (*Not verified* 4), then after 07:30 a contract
  that has traded that morning carries a `dailyBar` dated the new session,
  and its bar for the session that just closed has moved to
  `prevDailyBar`. A catch-up at 08:45 would then silently drop those
  contracts from the closed session's put/call. So a pre-Dec 4 "safe" from
  `chain-preopen` does not carry over. `chain-preopen` reports how many
  contracts are already dated today before the open, and it should be re-run
  after go-live, once before 07:30 and once after. If the after-07:30 run is
  unsafe, the catch-up has to finish before 07:30 or be removed.
  *Update, same day, from the Nov 27 evidence (Not verified 4):* a pre-open
  trade alone opens **no** daily bar, so the GTH hazard above is probably
  moot. A contract's `dailyBar` should not re-date before the regular open.
  `chain-preopen`'s count of contracts dated today before the open tests this
  directly on Dec 1 and Dec 8. Item 3's overnight answer still decides the
  catch-up.
  *Settled 2026-12-08:* at 07:50 ET on Dec 8, after GTH opened, 0 contracts
  carried a `dailyBar` dated that day, so the GTH hazard is moot. Item 3's
  overnight answer (unsafe) removes the catch-up anyway.
- **What the volume includes** (*Not verified* 4's dated note, added
  2026-12-16 in U11). From **2026-11-27 at the latest**, the series includes
  pre-open (GTH, 07:30–09:25 ET) and curb (16:00–16:15 ET) volume for every
  contract that also traded in the regular session, because `dailyBar.v`
  carries it. It excludes contracts whose only trades that day were before
  the open, which open no daily bar for the session. Measured on Nov 27,
  Nov 30, Dec 7 and Dec 8, before and after the Dec 4 go-live.
- **Forming** for its first 60 sessions (parent decision 5). That is about
  three months at one session a day, longer for every gap.

*Rejected:*
- **A backfill from historical option bars.** The parent's *Out of scope*:
  Phase 5's bulk download is where that becomes cheap.
- **Re-deriving session *t* the next day from `prevDailyBar`.** The
  contracts that expired on *t*, a large share of SPY's volume, are likely
  gone from the chain by then (*Not verified* 3). The ratio would then
  silently exclude 0DTE.
- **CBOE's own put/call statistics.** Free, reachable, and forbidden to
  automate (Phase 2 decision 15).
- **A ≤N-DTE chain.** The owner chose SPY's chain, and a DTE cut is a
  second definition nobody asked for.

### C5. VIX and junk come from FRED through a new job, at 11:15 ET and again after the close

`fred_macro` fetches `VIXCLS` and `BAMLH0A0HYM2` through the existing
`FredProvider.observations` and stores them in the existing
`fred_observation` by the existing `store_observations` upsert. It then
recomputes `volatility` and `junk_bond` over the recheck window.

- **Slots:** 11:15 ET on NYSE trading days, after junk's observed 10:44 ET
  posting. The close-hour prices job (C13) also calls the same fetch, so a
  late posting is picked up the same day.
- **Depth:** `limit=400` when a series has fewer than 320 stored
  observations (≥301 are needed for 252 raw `volatility` values). Otherwise
  `limit=10`, a fortnight, the way `DGS3MO` works.
- **A date that is not an NYSE session** (a bond-market day the NYSE closed)
  is stored, as FRED published it, and belongs to no session. The raw value
  for session *t* is computed from observations dated on or before *t*.

*Rejected:*
- **The 10:00 ET `fred_dgs3mo` slot.** Junk had not posted at 10:00 on
  2026-11-17.
- **Adding the series to `fred_dgs3mo`.** That job's skip-and-adopt rules
  are about the risk-free rate (decision 19). Mixing them in would make a VIX
  outage read as a rate outage.
- **VIX ETFs (VIXY, VXX) as an intraday VIX.** They are futures products,
  not the index, and they decay. A number labelled VIX that is not VIX is
  the invented-figure failure §8.5 exists to prevent.

### C6. The window, forming, and z

- **The window for as-of session *D*** is the trailing **252 NYSE sessions
  ending *D***, from `calendars.py`. A component's window holds its stored
  values dated within that span, at most one per session. Gaps shorten the
  count. They never stretch the window further back in time.
- **Forming:** fewer than **60** values in the window. A forming component
  is shown with its count ("forming, 23 of 60 sessions") and excluded from
  the composite (parent decision 5).
- **z = (x_D − mean) / s,** where *x_D* is the component's value for *D*
  (per the as-of rule, C8), the window includes *x_D*, and *s* is the
  **sample** standard deviation (n − 1). Computed in `Decimal` under an
  explicit 40-digit `localcontext`, with `Decimal.sqrt`.
- **s = 0** (a constant window) means no z. The component is excluded with
  the reason "no variance in the window", never treated as z = 0.

*Rejected:*
- **The last 252 observations, whenever they fell.** After a long gap that
  window reaches back more than a year and scores today against a different
  market.
- **The population standard deviation.** It is the wrong estimator for a
  sample window, though the difference at n = 252 is about 0.2%.

### C7. Scores are integers, Φ is exact, and the composite is the mean of what is printed

- **Score = `ROUND_HALF_UP`(100 · Φ(oriented z)), an integer from 0 to
  100.** Φ is computed in `Decimal`: the Taylor series of erf at 50 digits
  for |z| < 7. For |z| ≥ 7 the score is exactly 100 or 0, because
  100 · (1 − Φ(7)) < 1.3 × 10⁻¹⁰, which no integer rounding can see. z itself
  is never clipped, and it is served as computed.
- **Composite = `ROUND_HALF_UP`(mean of the integer scores of the
  non-forming, non-excluded components).** It is the mean of the numbers on
  screen, so anyone can recompute it from the printed breakdown and get the
  printed composite. The parent's *Testing* asks for exactly this
  (*"the composite equals the mean of the scores the endpoint prints"*).
- **"N of 7"** is served and printed whenever N < 7 (parent decision 5).
  Zero usable components means no composite, and the panel says why.

*Rejected:*
- **A float Φ** (`math.erf`, `statistics.NormalDist`). `schemas.py` says
  `JsonMoney` is *"the only float in the codebase"*, and a second float, even
  for a display figure, is a second exception to defend. The exact series is
  about 20 lines with a pinned test.
- **A composite from unrounded scores.** Seven components at 50.5 and 49.5
  print 51s and 50s, while the unrounded mean prints a composite one point
  off the mean of the rows beneath it. That is the disagreement §8.5 forbids.
- **Silent renormalisation** (parent decision 5).

### C8. The as-of rule. ~~**Blocked on Q28.**~~ **Q28: option (b), with a provisional marker (2026-11-17).**

Two rules are fixed whichever answer Q28 gets:

- The as-of session *D* is never a session whose close + 60 minutes has not
  passed.
- Every component carries its own `valueDate`.

Q28 decides only whether a component may lag *D* by one session, under
option (b), or must match *D*, under option (a). U2 builds the chosen rule as
one pure function with a test per boundary.

*Amended 2026-11-17, Q28 answered:* **the rule is (b).**

- ~~***D* is the latest session for which the five Alpaca components have
  values**, subject to the close + 60 minutes rule above.~~ *Amended
  2026-11-23 (Q29):* ***D* is the newest session among the five Alpaca
  components' newest rows**, subject to the close + 60 minutes rule above.
  Rows dated after the latest session whose close + 60 minutes has passed
  are not candidates, so *D* is always a session with an Alpaca row.
  A component with no rows at all is excluded with reason `no_value`. If no
  Alpaca component has a row, there is no *D* and no composite, and the
  result states why.
- **A component may lag *D* by at most one session.** This applies to Alpaca
  and FRED components alike (Q29). It then uses its newest value dated on or
  before *D*, and its `lagSessions` is 1. A value more than one session
  older than *D* is excluded with reason `stale`, and the count ("N of 7")
  drops.
- **`provisional` is true whenever any included component has `lagSessions`
  > 0.** That includes an Alpaca component, such as put/call missing *D*. The
  read result carries it, U7 serves it, and U8 and U9 render it in words,
  naming each lagged component and its date. It is derived on read like
  everything else, never stored, so it clears by itself once the lagging
  values for *D* land, or once *D* moves on past a gap that will never be
  filled (a put/call session with no snapshot, a bond-holiday junk gap).
- **Yesterday's change (C9) is unaffected.** A lagged component is still
  in the set, so lagging alone never trips *"component set changed"*.

*Rejected:* (a), and (b) without the marker. Both are under Q27 and Q28
above.

### C9. Yesterday's change is derived, and printed only when like is compared with like

`previous` is the composite as of the session before *D*, derived on read by
the same function, with windows ending at that session. The change in
points is printed **only when both days average the same set of
components**. Otherwise the panel says *"component set changed"*: on the
session put/call stops forming, a 6-of-7 against a 7-of-7 is a different
claim, not a move.

*Rejected:*
- **The fixture's stored `SENTIMENT_PREVIOUS`.** It is a copy that can
  drift.
- **A delta across different component sets.**

### C10. One server function feeds News and Pulse, and the client derives nothing

`corollary/data/macro/composite.py` exposes `read_composite(session, *,
now)`, a pure derivation over rows the caller loads. `/api/news/composite`
serves the full object. `/api/markets/pulse` embeds the same function's
summary (`asOf`, `composite`, `componentsAveraged`, `componentsTotal`), built
in the same request through the same schema type. The frontend formats both
with one helper. `compositeScore` and the fixtures behind it are deleted from
`web/src/lib/`. "Agrees to the digit" then holds by construction, and a test
asserts it.

*Rejected:*
- **Keeping `compositeScore` on the client.** Two derivations of one number
  is how the page and the breakdown come to disagree.
- **Pulse computing its own composite, or caching one.**

### C11. Pulse: VIX is FRED's last close, and the top sector comes from one snapshot request

- **VIX:** the newest non-missing `VIXCLS` observation, with its date. The
  day's change is against the observation before it, derived rather than
  stored (as the fixture already does). `intraday: false`, and the label
  reads *"last close, FRED (CBOE)"*. That is PRD §8.5's amendment, made true:
  the parent's step 0 found no intraday source on this plan.
- **Top sector:** one `stock_snapshots` request for the eleven sector funds,
  ranked by the Markets table's own change rule (`_change_pct` over
  `snapshot.price` and `previous_close`), ties broken by symbol. It is cached
  in process for 60 seconds, so two tabs cost one request. It is served with
  the session date of the bars it read, the feed (`iex` on Basic), and how
  many of the eleven answered. With no market-data provider (no keys), the
  card says so, and the VIX and composite cards are unaffected.

*Rejected:*
- **"Shares the Markets request"** (the parent). The Markets universe holds
  one of the eleven funds.
- **Adding the ten missing funds to the Markets universe.** That changes a
  Phase 2 surface and its 26-name budget for one card.
- **Any intraday VIX proxy** (C5).

### C12. The real halt, everywhere, and fail closed while it is unknown

Decision 16, extended to the third reader and to two gaps the parent did not
see:

- `Research.tsx`, `ChainOrderTicket.tsx` and `CommandPalette.tsx` read halt
  state from `useEngineState()` only. The palette's `fixtureHalted` OR goes
  in the same change, so no production module reads `useUIStore.isHalted`.
- **Execute (Research) and Review (the chain ticket) are disabled whenever
  the engine is halted, in Manual as in Auto.** PRD §8.5 says so, and the
  Dashboard already does it. Research's `executionMode === 'auto' &&` is
  removed.
- **While the engine state is loading or has failed, they are disabled too,
  and say which** (*"Reading engine state"* or *"Engine state unavailable:
  …"*). The palette omits Execute in both cases, as it does when halted.
  Dismiss is never gated.
- **A guard test** fails if any file under `web/src/` other than
  `lib/store.ts` and test files reads `isHalted` from the store.

The store's `isHalted` field and `halt()`/`resume()` stay. `flatten()`'s
test is where rule 7's distinction is written down (PRD §11's Phase 6
carry-forward), and pruning the store is Phase 6's question.

*Rejected:*
- **`?? false`.** It reads "not halted" before anyone has answered, which is
  the Dashboard pill's one wrong answer, and here it would enable a control.
- **Keeping the Auto-only gate.** Halt stops new entries (rule 7). A
  human-clicked entry while halted is still a new entry.
- **Leaving the palette's OR.** Decision 16's reason is *"two halts in one
  application"*. Fixing two surfaces of three leaves exactly that.
- **Deleting `isHalted` from the store** (above).
- **Changing the three "Submits to the risk manager" surfaces.** Phase 6,
  per the parent.

### C13. Three jobs, calendar-clocked, never rule 9 producers

| Job | Slot | Catch-up at start | What it writes |
|---|---|---|---|
| `fred_macro` | 11:15 ET, NYSE trading days | if either series' newest stored row is more than two sessions old, or has fewer than 320 observations | `fred_observation`; `volatility` and `junk_bond` raws |
| `composite_prices` | calendar close + 60 min, trading days | if any of its four components' newest row is older than the latest completed session | `momentum`, `strength`, `breadth`, `safe_haven`; also calls `fred_macro`'s fetch |
| `composite_put_call` | calendar close + 60 min, then every 15 min, and a closing slot at midnight ET ending the session's date (`AfterCloseUntil`, 2026-12-09), trading days; only a failed read retries | ~~only under C4's pre-open condition~~ ~~none (C4, 2026-12-08)~~ inside the read window only: the same read, if the session has no row (C4, 2026-12-09); outside it, a logged gap | `put_call` |

- **A new schedule type,** `AfterClose(offset, days)`: the calendar's close
  for the day plus `offset`, so a half-day runs at 14:00. Added to
  `engine/scheduler.py` beside `AtTime`, with a test across a half-day and a
  holiday. Inside the weekday runner's window (Q24d's 18:05 ET stop).
  *Amended 2026-12-09:* put/call uses a sibling, `AfterCloseUntil(offset,
  every, until, days)`: the same first slot, then every `every` while
  strictly before `until(session)`. `AfterClose` is unchanged.
- *Amended 2026-12-09, scheduler-wide:* **a slot that falls due while a
  job's start-up catch-up runs is run once the catch-up finishes.** Before,
  the first slot was asked from the instant the catch-up *ended*, so a start
  at 16:59:59 whose catch-up ran past 17:00 lost that day's slot silently.
  Every job's body decides from its stored rows, so the run straight after
  the catch-up is a no-op or an idempotent refetch for every shipped job.
  `sentiment_audit` is the one exception: if its catch-up's audit runs past
  the Saturday slot (possible only when an audit takes over about 28
  minutes: the catch-up stands down within `SENTIMENT_AUDIT_CATCH_UP_IMMINENT`,
  30 minutes, of the slot and waits up to 2 for positions), the slot then
  runs a second full audit. Nothing counts consecutive runs, so the cost is
  one more `audit_run` row and a repeated bar fetch.
  *Guarded 2026-12-09:* one definition, `audit_run_covers_slot`, decides
  whether a non-voided run covers the Saturday slot: it started at or after
  the slot (with its pre-change meaning, failed included), or it started
  at most `ABANDONED_RUN_AFTER` before the slot and either **succeeded**
  with `finished_at` at or after it, or is still a live `running` row. A
  failed or abandoned pre-slot run does not cover, so the slot runs its
  own audit. The slot's body skips a covered slot and logs
  `sentiment_audit_slot_covered`, so the second audit no longer runs. The
  catch-up and `scripts/weekly_audit.py` use the same function, so the
  launcher accepts the covering run rather than exiting 4 ("slot passed
  with no run"), which it also did before `first_ask`.
- **The history load is a catch-up, not a backfill.** An empty component
  loads its whole window from market prices (parent: *"a load of market
  prices for the z-score window, not a backfill of labels"*). Put/call has no
  history to load.
- **Rule 9:** each job is a context job (parent decision 1). Its module
  imports no runtime, no `engine.state`, no socket and nothing under
  `corollary.api`, and `context_jobs`' output pulls it into the existing
  `risk`-marked isolation tests. All parsing and arithmetic over the ~253,000
  history bars runs in `asyncio.to_thread`, because a CPU-bound loop on the
  event loop stalls the socket readers the watchdog judges. Sliding-window
  maxima and minima use a monotonic deque, so the load is linear in bars.
- **New services.** `ContextServices` gains `macro_prices`, a narrow
  `Protocol` over `stock_bars` and `option_snapshots`, which in production is
  the `AlpacaProvider` (market data, never the broker). `fred` already
  exists. The isolation walker covers the new field without change.
- **Failure.** A raise is logged by the scheduler with the job's rule and
  inputs, and the job's next slot comes round. Nothing notifies: a stale
  composite says so on its panel (C14), as every other context feed does.
  *Amended 2026-11-23 (Q29):* the whole panel reads stale only when **both**
  Alpaca jobs fail, since either job's row moves *D*. When one job fails,
  its components show as lagged on the first session (the composite is
  provisional and names them). From the second session they are excluded,
  each with reason `stale`, and the count drops. The failure is still on the
  panel in words, but as lags and exclusions rather than as C14's stale
  sentence.

*Rejected:*
- **One combined job.** A put/call outage would then stop momentum.
- **Running at 16:30 ET** (the parent's row). The indicative feed is 15
  minutes behind SPY's 16:15 option close.
- **A new notification event.** A composite failure is a stale panel, or
  under Q29 a provisional or reduced one (see *Failure* above), not an
  alert. No `notification_route` row, so no migration for one.

### C14. "Stale" is derived from the rows and the calendar

The composite is **stale** when its *D* is older than the latest NYSE session
whose close + 60 minutes has passed. The API serves `expectedAsOf` beside
`asOf`, and the panel reads *"stale: as of Nov 13; Nov 14's close not
computed"*. The scheduler's in-memory status is not read: a restart would
erase it, and the newest row is the durable answer (`engine/scheduler.py`'s
own note).

*Rejected:* `Scheduler.status()` as the source of staleness, because it does
not survive a restart.

### C15. The FRED raw series is displayed, never exported

The composite endpoint serves each component's **latest** raw value for
display: the OAS beside the junk row, and the VIX close on Pulse. It serves
no history, no series route and no CSV of either. This is the parent's
reading: displaying one value in a single-user local terminal is not
reproduction in the redistribution sense, but the series is not exported.
`FredObservationRecord`'s *"derived figures only"* is reworded to match in
U11. *This is an assumption the owner can override:* the alternative is to
serve junk's z and score only, which is one field.

*Rejected:* a history endpoint or CSV export of `fred_observation` or of
`composite_component_value` for the FRED components.

---

## Design

### Module layout

```
corollary/
├── calendars.py                  # + nyse_sessions_between(start, end) (U1)
├── data/macro/
│   ├── __init__.py               # docstring: no longer a stub (U11)
│   ├── risk_free.py              # unchanged
│   ├── components.py             # C2/C3: the seven raw computations — pure (U1)
│   ├── composite.py              # C6–C10: window, z, Φ, scores, as-of, previous — pure (U2)
│   ├── store.py                  # upsert with the recheck window; window reads (U3)
│   ├── fred_macro.py             # C5: fetch, store, recompute volatility/junk (U4)
│   ├── prices.py                 # C3: bars → momentum/strength/breadth/safe_haven (U5)
│   └── put_call.py               # C4: chain snapshot → put_call (U6)
├── db/models.py                  # + CompositeComponentValue (U3)
├── engine/scheduler.py           # + AfterClose; + the three jobs; + ContextServices.macro_prices (U4–U6)
└── api/
    ├── routes/news.py            # + GET /api/news/composite (U7)
    ├── routes/markets.py         # + GET /api/markets/pulse (U7)
    ├── routes/settings.py        # FRED source row (U7)
    └── schemas.py                # CompositeComponent, CompositeSummary, Composite, MarketPulse (U7)
scripts/probe_phase3_step8.py     # U0
web/src/
├── components/SentimentGauge.tsx # from the query (U8)
├── pages/News.tsx                # composite marker off (U8)
├── pages/Research.tsx            # Pulse from the query (U9); real halt (U10)
├── components/ChainOrderTicket.tsx, CommandPalette.tsx   # real halt (U10)
└── lib/{api,queries,types,news,mockData}.ts             # hooks, types; fixtures and compositeScore removed (U8, U9)
```

`components.py` and `composite.py` import nothing from the database, the
scheduler, the providers or the API. Their inputs are plain dataclasses of
`Decimal`, `int` and `date`, which is what makes them testable by hand
computation.

### Feeds and budgets

| Feed | Source | Cadence | Bucket | Spend |
|---|---|---|---|---|
| VIX and junk | FRED `VIXCLS`, `BAMLH0A0HYM2`, `limit=10` (`400` on first load) | 11:15 ET trading days, plus the close-hour refetch | `api.stlouisfed.org` 120/min | 4 a day |
| Composite prices: SPY, TLT | Alpaca daily, `split` (SPY, 130 sessions) and `all` (SPY and TLT, 25 sessions) | close + 60 min | `data.alpaca.markets` 200/min | 2 a day |
| Composite prices: universe | Alpaca daily `split`, ~503 names in ≤200-symbol batches, 252 + recheck sessions | close + 60 min | `data.alpaca.markets` | **~15 a day** (≈131,000 points); **~27 once** for the history load (≈253,000 points, 504 sessions) |
| Put/call | Alpaca SPY chain snapshot, whole chain | close + 60 min | `data.alpaca.markets` | ~~**~9 a day, unverified** (*Not verified* 1)~~ **~13 a day** (U11, 2026-12-16). Every read from Nov 27 to Dec 16 was 13 pages of 1,000 (12,288–12,968 contracts). Under the weekday launcher a failing evening is read at most 5 times, the 17:00 read included (17 on a half-day), so at most 4 retries (16) (U6) |
| Top sector | `stock_snapshots`, 11 sector funds, realtime feed | per `GET /api/markets/pulse`, cached 60 s, polled at 60 s while Research is open | `data.alpaca.markets` | ≤1/min, and only while Research is open |

Against the parent's row: **the universe fetch is ~15 a day, not ~1–2.**
Every recomputed day's strength needs the 252-session lookback for every name,
and step 8 stores no bars (C1). All ~26 close-hour requests fall after the
close, when the 150/min Markets poll is idle or backgrounded. They wait on the
bucket (`HostRateLimiter`) rather than refuse. **In session step 8 adds only
the Pulse poll**, ≤1/min against the ~49/min the Markets poll leaves.

### Database

One migration, `0021` at merge (Q22's rule), in U3:

`composite_component_value`:

| Column | Type | Notes |
|---|---|---|
| `date` | `Date`, PK | the NYSE session the value describes |
| `component` | `String(16)`, PK | CHECK in the seven keys of C2 |
| `raw_value` | `Money` | signed, quantized to `1E-10` (C1) |
| `source` | `String(64)` | e.g. `alpaca_daily:sip`, `alpaca_option_snapshot:indicative`, `fred:VIXCLS`. CHECK non-empty |
| `members` | `Integer`, nullable | the count behind the value: eligible names (strength, breadth), contracts counted (put/call), else NULL. CHECK ≥ 0 |
| `universe_as_of` | `Date`, nullable | the seed's report date, for strength and breadth only. CHECK it is set exactly for those two |
| `computed_at` | `UtcDateTime` | last write |

- `Money` refuses SQL comparison, so readers load the window's rows and
  compare as `Decimal` in Python, as `db.seed.risk_limits` does.
- `fred_observation` is unchanged. Its docstring gains the two series (U11).
- **No new notification route, audit category or event** (C13).

### API

Both routes are plain `GET`s depending on no broker, so
`tests/api/test_account_mode.py`'s structural guards apply unchanged. Every
exact value serialises through `JsonMoney`, the existing display-boundary
number. Scores and counts are `int`, and dates are `CalendarDate`.

**`GET /api/news/composite`:**

```
asOf: date | null              expectedAsOf: date      stale: bool
provisional: bool              provisionalNote: str | null  # C8 (Q28 b): names each lagged component and its date
composite: int | null          componentsAveraged: int componentsTotal: 7
unavailableReason: str | null  # e.g. "no component has 60 sessions yet"
previous: {asOf, composite, componentsAveraged} | null
change: int | null             changeNote: str | null  # C9
computedAt: datetime | null    # newest computed_at among the rows used
components: [{
  key, name, description,      # description says what it is a proxy of (C2)
  proxyOf, proxy, source,      # e.g. "S&P 500 vs its 125-day MA" / "SPY vs its 125-session MA" / "alpaca_daily:sip"
  rawValue, rawLabel,          # display only (C15); rawLabel e.g. "SPY 2.1% above its 125-session MA"
  valueDate, lagSessions,      # lagSessions per C8: 0 or 1 when included; a stale component reports its actual lag
  observations, formingNeeds: 60, forming: bool,
  z, score: int | null,
  orientation: "greed_up" | "fear_up",
  excludedReason: null | "forming" | "stale" | "no_variance" | "no_value",
  members, universeAsOf
}]
```

**`GET /api/markets/pulse`:**

```
vix: {close, previousClose, change, date, intraday: false, source} | {unavailableReason}
composite: CompositeSummary      # the same type as /api/news/composite's head, same function (C10)
topSector: {etf, sector, changePct, sessionDate, answered: int, of: 11, feed} | {unavailableReason}
```

**`GET /api/settings/sources`**'s FRED row stops saying *"The macro series are
a later step"*. It names the three series it now reads.

### Frontend

- **News, `SentimentGauge`.** It reads `useComposite()`. There are seven rows,
  always. A forming row shows *"forming, 23 of 60 sessions"* in place of a
  bar. An excluded row shows its reason in words. *"6 of 7 components"*
  appears beside the headline whenever N < 7. The change line is C9's.
- **Every proxy is stated visibly**, not on hover alone. A *Sources* toggle
  (a button, so it has a keyboard state) expands each row to its proxy, its
  source, its value date and its raw value. The component's own comment
  already argues that hover-only does not exist on a screenshot or to a
  keyboard. The row's `title` keeps the one-line description.
- **The gauge's designed states:**
  - loading: a skeleton.
  - no rows yet: *"first computed after today's close, 17:00 ET"*.
  - forming: put/call's count.
  - stale: C14's sentence.
  - error: the request failed, and it says so.
  - populated.
  The composite's `FixtureMarker` comes off. The footer reads *"as of the Nov
  14 close · computed 17:02 ET"* instead of a fixture timestamp.
- **Research, Market Pulse.** Three `StatCard`s from `useMarketPulse()`,
  polled every 60 s while the page is visible:
  - VIX: last close, with the change and its date.
  - Composite: the same number, formatted by the same helper as News, with
    *"N of 7"* when it applies.
  - Top sector: name, fund and change, with *"10 of 11 answered"* when it
    applies.
  The page's title marker narrows to *"Recommendations, strategies,
  origination stats and the chat are sample data"*.
- **Removed:**
  - `compositeScore`, from `lib/news.ts`.
  - `SENTIMENT_COMPONENTS`, `SENTIMENT_PREVIOUS`, `SENTIMENT_AS_OF` and
    `MARKET_PULSE`, from `mockData.ts`.
  - The `SentimentComponent` shape, from `types.ts`, replaced by the API's.

  The typechecker proves nothing still reads them. `sentimentBand` and
  `sentimentTone` stay, since they map a served integer to a word and a tone.
- **The real halt** (C12) in Research, the chain ticket and the palette.

---

## Testing

The pure computations get the careful coverage. They are the only place a
wrong number originates. Everything else gets the standard coverage.

**U1, `components.py`, every component against a hand-computed fixture:**
- `momentum` on a 125-close fixture, and **no value with 124 closes**.
- `strength`:
  - a tie with the window maximum counts as a high.
  - a name with a first bar inside the window is ineligible.
  - interior gaps are allowed.
  - the fraction uses the eligible count.
- `breadth`:
  - unchanged closes count only toward the total.
  - a name missing the previous session is excluded.
  - zero total volume gives no value.
- `put_call`:
  - a contract whose `dailyBar` is dated a different session is excluded.
  - zero call volume gives no value.
  - an adjusted-root contract is excluded.
- `volatility` skips FRED gaps when counting 50 observations.
- `safe_haven` is computed on its own bars, and a test asserts `momentum`'s
  caller asks for `split` and `safe_haven`'s for `all`.
- **Ratio stability:** rescaling every price before a date by one factor
  leaves every raw value unchanged (C1's reason, pinned).
- **No float:** a test asserts no `float` reaches any function in the module
  (inputs typed and checked).
- `nyse_sessions_between` across a holiday and a half-day.

**U2, `composite.py`:**
- **The window:**
  - 59 values is forming, 60 is not.
  - a gap shortens the window rather than stretching it.
- **z:**
  - z on a hand-computed window.
  - z includes *x_D*.
  - s = 0 gives `no_variance`, not 50.
- **Φ:**
  - Φ(0) = 0.5 exactly.
  - Φ(1), Φ(1.96) and Φ(−2.5) match published values to 15 digits.
  - the score at |z| = 6.99 and at 7.
  - integer rounding just either side of a .5 boundary.
- **Orientation:** VIX above its MA lowers the score, and so do a higher
  put/call and a wider spread.
- **The composite:**
  - it equals `ROUND_HALF_UP` of the mean of the served integer scores,
    asserted over random fixtures, not one.
  - forming and excluded components are not averaged and are counted.
  - zero usable components gives no composite and a reason.
- **The as-of rule (C8, Q28 option b, Q29):** one test per boundary. A
  lag of 0 and of 1 session, and a lag of 2, which is stale, for FRED and
  Alpaca components alike. *D* is the newest Alpaca row, and rows after the
  latest closed session + 60 minutes are not candidates. An Alpaca component
  with no rows is `no_value`, and the rest still average. No Alpaca rows at
  all gives no composite and a stated reason, not an exception. A bond-holiday
  junk gap. The close + 60 minute boundary for *D*. `provisional` is true
  exactly when an included component lags *D*, false once every included
  component is dated *D*, and its note names each lagged component and date.
- **The previous composite** is derived over windows ending the session
  before. A different component set gives `change: null` and the note.

**U3, the store:**
- The migration upgrades and downgrades. The CHECKs refuse:
  - an unknown component.
  - empty `source`.
  - negative `members`.
  - `universe_as_of` on the wrong component.
- The upsert rewrites only rows inside the recheck window. A row older than
  five sessions before the newest is never touched, even when newer inputs
  arrive.
- The model's component CHECK and C2's key list are the same set.

**U4–U6, the jobs, on recorded fixtures:**
- **The history load:** an empty table loads the window and a second run is
  a no-op.
- **Rule 9:** a fetch failure raises, is logged with the rule, and leaves
  earlier rows untouched. The three jobs are inside the `risk`-marked
  isolation tests (`test_the_shipped_context_jobs_never_move_the_halt_state`,
  `test_shipped_context_jobs_hanging_past_the_watchdog_window_never_halt_or_delay_the_heartbeat`)
  without the tests being edited to name them.
- **`breadth` and `strength` refuse a non-`sip` historical feed** and log
  the rule.
- **No seed:** strength and breadth are skipped with the reason, and the
  other two price components still write.
- **Put/call:** a session with no snapshot by the next open is a gap, never
  a row. *(Amended 2026-12-08: by midnight ET ending the session's date; C4.)* ~~The pre-open catch-up is exercised only in the form U0 allows.~~
  There is no pre-open catch-up (C4, U0 item 3): a start-up after a missed
  evening records the gap and writes nothing.
- **`AfterClose`:** a full day gives 17:00 ET, a half-day 14:00 ET, and a
  holiday no slot, on both sides of the DST change.
- **The history computation runs in `to_thread`:** a test asserts the event
  loop stays responsive while a 253,000-bar fixture is computed.

**U7, the API:**
- Both routes on a seeded store: populated, forming, stale, and empty.
- **News and Pulse agree:** with one store and one clock, the `composite`,
  `asOf` and `componentsAveraged` that Pulse serves equal those of
  `/api/news/composite`.
- **Pulse:**
  - the VIX change is derived from two observations, and a `"."` row is
    skipped.
  - with no provider, `topSector` is unavailable and VIX and the composite
    still serve.
  - the 60-second cache makes one snapshot request for two calls.
- No route serves a FRED or composite history (a test lists the routes, for
  C15).

**U8–U10, the frontend:**
- **The gauge:** each designed state renders from a mocked response. Seven
  rows, always. The *Sources* toggle works by keyboard. The *"N of 7"* text.
  C9's note. The marker is gone.
- **Pulse:** each card's states. The composite text equals the gauge's
  through one helper.
- **The halt (C12):**
  - Execute and Review are disabled when the engine is halted, in Manual
    and in Auto.
  - They are disabled with words while state is loading or failed.
  - The palette omits Execute in all three cases.
  - Dismiss is never gated.
  - The guard test fails on a planted `useUIStore((s) => s.isHalted)` in a
    page.
  - `CommandPalette.test.tsx`'s fixture-halt cases are rewritten against
    mocked engine state.
- `npm run typecheck` and `npm run test` pass.

**Before every engine change:** `uv run python -m pytest -m risk -p
no:time_machine`, `uv run python -m mypy corollary`, and the two `npm`
commands in `web/`.

---

## Doc amendments

Each lands with the unit that makes it true, or in U11.

- **Parent spec, step 8's entry.** *Depends on* loses the stale Q17 text
  (accepted 2026-10-01). Its status points here, made in this spec's own
  commit. Its status becomes "done" in U11. When answered, a Q27 and Q28
  entry points here, like Q23 and Q24. *(Applied 2026-11-17, with the
  answers. Status "built, live checks pending" applied 2026-12-11 in U11;
  "done" lands with U6's live record.)* *("Done" applied 2026-12-18 in U11.)*
- **Parent spec, *Feeds and budgets*:**
  - the composite-prices row: ~15 a day, ~27 once.
  - the top-sector row: one request for eleven funds, not shared.
  - the FRED row: junk at 11:15 ET, not 10:00.
  - the composite slot: close + 60 min, not 16:30.
  Applied in U11 as dated notes beside the text. *(Applied 2026-12-11, with
  the put/call slot and the top sector's cadence beside them.)*
- **PRD §8.3, Market Sentiment.**
  - Each component is a stated proxy (C2's table, in words).
  - The composite is computed once a day after the close.
  - It prints *"N of 7"* when components are forming or excluded.
  - Put/call is SPY's chain, accumulated forward and forming for 60
    sessions.
  - The breakdown is visible, not hover-only.
  - The as-of rule as Q28 settled it (option b). The composite is as of the
    latest close, a lagged component prints its own date, and the composite
    says it is provisional while any component lags.
  *(Applied 2026-12-11 in U11, as a dated amendment under §8.3's bullet. §7's
  composite row also names its inputs now.)*
- **PRD §8.5, Market Pulse.**
  - VIX is FRED's last close, with its date. Step 0 found no intraday
    source on this plan.
  - The composite is the same server-derived figure News prints.
  - The top sector is ranked from the eleven sector funds' snapshots on the
    realtime feed.
  *(Applied 2026-12-11 in U11, as a dated amendment under §8.5's bullet.)*
- **PRD §11, Phase 4 carry-forward.** *"Research reads a different halt"* is
  recorded as resolved by step 8, together with the palette's fixture OR and
  Research's Manual-mode gap (C12). *(Applied with U10, 2026-11-17.)*
- **Phase 2 spec, carried items.** The Research/`isHalted` item is closed by
  decision 16 (C12). *(Applied with U10, 2026-11-17.)*
- **CLAUDE.md, Layout.** `data/macro/` is no longer *"(stub)"*:
  `components.py`, `composite.py`, the store and the three jobs.
  *(Applied 2026-12-11 in U11, with `api/composite.py`. The marker itself
  had already gone; the modules are now listed. U11 also added a "Where
  frontend logic lives" entry: the composite is server state, read through
  `useComposite()`/`useMarketPulse()` and `formatComposite()`.)*
- **CLAUDE.md, "Where frontend logic lives".** *(Added 2026-11-17 by U10;
  lands in U11.)* *(Applied early, 2026-11-21, at the owner's request.)* An entry for `web/src/lib/entryGate.ts`: the one
  "may a new position open now" rule, read from the engine's halt and closed
  while it is unknown. It should name `useEntryGate()` and
  `haltSource.test.ts`, so the next surface that opens a position reaches
  for it, not for `useUIStore`.
- **Code docstrings:**
  - `corollary/data/macro/__init__.py`. *(Applied 2026-12-11 in U11.)*
  - `FredObservationRecord`: the two series, and C15's wording. *(Applied
    2026-12-11 in U11.)*
  - `CommandPalette.tsx`'s *"Still the fixture halt"* comment. *(Applied
    with U10, 2026-11-17.)*

---

## Order of work

Each unit gives **Status**, **Depends on**, **Files** and **Done when**, as the
parent and the remainder do, plus its rule 9 position, its rule 8 logging and
its `Decimal` handling. **A unit's status changes in the same commit as the
thing it describes.** Every unit is one pull request into `master`.

~~**Every unit is blocked on Q27.** U2 and everything that serves or renders the
composite (U7, U8, U9) is also blocked on Q28.~~ *Amended 2026-11-17:* both
are answered. U10 goes first, and the rest follow it (Q27). U2's as-of rule
is option (b), with the provisional marker (Q28, C8).

**U0. Pre-flight: keyed probes. Operational, launched by the owner.**
- *Status:* ~~not started. Blocked on Q27.~~ ~~Released 2026-11-17, to follow
  U10 (Q27).~~ **Script built 2026-11-29** on `phase3-step8-u0-probes`,
  branched from `master` `71bb12b`. ~~The probes have not run yet.~~ **First
  live runs 2026-11-29; the remaining runs are scheduled (below).** Items 2,
  5, 7, 9, 10 and 11 are answered. Items 1, 3, 4 and 8 are partly answered,
  and 6 is open. The
  owner's request to finish U0 is taken as the confirmation Q27 asked for.
  *Evidence:* `tests/scripts/test_probe_phase3_step8.py` passes (43 tests,
  no network: refusals, the clock across the Nov 27 half-day and the Dec 4
  go-live, the session filter, the catch-up verdict, and offline
  end-to-end runs through a fake GET-only client). `tests/test_hard_rules.py`
  walks the new script and passes; the rules audit confirmed it by injecting
  a `.post(` and seeing the guard fail. `pytest -m risk` passes (723). A real
  keyless launch refuses with exit 3 (clock) or exit 4 (keys), one JSON line
  each, with no request made. *The audit's fixes are in:* fixture names carry
  the session (and `chain-preopen`'s run time), so the scheduled re-runs
  never collide, and a collision is refused before any request (exit 8);
  `chain-preopen` compares against `chain-eth`'s evening when there is no
  `chain-close`, so the Dec 8 runs get a verdict; bodies are redacted before
  they are cut; a slow `/api/health` counts as running, and health is asked
  again before every page; `--ignore-clock` marks its RESULT lines and never
  lifts the Dec 4 gate; a lost bars batch marks every bars RESULT line
  INCOMPLETE. The eth fallback and the redaction order were each reverted
  once, and each one's test failed.
  ~~*Done when* is not met until the runs below are made and their `RESULT`
  lines are struck into *Not verified*.~~
  **Done 2026-12-08, apart from items 1 and 8.** Tasks 4 (Mon 12-07 18:11),
  5 (Tue 12-08 07:15) and 6 (07:50) ran with exit 0 and no vendor error, and
  their `RESULT` lines are in *Not verified*: item 3 answered (no catch-up),
  item 6 answered (`RECHECK_SESSIONS` stays 5), items 1, 2, 4, 5, 7, 8, 9
  and 10 re-read. ~~Items 1 and 8 are struck through as answered for the
  hours the probe can run.~~ *Reopened 2026-12-08 (owner):* item 1's 17:00
  ET read is closed by U6's first live 17:00 run, and item 8 by task 7 (`fred`,
  Dec 8 and 9 at 18:15 ET). Tasks 1–6 are spent. ~~The `\Corollary\U0\` folder is
  deleted once task 7's two runs are recorded.~~
  **Item 8 answered 2026-12-11** from task 7 (Dec 8 and 9) and one run by
  hand on Dec 11: the 11:15 slot stays (*Not verified* 8). Tasks 1–7 are
  deleted. **Only item 1 is left**, and it closes under U6: task 8 runs
  `chain-eth` at 18:15 ET on Dec 14–16 for comparison with U6's 17:00
  rows. U0 is done when U6's first live 17:00 row is recorded against it.
  **Done 2026-12-18.** Item 1 closed on Dec 16, U6's first 17:00 row with a
  probe read beside it: an exact match (*Not verified* 1). Dec 14 and 15
  were lost (U6), so task 8 gained Dec 17 and 18 triggers. Task 8, the
  `\Corollary\U0\` folder and the probes worktree are deleted.
- *Run schedule (2026-11-29).* **The weekday runner holds port 8000 from
  08:30 to 18:05 ET on every trading day** (`scripts/weekday_session.py`,
  Task Scheduler *Weekday Session*), and the probe refuses while anything
  answers `/api/health`. So the 17:00, 08:45, 10:00 and 11:15 sittings
  below all collide with it. Default schedule, which avoids the runner:
  - **Mon 2026-11-30, after 18:05 ET:** `chain-close`, `bars-close`, `fred`,
    `sectors`. The chain is then read about an hour after the job's 17:00
    slot. That still answers item 1's question, since the indicative feed's
    15-minute lag has long passed, but it cannot prove the 17:00 read is
    complete. `fred` reads FRED's own `last_updated`, so the day's posting
    time comes from FRED's timestamp, not from two clock samples.
  - **Tue 2026-12-01, before 08:30 ET:** `chain-preopen`, `bars-morning`.
    Before Dec 4 nothing trades before the open, so 08:00 reads the same
    chain as 08:45.
  - **Each evening of that week, after 18:05 ET:** `fred` again. One
    posting-time sample a day for item 8.
  - **Mon 2026-12-07, after 18:05 ET:** `chain-eth` (item 4). **Tue
    2026-12-08:** `chain-preopen` once before 07:30 ET and once after
    (see C4's note on GTH below).
  - *Alternative, the owner's call:* stop the runner for each sitting and
    run at the spec's own times. The cost is a gap in news labels and in
    R8's release retries for each stop.
  - **Decided 2026-11-29 (owner: *"run the probes by yourself please or if
    switching to stopping the runner makes more sense do that"*).** The
    default schedule is kept. Stopping the runner at 17:00 ends that day's
    run for good, because `weekday_session.py` never relaunches. That would
    cost the post-close news cycle and R8's retries to 18:00, only to read
    the chain an hour earlier. FRED's `last_updated` replaces the 10:00 and
    11:15 sittings with FRED's own timestamps.
  - **Automated as one-shot Task Scheduler tasks** under `\Corollary\U0\`.
    They run as the owner, wake the machine, and work when on battery,
    mirroring *Weekday Session*:
    - 1: Mon 11-30 18:10, `chain-close` `bars-close` `fred` `sectors`;
    - 2: Tue 12-01 08:00, `chain-preopen` `bars-morning`;
    - 3: `fred` at 18:15 on Dec 1–4;
    - 4: Mon 12-07 18:10, `chain-eth` `fred`;
    - 5 and 6: Tue 12-08, `chain-preopen` at 07:15 and 07:50.

    Each runs a gitignored runner,
    `.claude/scratch/phase3_step8_probe/run_u0.py` in this branch's worktree.
    The runner launches the probe through `uv run --env-file .env` from the
    main checkout root, holds the machine awake while it runs, retries a
    probe refused for a still-held port 8000 (every 2 min for 30 min), and
    logs every attempt to `runs/`. The scheduled path was tested on
    2026-11-29: task 2 was refused by the clock, as it should be, and task 3
    ran `fred` with the keys loaded. **The tasks can be deleted after
    2026-12-08.**
  - The **first live runs, Sun 11-29**, were made by hand with
    `--ignore-clock` against the Nov 27 half-day. Their results are in *Not
    verified*.
- *How to launch:* from the main checkout root, so the launcher reads that
  `.env` and the script finds that `corollary.db`, while the fixtures land
  in the branch's worktree:
  `uv run --env-file .env python .claude/worktrees/phase3-step8-u0-probes/scripts/probe_phase3_step8.py <check>`.
- *Depends on:* nothing.
- *What it does:* `scripts/probe_phase3_step8.py`, run with `uv run --env-file
  .env python scripts/probe_phase3_step8.py <check>`, so no agent reads
  `.env`. It is GET-only, so the rule 1 guard on `scripts/*.py` applies
  unchanged. It records redacted fixtures, **keeping the raw response text**,
  because the parent's fixtures went through a float (*Constraints*). Checks,
  one per *Not verified* item:
  - `chain-close` at about 17:00 ET: the whole SPY chain. Pages, contracts,
    the `dailyBar` date histogram, put and call volume, and every contract
    expiring today with its `dailyBar`.
  - `chain-preopen` at about 08:45 ET the next session: the same, plus
    whether yesterday's expiries are still listed and what `prevDailyBar` is
    dated.
  - `bars-close` and `bars-morning`: SPY, TLT and the ~503 seed names, 504
    sessions. The symbol cap at 200 and at 503. The SPY daily close against
    its last regular-session minute bar. The largest change between the two
    fetches.
  - `fred`: both series at `limit=400`, their depth, and the latest date at
    10:00 and at 11:15 ET.
  - `sectors`: one snapshot request for the eleven funds.
  - `chain-eth`: repeat `chain-close` once in the week after 2026-12-04.
- *Rule 9:* a script, not a job. It never starts the app, and it refuses to
  run while anything answers `GET /api/health` on 127.0.0.1:8000, so it never
  shares the account's 200/min with a live app (the drain script's
  precedent).
- *Rule 8:* each refusal (app running, keys missing, a vendor error) logs the
  rule, the inputs and the time as JSON on stderr, never a key or a URL with
  one.
- *Decimal:* response text is kept raw. Parsed figures in its report use
  `parse_float=Decimal`.
- *Files:*
  - `scripts/probe_phase3_step8.py` (removed on 2026-12-25; in git history).
  - `tests/fixtures/alpaca/p8_*.json`, `tests/fixtures/fred/p8_*.json`.
  - this spec's *Not verified*, each item struck through with its result.
- *Done when:*
  - *Not verified* items 1–3 and 5–11 are struck through with results.
  - C4's pre-open catch-up is confirmed or removed.
  - item 4 has a dated re-probe owner.

**U1. Session ranges and the seven raw computations, pure.**
- *Status:* ~~not started. Blocked on Q27.~~ ~~Released 2026-11-17, to
  follow U10 (Q27).~~ **Built 2026-11-21** on `phase3-step8-u1-components`,
  stacked on `phase3-step8-spec`; ~~not yet merged~~ **merged 2026-11-23
  (#29)**. *Evidence:* the U1 tests
  pass (101, in `test_components.py` and `test_calendars.py`), `pytest -m
  risk` passes (723), the full suite passes (7,249), and `mypy corollary` is
  clean (120 files, `compiled: no`). Ten deliberate mutations of the module
  (a tie not counting as a high, the first-bar rule dropped, the sliding
  window never evicting, flat closes counted as declines, and others) each
  fail at least one test. The audit's fixes are in: exact-type guards on the
  `universe` and `contracts` elements, so no float volume reaches the
  arithmetic, and an OCC `symbol` on each contract, with repeats refused, so
  a merged page cannot be counted twice. *Left for U5 and U6:* U5 fetches
  bars from some sessions before the earliest strength window, because a
  name's first bar stands in for its listing date. U6 parses `root` and
  `is_put` with `instruments.parse_occ_symbol`, which `components.py` may
  not import. *For the owner:* C1's "a ratio never goes stale" holds for
  prices but not for volume. A split rescales one name's earlier volume, so
  a `breadth` recomputed inside the recheck window can differ from the
  first computation. Frozen rows are unaffected.
- *Depends on:* nothing. Runs in parallel with U0, U3 and U10.
- *What it does:*
  - `calendars.nyse_sessions_between(start, end)`.
  - `components.py`: one function per component of C2, over plain input
    dataclasses, returning a value or a stated `NoValue(rule, detail)`.
  - The component keys as an enum.
  - The C2 orientation table as data.
  - Sliding-window maxima and minima for strength.
- *Rule 9:* pure. No I/O, no imports beyond `calendars` and the standard
  library.
- *Rule 8:* returns `NoValue` with its rule, never `None` and never zero. The
  caller (U4–U6) logs it.
- *Decimal:* inputs `Decimal`, volumes `int`, arithmetic under an explicit
  40-digit `localcontext`, output quantized to `1E-10` `ROUND_HALF_EVEN`. No
  float accepted or produced.
- *Files:*
  - `corollary/calendars.py`.
  - `corollary/data/macro/components.py`.
  - `tests/data/macro/test_components.py`.
  - `tests/test_calendars.py`.
- *Done when:* U1's tests in *Testing* pass, and `mypy` and `pytest -m risk`
  are clean.

**U2. Scoring and the composite, pure.**
- *Status:* ~~not started. Blocked on Q27 and **Q28**.~~ ~~Released
  2026-11-17, to follow U10 (Q27).~~ ~~Built 2026-11-21, except one case
  open with the owner.~~ **Built 2026-11-21 and amended 2026-11-23 for Q29**,
  on `phase3-step8-u2-composite`, stacked on U1's branch; ~~not yet merged~~
  **merged 2026-11-24 (#30)**.
  The as-of rule is option (b) (Q28), with *D* taken from the Alpaca
  components that have rows (Q29).
  - *Evidence, 2026-11-21:* Φ agrees with an independent series to better
    than 1E-45. Ten deliberate mutations each fail at least one test:
    - rounding half-to-even
    - the population standard deviation
    - a lag of 2 accepted
    - the 60-minute delay dropped
    - *x_D* left out of the window
    - forming at 59
    - no orientation
    - s = 0 treated as z = 0
    - a changed set not noticed
    - a lag of 0 marked provisional
  - *Evidence, 2026-11-23 (Q29):*
    - `test_composite.py` and `test_components.py` pass (152).
    - `pytest -m risk` passes (723).
    - The full suite passes (7,336).
    - `mypy corollary` is clean (121 files).
    - The Q29 tests were run against the old rule before the code changed,
      and six failed.
    - `AsOfUndetermined` and `NO_COMMON_SESSION` are gone. The two
      unavailable reasons that are still reachable are `no_rows` and
      `no_usable_components`.
  - *A consequence of Q29 to know about:* a failure of **one** Alpaca job no
    longer makes the panel stale (C13 is amended to say so). Its components
    lag for a session, which marks the composite provisional and names them.
    After that they are excluded as `stale`, and the count drops. The whole
    panel reads stale only when both Alpaca jobs fail.
  - *Carried into U3 and U7:* `read_composite(rows, *, now, loaded_from)` takes
  the first session the caller loaded. It raises `IncompleteLoad(needed_from)`
  rather than score a short window, and `load_start(as_of)` sizes the load.
  U7 loads from `load_start(expected_as_of(now))` and reloads once on
  `IncompleteLoad`. U3's loader must return every row on or after
  `loaded_from`. Verdicts that rest on a row's absence (`no_value`, no rows)
  cannot see rows from before `loaded_from`. Under Q29 the reload no longer
  repairs this. A component dead for more than a year reads `no_value` in
  U7's exact load, but `stale` in a load of everything. The composite and
  the count are the same either way. That needs data dead for most of a
  year to matter, and it is documented in `composite.py`.
- *Depends on:* U1 (the enum and the orientation table).
- *What it does:* C6–C10.
  - The window over rows.
  - z.
  - An exact `Decimal` Φ.
  - Integer scores.
  - The composite.
  - The as-of rule.
  - `previous` and the change.
  - `read_composite()`, over rows the caller loads.
- *Rule 9:* pure.
- *Rule 8:* each excluded component carries its reason (`forming`, `stale`,
  `no_variance`, `no_value`) in the result. Nothing is dropped silently.
- *Decimal:* everything, Φ included (C7). The only rounding is the two
  `ROUND_HALF_UP` integer quantizations.
- *Files:*
  - `corollary/data/macro/composite.py`.
  - `tests/data/macro/test_composite.py`.
- *Done when:* U2's tests in *Testing* pass, including the as-of boundaries
  for the rule Q28 chose (option b, C8), as amended by Q29, and the
  `provisional` flag.

**U3. Schema and store.**
- *Status:* ~~not started.~~ ~~Blocked on Q27.~~ Released 2026-11-17, to follow
  U10 (Q27). **Built 2026-11-24; merged 2026-11-29 (#31).**
  - *Evidence, 2026-11-24:*
    - `uv run python -m pytest`: 7433 passed.
    - `-m risk`: 723 passed.
    - `uv run python -m mypy corollary`: no issues in 123 source files (`compiled: no`).
    - `uv run alembic heads`: `0021 (head)`, one head.
    - On a scratch DB: `upgrade head`, then `downgrade -1` (0020, table
      gone), then `upgrade head` (0021, table back).
    - Both component CHECK lists, the model's and the migrated table's, are
      parsed and tied to `ComponentKey`.
  - *Departures, recorded above:*
    - `load_window` takes `loaded_from`, U2's contract, not a session count.
    - Each floor is anchored on the later of the caller's `newest_stored`
      and the table's own newest, so a caller can narrow the recheck
      window but never widen it.
    - A batch with any value outside the window is refused whole and logged
      with `composite_recheck_window`.
  - *Carried into U4–U6:*
    - `upsert_values` refuses a date that is not an NYSE session.
    - FRED can publish `junk_bond` on a day bonds trade and the NYSE does
      not (Good Friday). U4 must drop those observations before calling the
      store, or the whole batch raises.
    - The store does not refuse a future-dated session. Writing only
      through the latest completed session is the job's duty (C1). A
      future-dated row would become the newest, move the floor forward, and
      freeze real rows; later rechecks would then be refused loudly, not
      written silently.
- *Depends on:* nothing (the CHECK list is literal, and a test ties it to
  U1's enum once both exist). Runs in parallel with U1.
- *What it does:*
  - Migration `0021` (assigned at merge) for `composite_component_value`.
  - The `CompositeComponentValue` model.
  - `store.py`: `upsert_values(session, values, *, newest_stored)`, which
    writes only inside the recheck window.
  - ~~`load_window(session, components, end_session, sessions=252)`.~~
    `load_window(session, components, *, loaded_from)`, every stored row
    dated on or after `loaded_from`, with no end cap *(amended 2026-11-24)*.
    U2's contract requires it: `read_composite` needs every row on or after
    `loaded_from`, its `previous` window needs 253 sessions (`load_start`),
    and `IncompleteLoad.needed_from` is a date, so a count of 252 would
    silently short the load.
  - `newest_dates(session)`.
- *Rule 9:* ~~imports only `db`.~~ imports only `corollary.db`,
  `corollary.calendars`, and the pure siblings
  `corollary.data.macro.components` and `corollary.data.macro.composite`
  *(amended 2026-11-24)*. Used by context jobs and read routes, never by
  the runtime.
- *Rule 8:* an upsert outside the recheck window is refused with a logged
  rule, `composite_recheck_window`, and its inputs. It never writes
  silently.
- *Decimal:* `Money` column. No SQL comparison of `raw_value`; ordering and
  windows go by `date`.
- *Files:*
  - `corollary/db/models.py`.
  - `corollary/db/migrations/versions/0021_composite_component_value.py`.
  - `corollary/data/macro/store.py`.
  - tests.
- *Done when:* U3's tests pass, and `uv run alembic heads` shows one head.

**U4. The FRED macro job.**
- *Status:* ~~not started.~~ ~~Blocked on Q27.~~ Released 2026-11-17, to
  follow U10 (Q27). ~~**Built 2026-12-07 on `phase3-step8-u4-fred`; not yet
  merged.**~~ **Merged 2026-12-07 (#38), INFO follow-up merged 2026-12-08
  (#41).** *Live, Tue 12-08:* the 11:15 ET run wrote 253 `volatility` rows
  (2025-12-04 to 2026-12-07) and 252 `junk_bond` rows (to 2026-12-04), all
  `computed_at` 16:15 UTC. Dec 7's junk had not posted on FRED by then
  (*Not verified* 8), which is the not-yet-due case, logged at INFO. ~~The
  live Done-when is met for the 11:15 run~~ *Corrected 2026-12-08:* the live
  Done-when is **half met**. It asks for the previous session's VIX **and**
  junk; Dec 7's VIX is stored and its junk is not. The next 11:15 run (Wed
  12-09) rechecks Dec 7 and should store it; the Done-when is met when the
  database holds a `junk_bond` row for a session the same run also stored
  VIX for. The after-close refetch that would fill it the same day is U5's
  (#42). *Update, 18:15 ET the same day:* U5's after-close run (17:00 ET,
  after #42 merged and the session was restarted on it) re-fetched FRED and
  stored Dec 7's junk, 3.63, and FRED's own `last_updated` puts that value
  at 12:19 ET (*Not verified* 8). So both of Dec 7's values are stored. The
  11:15 run's own share of the Done-when, as worded, ~~waits on Wed
  12-09~~ **was met on Wed 12-09** (2026-12-11): that run stored Dec 8's
  junk, posted at 10:38, beside Dec 8's VIX.
  *Recorded 2026-12-11 (U11), from `logs/app.log`:* three later runs did
  not go to plan, and none is a fault in U4. (1) Dec 9's after-close FRED
  refetch failed (`composite_prices_part_failed`). (2) Dec 10's 11:15
  slot never ran: the Weekday Session launched at 15:08 ET. (3) Dec 11's 11:15 run fired late, at 13:44 ET, and
  failed with `database is locked`. *Cause:* the machine. The lid was closed
  on battery at 02:40 ET and Modern Standby froze the app. Windows woke it
  for six seconds at 12:34:54 to hibernate ("Standby Battery Budget
  Exceeded"); the 03:00 news prune, overdue, opened its write transaction
  in that window and was frozen holding the lock until the power button
  resumed the machine at 13:44:43. Every writer queued behind it timed out
  at the 5 s `busy_timeout`. It is the only `database is locked` in
  `logs/app.log` since Dec 8. No code change was made. Nothing stayed
  missing: U8/U9's live check that evening read `volatility` and
  `junk_bond` on the Dec 10 close, the newest FRED had posted. Four code
  commits: `f538c96` (the module), `8ef9c38` (the
  depth fix), `08f349e` (the job), and `6f60e70` (not-yet-due at INFO).
  ~~The *live* Done-when, the 11:15 ET run on a trading day, is
  **pending**; it can only happen after merge.~~
  - *The fetch U5 calls,* pushed first and fixed since:
    `refresh_fred_macro(*, fred, session_factory, now=_utc_now) ->
    FredMacroRefreshed | NotRefreshed`. `catch_up_fred_macro` has the same
    signature and decides from the rows whether to call it. `NotRefreshed`
    is `risk_free`'s, so the scheduler's `_skipped` maps it to `JobSkipped`.
  - *Evidence, 2026-12-07, at `08f349e`:*
    - `uv run python -m pytest -p no:time_machine`: 7620 passed.
    - `-m risk -p no:time_machine`: 723 passed, 6897 deselected.
    - `tests/data/macro`: 236 passed. `tests/engine` and
      `tests/api/test_risk_free_rate_wiring.py`: 979 passed.
    - `uv run python -m mypy corollary`: no issues in 125 source files
      (`compiled: no`).
    - `tests/data/macro/test_fred_macro.py`, on the recorded `p8_*` tails:
      - a first run fetches `limit=400` for both series, stores both
        histories (Thanksgiving's row included), and writes
        `WINDOW_SESSIONS + 1` rows a component, all NYSE sessions, none after the
        latest completed session.
      - a second run fetches `limit=10` and rewrites only the recheck window.
      - Thanksgiving never reaches `upsert_values`.
      - junk absent for the session logs `NoValue`'s rule, series, session
        and time. A `"."` logs `MISSING_OBSERVATION`.
      - a failure on the second fetch leaves both tables as they were.
      - `FredError` propagates. `fred=None` skips with no request.
      - depth counts stored rows, never FRED's `count`.
    - The two `risk`-marked isolation tests run the shipped `fred_macro`
      bodies through `context_jobs` and were not edited.
  - *Departures:*
    - **The first load writes 253 sessions, not 252.** That is
      `load_start(L)` through L, so U2's `previous` window (C9) is complete
      on the first day.
    - **Depth also goes to `limit=400` after downtime.** That happens when
      the sessions missed since a series' newest stored row, plus
      `RECHECK_SESSIONS`, exceed ten. Under C5 as written, a laptop off for
      more than five sessions left holes that froze once they fell behind the
      recheck floor. At exactly five missed, the floor session is not
      refetched. That leaves no hole, but one revision could be missed.
    - **The 320 threshold counts stored non-NULL rows.** A `"."` row is not
      a value, and 301 values are what `volatility` needs.
    - **Both series are fetched before anything is written.**
    - **A recheck session that now yields `NoValue` keeps its stored row**
      and logs `stored_row_kept`. The store has no delete path.
    - **Both job bodies take the scheduler's clock.** `now` decides the
      latest completed session, so a fake clock must govern it.
    - **The 252-session test history is synthetic.** The recorded `p8_*`
      fixtures hold ten observations each. The test history's newest ten are
      those recordings, and the older 390 come from a fixed formula.
  - *Owner decision, 2026-12-07: a FRED value not yet due logs at INFO.*
    FRED posts a session's values the next morning. So a `NoValue` for the
    latest completed session *L*, judged by `now`, is not yet due. It logs
    at INFO with `not_yet_due=True` and a `reason` saying it is not yet
    published, so it is still never silent (rule 8). An absence for any
    older session stays at WARNING.
    - At 11:15 ET on day *D*, *L* is the previous NYSE session, so a late
      junk value logs at INFO there.
    - At U5's after-close run, *L* is *D*. *D*'s own absence is INFO. The
      previous session still missing then is a WARNING, because it is
      genuinely late.
    - Landed as `6f60e70`, after two fix rounds through both gates.
  - *Departures from that decision:* two refinements, both erring toward
    WARNING.
    - **Only the absence rules count as not yet due.** Those are
      `NO_OBSERVATION_ON_SESSION` and `MISSING_OBSERVATION`.
      `INSUFFICIENT_HISTORY` or `NON_POSITIVE_MEAN` on *L* is not a posting
      delay and stays at WARNING.
    - **A session that already holds a stored row is never not yet due.**
      The row proves FRED published the value, so a withdrawal (a `"."` on
      *L*) stays at WARNING.
  - *Evidence, 2026-12-08, for that change:*
    - `uv run python -m pytest -p no:time_machine`: 7630 passed.
    - `-m risk -p no:time_machine`: 723 passed, 6907 deselected.
    - `tests/data/macro`: 246 passed.
    - `uv run python -m mypy corollary`: no issues in 125 source files.
    - New tests cover both levels, the 11:15 and after-close cases, and a
      `"."` on *L* against one on an older session. They also cover a
      withdrawal, `INSUFFICIENT_HISTORY` and `NON_POSITIVE_MEAN` on *L*.
      The close boundary is tested on a full session and on the 2026-11-27
      half-day: 1 µs before the close, at it, and an hour after.
  - ~~*Open, for the owner:*~~ *Answered 2026-12-08: fixed in #44* (app
    logging, `logs/app.log` via `--log-config`), merged 2026-12-08: the
    not-yet-due INFO lines are in `logs/app.log` from that evening. The
    original note: **INFO records are not emitted in the running
    app.** Nothing under `corollary/` gives the `corollary` loggers a handler
    or an INFO level, so they inherit the root's WARNING and INFO is
    dropped. As shipped, "never silent" holds for a not-yet-due absence only
    in the tests. This predates U4 and affects every INFO log, for example
    in `ledger.py` and `grouping.py`. The fix belongs in logging
    configuration at the launcher, not in this unit.
- *Depends on:* U0 (the `fred` check), U1, U3.
- *What it does:* C5. `fred_macro.py` fetches through `ObservationSource`,
  stores through `risk_free.store_observations`, and recomputes `volatility`
  and `junk_bond`. A `fred_macro` job runs at `AtTime(11:15,
  trading_days)` with the catch-up of C13.
- *Rule 9:* a context job. No runtime, state, socket or API import. It
  joins the shipped set, so the isolation tests cover it, and its SQLite
  work runs in `to_thread`.
- *Rule 8:* `fred=None` returns `JobSkipped` with the reason. A session with
  no computable value logs `NoValue`'s rule, the series, the session and the
  time. A malformed FRED value is refused (`FredError`) and never read as a
  gap.
- *Decimal:* FRED strings straight to `Decimal`, with `"."` caught before
  conversion, as the provider already does.
- *Files:*
  - `corollary/data/macro/fred_macro.py`.
  - `corollary/engine/scheduler.py` (the job).
  - tests on `tests/fixtures/fred/`.
- *Done when:*
  - on a recorded fixture, a first run loads both histories and writes 252
    `volatility` and junk raws, and a second run writes only the recheck
    window.
  - live, after deploy, the 11:15 ET run on a trading day stores the
    previous session's VIX and junk.

**U5. The composite prices job and the history load.**
- *Status:* ~~not started.~~ ~~Blocked on Q27.~~ Released 2026-11-17, to follow
  U10 (Q27). **Built 2026-12-07** on `phase3-step8-u5-prices`, stacked on
  U4's fetch (`f538c96`, `phase3-step8-u4-fred`); not yet merged. ~~Merges
  after U4 (#38).~~ *Amended 2026-12-08:* U4 merged in #38. U4's final head
  (`a1e8801`, with the not-yet-due INFO fix of #41) is merged into this
  branch, so both jobs ship together. **Merges after #41.**
  - *Evidence on the merged tree, 2026-12-08:* `uv run python -m pytest`:
    7723 passed. `-m risk`: 723 passed. `mypy corollary`: no issues in 126
    source files. Both `risk` isolation tests run `fred_macro` and
    `composite_prices` together without naming either.
  - *Evidence, 2026-12-07:*
    - `uv run python -m pytest`: 7702 passed.
    - `-m risk`: 723 passed.
    - `uv run python -m mypy corollary`: no issues in 126 source files
      (`compiled: no`).
    - `tests/engine/test_after_close.py` (27): a full day gives 17:00 ET, the
      Nov 27 half-day 14:00 ET, Thanksgiving and two daylight-time holidays
      no slot, on both sides of both DST changes; a Fridays-only rule reaches
      past the Dec 25 and Jan 1 Friday holidays; a calendar build failure
      raises rather than reading as the calendar's end.
    - `tests/data/macro/test_prices.py` (42): the history load, the recheck
      window, never past the latest completed session, the non-`sip` refusal,
      no seed, a missing SPY or TLT bar, gaps logged once with a bounded
      sample, the fetch starting 10 sessions before the earliest strength
      window, 200-symbol batches, a fetch failure writing nothing, and the
      event loop staying responsive over a 253,000-bar fixture. Ten
      deliberate mutations each failed at least one test.
    - `tests/engine/test_composite_prices_job.py` and
      `tests/api/test_composite_wiring.py` (24): **the after-close run calls
      `fred_macro`'s fetch** (`refresh_fred_macro`, with the job's clock);
      a prices failure still calls FRED and a FRED failure still writes
      prices, and either raises afterwards, logged by exception type, never
      text; a run at the slot instant writes the slot's own session; the
      catch-up loads 253 sessions on an empty table and never calls FRED.
    - Both `risk`-marked isolation tests run the real prices body against a
      daily-bars fake, unedited as to the job's name.
  - *Departures:*
    - **The history load writes 253 sessions, not 252**
      (`load_start(latest)`), the same as U4's `fred_macro`, so that C9's
      `previous` window is complete on the first day.
    - `latest_completed` is C14's `expected_as_of(now)` (close + 60 min). A
      later one is refused and logged before any request.
    - The after-close run's two parts are independent: a failure of either
      never stops the other (C13's reason for rejecting one combined job).
      The first failure is re-raised after both. With no market-data
      provider the prices part is skipped and the FRED call still runs. A
      run that only skips prices counts as a success in the scheduler's
      status; the stored dates show the lag.
    - The catch-up runs prices only. `fred_macro`'s own job (U4) does FRED's.
    - One correlation id per run on every record `prices.py` and the job
      emit. `refresh_fred_macro`'s own records do not carry it (U4's logging
      is unchanged).
    - `AfterClose` reads the day rule against the **session's** date, and
      refuses an offset outside `[0, 1 day)`.
    - **One universe name's corrupt bars never stop the run** *(2026-12-08,
      PR #42 review)*. A name whose bars U1 refuses with `ValueError` (a
      non-positive price, sessions out of order or duplicated) is computed
      as having no bars: strength counts it ineligible and breadth leaves
      it out. It is reported once a run under a `rejected_bars` gap kind,
      with U1's reason for each sampled name. Left to raise, a corrupt bar
      inside strength's ~265-session lookback would have stopped all four
      components on every run for about a year. A `TypeError` still fails
      the run (a code fault, not one name's data), and SPY and TLT still
      raise: a single-series component has nothing honest to compute
      around a corrupt series. ~~A failed universe *fetch* still writes
      nothing, as tested: it is transient, and the next run's recheck
      refills every component from its own newest row.~~ *Reversed by the
      owner 2026-12-08:* a failed universe fetch no longer stops momentum
      and safe_haven, which read only SPY and TLT. They are computed and
      written; strength and breadth are skipped for that run, the failure
      is logged with `composite_prices_fetch` (inputs, error type, the
      components written and skipped, the time), and the run then re-raises
      it, so the job still records a failed prices part. A SPY or TLT fetch
      failure still writes nothing.
    - **A name that stopped trading is not a missing session** *(2026-12-08,
      live)*. Dec 8's run warned `missing_sessions=2` for AES and TECH, whose
      bars end Dec 1 and Dec 2 (delisted after acquisitions; the Sep 30 seed
      still lists them), so it would have warned every evening until the
      seed refreshes. `missing_sessions` is now only a hole between a name's
      first and newest bar. A name with no hole whose newest bar is before
      the newest computed session is `stopped_trading`, with its last bar
      under `stopped_last_bars`. That is INFO unless more than
      `STOPPED_TRADING_WARN_AT` (5) names stop at once, which looks like a
      feed fault. `strength_ineligible` is unchanged.
  - *Known limitations, accepted:*
    - ~~The provider decodes each bars page on the event loop (existing
      provider code).~~ *Fixed 2026-12-08 (PR #42 review):* the provider's
      mapping of raw bars to `Bar` (`_collect_bars`, the Decimal-heavy part)
      now runs in `to_thread`, for `stock_bars` and `option_bars` alike, so
      C13 holds as written. Only each page's JSON parse stays on the loop,
      one page of at most `_BARS_PAGE_LIMIT` bars at a time.
    - Strength eligibility depends on the fetch's 10-session margin. A
      long-listed name with no bar for more than 10 sessions at the fetch's
      start reads as newly listed, so a recheck can change that session's
      `members`. This is rare for index members.
    - ~~A start-up catch-up that runs across 17:00 ET skips that day's slot.
      The next day's recheck fills it in.~~ Fixed 2026-12-09 (C13, amended):
      the slot runs once the catch-up finishes.
    - While any of the four components cannot land (a non-`sip` feed, no
      seed yet, a missing SPY or TLT bar on the latest session), every start
      re-runs the catch-up, including each `dev_app` `--reload` save. That
      costs about 3 to 28 `data.` requests. This is C13's condition as
      written.
    - `RECHECK_SESSIONS = 5` (owner, 2026-12-07). ~~*Not verified* item 6 is
      re-probed on Dec 7 and 8 and may tune that one constant in `store.py`.~~
      Item 6 answered 2026-12-08 (#46): the constant stays 5.
    - When the FRED part of `composite_prices` fails, the scheduler's
      failure record names the job's `host` input, `data.alpaca.markets`.
      The job's own `composite_prices_part_failed` record names the part
      (`fred_macro`), and the job's `also` input names the FRED endpoint.
    - Both jobs can call FRED at once only if `fred_macro`'s start-up
      catch-up is still running at the close + 60 slot. SQLite's write lock
      puts the two writes in order. The cost is duplicate requests.
  - ~~*Pending (live, after merge):* the first live run's 253 sessions and its
    ineligible count; the next trading day's 17:00 ET run. The run's
    `composite_prices_ran` summary, which carries the ineligible count, is
    INFO, so the live check needs INFO logging at the launcher.~~
    **Live, 2026-12-08 (merged as #42; the session restarted on it at
    15:41 ET):**
    - the start-up catch-up wrote **253 sessions of each of the four**
      (2025-12-04 to 2026-12-07) and reported **4 ineligible names**
      (`AES`, `FDXF`, `HONA`, `TECH`) in `composite_prices_ran`, which #44
      now logs;
    - the 17:00 ET after-close run wrote Dec 8 and rewrote the six sessions
      before it, Nov 30 to Dec 7 (7 rows a component, `computed_at` 22:00
      UTC). Dec 7's breadth became −0.4346450024, the overnight-revised
      value item 6 measured. It also called `fred_macro`, which stored
      Dec 7's junk.
    - So the live *Done when* items are met. `AES` and `TECH` stopped
      trading on Dec 1 and Dec 2 but stay in the Sep 30 seed, which logged
      `missing_sessions=2` at WARNING; that is being split into its own
      kind.
- *Depends on:* U0 (`bars-*`), U1, U3. Runs in parallel with U4 and U6.
- *What it does:* C3, C13.
  - `prices.py`: fetches SPY `split`, SPY and TLT `all`, and the seed
    universe `split` in ≤200-symbol batches, maps bars to U1's inputs, and
    computes and stores four raws.
  - The `AfterClose` schedule type.
  - `ContextServices.macro_prices`.
  - The `composite_prices` job with its catch-up (the history load). It
    also calls U4's fetch ~~, if U4 has merged; until then that call is
    absent~~ (`refresh_fred_macro`, amended 2026-12-07).
- *Rule 9:* a context job. The bar-to-input mapping and every computation
  run in `asyncio.to_thread`. `macro_prices` is market data, and the
  isolation walker refuses a broker there.
- *Rule 8:* a non-`sip` historical feed refuses `strength` and `breadth`
  (rule, configured feed, time). A missing seed skips those two with its
  reason. A missing SPY or TLT bar for a session logs `NoValue`. Per-name
  gaps are logged once a run, as counts with a bounded sample of symbols,
  not a line a name.
- *Decimal:* `Bar` is already `Decimal`. Volumes `int`. No float.
- *Files:*
  - `corollary/data/macro/prices.py`.
  - `corollary/engine/scheduler.py`.
  - `corollary/api/app.py` (pass the provider into `macro_prices`).
  - tests on U0's fixtures.
- *Done when:*
  - on fixtures, the history load and the recheck behave as *Testing*
    says.
  - live, the first run writes ~~252~~ 253 sessions of each of the four
    *(amended 2026-12-07, see Departures)*, and reports how many seed names
    were ineligible.
  - **the after-close `composite_prices` job calls `fred_macro`'s fetch,
    with a test proving it** *(owner, 2026-12-07)*.
  - the next trading day's 17:00 ET run writes that session and recomputes
    the six before it: from `RECHECK_SESSIONS` (5) sessions before the
    newest stored row, through that row *(amended 2026-12-08: "rechecks
    four" predated `RECHECK_SESSIONS = 5` and the store's floor)*.

**U6. The put/call job.**
- *Status:* ~~not started.~~ **Built and gated 2026-12-08** on
  `feat/phase3-step8-u6-put-call-job`; ~~not yet merged~~ **merged
  2026-12-09 at 21:13 ET (#53)**. ~~Blocked on Q27.~~
  ~~*Not live until Mon 12-14 (2026-12-11).*~~ The Weekday Session runs from
  the main checkout, which stayed at `e970a2f` (#50) through Dec 11's run.
  So the job never ran: `logs/app.log` has no `composite_put_call` line
  and no `put_call` row is stored. ~~Dec 9, 10 and 11 are gaps~~ Dec 9 and
  10 are gaps (Dec 11 was read later that evening; see the amendment
  below), and since C4 has no catch-up they stay gaps. The checkout was fast-forwarded to
  `f68670c` at 18:40 ET on Dec 11, after that day's 18:05 stop (no
  migration and no dependency change in between). The first live slot is
  **Mon 12-14 at 17:00 ET**, and task 8 (`chain-eth`, 18:15 ET on Dec
  14–16) supplies item 1's comparison for each of the three *Done when*
  sessions.
  *Amended 2026-12-11, 20:15 ET:* **the first row is Dec 11, not Dec 14.**
  A `corollary.api:dev_app` started at 19:59 ET from the main checkout (now
  `dd55bda`, #58) for U8/U9's live check runs the context scheduler, and
  the job read at start-up, inside C4's window (before midnight ET ending
  the session's date): `composite_put_call after_close: written for
  2026-12-11`. Stored: `raw_value` 1.0754094348, `source`
  `alpaca_option_snapshot:indicative`, `members` 5410, `computed_at`
  2026-12-12 00:59:12 UTC. **It is not a sample for item 1**, which
  compares the 17:00 read with the extended-hours chain: this one was read
  about four hours after the 16:00 close (three after the 17:00 slot). Dec 9 and 10 stay gaps. The *Done when*
  still counts three consecutive 17:00 rows, Dec 14–16. *To record:* each session's stored `raw_value` and `members`
  against the probe's `chain_<session>_eth.json`, then delete task 8 and
  the `\Corollary\U0\` folder. *If a session is lost* (the machine
  asleep through 17:00, as on Dec 10, or the app still up at 18:15, which
  task 8 retries for 30 min and then gives up on): that session is a gap
  under C4, item 1 is checked on the first of Dec 14–16 that has both
  reads, and the three consecutive rows start again from the next
  session. Task 8 gets a trigger for each added evening.
  **Done 2026-12-18.** The rule was applied twice, so the three rows are
  Dec 16, 17 and 18. The two lost sessions were the laptop, not the code:
  - **Dec 14:** Modern Standby from 16:55 to 18:28 ET held the app through
    17:00. The slot ran when the machine woke, at 18:28, and failed on
    `getaddrinfo` (DNS) before the network came back
    (`composite_put_call_fetch_failed`). The launcher's window had closed at
    18:05, so it stopped the app, and no retry ran. Dec 14 is a gap under
    C4. Task 8 read 1.3726464983 over 5,926 at 20:55 ET, with no row to
    compare.
  - **Dec 15:** the laptop powered off four times between 22:34 and 23:22
    ET on Dec 14 (Kernel-Power 41, no bugcheck), and Windows Update
    restarted it at 09:47 ET on Dec 15. The Weekday Session did not start
    until 18:33 ET, after its stop time, so it exited at once
    (`after_stop`); so did its relaunch at 18:53. The laptop powered off
    again at about 18:35. Task 8 read 1.4383601755 over 6,115 at 19:01 ET,
    with no row to compare. Dec 16's start-up logged the gap: "put_call
    has a gap of 2 session(s), 2026-12-14 to 2026-12-15".

  The three rows, each from the 17:00 slot (`composite_put_call_ran`,
  `after_close: written`), source `alpaca_option_snapshot:indicative`:

  | Session | `raw_value` | `members` | Contracts | Written (UTC) | Task 8 at 18:15 ET |
  |---|---|---|---|---|---|
  | Dec 16 | 1.1503503953 | 5,860 | 12,904 | 22:00:05 | **equal** (1.1503503953, 5,860, 12,904 in 13 pages) |
  | Dec 17 | 0.7680768384 | 6,269 | 12,780 | 22:00:07 | no read: ran 20:15 out of Modern Standby and failed on DNS |
  | Dec 18 | 0.7466422725 | 5,992 | 12,672 | 22:00:05 | **equal** (0.7466422725, 5,992, 12,672 in 13 pages) |

  The correlation ids are `b9374de1-5a1f-4aad-9721-6f20720af685`,
  `68042239-b8de-4577-b37b-c3a3e82b5284` and
  `aa68deba-a778-4da0-b216-4b0f99a9a796`. On Dec 17 and 18 the morning
  start-up check skipped the read as "put_call is current through" the
  previous session. On
  Dec 16 the laptop powered off about 17:01 ET, on battery, after the
  write; the Weekday Session relaunched at 17:02. **Item 1 closes on
  Dec 16** (*Not verified* 1), so the 17:00 slot stays.
  Released 2026-11-17, to follow U10 (Q27). *Unblocked 2026-12-08:* U0
  answered item 3, so the form of the catch-up is settled: there is none.
  Its first live 17:00 run also closes item 1's 17:00 question (*Done when*).
  - *Built:* `corollary/data/macro/put_call.py` and the `composite_put_call`
    job in `engine/scheduler.py`. ~~(`AfterClose(AS_OF_DELAY)`, trading days)
    The start-up check only logs a gap and never reads the chain.~~ *Since
    2026-12-09:* `AfterCloseUntil` gives the close + 60 min slot, then one
    every 15 min until midnight ET; a start-up inside that window reads, and
    outside it only logs the gap. A row is written once and never rechecked.
  - *Departure, from the gate (2026-12-08):* the read window ends at
    midnight ET ending the session's date, not the next open (C4, amended).
  - *Fixture evidence:* Nov 30's recorded chain gives 4999/143 =
    `34.9580419580` over 4 members, with P617 (dated Nov 27) excluded. The
    gate passed: 8186 + 21 tests, `mypy` clean (130 files), 723 risk tests
    collected.
  - ~~*Pending (live):* three consecutive trading days writing three rows,
    and item 1: the first live 17:00 row against the probe's `chain-eth` of
    the same session.~~ **Met 2026-12-18** (above).
  - *For the owner:* ~~(1) a restart after the 17:00 slot and before midnight
    ET makes that session a gap, though the chain is still sound then; C13
    says no catch-up, so none was added. (2) The scheduler's start-up check
    runs before the first slot is planned, so a start at 16:59:59 can lose
    17:00 silently. That is pre-existing, and harmless for `composite_prices`
    (its recheck refills it), but put/call has nothing to refill it.~~ (1)
    and (2) fixed 2026-12-09 (C4, C13, amended). (3) An unparseable OCC
    symbol is excluded and logged, not fatal, so one bad symbol cannot make
    a permanent gap. ~~(4) *New, 2026-12-09:* any outcome that writes no row
    retries, an empty chain or zero call volume included, so a bad evening
    costs at most ~28 chain reads (~40 on a half-day) and as many WARNINGs
    if the process stays up to midnight; under the weekday launcher's 18:05
    ET stop, about five. A `--reload` save inside the window re-reads the
    chain on an evening with no row.~~ (4) Fixed 2026-12-09: only a failed
    read retries, at most 28 times a full evening (40 on a half-day), or 5
    (17) under the launcher's 18:05 ET stop. A final outcome is read once per
    process, so a restart inside the window, `--reload` included, reads one
    more time. (5) Fixed 2026-12-09: a session whose every in-window read
    failed is logged as a gap at the window's closing slot, or by the
    late read itself if it raises after midnight. No contract dated on the
    session retries quietly, since at 17:00 it may be the feed not having
    re-dated yet. (6) Fixed
    2026-12-09: the duplicate sentiment audit (C13, guarded). (7) Fixed
    2026-12-09: with no provider, the skip is logged once a session, not on
    every slot. *Left:* only the live checks below.
- *Depends on:* U0 (`chain-*`), U1, U3, and U5's `AfterClose` and
  `macro_prices`. If U5 has not merged, U6 adds those two itself and U5
  rebases.
- *What it does:* C4. `put_call.py` reads the whole SPY chain after the
  close and writes `put_call` for the session. ~~A pre-open catch-up is
  included only in the form U0 confirmed.~~ **No pre-open catch-up:** U0
  found the session's expiring contracts delisted overnight (*Not verified*
  3), so a session with no snapshot by the next open is a gap, logged as
  one. *(Amended 2026-12-08: by midnight ET ending the session's date, which
  is always earlier than the next open; C4.)*
- *Rule 9:* a context job. Pagination runs in the provider, and the
  summation runs in `to_thread`.
- *Rule 8:* zero call volume, an empty chain, or a snapshot taken after the
  ~~next open~~ read window's end (midnight ET ending the session's date;
  C4, amended 2026-12-08) each log the rule, the session, the counts and the
  time, and write nothing. A gap is logged as a gap.
- *Decimal:* volumes are `int`, and the ratio is `Decimal` quantized
  `1E-10`.
- *Files:*
  - `corollary/data/macro/put_call.py`.
  - `corollary/engine/scheduler.py`.
  - tests on U0's `chain-*` fixtures.
- *Done when:*
  - on fixtures, a contract with a stale `dailyBar` is excluded and a
    missed session is a gap.
  - live, three consecutive trading days write three rows at the 17:00
    slot (Dec 11's start-up read at 19:59 ET does not count).
  - live, on the first of those three, U6's 17:00 row equals the probe's
    `chain-eth` read of the same session after 18:05 ET, value and
    `members`. That closes *Not verified* 1. A mismatch moves the slot
    later before U6 counts as done.
  - **All three met 2026-12-18:** fixtures by #53's tests; three rows,
    Dec 16–18, at the 17:00 slot; and Dec 16's row equal to the probe's.

**U7. The two routes.**
- *Status:* ~~not started.~~ ~~Blocked on Q27 and Q28 (through U2).~~ Released
  2026-11-17, to follow U10 (Q27). Q28 is answered. **Built 2026-11-30 on
  `phase3-step8-u7-routes`; ~~not yet merged~~ merged 2026-11-30 (#33–#36).**
  *Live Done when met 2026-12-11:* both routes served the stored composite
  in U8/U9's live check (see U9). The backend half only; the
  `web/src/lib/{api,types}.ts` response types are a separate dispatch.
  - *Evidence, 2026-11-30:*
    - `uv run python -m pytest -m risk`: 723 passed.
    - `uv run python -m pytest tests/api`: 1346 passed, 1 failed -- `test_engine_routes.py`'s route inventory, which lists every served path; the two new paths were added to it, and it then passed.
    - `uv run python -m pytest` (after that fix): 7505 passed.
    - `uv run python -m mypy corollary`: no issues in 124 source files.
    - `tests/api/test_composite_routes.py` (26 tests): populated, forming,
      stale, empty and provisional stores; the `IncompleteLoad` reload;
      News-and-Pulse agreement on all five stores; VIX change with `"."`
      skipped; ties by symbol; the 60-second cache; no provider; a provider
      error logged with its rule; the C15 route listing.
  - *Evidence, 2026-11-30, after the rules-auditor's F1/F2 fix:*
    - `uv run python -m pytest -m risk`: 723 passed, 6787 deselected.
    - `uv run python -m pytest tests/api`: 1352 passed.
    - `uv run python -m mypy corollary`: no issues in 124 source files.
    - `tests/api/test_composite_routes.py` (31 tests, +5): missing keys name
      the keys and not a feed; a `FeedConfigError` (real `FeedConfig.from_env`
      raise, `ALPACA_STOCK_FEED_REALTIME=iexx`) names the variable, not the
      keys, logs at WARNING or above with rule and time and no key; a 200
      snapshot whose quote lacks `t` (`KeyError`) and a 200 `[]` body
      (`AttributeError`) each serve 200 with topSector unavailable and VIX
      and the composite present; `asyncio.CancelledError` still propagates
      through the top-sector boundary. The feed-config and both malformed-body
      tests were run red against the unfixed code first (the card blamed the
      keys; the request answered 500).
  - *Evidence, 2026-11-30, after the re-audit's LOW finding and notes:*
    - `uv run python -m pytest tests/api/test_composite_routes.py`: 34 passed.
    - `uv run python -m pytest -m risk`: 723 passed, 6790 deselected.
    - `uv run python -m mypy corollary`: no issues in 124 source files.
    - `tests/api/test_composite_routes.py` (34 tests, +3, two changed): a
      `RuntimeError` raised inside ranking (`_change_pct` patched) is logged
      ERROR as `pulse_top_sector_internal_error` with `exc_info`, and the card
      says it is an internal error naming `RuntimeError`, not that the vendor
      could not be read or will be asked again, with VIX and the composite
      present; the two malformed-body tests now expect that branch; a
      `ProviderError` keeps WARNING, no `exc_info`, and the "could not be
      read ... asked again" wording; a feed variable holding a 20-character
      lowercase key-shaped value appears in no log record; a
      `CredentialsError` logs the variable names. All but the
      `ProviderError` guard were run red first (the value was in the log's
      `detail`; there was no `variables`; all three failures read "could not
      be read ... asked again").
  - *Departures and choices, recorded:*
    - The shared helper is `corollary/api/composite.py`, not a route
      module: `routes/news.py` imports `routes/markets.py`, so neither can
      host what both call. `composite_summary()` builds the four head
      fields; `composite_response()` spreads that object into the News
      response, so C10's agreement holds by construction.
    - The feed `topSector` names comes from a new non-abstract
      `MarketDataProvider.stock_snapshot_feed` (default `None`), which
      `AlpacaProvider` answers from its `FeedConfig`. No feed literal leaves
      the provider.
    - With no Alpaca row at all, U2 returns no component readings; the
      route serves seven `no_value` rows worded as U2 words its own.
    - `z` is served at four places (half-even). U2's 40-digit z cannot
      round-trip a JSON number, and `JsonMoney` would log a lossy
      serialization on every request. Scores use the unrounded value.
    - Two fields beyond *Design → API*: `excludedDetail` per component
      (U2's words naming the inputs) and `unavailableCode`
      (`no_rows` | `no_usable_components`) beside the worded
      `unavailableReason`.
    - With no market-data provider (`CredentialsError` or
      `FeedConfigError` from the existing `market_data` dependency), Pulse
      still answers 200, and the top-sector card names the true cause:
      missing paper keys for `CredentialsError` (logged INFO with the
      variable names), the feed variable that is unset or not accepted for
      `FeedConfigError` (logged ERROR as `pulse_feed_config_invalid`, with
      rule, variable names, exception type and time). Neither log carries the
      exception message: `FeedConfigError`'s message holds the variable's
      raw value, and a key pasted there need not match any credential shape
      a redactor knows (a 20-character lowercase Finnhub key does not), so
      rule 6 drops it and the names stand as rule 8's input. On the other
      markets routes both are a 503 that `app.py` maps: `CredentialsError`
      as `credentials_missing`, and `FeedConfigError` as
      `feed_config_invalid`, naming the variable (from the same
      `FEED_VARIABLES` list Pulse uses) and never its value, in the body
      and in its ERROR log (`api_feed_config_invalid`).
    - The top-sector card catches `Exception`, not only `ProviderError`, at
      its one boundary (the sector fetch and ranking, never the VIX or
      composite reads): "not as a 500" plus "each independently available"
      require any failure there, including one in our own ranking code, to
      cost only its own card. `asyncio.CancelledError` still propagates. A
      malformed-but-200 snapshot no longer reaches this catch as a bare
      exception: the provider's parsers raise `ProviderError` for a missing
      required field or a value of the wrong JSON type, which also takes
      `/stocks` from a 500 to its 502 `provider_unavailable`. The catch
      splits by type: `ProviderError` is the vendor failing, logged WARNING
      as `pulse_top_sector_unavailable` and worded "could not be read ...
      asked again on the next call"; anything else is treated as a fault in
      the terminal, logged ERROR as `pulse_top_sector_internal_error` with
      its own rule and the traceback (`exc_info`), and worded as an internal
      error naming the exception type, without promising a retry, because a
      bug fails the same way every call and a quiet WARNING would make it
      look like an outage. A malformed-but-200 body lands in the first
      branch, as the vendor's fault, because the parser names it so.
    - The settings FRED row stays `degraded` with a key: `VIXCLS` and
      `BAMLH0A0HYM2` have no refresh job until U4.
  - *Live Done when* (both routes serving a stored composite) waits on U4–U6
    writing rows.
- *Depends on:* U2, U3. U4–U6 are needed for the live check, not for the
  code.
- *What it does:*
  - `GET /api/news/composite`.
  - `GET /api/markets/pulse`, with the top-sector cache.
  - The schemas.
  - The FRED sources row.
- *Rule 9:* read-only `GET`s, depending on no broker and no runtime.
  `topSector` uses the market-data provider through the existing
  dependency.
- *Rule 8:* a route never refuses a request for missing data. It answers
  200 with the stated `unavailableReason` (decision 1's *never silence*). A
  failure fetching or ranking the sector snapshot is logged with its rule
  and served as unavailable, not as a 500: a provider error (a
  malformed-but-200 body included, which the parser raises as one) at
  WARNING, anything else at ERROR with the traceback and a card that calls
  it an internal error.
- *Decimal:* every exact value is `JsonMoney` at the display boundary.
  Nothing parses it back.
- *Files:*
  - `corollary/api/routes/{news,markets,settings}.py`.
  - `corollary/api/schemas.py`.
  - `web/src/lib/{api,types}.ts` (the response types only).
  - tests.
- *Done when:* U7's tests pass, including News-and-Pulse agreement. Live,
  both routes serve the stored composite.

**U8. News: the real gauge.**
- *Status:* ~~not started.~~ ~~Blocked on Q27 and Q28 (through U7).~~ Released
  2026-11-17, to follow U10 (Q27). Q28 is answered. **Built 2026-12-11** on
  `feat/news-composite-market-pulse`, together with U9; ~~not yet merged~~
  **merged 2026-12-11 (#58)**. *Live Done when met 2026-12-11* in the
  owner's side-by-side check, recorded under U9.
  - *Evidence, 2026-12-11:* `scripts/gate.py` over the changed files is
    green for both parts. Web: rules lint clean, `npm run typecheck` clean,
    `npm run test` 1,518 passed in 47 files. Backend (pulled in by
    `types.ts`): 8,600 + 21 passed, mypy clean, `-m risk` collects 754.
    `SentimentGauge.test.tsx` (15 tests) renders each designed state from a
    stubbed response: loading, populated, forming (put/call's count, 6 of 7),
    `no_rows`, `no_usable_components`, stale (C14's sentence), provisional
    (the server's note verbatim), a failed request, a failed refresh over a
    composite already shown, C9's note, the footer from served dates, no
    marker, and the *Sources* toggle (a native button that takes focus).
  - *As built, where it adds to the text above:*
    - `formatComposite(summary)` returns `{ value, count }`: the served
      integer as text (an em dash when there is none), and *"6 of 7
      components"* whenever fewer than all are averaged.
    - `news.ts` keeps only wording: `componentExclusion`,
      `compositeStaleNote` (C14) and `compositeChange` (C9). None does
      arithmetic on a served figure; a test pins that the change is the
      served one, not the difference of the two composites.
    - `useComposite()` is keyed `['composite']`, not under `['news']`, so a
      watch-list change does not refetch it, and polls at 60 s while the
      tab is visible (`COMPOSITE_POLL_MS`).
    - The no-rows state reads *"the first composite is computed after a
      session's close, at 17:00 ET"*, not *"after today's close"*: on a
      weekend or holiday there is no close today. The server's reason is
      printed beneath it verbatim.
    - The *Sources* block shows each row's proxy, what it is a proxy of, its
      source, value date (and *"1 session behind the composite"* when
      lagged), raw label, z, universe, window count and, when excluded, the
      server's `excludedDetail`.
    - The `/api/news/composite` and `/api/markets/pulse` test builders live
      in `web/src/test/compositeFixtures.ts`, not `mockData.ts`: the app
      holds no composite fixture any more, and a test-only module cannot be
      read by a page.
- *Depends on:* U7. Runs in parallel with U9.
- *What it does:*
  - `useComposite()`.
  - `SentimentGauge` rewritten per *Frontend*.
  - The composite's marker off.
  - `compositeScore`, the fixtures and `SentimentComponent` removed. Pulse
    still reads `MARKET_PULSE` until U9; if U9 lands first, U8 removes
    nothing U9 still needs.
- *Rule 9:* none, display only.
- *Rule 8:* none on the client. Unavailable and stale states render the
  server's reason verbatim.
- *Decimal:* the client formats and never computes. Its one helper,
  `formatComposite`, in `lib/format.ts`, is shared with U9.
- *Files:*
  - `web/src/components/SentimentGauge.tsx`.
  - `web/src/pages/News.tsx`.
  - `web/src/lib/{queries,news,mockData,types,format}.ts`.
  - tests.
- *Done when:*
  - News shows the composite with all seven components.
  - Every proxy is stated visibly.
  - Put/call is shown forming with its count.
  - While any component lags, the gauge says it is provisional and names
    each lagged component and its date (C8, Q28).
  - The panel's marker is off.
  - `typecheck` and `test` pass.

**U9. Research: the real Market Pulse.**
- *Status:* ~~not started.~~ ~~Blocked on Q27 and Q28 (through U7).~~ Released
  2026-11-17, to follow U10 (Q27). Q28 is answered. **Built 2026-12-11** with
  U8 (same branch and evidence); ~~not yet merged~~ **merged 2026-12-11
  (#58)**.
  - *Evidence, 2026-12-11:* `Research.test.tsx`'s Pulse block (12 tests):
    each card's loading, failed and unavailable states (a reason costs only
    its card), VIX's served change in points with its date and source and
    no bullish/bearish tone, the top sector's fund, change, session and
    answered count, *"6 of 7 components"*, the provisional note, and
    **agreement with the gauge to the digit** for three served composites,
    with Pulse and the gauge rendered side by side through
    `formatComposite`. The title marker's tests pin the narrowed wording.
  - *Live check, 2026-12-11, at the API only:* `corollary.api:dev_app` on
    port 8765, keyless, over a backup copy of the main checkout's database
    (not the live file: U6 reads put/call at start-up and would have
    written a row). Both routes answered 200. Pulse's composite (12, 6 of 7,
    as of Dec 11) equals `/api/news/composite`'s head field for field; the
    composite is provisional on `volatility` and `junk_bond` (Dec 10), and
    put/call is `no_value`. The top sector said no provider is configured,
    as it should without keys. ~~**The visual side-by-side on the live app is
    not done** and is the owner's to make.~~
  - *Merged 2026-12-11 (#58)*, after the review's one Important finding and
    four lesser ones were fixed in `86a596d` and re-reviewed clean.
  - ***Live Done when* met, 2026-12-11 ~20:10 ET.** The owner checked News
    and Research side by side on the live app (`dev_app` with `.env`, main
    checkout at `dd55bda`). Both pages printed 12, *"6 of 7 components"*,
    as of the Fri, Dec 11 close, with the same provisional note
    (`volatility` and `junk_bond` on the Dec 10 close). Put/call read
    *"forming, 1 of 60 sessions"*. VIX 26.23, +5.50 pts, Thu, Dec 10. Top
    sector Industrials (XLI) +1.41%, Fri, Dec 11 session, 11 of 11
    answered on `iex`. The title marker no longer names Pulse.
  - *As built, where it adds to the text above:*
    - **Pulse's summary carries no provisional or stale verdict** (U7's
      `CompositeSummary` is the four head fields), so the composite card
      reads them from `useComposite()`, and only when that query answers
      for the **same** `asOf`: the two requests can straddle the 17:00
      job, and a note for one session under another session's number would
      look right and be wrong. A test pins the mismatch. *Amended after
      PR #58's review:* when that query has failed, or answered for another
      session, the card says *"Whether this is provisional or stale could
      not be read — see News"* rather than nothing, since silence printed a
      provisional composite as final (C8). Only the first read in flight
      passes silently. The same round made a zero `StatCard` change flat
      (no arrow, no sign; it printed "↑ +0.00 pts"), worded Pulse's
      no-usable-component state apart from no-rows, dated the gauge's
      failed-refresh note, and made `compositeChange` report *no previous
      composite* ahead of the server's "component set changed", which the
      server also sends when yesterday had no composite.
    - `StatCard` gained `footnote` (a caption line; all three cards set
      one, so the row stays even) and `changeDigits` (VIX moves in
      hundredths; at one place −0.45 printed as −0.5).
    - The client computes nothing: VIX's change is the served points (no
      client percent), and the top sector's percent is the served
      `changePct`.
- *Depends on:* U7. Runs in parallel with U8.
- *What it does:*
  - `useMarketPulse()`, polled at 60 s while visible.
  - The three cards.
  - The narrowed title marker.
  - `MARKET_PULSE` removed.
- *Rule 9:* none.
- *Rule 8:* none on the client. It renders the server's reasons.
- *Decimal:* display only, through `formatComposite` (U8, or added here if
  U9 lands first).
- *Files:*
  - `web/src/pages/Research.tsx` (the Pulse block only; the halt is U10's).
  - `web/src/lib/{queries,mockData}.ts`.
  - tests.
- *Done when:*
  - Pulse's composite agrees with News to the digit on the same load (a
    test, and a side-by-side check on the live app).
  - VIX shows its close date.
  - The composite carries the same provisional note as News (C8, Q28).
  - The top sector shows its session and answered count.

**U10. The real halt on Research, the chain ticket and the palette.**
- *Status:* ~~not started. Blocked on Q27 only. It is the one unit Q27
  option (b) releases on its own.~~ ~~**Released 2026-11-17 (Q27), first,**
  ahead of every other unit.~~ **Built 2026-11-17** on
  `phase3-step8-u10-real-halt`, stacked on `phase3-step8-spec`; ~~not yet
  merged~~ **merged 2026-11-21 (#26)**. *Evidence:* `npm run typecheck` is clean and `npm run test` passes
  (1,479 tests in 46 files, after the audit fixes below). The guard test
  fails by name on a planted `useUIStore((s) => s.isHalted)` in a new page
  file, which was removed afterwards. `npm run build` succeeds, and the
  three colour utilities are in the emitted CSS. The rules audit found
  nothing high-severity; its findings and what was done follow the as-built
  notes.
  *As built, where it adds to the text below:*
  - **One gate, not three reads.** `web/src/lib/entryGate.ts` holds the rule
    as a pure function over the engine-state query's fields, and
    `useEntryGate()` in `queries.ts` wraps it. Research and the chain ticket
    call the hook. The palette calls `entryGate(engineQuery)` over the query
    it already holds for Halt/Resume.
  - **A failed read closes the gate even with a cached "running"**, because
    a refetch that fails leaves the last answer in `data`. A cached halt
    stays the stated reason.
  - **The confirm dialogs honour the gate too.** On Research and the chain
    ticket, a halt that lands while the confirm is open disables its submit,
    states the reason, and `onConfirm` re-checks before acting. The
    dead-man's switch fires on its own (rule 9), so the halt can arrive
    between Review and Submit.
  - **The reason is on the page**, as a `role="status"` line, not only in
    the button's `title`. The colours are `ENTRY_BLOCK_CLASS`: `caution`
    for a halt, `error` for a failed read, `on-surface-variant` for a read
    in flight.
  - `RecommendationActions` takes `entryBlocked: string | null` in place of
    `halted: boolean`.
  - **The palette's Halt/Resume pair is unchanged:** neither is offered while
    pending, and a failed read falls through to Halt.

  *The rules audit (2026-11-17), and what was done about it:*
  - **Engine state was never polled (medium, pre-existing; fixed here).**
    `useEngineState()` had no `refetchInterval`, though the Phase 2 frame
    contract (human decision 2, 2026-09-13), `liveSocket.ts`, `types.ts` and
    `queries.ts` all said it was polled at 15s. So a halt the dead-man's
    switch took reached an open page only on a refocus. That held for the
    Dashboard's pill as well as the new gate. It now polls at
    `ENGINE_STATE_POLL_MS` = 15s with `refetchIntervalInBackground: true`.
    That setting is a parent-session choice, flagged for the owner: a
    visible, unfocused window is how the terminal is watched, and this read
    is local, with no vendor budget behind it. A test pins the cadence the
    way the bell's is pinned.
    *Owner decision, 2026-11-20:* *"for the halt bell whatever makes the
    most sense"*. The choice was to **keep it, and give the notification
    bell the same setting.** The bell is how a rule 9 halt reaches the
    screen, and it reads the local engine only. Both polls now run while
    the window is unfocused. A hidden-tab poll of market data stays
    forbidden (decision 18), because that one spends vendor budget.
  - **The gate opens only on `halted: false`** (low; fixed). An empty body
    or a renamed field reads `unavailable`, with a stated reason.
  - **The guard catches `{ isHalted = false }` too** (low; fixed). Its
    remaining blind spots are written into its docstring: a selector
    exported from the store, and a read on a line beginning with `*`.
  - **Nits fixed:** the chain ticket's confirm no longer nests a `<p>` in a
    `<p>`, and a failure with no message reads *"The request failed."*
  - **Carried to Phase 6 (not U10's surface):** Activity's *Add to
    position* (`OrderTicket.tsx`, `mode === 'add'`) is a new entry. It is
    disabled today only by `READ_ONLY_REASON`. When that is lifted it must
    take `useEntryGate()`, and nothing forces it to.
- *Depends on:* nothing. It runs in parallel with everything.
- *What it does:* C12 and decision 16.
- *Rule 9:* reads the halt, writes nothing, resumes nothing. Fail-closed
  while the state is unknown is the conservative direction.
- *Rule 8:* the disabled states name their reason in words. Nothing is
  silently disabled.
- *Decimal:* none.
- *Files:*
  - `web/src/pages/Research.tsx` (the halt lines only).
  - `web/src/components/ChainOrderTicket.tsx`.
  - `web/src/components/CommandPalette.tsx`.
  - their tests.
  - a guard test (`web/src/lib/haltSource.test.ts`).
- *Done when:*
  - Research and the chain ticket read the real halt, in Manual and in
    Auto.
  - The palette has no fixture OR.
  - The guard test passes and fails on a planted read.
  - `typecheck` and `test` pass.

**U11. Doc amendments and statuses.**
- *Status:* ~~not started.~~ ~~Blocked on Q27.~~ Released 2026-11-17, to follow
  U10 (Q27). **Started 2026-12-11** on `docs/u11-start-and-docs-sync`, from
  `master` `9fe4a27`. Every item under *Doc amendments* is applied (each is
  marked there). The parent's step 8 reads *built*, and its step 10 carries
  step 8's items as already applied. ~~*Left:* recording U6's Dec 14–16 17:00
  rows and item 1 under U6 and *Not verified* 1, then the parent's step 8
  reads done. The pull request opens after that.~~ **Done 2026-12-18.**
  U6's 17:00 rows (Dec 16–18, after Dec 14 and 15 were lost) and item 1
  are recorded under U6 and *Not verified* 1. The parent's step 8 reads
  done, with this spec as its record. The put/call budget rows read ~13
  pages a day, and *Not verified* 4's dated note is in C4.
- *Depends on:* U0–U10.
- *Files:*
  - `PRD.md`.
  - `CLAUDE.md`.
  - the parent spec.
  - `2026-09-10-phase-2-real-data-design.md` (its carried item).
  - this spec.
  - the three docstrings under *Doc amendments*.
- *Done when:*
  - every item under *Doc amendments* is applied or struck with a reason.
  - the parent's step 8 reads done, with this spec as its record.
  - the parent's step 10 carries step 8's items as already applied.

**Parallelism.** ~~Once Q27 is answered, U0, U1, U3 and U10 can start at once.
U2 follows U1 once Q28 is answered.~~ *Amended 2026-11-17:* U10 goes first
(Q27). After it, U0, U1 and U3 can start at once. U2 follows U1. U4, U5 and U6 follow U0, U1 and U3, in
parallel with each other. U7 follows U2 and U3. U8 and U9 follow U7, in
parallel. U11 is last. **The longest path is U0's two sittings** (a close
and the next pre-open), then U5, U7, U8 and U11. Put/call then forms for 60
sessions after U6 deploys. That is a property of the data, not a unit, and
the parent's *Done when* already reads it as *"shown forming with its
count"*.

---

## Out of scope

- **Step 9** (social attention, analyst consensus). It is still paused
  under Q20.
- **Any consumer of the composite as an input.** The scanner is Phase 4.
- **No order path of any kind**: no `submit_order`, no
  `RiskManager.approve()`, no `BrokerExecution`, and no change to the three
  *"Submits to the risk manager"* surfaces (Phase 6).
- **No LLM or Anthropic call, and no MCP** anywhere in the data path (rule
  3).
- **A put/call backfill** from historical option bars (parent; Phase 5).
- **An intraday composite or intraday VIX** (parent decision 5; C5, C11).
  Revisit at Phase 4's plan upgrade.
- **A point-in-time S&P 500 universe** (C3) and **component smoothing**
  (C2). Each is the owner's to ask for.
- **Adding sector funds to the Markets universe** (C11).
- **Exporting** any FRED series or the composite's history (C15).
- **A notification event, Settings control or audit category** for the
  composite (C13).
- **Pruning the fixture store** (`isHalted`, `flatten()`). That is Phase 6's
  question (C12).
- **Algo Trader Plus**, or any cadence that depends on the plan.
