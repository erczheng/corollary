# Phase 3, step 10: doc amendments

**Date:** 2026-12-22
**Status:** **Released from Q20 2026-12-22 (Q34), and held: no unit starts
until step 9 is done or the owner says so.** Q35 is answered (a). Both are
recorded directly below.
Planning was authorised by the owner's request of 2026-12-22 (*"lay out the
development map using the corollary planner for phase 3 step 10 using
existing documentation. step 9 is not fully complete yet"*). Implementation
was not: the parent says step 10 *"has not been released by name and stays
under Q20 until the owner says so"*, and, as the step 9 spec said of itself,
planning does not release. *Amended 2026-12-22, later:* the owner then
answered Q34 and Q35 in one message. Q34 releases step 10 from Q20 but holds
every unit until step 9 is done (its U11 merged and the parent's step 9
reading done) or the owner says to start. The same evening step 9's whole
stack merged (U4 #70, U8 #73, U9 #78, U10 #79, the last two through #84;
`master` `589ca6b`), so of step 9 only U11 remains.
*Amended 2026-12-23:* **the owner said to start U0–U5**, in these words:
*"run an corollary orchestrator to run the development of units U0-U5 for
step 10 over night. do not stop until all features are done. use all usage
if necessary. list any questions at the end of your output."* That lifts
Q34's hold for U0–U5 only. U6 and U7 still wait on step 9's U11. U0–U4 are
done 2026-12-23.
Planned by the planner seat on Opus: Fable, the seat's configured model, has
been unusable on the owner's account since 2026-12-21 ("Usage credits are
required").
**Parent spec:** `2026-09-23-phase-3-context-design.md`. This spec carries its
step 10: every item under the parent's *Doc amendments* section, plus the
two items other specs deferred to step 10 by name (the CLAUDE.md
vendor-surface paragraph, from the step 9 spec, and the PRD §7 sector-leader
wording, which the parent itself deferred and step 9 now carries). It amends
none of the parent's decisions. It records which items are already applied,
which are step 9's, which it applies, and which it strikes, and why.
**Branch:** every unit branches from, and its pull request targets,
**`master`** (`8a95a7a` when this was written).
**Phase:** 3, context. **Documentation, plus one unit of code comments. No
behaviour changes, no order reaches a broker, and no limit, order type, exit
or live-money semantic is touched.**

Every detail the owner did not state is labelled **planner assumption**, and
the owner can override any of them, the way the parent labels a
*parent-session assumption*.

---

## Owner decisions — 2026-12-22 (Q34, Q35)

The planner seat has no `AskUserQuestion` tool, so the main session put
both questions to the owner on 2026-12-22. The owner answered both in one
message: *"Q32 yes release it from the pause, but dont start anything until
step 9 is fully done/I say so. Q35 a. we may need to look at all of the
cutoffs that we manually determined and set better ones trhough backtesting
or validation"*. **"Q32" is read as Q34** (*main-session reading*). Q32 is a
step 9 question that was answered on 2026-12-20, and only Q34 asks about the
pause. Each answer is recorded at the top of its question, and the question
text is kept below it as it was asked.

**Q34: Does this spec release step 10 for implementation?**
- **Answer, 2026-12-22:** *"yes release it from the pause, but dont start
  anything until step 9 is fully done/I say so"*. **Step 10 is released from
  Q20, and every unit, U0–U7, is held** until step 9 is done (its U11 merged
  and the parent's step 9 reading done) or the owner says to start, whichever
  comes first. It is none of the options as worded: the release is (a)'s, the
  timing is (c)'s, and the owner keeps the word to start early.
  - *U6 and U7* still depend on step 9's U11 whatever the owner says, because
    they confirm and close what U11 writes.
  - *CLAUDE.md:* the question said a release would be read as the owner's
    go-ahead for U4's and U6's CLAUDE.md text, as this spec words it. This is
    a release, so it is read that way, taking effect when the hold lifts and
    for nothing else in CLAUDE.md (*main-session reading*; the owner can
    withdraw it before U4 starts).
  - *T1's two waves* stand as the order. If the hold lifts when step 9 is
    done, the waves run back to back.

*As asked (2026-12-22):*

*What Q20 is:* on 2026-09-30 the owner paused Phase 3 at step 5. Steps 5–7
(Q22), 8 (Q27) and 9 (Q30) were released by name. Step 10 is the last step
still paused.

*What the units need:* U0–U5 describe code already merged on `master`, and
can run now. U6 and U7 cannot run until step 9's U11 lands, and U11 needs
weeks of live records (three complete sessions and overnights, the first ten
trading days under the 07:00 launcher, and **the first four Saturdays'
drains**), so U6 and U7 are late January 2027 at the earliest.

*CLAUDE.md:* U4 and U6 edit `CLAUDE.md`. The Phase 2 spec records that a
CLAUDE.md edit *"needs the repo owner's own go-ahead — no agent message
authorizes a CLAUDE.md edit"*. **A release under (a) or (b) is read as that
go-ahead for U4's and U6's CLAUDE.md text as this spec words it**, and for
nothing else in CLAUDE.md.

- **(a) Release all of step 10 now.** U0–U5 start now. U6 and U7 wait on
  step 9's U11 by dependency, and need no second word.
- **(b) Release U0–U5 now; hold U6 and U7** for a second release once step 9
  is done.
- **(c) Hold all of step 10 until step 9 is done**, then release it in one
  piece, as the parent's *"Last, so they describe what was built"* reads
  literally.
- **(d) Hold everything.** Step 10 stays paused under Q20.

*Recommendation:* **(a).**

*Trade-off:*
- **The cost of waiting is stale instructions, not stale prose.** CLAUDE.md
  is what every agent reads first. Today its vendor-surface paragraph says
  the two `alpaca` files *"are the entire vendor surface area"*, while
  `tests/test_hard_rules.py` already guards seven vendor files and a
  transport. PRD §9 still describes an LLM tier as tier 2 and a single
  all-sources demotion, and PRD §10's table is missing eleven events the
  app sends. Under (c) that holds for five weeks or more.
- **The cost of going early is a second look.** Step 9's U11 edits
  neighbouring lines (PRD §7's consensus and social rows, §8.3's social and
  consensus bullets, CLAUDE.md's Layout), so whichever lands second may meet
  a merge conflict. And a fix between now and January could change a fact
  worded now. U7 re-reads every applied item against the tree before it
  closes the step, which bounds that.
- **(b) differs from (a) only by a checkpoint** before U6 and U7, which are
  mechanical: a sweep of what step 9's U11 did not name, and the close.
  It costs one more question for little.

**Q35: How should PRD §9 state the 52% demotion floor's provenance?**
- **Answer, 2026-12-22:** *"Q35 a"*. U2 writes the one clause as worded
  under (a), and nothing in U2 is held on it any longer.
- **The owner added:** *"we may need to look at all of the cutoffs that we
  manually determined and set better ones trhough backtesting or
  validation"*. This is recorded as owner intent, **not scoped here**.
  Step 10 re-derives nothing (*Out of scope*), and no phase has been given
  the work yet. The cutoffs it would cover include the audit's 52%, 66%,
  30- and 100-label and five-session floors and its 250-ticker cap, the
  movers' 1M-share ADV and $5 close, and step 9's 20-labelled-message
  sentiment floor. Each was set by hand or by assumption, not measured. An
  (a) clause that calls 52% a judgement fits the owner's note: re-setting it
  later from data is a refinement, not overturning a measurement.

*As asked (2026-12-22):*

The parent's amendment list says: *"The 52% floor is stated as PRD-given
with no empirical derivation."* The PRD itself calls 52% *"coin-flip
territory"* and gives no derivation. The code labels two of the audit's
other figures as parent-session assumptions (`REPROMOTION_FLOOR` = 100,
`DISCOVERY_TICKER_CAP` = 250).

- **(a) One clause, as the parent wrote:** *"The 52% floor is a set
  threshold, just above a coin flip, not one derived from data."*
- **(b) No provenance.** State the thresholds as rules and nothing more.
- **(c) Provenance for every audit figure:** 52% and 66% as owner-set, the
  30-label and five-session floors as owner decisions (decision 13, Q23b),
  and the 100-label re-promotion floor and the 250-ticker cap as assumptions
  the owner can override.

*Recommendation:* **(a).**

*Trade-off:* (a) tells a reader, and Phase 4, that 52% is a judgement, so
re-deriving it later from audit data is a refinement, not overturning a
measurement. (c) is the most complete, but it turns §9 into a provenance
list, and the specs already carry that. (b) is shortest, and drops the one
caveat the parent asked for. **It gates one clause of U2.** U2 can land
without it and add it when Q35 is answered.

---

## Problem

The parent's *Doc amendments* list was written on 2026-09-23, before any of
steps 1–9 was built. It is 39 items across `PRD.md`, `CLAUDE.md`, one code
docstring, `.env.example` and the Phase 2 spec. Three months of building
have moved it in four ways.

**Some items are already applied.** Step 8's U11 applied the composite and
Market Pulse items. The remainder spec's U7 applied §7's and §8.3's
economic-release items. The Phase 6 data-freshness item was applied with
Q19. PRD §10 already carries the two sentiment transition rows.

**Some items now belong to step 9.** Its spec says it applies its own share
of the parent's list and step 10 does not re-apply it: PRD §7's sector
leaders and consensus row, the social baseline, and consensus as counts.

**Some items' wording no longer matches what was built.** The sector seed
comes from SEC N-PORT filings (Q14), not "the funds' published holdings".
Eligibility needs five sessions as well as 30 labels (R3, Q23b), which the
parent's §9 wording predates. The data-package docstring was half
rewritten: it no longer says "three-tier", but it still calls `rules.py`
"not yet written", and `rules.py` landed the same day. `.env.example` did
gain variables in Phase 3, just not the two the item was about.

**Some things the list never named are now false in the docs.** PRD §10's
table lacks the Cash-session, calendar and manual-audit events, as well as
the operator events the list does name. PRD §8.3's Market Calendar promises
*"exact scheduled times"*, which earnings and dividends do not have, and it
does not mention IPOs (Q15). CLAUDE.md's Layout omits several Phase 3
modules beyond those the list names. Three comments in `api/schemas.py`
still say "until step 6".

So step 10 is not a transcription of the list. It is a ledger: each item
checked against the tree, then applied, confirmed as step 9's, or struck
with a reason. The parent's *Done when* for step 10 says exactly that:
*"every item under* Doc amendments *is applied or struck with a reason."*

**Step 9 is not done.** Its U4 (#70), U8 (#73), U9 (#78) and U10 (#79) are
open and stacked, and its U11 (doc amendments and live records) has not
started. Step 10's items that describe merged code need not wait for it.
Those that close Phase 3 must. *Amended 2026-12-22, later:* the four PRs
merged that evening (#84 landed U9 and U10, `master` `589ca6b`), so only U11
remains. The owner holds all of step 10 until step 9 is done or the owner
says to start (Q34).

---

## Constraints verified against the tree and the specs

No vendor shape is needed. Every item below was checked on 2026-12-22
against `master` at `8a95a7a`, the specs, and the step 9 stack at
`origin/feat/step9-u10-sector-panel`.

**Step 9's state** (`gh pr list`, 2026-12-22): merged are U0 (#67), U1 (#63),
U2 (#65), U3 (#66), U5 (#68), U6 (#69), U7 (#64), U12 (#62, with #80 recording
the first 07:00 launch). Open and stacked: U4 #70 (base `master`), then U8
#73, U9 #78 and U10 #79. `git merge-tree` reports the top of the stack
merging into `master` cleanly, and the three-dot diff shows the stack touches
neither the parent spec nor the remainder spec. The stack adds a CLAUDE.md
paragraph (*"Run one app process at a time"*, after the entry points). That
is step 9's, in a region step 10 does not edit. *Amended 2026-12-22, later
(`gh pr list`):* #70, #73, #78 and #79 all merged that evening, the last two
through #84 (`master` `589ca6b`). Step 9's only unfinished unit is U11.
Nothing above was re-checked against `589ca6b`. U7 re-reads every applied
row against the tree of its day anyway.

**Step 9's own doc share** (its *Doc amendments*, identical on `master` and
on the stack): PRD §7's Analyst consensus and Social attention rows; PRD
§8.3's Social Attention and Top rated by sector bullets; CLAUDE.md's Layout
for `providers/stocktwits.py`, `data/news/social.py`,
`data/news/social_store.py` and `data/consensus.py`; one "Where frontend
logic lives" line; and the parent's StockTwits constraints, decision 10,
*Feeds and budgets*, *Database* and *Frontend* notes. **It leaves the
CLAUDE.md vendor-surface paragraph to step 10 by name** (its *Doc
amendments* and *Out of scope*).

**Notifications** (`corollary/api/schemas.py` `NotificationEvent`, the
routing migrations `0006`, `0008`, `0011`, `0014`, `0015`, `0016`, `0018`,
`web/src/lib/notifications.ts` `SEVERITY`, `web/src/lib/types.ts` labels):
22 events. PRD §10's table lists 11. The 11 missing, each with its Settings
label, default routes and severity, are in U3. `routes/notifications.py`'s
read and dismiss routes import nothing from `api/operator.py`, so neither
notifies.

**The self-audit** (`corollary/data/news/audit.py`): `DEMOTE_BELOW_PCT` 52,
`REPROMOTE_AT_PCT` 66, `DEMOTION_FLOOR` 30, `REPROMOTION_FLOOR` 100,
`MIN_ELIGIBLE_SESSIONS` 5, `TRAILING_WINDOW` 28 calendar days,
`DISCOVERY_TICKER_CAP` 250, `BENCHMARK_SYMBOL` SPY, windows of 60 and 390
regular-session minutes. `MARKET` and SPY labels grade raw. An exact-zero
excess is incorrect. Neutral is excluded and counted. `settings.ts` mirrors
52, 66, 30 and 100 for display, pinned by
`tests/api/test_schema_contract.py::test_sentiment_thresholds_match_the_engine`.
Its comment says the status is the server's and nothing client-side decides
it. `SentimentAuditPanel.tsx` shows the rule paragraph, both thresholds and
the dead band, re-promotion progress, the watch/discovery split, the last
run and voided runs.

**News** (`api/routes/news.py`, `data/news/{watchlist,tradeability,signals,pollers}.py`,
`web/src/pages/News.tsx`): scope `watch` (the default) is the watch universe
plus `MARKET`, and `all` is everything. The watch universe is the Markets
universe, open-position underlyings, the sector leaders, manual watches and
`MARKET`. Manual watches are capped at 34 (Q13). Tradeability is a 1,000,000
share 20-session ADV and a $5 close, on daily bars from the historical feed.
`has_options` is required, along with a standard contract and no adjusted
root, and one completed session is enough (Q10). The watch tier is Finnhub
`/company-news`. The discovery tier is Alpaca, Finnhub market news and
Massive.

**Calendar** (`data/calendar_finnhub.py`, `calendar_dividends.py`,
`data/seeds/`, `web/src/lib/calendar.ts`): an earnings `hour` is a session
(`bmo`/`amc`/`dmh`), and no instant is composed from it. Dividends come from
Alpaca corporate actions, date-only, with ex-dates up to 90 days ahead. IPOs
come from Finnhub as an `ipo` kind (Q15, built). The economic release
times are a committed table (`econ_release_times.csv`).

**Vendor files** (`corollary/data/providers/`): `alpaca.py`, `finnhub.py`,
`fred.py`, `massive.py`, `sec.py`, `openfigi.py`, `stocktwits.py` (step 9 U1,
merged), plus the interfaces `interface.py` and `fundamentals.py`.
`tests/test_hard_rules.py` `VENDOR_PACKAGES` is `engine/execution/`,
`data/providers/` and `sockets.py`. No write verb is allowed on it, with
**two** exemptions: `self._connection.send(...)` in `sockets.py`, which
writes websocket frames held to an action allowlist, and OpenFIGI's one
mapping POST to one URL. *(Corrected 2026-12-22 after PR #87's review,
which found the draft named only OpenFIGI's.)* `engine/notify.py` imports `httpx`
for Discord, outside the vendor surface.

**Stale code comments** (grep for pending-step wording under `corollary/`):
`data/news/__init__.py` line 4 (*"``rules.py``, not yet written"*; `rules.py`
was added in `400aff1` on 2026-10-10); `api/schemas.py` ~390 (*"No emitter
until step 6's transition unit lands"*; the audit runner emits through
`scheduler.py`); `api/schemas.py` ~1699 and ~1792 (*"``unaudited`` for both
sources until step 6"*).

**The gate on a docs-only diff** (`scripts/gate.py` docstring and
`parts_for`): `docs/`, `.claude/` and top-level Markdown put nothing in
scope. The gate prints *"nothing in scope"*, exits 0 and writes no receipt.
(True when written. Since 2026-12-25 they are a part of their own, `docs`:
the leaked-credential sweep and the other `whole_tree` tests, 20 to 40 s,
with a receipt.)
`corollary/` paths bring in the backend part: the two-lane suite, mypy, and
the rules lint over the whole tree. No test reads `PRD.md` or `CLAUDE.md`.

**The orchestrator's rules** (`.claude/agents/corollary-orchestrator.md`):
engine-dev takes anything under `corollary/` and web-dev anything under
`web/`. The simplifier is skipped *"for docs-only or config-only steps"*.
Every new PR gets a `pr-reviewer` pass (#52).

---

## Not verified

1. **`/index/constituents` is premium by Finnhub's OpenAPI flag only.** Step
   0's 403s covered `/calendar/economic`, `/etf/holdings`, `/stock/dividend`
   and `/stock/dividend2`. `/news-sentiment` was found paywalled on
   2026-09-11. Nothing ever called `/index/constituents`. *Changes:* U1's
   PRD note says "flagged" for that one, not "confirmed". No probe is
   planned, because nothing uses it.
2. **What step 9's U11 will actually write.** Its wording may change after
   its live record (for example S5's timing table), and its Layout list may
   or may not grow to cover `api/social.py`, `api/consensus.py`,
   `data/consensus_store.py` and `data/news/social_walk.py`. *Changes:*
   U6 confirms what landed rather than assuming, and adds only what is
   still missing.
3. **Merge adjacency with step 9's U11.** Both edit PRD §7's table and §8.3,
   two rows and two bullets apart, and CLAUDE.md's Layout block. Whether git
   merges them cleanly depends on the final hunks. *Changes:* whichever
   lands second runs `git merge-tree` first and rebases if needed. Nothing
   is lost either way.
4. **The running app was not looked at.** Every claim here is checked
   against source and tests, not a live screen. *Changes:* each docs unit's
   reviewer checks each sentence against the files the unit cites.
5. **Whether the owner wants Phase 3 marked complete in PRD §11.** Phase 1
   reads *"Complete."*, and Phase 2 carries no marker. *Planner assumption*
   in U7 (decision T8). *Amended 2026-12-22:* PR #86 gives Phase 2 its
   marker, so once it merges Phase 3's would follow the form both earlier
   phases carry.

---

## Decisions

### T1. Two waves: what describes merged code now, what closes Phase 3 after step 9

*Amended 2026-12-22 (Q34):* the owner released step 10 and held every unit
until step 9 is done or the owner says to start. The two waves stay the
order. Wave one waits on the hold rather than on step 9 itself, and if the
hold lifts when step 9 is done, the waves run back to back. *As written:*
Pending Q34 (recommended (a)). U0–U5 apply every item whose subject is
merged on `master` today. U6 and U7 wait on step 9's U11: U6 sweeps what
U11 leaves, and U7 closes the step. An item whose subject is step 9 code
still on the stack (`social_walk.py`, the consensus store and route) is in
U6, never worded ahead of its merge.

*Rejected:* **everything at the end** (Q34 (c)). It matches the parent's
"last" literally, but the parent's own rule is *"to land with the step that
makes them true"*. For steps 1–7 that was months ago, and CLAUDE.md is read
by every dispatch. *Rejected:* **wording step 9's open PRs now.** The stack
has changed under review three times (2026-12-21's owner decisions), and a
sentence about code that has not merged is a guess.

### T2. Each unit marks its items in the parent's list, in the same commit

The parent's rule is that a step's status changes in the same commit as the
thing it describes. So each docs unit adds a dated italic note to every
parent item it applies or strikes, the way step 8's U11 did on its own list.
For example: *(Applied 2026-12-NN by step 10, U1.)* or *(Struck 2026-12-NN by
step 10, U0: reason.)* Each unit also marks the ledger row below.

**The one exception is U5**, which marks only this spec's ledger. It is a
code unit that can run beside the docs units, and keeping it out of the
parent spec avoids two writers on one file. U7 copies its mark to the
parent's list.

*Rejected:* **one marking pass at the end**, which breaks the
same-commit rule. *Rejected:* **marking only this spec's ledger.** The
parent's *Done when* is judged on the parent's list.

### T3. Step 9's items are confirmed, never re-applied

Three parent items are step 9's (ledger L2, L8, L10). Step 10 does nothing
to them but confirm, in U6, that U11 applied them, and mark the parent's
list where U11 did not. If U11 applied one with different wording, step 10
keeps U11's wording. Step 9 wrote it against the code it built.

*Rejected:* **re-wording step 9's text to match the parent's 2026-09-23
wording.** The parent's wording predates S1–S15.

### T4. PRD changes are dated amendments, with superseded text struck where it would mislead

PRD §7 has a dated note in the row's cell (as its Economic row has). §8.3
and §8.5 have a dated sub-bullet under the bullet. §8.2 has *"Amended
2026-09-10:"* inline. Step 10 follows the same forms:
- a dated note in a §7 cell, or a new row where none exists (dividends);
- a dated sub-bullet in §8.3 and §8.7;
- a dated block in §9, with the superseded tier line and the superseded
  demotion sentence struck through with `~~`, because an unstruck *"2.
  LLM"* above a block saying the LLM tier is Phase 4's is a contradiction;
- new rows plus one dated paragraph in §10;
- a new carried-forward paragraph in §11, in the form of the two already
  there.

*Rejected:* **rewriting sections in place**, which loses the record of what
was claimed and when. That record is why §9's provider-tier history is
still on the page. *Rejected:* **notes only, no strikes**, which leaves
§9 asserting two contradictory tier lists.

### T5. Items the list missed are taken when they are Phase 3 facts the docs now contradict

*Planner assumption.* Six found items (F1–F6) are added to the ledger. Each
is a sentence a Phase 3 step made false, or a Phase 3 module the docs omit,
of the same kind as a listed item and in a section a unit already edits:
- **F1:** §8.3's calendar, its *"exact scheduled times"* and its missing
  IPOs (Q15);
- **F2:** four more §10 rows, `sentiment_audit_requested`,
  `calendar_changed` and the two Cash-session events;
- **F3:** §11's Phase 4 carry of Q24a and decision 13's `unaudited`
  question;
- **F4:** three stale `schemas.py` comments;
- **F5:** further Phase 3 modules in CLAUDE.md's Layout (`api/operator.py`,
  `pricing/rates.py`, `econ_*.py`, `sec.py`, `openfigi.py`);
- **F6:** U6's sweep of step 9 modules that U11 leaves unnamed.

*Rejected:* **the list's letter only.** That leaves PRD §10's table wrong
by four rows the code sends today, in the same edit that fixes seven.
*Rejected:* **a full doc audit.** Staleness that is not Phase 3's goes in
the report, not here. Examples are PRD's *"Draft — pre-implementation"*
header, CLAUDE.md's missing `engine/cash_session.py` and `logpreflight.py`,
and Phase 2's missing completion marker. *(PR #86, opened 2026-12-22 at
the owner's request, fixes all three outside step 10. Until it merges they
stay stale on `master`.)*

### T6. The vendor-surface paragraph names the surface the guard walks

The parent asked that the paragraph name `massive.py`, `stocktwits.py` and
`fred.py` *"with the same one-file-per-vendor rule"*. As built there are
three more: `sec.py` (Q14), `openfigi.py` (Q17/Q21) and `finnhub.py` (Phase
2, which grew five Phase 3 reads). The guard in `tests/test_hard_rules.py`
also walks `engine/execution/` and `sockets.py`. So the paragraph names all
seven vendor files, says what each is for, names `VENDOR_PACKAGES` as the
surface, states the guard's two exemptions (the websocket frame `send` in
`sockets.py` and OpenFIGI's one POST), and says Discord
(`engine/notify.py`) is a notification channel outside the surface. It keeps
the `alpaca`-import sentence unchanged.

*Rejected:* **the parent's three names.** The paragraph would still be
false the day it lands. *Rejected:* **dropping the per-file list for a
pointer to the test**, which loses what each file is for, the thing an
agent needs when deciding where a new call goes.

### T7. Code comments are one unit, gated; docs units carry no code

U5 holds every comment edit (L36, F4) and goes through the backend gate.
The docs units touch no path that would bring a gate part into scope.

*Rejected:* **folding the docstring into a docs unit.** It would drag a
docs PR through the three-minute suite and onto the engine-dev seat, for
four comment lines.

### T8. PRD §11's Phase 3 criterion and status land last

U7 adds Phase 3's done-criterion to §11, from the parent's *Done when*. It
adds *"Complete."* and the date only if every step 1–9 reads done in the
parent. *Planner assumption:* the marker follows Phase 1's form, even
though Phase 2 has none. Phase 2's gap is reported, not fixed here. The
owner can strike the marker and keep the criterion. *Amended 2026-12-22:*
PR #86 gives Phase 2 its marker, so once it merges both earlier phases
carry one. U7 also brings PRD's own header *Status* and *Last updated*
lines up to date when it marks Phase 3: #86 sets them to "Phase 3 in
progress", and if #86 has not merged when U7 runs, U7 replaces the old
"Draft — pre-implementation" lines instead.

*Rejected:* **adding the criterion now.** It is a definition, but it names
both of step 9's panels being real, which today they are not.

### T9. Who writes each unit, and which gates apply

*Planner assumption; the orchestrator's definition does not name a seat for
docs-only work.*
- **Docs-only units (U0–U4, U6, U7):**
  - The main session writes them directly, as it did for step 8's U11 (#60)
    and step 9's U12 record (#80). Neither engine-dev nor web-dev is
    dispatched.
  - No simplifier (the orchestrator skips it for docs-only steps).
  - `scripts/gate.py` runs its `docs` part, 20 to 40 s, and writes a
    receipt. (Until 2026-12-25 it reported nothing in scope.)
  - The PR gets the standing `pr-reviewer` pass at a **low** floor,
    instructed to check every changed sentence against the files the unit
    cites.
  - **U4 also gets the rules auditor**, because it rewrites the paragraph
    that states rule 3's vendor boundary. The auditor checks the new
    wording against `VENDOR_PACKAGES`, both exemptions (the websocket `send`
    and OpenFIGI's POST) and
    `scripts/rules_lint.py`.
- **U5 (comments under `corollary/`):** engine-dev at its default effort,
  scoped to comments only. Skip the simplifier, because a comment-only
  diff is docs in substance. The backend gate (full suite, mypy and rules
  lint) runs because the paths require it, and `pr-reviewer` runs at a low
  floor. No escalation: nothing computes.

**U0–U3 may share one PR** (`PRD.md` plus the parent spec). U4 and U5 each
get their own, because each has its own gate and U4 needs the auditor.

*Rejected:* **engine-dev for PRD and CLAUDE.md.** That seat is sized and
priced for engine code, and its tests-first loop has nothing to test here.

---

## Design: the item ledger

Each row is one bullet or sub-bullet of the parent's *Doc amendments*, in
its order, then the two named deferrals and the found items.

Categories:
- **A** already applied, where;
- **S9** step 9's, confirmed in U6;
- **N** step 10's, applicable now;
- **W** step 10's, waiting on step 9;
- **X** struck, with the reason.

| # | Parent item | Cat. | Evidence and reason | Unit |
|---|---|---|---|---|
| L1 | §7 economic calendar: FRED dates, hand-kept time table, prior and actual from FRED, no consensus | **N** (residual) | Dates, first print and *"consensus not available"* were applied 2026-11-16 by the remainder's U7 (§7 row). **The hand-kept time table is not stated** | U1; applied 2026-12-23 |
| L2 | §7 sector leaders plural, top five by fund weight, from a seed (*since Q14, N-PORT*) | **S9** | Step 9's §7 Analyst consensus row: *"top five holdings of each SPDR sector ETF by weight, from the SEC N-PORT seed, rolled up weighted by fund weight"*. The parent's own wording, *"the funds' published holdings"*, is superseded by Q14 | U6 confirms; marked 2026-12-23 (U0) |
| L3 | §7 note: Finnhub's premium endpoints, flagged 2026-09-23, confirmed in step 0 | **N** | Absent from PRD. Four of the six were confirmed by step 0's 403s; `/news-sentiment` was found paywalled 2026-09-11; `/index/constituents` is flagged only (*Not verified* 1) | U1; applied 2026-12-23 |
| L4 | §7 dividends from Alpaca corporate actions (or removed per step 0) | **N** | Built (`calendar_dividends.py`, step 7). The "or removed" branch is moot. §7 has no dividends row | U1; applied 2026-12-23 |
| L5 | §7 News sentiment row: rules and Massive, LLM from Phase 4 | **N** | The row still reads *"Rules → LLM"* | U1; applied 2026-12-23 |
| L6 | §7 News row, two tiers, no scraping | **N** | Built (decision 21, `pollers.py`). The row still reads *"Alpaca news feed + Finnhub"* | U1; applied 2026-12-23 |
| L7 | §8.3 composite's proxies, daily cadence, *"N of 7"* | **A** | Step 8 U11, 2026-12-11, the dated §8.3 sub-bullets | none; already noted, checked 2026-12-23 (U0) |
| L8 | §8.3 social baseline over 30 sessions | **S9** | Step 9's §8.3 Social Attention amendment (30 complete sessions, found within 45) | U6 confirms; marked 2026-12-23 (U0) |
| L9 | §8.3 earnings carry a session, not a time | **N** | Built (`EarningsSession`, `calendar.ts` *"Before open"*). Merged with F1 | U1; applied 2026-12-23 |
| L10 | §8.3 consensus as counts | **S9** | Step 9's §8.3 Top rated amendment (*"Counts are shown with derived shares"*) | U6 confirms; marked 2026-12-23 (U0) |
| L11 | §8.3 economic releases show no consensus | **A** | Remainder U7, 2026-11-16 (§8.3's first-print sub-bullet: *"Consensus is not available."*) | none; marked 2026-12-23 (U0) |
| L12 | §8.3 Live feed defaults to the watch list plus `MARKET`, with an *everything* scope | **N** | Built (`News.tsx` `useState<NewsScope>('watch')`; `routes/news.py`) | U1; applied 2026-12-23 |
| L13 | §8.3 new *Movers in the news* bullet | **N** | Built (decision 21, Q10–Q13; `signals.py`, `tradeability.py`, `/api/news/movers`) | U1; applied 2026-12-23 |
| L14 | §8.3 social attention and consensus stay on their own sets | **N** | True on `master`: S1's social set and S9's 55 leaders exclude movers and manual watches. Worded inside the Movers bullet | U1; applied 2026-12-23 |
| L15 | §8.5 VIX is the last close | **A** | Step 8 U11, 2026-12-11 (§8.5's dated sub-bullet) | none; already noted, checked 2026-12-23 (U0) |
| L16 | §8.7 the readout carries samples, eligibility, both thresholds, the dead band, re-promotion progress | **N** | Built (`SentimentAuditPanel.tsx`; R9's sessions and voided runs) | U2; applied 2026-12-23 |
| L17 | §9 vendor tier reinstated, from Massive | **N** | Built (`vendor.py`, decision 17) | U2; applied 2026-12-23 |
| L18 | §9 LLM tier to Phase 4; Phase 3's `Unclassified` is decision 4's | **N** | Decision 18; no LLM code under `corollary/engine/llm/` (stub) | U2; applied 2026-12-23 |
| L19 | §9 independent labelling and grading; rules-first display | **N** | Decision 4, built | U2; applied 2026-12-23 |
| L20 | §9 sign against the return in excess of SPY; neutral excluded and counted | **N** | `audit.py` (`BENCHMARK_SYMBOL`, `_is_correct`). Adds the `MARKET`/SPY raw-grade and exact-zero rules | U2; applied 2026-12-23 |
| L21 | §9 per-source demotion, 52/66 hysteresis, automatic re-promotion; *"the 52% floor stated as PRD-given"* | **N** | `audit.py` constants. **Must add R3's five-session floor** (Q23b), which postdates the parent's wording. The provenance clause is **Q35 (a)**, answered 2026-12-22 | U2; applied 2026-12-23 |
| L22 | §9 no backfill; the audit starts empty | **N** | Q7 | U2; applied 2026-12-23 |
| L23 | §9 what is graded: watch uncapped, at most 250 discovery tickers a run, split shown, combined figure acts | **N** | `DISCOVERY_TICKER_CAP`; the panel's split | U2; applied 2026-12-23 |
| L24 | §10 `Watch list changed` (bell off, Discord on, info) | **N** | Built (`watchlist_changed`, migration 0008). Settings labels it *"News watchlist changed"*; the PRD row uses the label on screen | U3; applied 2026-12-23 |
| L25 | §10 the two sentiment transition rows | **A** | Already in PRD §10's table, with their severity paragraph | none; marked 2026-12-23 (U0) |
| L26 | §10 the five operator rows (decision 20) | **N** | Built (`api/operator.py`, migration 0006) | U3; applied 2026-12-23 |
| L27 | §10 bell reads and dismissals never notify | **N** | `routes/notifications.py` imports nothing from `operator.py` | U3; applied 2026-12-23 |
| L28 | §10 `SPDR seed amended` (Q18) | **N** | Built (migration 0011) | U3; applied 2026-12-23 |
| L29 | §11 Phase 3's done-criterion | **W** | Names both step 9 panels as real | U7 |
| L30 | §11 Phase 4: the LLM tier; the scanner reads the demotion flag once per scan | **N** | Decisions 13 and 18. Merged with F3 | U2; applied 2026-12-23 |
| L31 | §11 Phase 6: rule 9's data-freshness signal | **A** | Applied 2026-09-30 with Q19 (PRD §11, Phase 6's third paragraph) | none; already noted, checked 2026-12-23 (U0) |
| L32 | CLAUDE.md, market data: discovery's ADV filter is the first `min_avg_volume` consumer, on `ALPACA_STOCK_FEED_HISTORICAL` | **N** | `tradeability.py` docstring and `adv_daily_bars` | U4; applied 2026-12-23 |
| L33 | CLAUDE.md, Layout: `data/news/`, `data/macro/`, `data/seeds/`, `data/calendar.py`, `engine/notify.py`, the scheduler not a stub, new routes | **N** (residual) | `data/news/` is already listed. `data/macro/` was applied by step 8's U11. The scheduler already carries no *(stub)* marker. **Missing:** `data/seeds/`, the calendar modules, `engine/notify.py`, and the routes `calendar`, `news`, `notifications`, `sentiment`. Merged with F5 | U4; applied 2026-12-23 |
| L34 | CLAUDE.md, the vendor-surface paragraph names the Phase 3 vendor files | **N** | All seven vendor files are on `master` (`stocktwits.py` via #63). Deferred to step 10 by name by the step 9 spec. See T6 | U4; applied 2026-12-23 |
| L35 | CLAUDE.md, the `settings.ts` entry: demotion is server state; the 66% bar | **N** | `settings.ts` lines ~300–330 and the schema-contract pin | U4; applied 2026-12-23 |
| L36 | `data/news/__init__.py` docstring: *rules and vendor, LLM in Phase 4* | **N** (residual) | Rewritten 2026-10-10 (`c03b4d2`), but it calls `rules.py` *"not yet written"*, and `rules.py` landed the same day (`400aff1`) | U5; applied 2026-12-23 |
| L37 | `.env.example`: nothing added (no StockTwits key, no sentiment-model variable) | **X** | **Struck as worded:** Phase 3 did add `SEC_USER_AGENT` (`c7aa382`, Q14) and `OPENFIGI_API_KEY` (`bb4b099`, Q17/Q21). **Its substance holds, checked 2026-12-22:** no StockTwits variable and no sentiment-model variable. Nothing to apply | U0 marks; struck 2026-12-23 |
| L38 | Phase 2 spec carried item: `SentimentTier` closed by decision 17 | **N** | Closed in code 2026-10-10 (`80775f6`: `'rules' \| 'vendor'`, no `'provider'` in fixtures or tests). The Phase 2 spec's paragraph has no closure note | U2; applied 2026-12-23 |
| L39 | Phase 2 spec carried item: Research/`isHalted` closed by decision 16 | **A** | Step 8 U10, 2026-11-17 (the Phase 2 spec's *Closed 2026-11-17* note) | none; already noted, checked 2026-12-23 (U0) |
| F1 | *(found)* §8.3 Market Calendar: *"exact scheduled times"* and the missing IPOs | **N** | Earnings carry a session, dividends and BoE/BoJ rows are dated (Q23d), and IPOs are built (Q15) | U1; applied 2026-12-23 |
| F2 | *(found)* §10: `sentiment_audit_requested`, `calendar_changed`, `cash_session_confirmed`, `cash_session_ended` | **N** | Built (migrations 0014, 0015, 0016; `operator.py`) | U3; applied 2026-12-23 |
| F3 | *(found)* §11 Phase 4: tradeability verdicts read for today only (Q24a), and the `unaudited` case (decision 13) | **N** | Remainder Q24a's *"Carried to Phase 4"*; the parent's *Out of scope* | U2; applied 2026-12-23 |
| F4 | *(found)* `api/schemas.py`: three "until step 6" comments | **N** | Step 6 is done; the audit runner emits | U5; applied 2026-12-23 |
| F5 | *(found)* CLAUDE.md Layout: `api/operator.py`, `pricing/rates.py`, `data/econ_*.py`, `providers/{fred,massive,sec,openfigi}.py` | **N** | All on `master`, all Phase 3 | U4; applied 2026-12-23 |
| F6 | *(found)* CLAUDE.md Layout: step 9 modules U11 does not name (`api/social.py`, `api/consensus.py`, `data/consensus_store.py`, `data/news/social_walk.py`) | **W** | `api/social.py` is merged; the rest are on #70, #73 and #78 | U6 |
| F7 | *(found 2026-12-23, U4's run)* CLAUDE.md's broker paragraph: `sockets.py`'s transport *"lives outside the surface"* | **N** | U4's vendor paragraph puts `sockets.py` on the surface (`VENDOR_PACKAGES`). What it lives outside is the two Alpaca files | Follow-up; applied 2026-12-23 |
| F8 | *(found 2026-12-23, #92's description)* `web/src/lib/types.ts`, `NewsItem.sourceStatus`: *"`unaudited` until step 6's audit runs"*; the same in `News.test.tsx`'s comment (#93's review) | **N** | Step 6 is done. A run moves a source, and `audit_void.py` can put it back to `unaudited` | Follow-up; applied 2026-12-23 |
| F9 | *(found 2026-12-23, U3's run)* PRD §10: a stop loss is *"`caution`"*, and the others *"`error`"* | **N** | Pre-dates Phase 3, but it sits in §10, the section U3 edited. The severities are `critical`, `warning` and `info` (`NotificationSeverity`); `stop_loss_hit` is `warning` (`notifications.ts`). `error` and `caution` are the colours the bell renders them in | Follow-up; applied 2026-12-23 |
| F10 | *(found 2026-12-23, #92's review)* PRD §10: only *"the weekly audit run"* sends the transitions; `schemas.py`'s two *"until an audit run makes the source eligible"*; *"the weekly audit run"* as the only writer of a status, three times in `db/models.py` and once in `db/seed.py` (#93's review) | **N** | Both triggers emit through `_audit_notice_sink` (U5's finding). *Eligible* is a sample-size condition (PRD §8.7, §9), not something a run does, and a void undoes the move. A void also writes a status and its `audit_log` row (`audit_void.py`, R4). Migration 0014's docstring is left as the record of its day | Follow-up; applied 2026-12-23 |

**Counts, over the parent's 39 items:** 6 already applied (A), 3 step 9's
(S9), 28 applicable now (N), 1 waiting on step 9 (W), and 1 struck (X).
The found items add 5 applicable now and 1 waiting. *Added 2026-12-23:*
F7–F10, found by U3's and U4's runs and #92's review, add 4 more, applied
the same day by the owner's word (see *Follow-up* in the Order of work).

---

## Design: the wording to apply

Each block below is the text a unit writes, checked against the code on
2026-12-22. `<date>` is the day the unit lands. A unit re-checks its block
against the tree before applying it. If a fact moved, it words the fact as
built and says so in its PR.

### U1: PRD §7 and §8.3

**§7, News row.** The source column becomes *"**Alpaca news feed** +
**Finnhub** + **Massive**"*. Append to the notes cell:

> **Amended <date> (Phase 3, decision 21, Q9):** two tiers into one store.
> *Watch tier:* Finnhub `/company-news`, one symbol per request, for the
> watch universe: the Markets names, open-position underlyings, the sector
> leaders and manual watches. *Discovery tier:* Alpaca news untickered (all
> Benzinga), Finnhub market news, and Massive news untickered. Every article
> is ticker-tagged and deduplicated across vendors, with each copy's
> provenance kept. The market-wide sweep is the vendors' own feeds. Nothing
> scrapes a publisher's site, and a source the feeds miss is a vendor
> decision (Benzinga Pro, or Marketaux, already deferred below).

**§7, News sentiment row.** Source becomes *"**Rules** + **Massive**
(vendor); LLM tier from Phase 4"*. Append:

> **Amended <date> (Phase 3, decisions 4, 17, 18):** Massive's per-ticker
> `insights[]` label is the vendor tier, on the free key. The LLM tier is
> Phase 4's.

**§7, Economic + earnings calendar row.** Append one sentence to the
2026-11-16 amendment:

> Release **times** come from a hand-kept per-release table
> (`econ_release_times.csv`), since FRED publishes dates, not times.

**§7, a new Dividends row**, after the calendar row:

> | Dividends | **Alpaca** corporate actions | Added <date> (Phase 3,
> decision 7): announced cash dividends by ex-date, up to 90 days ahead,
> date-only. Finnhub's dividends endpoints are premium |

**§7, a paragraph after the table**, before *"Provider abstraction is
mandatory"*:

> **Finnhub's free key, checked 2026-09-23 and 2026-09-24 (Phase 3
> design).** Finnhub's own OpenAPI document flags as premium the economic
> calendar, ETF holdings, both dividends endpoints, index constituents and
> `/news-sentiment`. The economic calendar, ETF holdings and both dividends
> endpoints answered this project's key with a JSON 403 on 2026-09-24, and
> `/news-sentiment` answered a 502 on 2026-09-11 (§9). Index constituents
> is known from the flag alone. The free key carries what Phase 3 uses:
> company and market news, the earnings and IPO calendars, recommendation
> trends and company profiles.

**§8.3, Live feed: a dated sub-bullet.**

> **Amended <date> (Phase 3, decision 21).** The feed opens on the **watch
> list**, meaning the watch universe plus `MARKET`, with an **Everything**
> scope beside it. An item no source labelled reads `Unclassified` (§9),
> and that is most rows.

**§8.3, a new bullet after Live feed.**

> - **Movers in the news** (added <date>, Phase 3 decision 21, Q9–Q13).
>   Off-watch-list tickers carrying a high-signal rules event or a
>   directional Massive label. The list is filtered to names with standard
>   listed options and no adjusted root, at least 1,000,000 shares of
>   20-session average daily volume on the historical SIP feed, and a last
>   close of at least $5. A recent IPO qualifies from its first completed
>   session once its options list.
>   - Each row gives its reason and its articles, plus a one-click
>     **Watch**, which is audit-logged and notifies (§10). Manual watches
>     are capped at 34.
>   - The panel surfaces and never triggers. It carries no price move,
>     nothing joins the watch list automatically, and nothing on it is an
>     input to anything.
>   - Social attention and analyst consensus are not extended to movers or
>     manual watches. Each keeps its own set.

**§8.3, Market Calendar: a dated sub-bullet (L9 and F1).**

> **Amended <date> (Phase 3, decisions 7–9, Q15).**
> - Earnings carry a **session** (before the open, after the close, or
>   during market hours) when Finnhub supplies one, and most rows have
>   none. No time is ever composed from it.
> - Dividends are Alpaca's announced cash dividends on their ex-date, with
>   no time.
> - Central-bank decisions come from a committed seed per year, with a
>   time where the bank publishes one.
> - Economic releases are at the hand-kept table's times (§7).
> - Upcoming IPOs from Finnhub are listed daily. An IPO reaches Movers only
>   through Movers' own checks, never from its calendar row.
> - Manual entries are audit-logged and notify (§10).
>
> *"Exact scheduled times"* holds where a time is published. Earnings and
> dividends are dated, not timed.

### U2: PRD §8.7, §9, §11's Phase 4 carry, and the Phase 2 spec note

**§8.7, Sentiment accuracy readout: a dated sub-bullet.**

> **Amended <date> (Phase 3, decision 13, R3, R9).** For each source, the
> readout shows:
> - its status: `unaudited`, `active` or `demoted`;
> - graded counts and accuracy per window, with the watch/discovery split;
> - how many more labels and sessions it needs to be eligible;
> - both thresholds and the dead band between them;
> - a demoted source's re-promotion progress;
> - the last run, and any voided run.
>
> The status is the audit's. The page derives nothing that could disagree
> with it, and there is no manual control.

**§9, the tier list.** Strike item 2 (`~~2. **LLM** — batched (20
headlines per call), cached by article ID.~~`). Then a dated block directly
after the list:

> **Amended <date> (Phase 3, decisions 4, 12, 13, 17, 18; remainder R3).**
> As built, Phase 3 has two sources, and neither is an LLM.
> - **Rules**, as above.
> - **Vendor: Massive**, reinstated. This is the *bought for $0* case below.
>   Its per-ticker `insights[]` label is published as shipped, with its
>   reasoning. `mixed` is not a label.
> - **The LLM tier moves to Phase 4**, with the confidence gating below.
>   Until then, `Unclassified` means no source labelled the item for that
>   ticker. A Massive `neutral` is a label and reads Neutral.
>
> Every source labels every headline it can reach, independently. The
> feed displays one label, by precedence rules then vendor, and each
> source is graded on its own.

**§9, Self-auditing.** Strike *"automatically demotes news sentiment from a
scanner input to display-only"* and *"and per tier"*. Then add a dated
block:

> **Amended <date> (Phase 3, decisions 12 and 13; remainder R3, Q23b).**
> - **Scoring.** A directional label is correct when its sign matches the
>   ticker's return in excess of SPY's over the window. The windows are
>   one hour and one full session (390 minutes) of regular-session time,
>   from the story's earliest publication stamp across its copies.
>   `MARKET` and SPY labels grade raw. An exact zero is incorrect. Neutral
>   labels are excluded from accuracy, and counted.
> - **No backfill.** The audit started empty and grades forward.
> - **What is graded.** Every label on the watch universe, uncapped, plus
>   at most 250 tradeable discovery tickers a run. Discovery labels count
>   toward the floors. Settings shows the watch/discovery split, and
>   transitions act on the combined figure.
> - **Demotion is per source, with hysteresis, and re-promotion is
>   automatic.**
>   - *Eligible:* each window holds at least 30 graded directional labels,
>     spanning at least five sessions, over the trailing 28 calendar days.
>   - *Promoted or demoted:* an `unaudited` source becomes `active` at 52%
>     or better in both windows. Below 52% in either window demotes it.
>   - *Re-promoted:* a demoted source is re-promoted at 66% or better in
>     both windows, with at least 100 graded labels spanning five sessions
>     in each since the demotion.
>   - *Dead band:* between 52% and 66% a source keeps its status.
>   - The 52% floor is a set threshold, just above a coin flip, not one
>     derived from data.
> - **Notification and control.** A demotion or re-promotion notifies
>   (§10). Only the audit changes a status, or a void by script (§10).
>   There is no manual control.
> - **Effect.** A demoted source is withdrawn from what the scanner may
>   read (Phase 4) and stays on display.

The sub-bullet after *Dead band* is Q35's clause. The owner answered (a) on
2026-12-22, so it is written as worded above. *(As drafted, it carried a
`[Q35 (a)]` marker, to be omitted under (b) or extended under (c).)*

**§11, a new paragraph under Phase 4**, after the two Phase 2 carries (L30
and F3):

> **Carried forward from Phase 3: what the scanner owes the sentiment
> audit.**
> - The LLM sentiment tier is built here, with §9's confidence gating, as a
>   third source graded like the other two (Phase 3 decision 18).
> - The scanner reads each source's audit status once per scan and never
>   uses a `demoted` source's labels. This phase decides what an
>   `unaudited` source means to it (decision 13).
> - It reads a tradeability verdict only for today's session, never a
>   backfilled older one as current (remainder spec, Q24a).

**Phase 2 spec, the `SentimentTier` follow-up paragraph** (~line 2044). A
dated note at its end:

> *Closed 2026-10-10* by Phase 3 decision 17 (`80775f6`). `SentimentTier`
> is `'rules' | 'vendor'`, `'provider'` is gone from the fixtures and the
> tests, and an unlabelled item carries no tier. Recorded <date> by Phase 3
> step 10.

### U3: PRD §10

Eleven rows appended to the table. Labels are Settings' (`types.ts`), and
routes are the shipped defaults (the migrations named under *Constraints*):

| Event | Bell | Discord |
|---|---|---|
| Engine halted by operator | ✓ | ✓ |
| Engine resumed by operator | ✓ | ✓ |
| Risk limits changed | — | ✓ |
| Data feeds changed | — | ✓ |
| Notification routing changed | — | ✓ |
| News watchlist changed | — | ✓ |
| SPDR seed amended | — | ✓ |
| Calendar entry changed | — | ✓ |
| Sentiment audit started by operator | — | ✓ |
| Cash session confirmed | ✓ | ✓ |
| Cash session ended | ✓ | ✓ |

Then a dated paragraph after the *Sentiment audit run voided* paragraph:

> **The owner's own actions** (added <date>; Phase 3 decision 20, Q18, the
> remainder spec, rule 5). The owner, 2026-09-24: *"any action i do should
> be put into the discord."*
> - Each state-changing operator route notifies once, after its commit.
>   The notification is built from the audit row it wrote and the server's
>   own reads, never from the request body.
> - Halting is a **warning**: nothing opens until someone resumes. The rest
>   are `info`.
> - Configuration changes, watch-list changes, manual calendar entries and
>   a manual audit start go to Discord with the bell off.
> - Halt, resume and the Cash session go to both, since which book the
>   engine may read is worth the bell.
> - *SPDR seed amended* is the weekly holdings job adopting an amended
>   N-PORT filing (Q18), not an operator action. It routes like the
>   configuration changes.
> - The watch list, the seed, the calendar and the audit start belong to
>   no book and show in both bells.
> - Reading or dismissing a notification never notifies.

*Check at apply:* the Cash-session events' `account` field. The paragraph
says *"belong to no book"* only for the events whose emitter sets
`account: null`. U3 reads `operator.py` and words the Cash pair as built.

### U4: CLAUDE.md

**Working with market data, the vendor paragraph.** Keep the first sentence
(*"Do not import `alpaca` anywhere except these two files …"*). Replace
*"Those two are the entire vendor surface area."* with:

> **Every other vendor gets one file of its own under `data/providers/`,
> and nothing else in the tree speaks to it:**
> - `finnhub.py`: market cap, company and market news, the earnings and IPO
>   calendars, and recommendation trends;
> - `massive.py`: news and its per-ticker sentiment;
> - `fred.py`: the risk-free rate, VIX and junk-bond closes, release dates
>   and vintages;
> - `sec.py`: the SPDR funds' N-PORT filings;
> - `openfigi.py`: ISIN to ticker for that seed's lines with no CUSIP, the
>   one POST on the surface, exempted to exactly one URL;
> - `stocktwits.py`: keyless symbol streams.
>
> `engine/execution/`, `data/providers/` and `sockets.py` are the vendor
> surface that `tests/test_hard_rules.py` (`VENDOR_PACKAGES`) walks, and
> nothing on it may call a write verb on a vendor, with two exemptions:
> `sockets.py`'s websocket frame `send`, whose frames are held to an action
> allowlist, and `openfigi.py`'s one mapping POST to one URL. Discord, in
> `engine/notify.py`, is a notification channel, not a data vendor, and
> sits outside it.

**Working with market data, after the `min_avg_volume` sentences** (L32):

> **Its first consumer is already built:** Phase 3's discovery filter
> (`data/news/tradeability.py`, decision 21) requires a 1,000,000-share
> 20-session average volume. It is computed from daily bars on the
> historical feed (`ALPACA_STOCK_FEED_HISTORICAL`, `sip` here), never IEX
> and never snapshot volume. A scanner threshold reads the same feed for
> the same reason.

**Layout** (L33, F5). Add to the preamble: *"Phase 3 made the context half
real: news, the calendar, the composite, the self-audit and notifications.
None of it places or informs an order."* Add these lines, worded in the
block's style:
- under `data/providers/`: `fred.py`, `massive.py`, `sec.py`, `openfigi.py`
  (`stocktwits.py` is step 9's U11);
- under `data/`:
  - `seeds/`: central-bank dates per year, release series and times, the
    N-PORT seed builder;
  - `calendar.py` and its siblings: the Market Calendar's events;
  - `econ_*.py`: economic first prints from FRED vintages (remainder R6,
    R7);
- `data/news/`'s line gains *"and the weekly self-audit"*;
- under `engine/`: `notify.py`, the `Notifier`, its bell and Discord
  channels and routing (decision 14);
- under `api/`: `operator.py`, every operator action notifies (decision
  20);
- the routes line becomes *account, activity, calendar, engine, markets,
  news, notifications, positions, sentiment, settings, ws*;
- under `pricing/`: `rates.py`, the risk-free rate's fallback and source
  (decision 19).

**Where frontend logic lives, the `settings.ts` entry** (L35). Append:

> **The sentiment status is server state.** Whether a source is `active`,
> `demoted` or `unaudited` is written by the audit run and read from the
> API, never recomputed from accuracy on the client. `SENTIMENT_FLOOR` (52)
> and `SENTIMENT_REPROMOTE` (66) are display mirrors of `audit.py`'s
> thresholds, pinned equal by `tests/api/test_schema_contract.py`.

### U5: code comments

- `corollary/data/news/__init__.py` line 4: *"(``rules.py``, not yet
  written)"* becomes *"(``rules.py``)"*.
- `corollary/api/schemas.py` ~390: *"No emitter until step 6's transition
  unit lands."* becomes *"Emitted by the weekly audit run, through the
  scheduler's notice sink."*
- `corollary/api/schemas.py` ~1699 and ~1792: *"``unaudited`` for both
  sources until step 6."* becomes *"``unaudited`` until an audit run makes
  the source eligible."*

No other change. If the step 9 stack's `schemas.py` hunks are still open
when U5 merges, run `git merge-tree` against
`origin/feat/step9-u10-sector-panel` first. The stack adds consensus schemas
elsewhere in the file.

---

## Testing

No behaviour changes, so no test is added or changed.
- **U5** runs the backend gate (`uv run python scripts/gate.py
  corollary/data/news/__init__.py corollary/api/schemas.py`). Its green
  receipt is the check.
- **Each docs unit's check is a read against the code.** The reviewer
  confirms each changed sentence against the files the unit's ledger rows
  cite. Then, mechanically:
  - **U3:** the PRD §10 table holds exactly one row per
    `NotificationEvent` member in `corollary/api/schemas.py` (22), and each
    row's ticks equal the default routes in the migrations.
  - **U2:** every number in the §9 block equals its constant in
    `audit.py` (52, 66, 30, 100, 5, 28, 250, 60, 390).
  - **U4:** the vendor paragraph's file list equals the vendor modules in
    `corollary/data/providers/` other than `__init__.py`, `interface.py` and
    `fundamentals.py`. The Layout's routes line equals
    `corollary/api/routes/*.py` other than `__init__.py`.
  - **U1:** the Movers bullet's three thresholds equal `tradeability.py`'s
    `MIN_AVG_DAILY_VOLUME`, `ADV_SESSIONS` and `MIN_LAST_CLOSE`, and the
    cap equals `watchlist.py`'s `MANUAL_WATCH_CAP`.
- **Context packs.** A docs unit that moves lines in the parent spec or PRD
  can stale a context pack an in-flight step 9 dispatch cites. After each
  docs unit merges, the orchestrator runs `uv run python
  scripts/context_pack.py check` on open step 9 packs and refreshes any it
  flags.

---

## Doc amendments

This spec's own, beyond the ledger, which is the work itself.

- **Parent spec, header and step 10's entry.** A dated note in each points
  here: *scoped, not released; Q34 asks*. *(Made with this spec,
  2026-12-22. Updated the same day, when Q34 and Q35 were answered, to
  read released 2026-12-22 (Q34) and held.)*
- **Parent spec, *Owner decisions*.** A short Q34/Q35 entry points to this
  spec, as the Q27/Q28 and Q30–Q33 entries do. *(Made 2026-12-22, when they
  were answered.)*
- **Parent spec, step 10's status.** It moves with each unit: *in progress*
  from U0's commit, and *done* in U7. *(In progress made 2026-12-23 by U0.)*
- **Parent spec, the Order of work preamble.** One sentence, *"Since
  2026-12-22 (Q34): step 10 is released and held …"*, matching the
  preamble's Q22, Q27 and Q30 sentences. *(Made 2026-12-22 with the
  answers, not in U0 as first planned, because the preamble's "remains
  under Q20" became false that day.)*
- **This spec.** Each unit's status, and the ledger's last column, as each
  lands.
- **`.env.example`:** nothing (L37).
- **Step 9's spec:** nothing. Step 10 never edits it.

---

## Order of work

Each unit gives **Status**, **Depends on**, **Files**, **Done when**, its
**seat** and its **gates** (decision T9). Every unit branches from, and its
pull request targets, **`master`**. A unit's status changes in the same
commit as the thing it describes. ~~**Nothing below starts until Q34 is
answered.**~~ **Released 2026-12-22 (Q34) and held: nothing below starts
until step 9 is done (its U11 merged and the parent's step 9 reading done)
or the owner says to start.** U6 and U7 also wait on step 9's U11 whatever
the owner says. *Amended 2026-12-23:* **the owner said to start U0–U5**
(*"run an corollary orchestrator to run the development of units U0-U5 for
step 10 over night. do not stop until all features are done. use all usage
if necessary. list any questions at the end of your output."*), which lifts
the hold for U0–U5 only. A *Held (Q34)* in U1–U5's status below no longer
holds them; each unit updates its own status when it lands. U6 and U7 still
wait on step 9's U11.

**Order.**
1. U0, U1, U2 and U3, in that order, by one writer, since they share
   `PRD.md` and the parent spec. They may be one PR.
2. U4 after U3, because it marks the parent's list too. Its own PR.
3. U5 in parallel with all of the above. Its own PR.
4. U6 after step 9's U11 merges.
5. U7 after U6.

**U0. Mark the parent's list: already applied, step 9's, struck.**
- *Status:* ~~not started. Held (Q34): waits for step 9 to be done or the
  owner's word.~~ **Done 2026-12-23**, after the owner's go of that day.
  L11 and L25 gained their notes. L7, L15, L31 and L39 already carried one
  naming where, so none was added. L2, L8 and L10 are marked step 9's, and
  L37 is struck.
- *Depends on:* the Q34 hold lifting.
- *What it does:*
  - adds a dated italic note to each parent item in category A (L7, L11,
    L15, L25, L31, L39), naming where it was applied;
  - marks each S9 item (L2, L8, L10) *"step 9's (its U11); step 10 confirms
    in U6"*;
  - marks L37 struck, with the reason in the ledger;
  - ~~adds the Order of work preamble sentence~~ *(made 2026-12-22 with the
    Q34 answer; see* Doc amendments*)*;
  - sets the parent's step 10 status to *in progress*.
- *Files:* the parent spec, this spec.
- *Done when:* every A, S9 and X row's parent item carries its note, and
  the parent's step 10 reads *in progress (U0)*.
- *Seat and gates:* main session; `pr-reviewer` at a low floor.

**U1. PRD §7 and §8.3: sources, news, Movers, the calendar.**
- *Status:* ~~not started. Held (Q34): waits for step 9 to be done or the
  owner's word.~~ **Done 2026-12-23**, after the owner's go of that day.
  Every ledger row below is in PRD §7 and §8.3 and marked in the parent's
  list. One fact had moved: a manual calendar entry notifies but is kept
  out of the configuration audit log (decision 9, `routes/calendar.py`), so
  the Market Calendar sub-bullet says that instead of *"audit-logged"*.
- *Depends on:* U0 (same files).
- *Ledger:* L1, L3, L4, L5, L6, L9, L12, L13, L14, F1.
- *What it does:* applies *U1: PRD §7 and §8.3* above, and marks each item
  in the parent's list.
- *Files:* `PRD.md`, the parent spec, this spec.
- *Done when:*
  - each ledger row's text is in the PRD;
  - *Testing*'s U1 check holds;
  - each parent item reads *(Applied <date> by step 10, U1.)*.
- *Seat and gates:* main session; `pr-reviewer` at a low floor.

**U2. PRD §8.7, §9 and §11's Phase 4 carry; the Phase 2 spec note.**
- *Status:* ~~not started. Held (Q34). The Q35 clause is answered (a),
  2026-12-22, so nothing in U2 waits on Q35.~~ **Done 2026-12-23**, after
  the owner's go of that day. Every ledger row below is in PRD §8.7, §9 and
  §11 or the Phase 2 spec, and marked in the parent's list. The Q35 clause
  is written as answered (a), and every number in §9's block equals its
  `audit.py` constant. Two facts had moved:
  - *`mixed`:* `vendor.py` maps a Massive `mixed` insight to a `neutral`
    label rather than writing none, so §9's vendor bullet says it *"is not
    a label of its own: it is stored as `neutral` and reads Neutral"*
    instead of *"`mixed` is not a label"*.
  - *Manual control:* the readout has a *Run audit now* button
    (`SentimentAuditPanel.tsx`; `POST /api/settings/sentiment/audit`, at
    most one manual run an hour), so §8.7 says there is no manual control
    *over the status*, naming that button, and §9 says *"no manual control
    over a status"*.
- *Depends on:* U1 (same files).
- *Ledger:* L16–L23, L30, L38, F3.
- *What it does:* applies *U2* above: the §9 strikes and blocks, the §8.7
  sub-bullet, the §11 paragraph and the Phase 2 spec note.
- *Files:* `PRD.md`, `2026-09-10-phase-2-real-data-design.md`, the parent
  spec, this spec.
- *Done when:*
  - every item is applied and marked;
  - *Testing*'s U2 check holds;
  - the Q35 clause is written as answered ((a), 2026-12-22).
- *Seat and gates:* main session; `pr-reviewer` at a low floor.

**U3. PRD §10: eleven rows and one paragraph.**
- *Status:* ~~not started. Held (Q34): waits for step 9 to be done or the
  owner's word.~~ **Done 2026-12-23**, after the owner's go of that day.
  PRD §10 has the eleven rows and the dated paragraph, and every ledger row
  below is marked in the parent's list. The table holds one row per
  `NotificationEvent` member (22), each with its seeded routes (`seed.py`,
  migrations 0001, 0006, 0008, 0011, 0014, 0015, 0016, 0018; no later
  migration changes a route). Two facts had moved:
  - *Calendar entries:* a manual calendar entry writes no audit row
    (decision 9), so its notice is built from the stored `calendar_event`
    row. The paragraph's first bullet says the notice is built from *"what
    the route stored"* instead of *"the audit row it wrote"*.
  - *The Cash pair's book:* `operator.py` builds `cash_session_confirmed`
    and `cash_session_ended` with no `account`, like every operator notice,
    so they show in both bells. The no-book bullet says so.
- *Depends on:* U2 (same files).
- *Ledger:* L24, L26, L27, L28, F2.
- *Files:* `PRD.md`, the parent spec, this spec.
- *Done when:*
  - the table has one row per event (22) with the shipped routes;
  - the paragraph is in;
  - *Testing*'s U3 check holds;
  - the items are marked.
- *Seat and gates:* main session; `pr-reviewer` at a low floor.

**U4. CLAUDE.md: the vendor surface, `min_avg_volume`, Layout, `settings.ts`.**
- *Status:* ~~not started. Held (Q34). **Q34's release is read as the
  owner's go-ahead for this CLAUDE.md text** (Phase 2 precedent;
  *main-session reading*, which the owner can withdraw before U4 starts).~~
  **Done 2026-12-23**, after the owner's go of that day, which named U4.
  CLAUDE.md has the vendor paragraph, the `min_avg_volume` sentences, the
  Layout lines and the `settings.ts` sentences, and every ledger row below
  is marked in the parent's list. The vendor paragraph's files equal the
  vendor modules in `corollary/data/providers/` (`alpaca.py` in the kept
  first sentence; `finnhub`, `fred`, `massive`, `openfigi`, `sec` and
  `stocktwits` in the list), and the routes line equals
  `corollary/api/routes/*.py` (11). Four facts had moved:
  - *The guard's walk:* `test_hard_rules.py` walks `vendor_surface()`,
    which is `VENDOR_PACKAGES` plus every fixture recorder and every
    `scripts/*.py`. The paragraph says so rather than calling the three
    entries the whole walk.
  - *"Nothing else in the tree":* `scripts/probe_phase3.py` and
    `tests/fixtures/record_sec.py` call vendors over `httpx` directly (GET
    only, inside the guard's walk), so the paragraph says *"nothing else in
    the package"*.
  - *`notify.py`:* the `Notifier` protocol and the routing decision
    (`_channels_for`, read at emit time) are in `engine/runtime.py`;
    `notify.py` is the delivery half (`DbNotifier`, `DiscordNotifier`,
    `FanoutNotifier`). Its Layout line says so.
  - *`econ_*.py`:* the three modules cite remainder R6, R7 and R8
    (`econ_first_prints.py` is R8's fill run), so the line cites R6–R8.
- *Depends on:* U3 (the parent spec).
- *Ledger:* L32, L33, L34, L35, F5.
- *What it does:* applies *U4: CLAUDE.md* above. It does not touch the
  stack's *"one app process"* paragraph, step 9's Layout lines, or any
  hard rule.
- *Files:* `CLAUDE.md`, the parent spec, this spec.
- *Done when:*
  - the text is in;
  - *Testing*'s U4 check holds;
  - the items are marked;
  - the rules auditor reports the vendor paragraph consistent with
    `VENDOR_PACKAGES` and both exemptions (the websocket `send` and
    OpenFIGI's POST).
- *Seat and gates:* main session; the rules auditor and `pr-reviewer` at a
  low floor.

**U5. Stale Phase 3 code comments.**
- *Status:* ~~not started. Held (Q34): waits for step 9 to be done or the
  owner's word.~~ **Done 2026-12-23**. The four comment edits are in, and
  L36 and F4 are marked in this spec's ledger (U7 copies them to the
  parent's list). One fact had moved:
  - *The transition notices' emitter:* not the weekly run alone. Both
    triggers (`AuditTrigger`, `scheduled` and `manual`) build their deps
    through `sentiment_audit_deps`, whose `emit` is `_audit_notice_sink`
    (`engine/scheduler.py`), so the Saturday slot and the manual `POST`
    both emit. The comment says *"Emitted by an audit run, scheduled or
    manual, through the scheduler's notice sink."*
- *Depends on:* the Q34 hold only. It runs in parallel with U0–U4, and
  touches no file they touch.
- *Ledger:* L36, F4. Marked in this spec's ledger. U7 copies the mark to
  the parent's list (T2).
- *Files:* `corollary/data/news/__init__.py`, `corollary/api/schemas.py`,
  this spec.
- *Done when:* the four comment edits are in, the backend gate is green on
  the tree, and the ledger rows are marked.
- *Seat and gates:* engine-dev at its default effort, comments only; no
  simplifier; backend gate; `pr-reviewer` at a low floor.

**Follow-up. The overnight run's four questions (F7–F10).**
- *Status:* **Done 2026-12-23.** The overnight run that built U0–U5 left
  four questions for the owner. After #90–#92 merged the owner said *"fix
  1-4 right now then"*. None waits on step 9, and none touches what step
  9's U11 edits (PRD §7 and §8.3, CLAUDE.md's Layout and frontend list).
- *Ledger:* F7, F8, F9, F10.
- *What it does:*
  - CLAUDE.md's broker paragraph says the shared transport lives outside
    the two Alpaca files, not outside the surface (F7);
  - `types.ts`'s `sourceStatus` comment, and `News.test.tsx`'s matching
    one, drop *"until step 6's audit runs"* (F8);
  - PRD §10 names the severities, `critical` and `warning`, where it named
    their colours, with the old words struck (F9);
  - PRD §10 says either audit run sends the transitions, and `schemas.py`'s
    two `unaudited` comments use the wording #92's review suggested (F10).
    `db/models.py` and `db/seed.py` stop calling the weekly run the only
    writer of a status: a manual run writes one, and a void restores one
    (F10, found by #93's review).
- *Files:* `CLAUDE.md`, `PRD.md`, `web/src/lib/types.ts`,
  `web/src/pages/News.test.tsx`, `corollary/api/schemas.py`,
  `corollary/db/models.py`, `corollary/db/seed.py`, this spec.
- *Seat and gates:* main session; the backend and web gate; `pr-reviewer`
  at a low floor.

**U6. After step 9's U11: confirm its share, and sweep what it left.**
- *Status:* not started. Held (Q34), and waiting on step 9's U11 either
  way.
- *Depends on:* **step 9's U11 merged**, which itself waits on U4 #70, U8
  #73, U9 #78 and U10 #79, and on U11's live record (three complete
  sessions and overnights, ten trading days under the 07:00 launcher, four
  Saturdays' drains). *Amended 2026-12-22, later:* #70, #73, #78 and #79
  are merged (#84), so only U11's live record and its PR remain.
- *Ledger:* L2, L8, L10 (confirm), F6.
- *What it does:*
  - checks that step 9's U11 applied L2, L8 and L10, and marks each in the
    parent's list, keeping U11's wording (T3). If one was not applied,
    U6 says so in its PR and asks the main session rather than writing step
    9's text;
  - adds CLAUDE.md Layout lines for any step 9 module U11 did not name
    (F6);
  - re-checks the U4 vendor paragraph's file list against
    `data/providers/`.
- *Files:* `CLAUDE.md` (Layout only), the parent spec, this spec.
- *Done when:* every S9 row is confirmed and marked, and every module
  under `corollary/` that step 9 added is named in the Layout.
- *Seat and gates:* main session; `pr-reviewer` at a low floor.

**U7. Close step 10, and Phase 3's step list.**
- *Status:* not started. Held (Q34): waits for step 9 to be done or the
  owner's word.
- *Depends on:* U0–U6, and the parent's steps 1–9 all reading done.
- *Ledger:* L29.
- *What it does:*
  - adds Phase 3's done-criterion to PRD §11, from the parent's *Done
    when* (below);
  - adds *"Complete."* with the date if steps 1–9 all read done (T8);
  - updates PRD's header *Status* line to match (Phase 3 complete, or what
    it still waits on) and its *Last updated* date *(added 2026-12-22 after
    PR #87's review)*;
  - copies U5's marks to the parent's list;
  - re-reads every row applied by U1–U5 against the tree as of that day.
    A fact that moved is re-worded, and the PR says which and why;
  - sets the parent's step 10 to *done* and updates the parent's header
    (*"Step 10 done <date>"*) and the Order of work preamble;
  - sets this spec's status to done.
- *PRD §11 text,* appended to the Phase 3 line:

  > *Done when: you open it at 08:00 and learn something true about the day
  > ahead, and the system tells you whether its own sentiment is worth
  > reading yet, or, on day one, exactly how far it is from being able to
  > say.* On day one *"self-audit job running"* means the job runs on
  > schedule and Settings shows each source's sample and eligibility, not a
  > score. The audit starts empty, and a label is gradable a trading day
  > after publication at the earliest. The criterion's seven concrete
  > checks are in the Phase 3 design spec's *Done when*.

- *Files:* `PRD.md`, the parent spec, this spec.
- *Done when:*
  - **every item under the parent's *Doc amendments* is applied or struck
    with a reason** (the parent's own *Done when* for step 10);
  - the parent's step 10 reads done, and its header says so;
  - PRD §11's Phase 3 line carries its criterion.
  - PRD's header *Status* and *Last updated* lines agree with §11 *(added
    2026-12-22 after PR #87's review)*.
- *Seat and gates:* main session; `pr-reviewer` at a low floor.

**Parallelism.** Once the Q34 hold lifts: U0 → U1 → U2 → U3 → U4 in one
lane, U5 in a second. Both lanes are short, a day or two of review in all.
Then nothing until step 9's U11, then U6 → U7. **The longest path is step
9's U11's live record**, not anything in this spec.

---

## Out of scope

- **Step 9's share of the parent's list**, and anything in step 9's spec.
  Step 10 confirms and never re-applies (T3).
- **Any behaviour change.** U5 edits comments only, and no other unit
  touches code.
- **Staleness outside Phase 3** (T5), reported instead. *PR #86 (opened
  2026-12-22 at the owner's request) fixes all three outside step 10; until
  it merges they stay stale on `master`:*
  - PRD's *"Version 0.1 / Draft — pre-implementation / Last updated
    2026-08-06"* header;
  - Phase 2's missing completion marker in §11;
  - CLAUDE.md's Layout omitting `engine/cash_session.py` and
    `corollary/logpreflight.py`.
- **Phase 4's CLAUDE.md amendment** that the Phase 2 spec defers to Phase
  4.
- **Re-deriving any threshold.** The 52%, the 66% and the floors stay as
  decided; Q35 settled only how to describe them ((a), 2026-12-22).
  **Re-setting the hand-set cutoffs through backtesting or validation**,
  which the owner raised with that answer (*Owner decisions*), is later
  work. Nothing here scopes it or names a phase for it.
- **Any vendor probe**, including `/index/constituents` (*Not verified*
  1).
- **No order path of any kind**: no `submit_order`, no
  `RiskManager.approve()`, no `BrokerExecution`, and no change to the three
  *"Submits to the risk manager"* surfaces (Phase 6).
- **No MCP** anywhere (rule 3), and **no LLM or Anthropic call**.
