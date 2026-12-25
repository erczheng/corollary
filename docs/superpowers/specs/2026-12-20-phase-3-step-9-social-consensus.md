# Phase 3, step 9: social attention and analyst consensus

**Date:** 2026-12-20
**Status:** **Released 2026-12-20 (Q30 (a)), nothing blocking.** ~~Every unit,
U0–U12, is not started.~~ *(Superseded: see the 2026-12-23 note below.)*
Planning was authorised by the owner's request for this scope ("plan out the
specs for phase three step 9"). Implementation was paused by **Q20
(2026-09-30)** until the owner released it; Q22 had lifted it for steps 5–7
and Q27 for step 8. **Q30 lifts it for step 9 in full**, social units first.
*Amended 2026-12-20, later:* **Q31 and Q32 are answered** (see *Owner
decisions — 2026-12-20 (Q31, Q32)*). Q31 was delegated by the owner and
chosen in the main session: social counts every message at all hours into
30-minute buckets, with the headline velocity on regular hours and an
overnight figure beside it. Q32 takes option (a). The social half is
rewritten around them (S3–S7, *Design*, *Testing*, *Order of work*).
*Amended 2026-12-20, final:* **Q30 and Q33 are answered** (see *Owner
decisions — 2026-12-20 (Q30, Q33)*). Q30 (a) releases step 9. Q33 (b) moves
the weekday launcher's start from 08:30 to **07:00 ET**, which adds **U12**
and re-states S5's timing and *Feeds and budgets* for a 07:00 start. The
18:05 ET / close + 30 min stop is unchanged.
*Amended 2026-12-20, after PR #61's review:* the Saturday audit app runs
the social job and the consensus catch-up (*Constraints*, S5, S9); every
panel row is pinned to one session and one overnight window (S7, *API*);
S4's 96-hour cap is measured from the coverage end and its cases are one
rule; S2 computes the cursor from the messages and keeps it on an empty
page; U8's live *Done when*, S11's weight lookup, U12's test list and
PowerShell, and the PRD wording are corrected. Each change is labelled
where it lands.
*Amended 2026-12-20, after PR #61's re-review:* a poll that makes no
progress goes to the back of the selection and five in a row stall the
walk, labelled `incomplete` (`stalled`) and logged (S5); S4 gains a
lossless cursor refresh that bounds the age of every `since` id, and U0
probes old ids (item 6); U8's Done-when names its two expected
exceptions; *Feeds and budgets*, the `leader_holdings` type, the Monday
example and U12's Good Friday cases are corrected.
*Amended 2026-12-23 (status only):* U0–U10 and U12 are merged to `master`.
U0 is done but for item 2 (iii), which passes to U11. ~~U4, U5, U6, U8, U9
and U10 wait on their live *Done when*. Their weekday parts can first be
checked in the 2026-12-23 session, U4's Saturday part on Saturday
2026-12-26, and U4's, U5's and U6's Monday parts on Monday 2026-12-28.
U11 is not started.~~ *(Superseded: see the 2026-12-24 note below.)* Each
unit's **Status** under *Order of work* holds the detail.
*Amended 2026-12-24 (status only):* **U8, U9 and U10 are done.** U9's and
U10's live *Done when* was met on 2026-12-23, and U8's on 2026-12-24, the
day after its first fetch. The weekday parts of U4, U5 and U6 were met on
2026-12-24, the first weekday after a weekday with a full 07:00 start.
Still open: U4's Saturday part (Saturday 2026-12-26), and the Monday parts
of U4, U5 and U6 (Monday 2026-12-28). U11 is in progress. Each unit's
**Status** under *Order of work* holds the detail.
**Parent spec:** `2026-09-23-phase-3-context-design.md`. This spec carries
its step 9: decision 10 (social attention), decision 11 (analyst consensus),
decision 6's consensus roll-up, decision 15's StockTwits bucket, and the PRD
§7 and §8.3 doc amendments for both panels. It **amends decision 10**, on
evidence gathered for this spec and on Q31:
- the poll is a contiguous forward walk, so a budget shortfall is a lag,
  not a lost count (S2);
- counting runs at all hours into 30-minute buckets (S3);
- `truncated` becomes `incomplete` with a reason, derived from coverage
  (S6);
- there is a second, overnight velocity beside the session's (S7).

It corrects the parent's StockTwits label shape, its *Database* row for
social, its *Feeds and budgets* rows for social and consensus, and step 9's
stale dependency (see *Doc amendments*).
**Branch:** every unit branches from, and its pull request targets,
**`master`** (`7957173` when this was written).
**Phase:** 3, context. **No order reaches a broker, and nothing built here is
an input to anything that could place one.** Both panels are context, never
a trigger (PRD §8.3, parent decision 10). No consumer of either as an input
is built here.

Every detail the owner did not state is labelled either **planner
assumption** or **main-session choice** (Q31, which the owner delegated),
and the owner can override either, the way the parent labels a
*parent-session assumption*.

---

## Owner decisions — 2026-12-20 (Q30, Q33)

The coordinating session put both to the owner on 2026-12-20, after Q31 and
Q32. The owner answered both in one message: *"yes on q33 and yes step 9
right now"*. Each answer is recorded at the top of its question, and the
question text is kept below it as it was asked.

**Q30: Does this spec release step 9 for implementation?**
- **Answer, 2026-12-20:** *"yes step 9 right now"*, read as **(a): step 9
  is released from Q20 in full, U0–U12**, social units first, as
  recommended. Nothing in this spec is blocked any more.

*As asked (2026-12-20; the owner had asked what the Q20 pause is):*

*What Q20 is:* on 2026-09-30, after step 4's follow-ups, the owner paused
Phase 3 at step 5: *"step 5 and everything after it is not started until the
owner says so"*. The owner then released steps 5–7 (Q22, 2026-10-10) and
step 8 (Q27, 2026-11-17) by name. Step 9 is the only step still paused.
Planning it does not release it.

- **(a) Release all of step 9** (U0–U11).
- **(b) Release the consensus half only** (U0 item 1, U7–U10, and U11's
  consensus share). Hold social.
- **(c) Release the social half only** (U0 items 2–5, U1–U6, U11's social
  share). Hold consensus.
- **(d) Hold everything.** Step 9 stays paused under Q20.

*Trade-off:*
- **The halves are independent:** no shared table, job or route.
- **Consensus is small.** It adds about 55 Finnhub calls a week to a key
  and a bucket that already exist, and it has no forming period.
- **Social adds a new vendor host.** It is keyless, its limit is
  unpublished, and it would be polled from the owner's IP at up to 180
  requests an hour: about 1,400–1,700 on each trading day the app runs
  (*Feeds and budgets*). The owner read StockTwits' terms on 2026-09-24 and
  raised no objection.
  *[Corrected after PR #61's review; the words above are as asked.]* The
  as-asked figure was the 08:30 design's, and it overstated even that:
  under 08:30 it comes to about 1,475 at most. Under the 07:00 start the
  owner then chose (Q33 (b)) it is **about 1,700–1,765 on a full trading
  day, about 1,350–1,400 on a half-day, and about 45 on a Saturday**
  (*Feeds and budgets*, S5). The hourly ceiling, 180, is unchanged.
- **Social has a clock and consensus does not.** The session velocity is
  not printed until a symbol has 30 complete sessions, and the overnight
  velocity until 30 complete overnights. Neither count starts until U4
  runs live. With holidays and the sessions this laptop loses, that is
  about seven weeks.
- **The owner's part in U0:** launching one keyed script once
  (`uv run --env-file .env`, as step 8's U0 was launched).

*Planner recommendation:* **(a), with the social units first**, since the
baseline clock is the long pole.
*Blocks:* every unit.

**Q33: Should the weekday launcher start earlier than 08:30 ET, so the
overnight figure is ready for an 08:00 read?**
- **Answer, 2026-12-20:** *"yes on q33"*, read as **(b): the weekday
  launcher starts at 07:00 ET**, against the planner's recommendation of
  (a) for now.
  - **This supersedes Q24d's start time only.** The stop is unchanged: the
    later of the calendar close + 30 minutes and 18:05 ET. So is the
    at-logon trigger, the 60-minute runway and every exit code.
  - **U12 makes it true**: `scripts/weekday_session.py`'s docstring, its
    tests, dated notes beside Q24d where the specs name 08:30 as the start,
    and, after merge, the Task Scheduler trigger, which the main session
    re-registers. **No line of the launcher's logic changes**: nothing in
    it encodes the start time (U12, *What it found*).
  - **Two corrections to (b) as asked**, found while specifying U12:
    - The provisional overnight prints from **07:45**, not from the end of
      the drain at about 07:15–07:40: S7's 90% rule holds the figure until
      90% of a 17.5-hour overnight has passed. It is still ready before an
      08:00 read on a weekday. After a weekend it is not: about 08:00–08:35
      in the ordinary week, when the Saturday audit app has drained part
      of Friday night, and 08:15–08:50 when it has not (S5, as corrected
      after PR #61's review).
    - "Every other job is unaffected" holds for what each job does, but the
      start moves which morning jobs run on their own slot and which reach
      it through a start-up catch-up. See U12's *What it found*, which
      includes one pre-existing defect the change does not cause.
  - **One consequence for S5's pace**, a planner assumption: from 90% of
    the overnight window to the close, the social job holds the 20-second
    pace even when caught up. Under 08:30 the drain ran into the open, so
    the question never arose. At 07:00 the walk is caught up before 07:45,
    and the 60-second pace would cycle 26 symbols in 26 minutes: inside the
    provisional rule's 30 minutes, but only up to 30 symbols, and S1 has no
    cap. See S5.

*As asked (2026-12-20, non-blocking):* This is optional. Nothing in this
spec depends on the answer, and **this spec does not change the launcher**.
- **(a) Leave it at 08:30** (Q24d).
  - The overnight figure is ready at about **08:50–09:10 ET on a weekday**
    and about **09:45–10:20 ET after a weekend** (S5, *When the overnight
    figure is ready*).
  - The 08:00 read sees the previous session's figures and the previous
    overnight's. If the owner opens the app interactively at 08:00, the
    launcher defers to it (`already_running`), and the drain starts at
    08:00 instead.
- **(b) Start at 07:00.**
  - The night's drain finishes at about 07:15–07:40 on a weekday, and the
    overnight figure prints provisionally from then. After a weekend it is
    ready at about 08:10–08:45, provisional until the open either way.
  - The cost is 90 more minutes of headless runtime on every trading day,
    and the machine is held awake for them. Every other job is unaffected,
    because each one's slot or catch-up already handles an early start.

*Planner recommendation:* **(a) for now.**
- Every drain time above rests on an unmeasured weekday-evening message
  rate (*Not verified* 4).
- U0 item 2 measures one weekday morning's drain and one Monday's, and
  U11 records the first two weeks of real ones.
- If the overnight figure routinely lands after the owner's reading time,
  (b) is a one-line change to the Task Scheduler trigger, plus
  `weekday_session.py`'s docstring.

## Owner decisions — 2026-12-20 (Q31, Q32)

These were not put to the owner during planning, because no question tool
was available to the planning session. The coordinating session put them to
the owner the same day. Each answer is recorded at the top of its question,
with the owner's words quoted. The question text below each answer is kept
as it was asked.

**Q31: What does one session's social count cover?**
- **Answer, 2026-12-20:** *"whatever you reccomend i think around the clock
  is most optimal here"*. The owner delegated the choice and leaned toward
  around-the-clock counting. **The main session chose the following on that
  delegation.** It is neither the planner's recommendation, which was (a),
  nor any one of the three options as written. S3–S7 carry it.
  1. **Every message is counted, at all hours, into fixed 30-minute ET
     buckets per symbol.** Only raw counts are stored. Weekends and
     holidays are counted too. Sessions and other windows are **derived**
     from the buckets plus `calendars.py`, never stored.
  2. **The headline velocity stays regular hours**, `[open, close)`, as
     option (a) had it, so sessions compare like with like.
  3. **An overnight figure is added:** the previous session's close to this
     session's open, compared as a per-hour rate against its own baseline.
     A window that spans a weekend or holiday is labelled with its length
     (*"since Fri close, 65.5 h"*), and quiet weekend hours drag that
     window's per-hour rate down. There are no day-of-week baselines,
     because they would take 30 weeks to form.
  4. The weekday launcher is **not** changed. An earlier start is Q33,
     non-blocking. *(Superseded 2026-12-20 by Q33 (b): the launcher starts
     at 07:00 ET, U12.)*
  - **Bucket edges meet every session edge (checked 2026-12-20).** Across
    `calendars.py`'s whole range, 5,281 sessions from 2006-12-20 to
    2027-12-20, every open is 09:30 and every close is 16:00 (5,236) or
    13:00 (45, the half-days). All of them fall on a 30-minute boundary,
    so every session and overnight window is a whole number of buckets.
    ET's offset from UTC is a whole number of hours in both standard and
    daylight time, so **the 30-minute ET grid is the 30-minute UTC grid**.
    Buckets are therefore keyed by their UTC start, which also avoids the
    repeated 01:00 ET hour on the night clocks go back.

*As asked:* Parent decision 10 says *"per Eastern session"* and does not say
which hours.
- **(a) Regular hours only:** messages created in `[open, close)` of an
  NYSE session, read from `calendars.py`, so a half-day is 09:30–13:00.
  Everything else is walked over and not counted.
- **(b) The session day:** from the previous session's close to this
  session's close, so a Monday includes the weekend and the day after a
  holiday includes the holiday.
- **(c) Extended hours:** 04:00–20:00 ET on session days.

*Trade-off as asked:* (a) is the only option whose window the weekday
launcher (08:30–18:05 ET) watches live, and every session is the same kind
of thing. What it gives up: an after-close earnings reaction is counted only
through the following session's conversation, and overnight news only
through the open. (b) catches both, but every Monday holds about 62 hours of
weekend chatter, and every morning starts by draining the night's backlog,
measured at about 100 messages an hour on a weekend night. (c) sits between
the two. All three fit the budget. *Planner recommendation as asked:* (a).

**Q32: While a session is in progress, what does the panel show?**
- **Answer, 2026-12-20:** *"whatever the planner thinks is the best
  choice."* The planner's recommendation was **(a)**, and it is taken: the
  last complete session's velocity, plus today's session count so far with
  no velocity.
  - **Q31's buckets remove (b)'s irreversibility cost.** As asked, choosing
    (b) later meant starting a new 30-session forming period, because
    totals cannot be split back into buckets. Under Q31 the buckets are the
    stored raw form from day one. A same-time velocity can therefore be
    added later from rows already on disk, with no new forming period and
    no migration of counts.
  - **(b) stays out of scope for now** (*Out of scope*). It is the owner's
    to ask for.

*As asked:*
- **(a) The last complete session's velocity, plus today's count so far
  with no velocity.** Storage was one row per symbol per session, the
  parent's shape.
- **(b) Also a same-time velocity:** today's count through the last
  completed 30-minute bucket, against the mean of the same buckets over the
  baseline sessions. Storage became one row per symbol per session per
  30-minute bucket.

*Trade-off as asked:* social chatter is U-shaped through the day, so today's
partial count against a whole-session baseline is no velocity at all. (b)
was the honest intraday velocity, at the cost of a larger table and a second
comparison path, and choosing it later was not free. The owner's stated
reading time is 08:00, when there is no session in progress.

## Owner decisions — 2026-12-21 (after the stack's review)

Put to the owner in the main session once U0–U7 and U12 had merged. Each
lands where it is labelled.
- **A restart past the cap with no anchor reads `gap`**, as S6 derives it;
  S4 case 3 and the Testing list follow (U4).
- **No bound value reaches a log.** Every engine is built with
  `hide_parameters=True`, so a logged `StatementError` names the SQL and
  never a symbol or date (U5's read-failure traceback, rule 6).
- **PR #66's cursor-refresh edge is closed.** The refresh reads its anchor
  one bucket before case 2's (S4), so anything it steps over predates the
  front by at least 30 minutes rather than seconds.
- **A leader whose newest answer is no coverage is dropped** from its
  sector's roll-up, with reason `no_coverage`, even when older periods are
  stored, and **it is re-asked on any later ET day**, weekends included (a
  Saturday app start asks again about Friday's), rather than after 7 days, so
  a returning rating is served from the next morning. What is served is the
  leader's **newest stored period**: a returning answer that stops short of
  a month stored before the gap does not replace that month, which is
  S10's rule (owner, 2026-12-21) (S9, S10; U8, U9).
- **The period range covers only the leaders in the bar.** An all-zero or
  no-coverage leader's month does not widen *"Nov–Dec 2026"* (S12; U9).

## Owner decision — 2026-12-22 (Finnhub's share-class labels)

U0 item 1's recording (PR #82) showed Finnhub answering some symbols with
rows that name another one: `BRK.B` (and `BRK-B`) as `BRK.A`, `GOOG` as
`GOOGL` with GOOGL's own counts, and `TSM` as `2330.TW`. U7 refused any row
whose symbol is not the one sent, so BRK.B (12.08% of XLF) and GOOG (10.42%
of XLC) would have failed every U8 run. Asked to choose between a fixed
alias table, treating both as no coverage, and accepting any label, the
owner chose **(a), a fixed table**:
- **Exactly two aliases are accepted:** `BRK.B` answered as `BRK.A`, and
  `GOOG` answered as `GOOGL` (`RECOMMENDATION_ECHO_ALIASES` in
  `finnhub.py`). Each runs one way and belongs to its own symbol only.
- **Every other mismatch still fails the whole symbol** (S10's retry), TSM's
  `2330.TW` included. TSM is not a leader.
- **The periods are reported under the symbol asked for**, so XLC's two
  Alphabet leaders keep their own weights, as the Testing list's XLC case
  already says. The `BRK.B` spelling stays the dot.

---

## Open questions

None. Q30–Q33 are all answered: see *Owner decisions — 2026-12-20 (Q30,
Q33)* and *Owner decisions — 2026-12-20 (Q31, Q32)* above.

---

## Problem

Read on 2026-12-20 at `master` `7957173`. Step 9 is the last step of Phase 3
that leaves sample data on the News page, and four things stand between the
tree and the parent's step 9 *Done when* (*"both panels are real, the
baseline says how many sessions it has, consensus shows both as-of dates,
and both markers are off"*).

**1. Nothing reads StockTwits or Finnhub's recommendations.** There is no
`corollary/data/providers/stocktwits.py` and no `corollary/data/news/social.py`.
`FinnhubProvider` has no recommendation method. There is no social or
consensus table, no job and no route. The one piece that exists is the
limiter's bucket: `ratelimit.py` defines `STOCKTWITS_HOST =
"api.stocktwits.com"` at 200 a **3,600-second** window.

**2. Both News panels are fixtures.** `News.tsx` renders `SocialAttention`
from `SOCIAL_ATTENTION` and `TopRatedBySector` from `SECTOR_CONSENSUS`, each
with a `FixtureMarker` (`FIXTURE_DETAIL`, `News.tsx` line 92). The client
derives the velocity (`attentionVelocity`), the labelled share
(`labeledShare`), the net rating (`consensusNet`) and both orderings, in
`web/src/lib/news.ts`. `SectorConsensus` models one `leader` and
percentages that sum to 100, but Finnhub serves counts, and decision 6 rolls
up five leaders. Settings' `GET /api/settings/sources` says StockTwits is
*"Not configured. Social attention is a later phase"*.

**3. Decision 10's mechanics rest on a reading of StockTwits' cursor that
this spec's probe overturned.** Decision 10 pages *"while `cursor.more` is
true until the per-symbol share of the hourly budget is spent"* and flags a
session that hit the budget as `truncated`. That reads `since` as returning
the newest 30 messages, so a busy symbol's surplus between polls would be
lost. In fact `since=X` returns the **30 messages immediately after X**, so
the walk is contiguous: a slow walk lags, and it loses nothing
(*Constraints*). The same fact is what makes Q31's around-the-clock
counting affordable without running the app around the clock: whatever the
app misses while it is stopped is drained when it next starts.

The parent's label shape is also wrong: the label is
`entities.sentiment.basic`, not a string at `entities.sentiment`. And its
*"~6 polls per symbol per hour"* is uniform, where measured in-session rates
run from 0.2 messages an hour (HD) to about 490 (SPY).

**4. The parent's step 9 entry is out of date.** It depends on *"the
holdings seed (no accepted snapshot until Q17's guard decision lands)"*.
That was resolved on 2026-10-01: the 2026-06-30 N-PORT snapshot was accepted
(Q17, Q21), and the weekly `spdr_holdings` job has kept it current since.
Step 8's U0 read 499 names on 2026-11-29 and 501 on 2026-11-30, so the
seed's membership moves between quarters, and step 9 has to follow it
(S9). Step 8 corrected the same stale note for itself. **The only block was
Q20**, and Q30 lifted it on 2026-12-20.

---

## Constraints verified against the vendors

**Probed** means observed against the live service. **Read** means read
from the code or a recorded fixture. The planning session cannot read
`.env` (rule 6's deny, by design), so it made **no keyed call**: every
Finnhub claim below is step 0's (2026-09-24) or is a U0 item.

### StockTwits: probed 2026-12-20, keyless, by the planning session

Sixty-one requests, from 00:13 to about 00:40 ET on Sunday 2026-12-20, one
every 4 seconds, with `httpx`'s default user agent and no credentials. The
script kept ids, timestamps, labels, symbol lists and cursors only, and no
message body or user field. It lives in the session scratchpad. Nothing was
committed and no fixture was recorded, so U0 records the fixtures.

- **60 answered 200 JSON**, and the 61st was the deliberate unknown symbol.
  No 429, no challenge, no rate-limit header (no `*rate*` or `retry-*`
  header on any response).
- **Every Markets symbol resolves** (all 26), and so does **`BRK.B`**, a
  class share, spelled with the dot (`symbol_display: "BRK.B"`). SPY and XLE
  answer with `instrument_class: "ExchangeTradedFund"`.
- **An unknown symbol is a JSON 404**: `{"response": {"status": 404},
  "errors": [{"message": "Symbol not found"}]}`.
- **The label is `entities.sentiment.basic`**, `"Bullish"` or `"Bearish"`,
  and `entities.sentiment` is `null` on an unlabelled message. Across 810
  messages the values were `null` 532, `{"basic": "Bullish"}` 215 and
  `{"basic": "Bearish"}` 63. Step 0's committed fixture
  (`tests/fixtures/stocktwits/p3_streams_symbol_sample.json`, 2026-09-24) has
  the same shape. **The parent's Constraints say `entities.sentiment` holds
  the string, which is wrong** (*Doc amendments*).
- **`cursor` is `{more, since, max}`, where `since` is the page's newest
  message id and `max` its oldest.**
- **`max=M` is exclusive and pages backwards without overlap.** Three pages
  back from AAPL's newest gave 120 distinct ids, and each page's newest id
  was below the previous page's oldest.
- **`since=X` returns the 30 messages immediately after X, not the newest
  30.** On AAPL, `since=672036330` returned ids 672036572–672053182, which
  are exactly the 30 that follow X in the backward pages, with `more: true`.
  `since=672082300` returned the 3 newer messages, with `more: false`. So a
  forward walk (`since` = the previous answer's `cursor.since`, repeated
  while `more`) visits every message once, in order, and resumes exactly
  from a stored id.
- **Message ids are global and ordered by time across symbols.** Over 825
  distinct messages from 27 streams, sorting by id gave **zero** inversions
  of `created_at`. `since` accepts another symbol's id: HD with an id first
  seen on AAPL's stream returned HD's 6 messages after it, with
  `more: false`. So an id seen on any stream marks one instant for every
  stream (S4).
- **52% of messages tag more than one symbol** (423 of 810), and 17% are
  reshares (139). A message tagging five symbols appears in all five
  streams.
- **Labelled share: 34.3%** of 810 (weekend night) and **42.6%** of 779
  (Friday midday). Both are inside the PRD's *"roughly 30–50%"*. Step 0 saw
  41.6% overnight and 20% on its first single page.

**In-session rate, Fri 2026-12-18.** This was a quad-witching session, so
it is a high sample. One `max` page per symbol was taken at the global id
first seen at 13:21 ET, so each page is that symbol's 30 messages before
about 13:21. Messages per hour: **SPY ~486, NVDA ~324, QQQ ~145, TSLA ~82**.
CRWV, AAPL, META, AVGO, IWM, AMZN, MSFT, GOOGL and RDDT ran at 10–26. Eleven
names ran under 3, down to **HD at 0.2** (30 messages over seven days).
**The total was ~1,212 an hour**, which is ~40 pages an hour if every
message is read, against a 180-an-hour budget. Midday is the quiet part of
a U-shaped day, so a whole session will be higher (*Not verified* 4).

**Weekend night, Sun 2026-12-20, 00:13 ET:** about **100 messages an hour**
across the 26, about 3.4 pages an hour. **A weekday evening and the
pre-market hours were not sampled.**

### StockTwits: carried from step 0 (2026-09-24)

180 requests in one hour at one every 20 seconds, round-robin over the 26
names, drew no 429 and no challenge, and still no rate-limit header.
Cloudflare set `__cf_bm` about every 30 minutes. **The owner read
StockTwits' terms on 2026-09-24 and raised no objection.**

### Finnhub `/stock/recommendation`: step 0 (2026-09-24), one symbol

- AAPL answered 200 with **4 monthly periods**, each `{symbol, period,
  strongBuy, buy, hold, sell, strongSell}`, integer counts. `period` is the
  **first of the month** (`"2026-09-01"`, fetched 2026-09-24).
  `tests/fixtures/finnhub/p3_stock_recommendation_aapl.json`.
- Finnhub's OpenAPI marks the endpoint neither `premium` nor `freeTier`
  (parent Constraints table). A premium refusal on this key is a **JSON
  403**, `{"error": "You don't have access to this resource."}`, which a
  client must read as "not on this plan", distinct from a transport failure.
- Nothing else is known: not a fund, an ADR, a class share, an unknown
  symbol, nor when a new month's period first appears. See U0 item 1.

### The code, at `master` `7957173`

**Read:**

- **Migration head `0021`** (`0021_composite_component_value.py`). Step 9's
  migrations take the next free numbers **at merge**, under Q22's rule.
- **The calendar's session edges** (checked 2026-12-20). Every session in
  `calendars.py`'s range opens at 09:30 and closes at 16:00 or 13:00, on the
  30-minute grid (*Owner decisions*, Q31).
- **The seed.** `SpdrSeed.leaders(per_fund=5)` gives each fund's top five
  by weight, with ties broken by symbol. `LEADERS_PER_FUND = 5`. The rows
  carry `weight` as `Decimal`. `SpdrSeed.staleness(today)` gives the stale
  sentences, on N-PORT's assumed 200-day rule (`NPORT_STALE_AFTER_DAYS`),
  which replaced decision 6's 100. The context jobs read the seed through
  `ContextServices.seed_loader`, the same loader the watch routes use.
- **The leaders, from the committed 2026-06-30 fixtures**
  (`tests/fixtures/sec/nport_XL*_primary_doc.xml`):
  - **XLC holds Alphabet twice:** GOOGL 13.08% and GOOG 10.42%, as two
    leaders.
  - **XLF's top holding is Berkshire** (`BRK.B`, 12.08%).
  - **XLB's is Linde** (14.06%), one of the ISIN-only lines OpenFIGI
    resolves to `LIN`.
  - The top five's combined weight runs from 28.15% (XLI) to 55.77%
    (XLY).
- **The watch universe** (`data/news/watchlist.py`) takes the Markets
  universe, the leaders, the **paper book's** position underlyings
  (`ContextServices.position_underlyings`) and manual watches. The Cash
  book's underlyings (`cash_underlyings`) are scoped to the calendar only,
  *"deliberately not a member of the watch universe"*.
- **`WatchTierPoller`** is a round-robin that rebuilds its universe on
  every call and advances before it requests. `WatchTierCadence` is a
  non-grid schedule that asks a callable for the next slot. The social job
  copies both shapes (S5).
- **The scheduler's day rules and the launchers:**
  - `spdr_holdings` runs Mondays at 09:00 ET.
  - The sentiment audit runs Saturdays at 10:00 ET.
  - The weekday launcher (`scripts/weekday_session.py`) runs trading days
    from 08:30 ET to 18:05 ET (Q24d). **Q33 (b) moves the start to 07:00
    ET** (U12); every figure in this spec from S4 on assumes 07:00.
  - **The Saturday launcher** (`scripts/weekly_audit.py`, read 2026-12-20
    after PR #61's review) is triggered at **Saturday 09:45 local** and
    launches `corollary.api:headless_app`, the same entry point the weekday
    launcher uses: `create_app(scheduler=build_context_scheduler,
    discord=True)`, so **every context job runs in it**, start-up catch-ups
    included. It polls `GET /api/settings/sentiment` every 30 seconds
    (`RUN_POLL`) until the 10:00 slot's audit has finished, then stops the
    server (a graceful signal, `STOP_GRACE` 60 s). Run 10 on 2026-12-19 ran
    15:00:00–15:00:20Z, so in the ordinary week the app is up from about
    **09:45 to about 10:01 ET, some 15 minutes**. It also launches on a
    weekday holiday or after a trading day's close when its Saturday run
    was missed (its step 2), but the trigger itself is Saturday only.
  - **No launcher runs the app on weekday nights, Sundays or a weekday
    holiday's daytime**, so the app is down about 14.4 hours each weeknight
    at 08:30 and **12.9 hours** once U12's 07:00 trigger is registered.
    Over a weekend it is down **Fri 18:05 → Sat ~09:45 (15.7 h)** and
    **Sat ~10:01 → Mon 07:00 (45 h)**, with the Saturday app's quarter-hour
    between; 60.9 hours only when the Saturday run does not happen (the
    machine asleep or off). S5 takes both cases.
- **The vendor-surface guard** (`tests/test_hard_rules.py`) walks
  `corollary/data/providers/` whole, so a new `stocktwits.py` is under the
  GET-only rule the day it exists. Rule 3's MCP scan covers every module
  under `corollary/`.
- **Settings' sources row** for StockTwits is hard-coded `disconnected`.

---

## Not verified

Each item is a check at implementation time, mostly U0's, and each states
what its answer changes.

1. **Finnhub `/stock/recommendation` beyond AAPL** (keyed, U0 item 1). The
   checks:
   - the symbol form for `BRK.B`: dot, dash or slash;
   - `GOOG` beside `GOOGL`;
   - `LIN`;
   - a fund (`SPY`) and an ADR (`TSM`);
   - an unknown symbol (`ZZZZQ`);
   - what "no coverage" looks like: `[]` with 200, an error body, or a
     4xx;
   - how many of the current 55 leaders return nothing;
   - from the dates fetched, how far the newest `period` lags the fetch
     date.

   *Changes:* `finnhub.py`'s symbol mapping (one table, if any), S10's
   `no_coverage` test, and whether the 7-day refetch catches a new month
   promptly enough (S9).

   **Answered by U0 item 1, Mon 2026-12-21 18:50 ET** (60 calls, no vendor
   error; recordings in PR #82):
   - `BRK.B` and `BRK-B` both answer with 4 periods; `BRK/B` answers `[]`.
     **Both rows name `BRK.A`**, and `GOOG`'s rows name `GOOGL` with
     GOOGL's own counts. The owner's fixed alias table (2026-12-22, PR #83)
     accepts exactly those two, and the spelling stays the dot.
   - `LIN` answers with 4 periods. `TSM` answers with 4 periods named
     `2330.TW`, which still fails the symbol; TSM is not a leader.
   - **No coverage is `200` with `[]`**, for `SPY` (a fund) and `ZZZZQ`
     (unknown) alike: no error body and no 4xx. S10's `no_coverage` test
     reads exactly that.
   - **0 of the 55 leaders** returned no periods.
   - **Every newest `period` was 2026-12-01**, fetched 2026-12-21: a lag of
     20 days on all 57 symbols with data. One fetch shows that December's
     period was out by the 21st. It does not show how early in a month the
     new period appears, so whether the 7-day refetch catches January's
     promptly is first seen in U8's runs after 2027-01-01.
2. **Whether the default symbol stream is every message.** The endpoint
   takes a `filter` (`all`, `top`, `links`, `charts`, `videos`) and the
   default is not documented anywhere this session read. HD's 30 messages
   over seven days are plausible for HD, and are also what a filtered
   stream would look like. U0 item 3 compares the plain stream with
   `filter=all` on three names. *Changes:* one request parameter in U1.

   **Answered by U0 item 3, Mon 2026-12-21 14:39 ET:** on HD, SPY and RBRK
   the plain stream and `filter=all` returned the same 30 ids, with none
   on one side only. **The default stream is every message**, so U1 sends
   no `filter` and nothing changes.
3. **Global id order over a whole day.** It was checked on 825 messages,
   all off-hours. U0 item 4 re-checks over a full trading day. *Changes:*
   S4's anchor. If ids and times disagree near a boundary, the anchor
   moves one bucket earlier.

   **Answered by U0 items 2 and 4, Tue 2026-12-22:** the weekday walk
   (07:02–16:09 ET, all 26 names) read **10,764 messages with one id/time
   inversion**, between two consecutive ids (672230672 and 672230673), and
   no page out of newest-first order. Item 4's backward walk over RDDT's
   session re-checked 60 messages: no inversion, no page overlap.
   - The probe compares neighbours in id order and kept no times, so one
     inversion alone could have been a message far from its place. **The
     pair's times were fetched afterwards** (2026-12-22, two keyless GETs
     of `/api/2/messages/show/{id}.json`): 672230672 at 16:44:07Z (TSLA)
     and 672230673 at 16:44:06Z (SPY, QQQ). **They are one second apart**,
     at 11:44 ET, mid-session: the order within one second, not a
     misplaced message.
   - **Nothing changes.** The anchor refresh already reads one bucket
     earlier (owner, 2026-12-21). Case 2's anchor still reads the last half
     hour (S4). So a joining symbol could miss a message only when that
     bucket's smallest id falls in the close's last second or two and a
     message created just after the close carries a smaller id. The one
     measured disagreement is that size, and was nowhere near a close.
4. **Overnight and whole-session volumes, and so every drain time in S5.**
   The weekday-evening and pre-market rates were not sampled. S5's figures
   bracket them between the measured weekend-night floor (~100 an hour)
   and an assumed ceiling (~250 an hour on a weeknight, ~150 over a
   weekend). U0 item 2 measures one weekday morning's drain and one
   Monday's, and U11 records two weeks of real ones. *Changes:* the
   figures in S5 and *Feeds and budgets*. (It no longer changes Q33, which
   the owner answered (b), 07:00.)

   **The weekday half answered by U0 item 2, Mon 2026-12-21 18:07 ET to
   Tue 2026-12-22 16:09 ET** (26 of 26 names; no refusal, no stall, no
   vendor error):
   - **Overnight (Mon 18:05 → Tue 09:30, 15.4 h): 5,257 messages**, an
     average of about 340 an hour *with the pre-market included*. NVDA
     was 2,545 of them, SPY 1,272 and QQQ 717; fourteen names had under
     20. These counts are per stream: a message under several symbols
     counts once in each, as S3 counts it. The 10,764 in *Not verified* 3
     are distinct ids.
   - **The probe does not split the night from the pre-market.** It does
     bound it. 142 requests had caught up by 07:49:04. The fourteen quiet
     names took at least one each and held 97 overnight messages between
     them, so the other twelve read at most 128 pages. So **at most about
     3,940 messages had been read by 07:49:04.** That counts each walk up
     to its last poll, not to 07:49, so what arrived since a walk's last
     poll (its lag then was up to about 47 minutes) comes on top: perhaps
     a hundred more. **The night to 07:49 was therefore about 4,000
     messages, about 290 an hour**: at or somewhat above the assumed
     weeknight ceiling of ~250. **The pre-market from 07:49 to 09:30 took
     the rest, roughly 1,200–1,300**, some 700–800 an hour, so it carried
     much of the window.
   - **The drain:** started 07:02:01, **caught up 07:49:04** after 142
     requests (9 minutes past the weekday estimate's latest, ~07:40),
     every walk **past the open at 09:40:04**, so the overnight was
     complete one cycle after 09:30 as S5 estimated.
   - **The session (09:30–16:00): 7,363 messages, about 1,130 an hour or
     38 full pages**, in line with Friday midday's ~40. In session at most
     one walk was behind (09:30:04), the largest lag was 11 minutes
     (10:30:04), and every walk **passed the close at 16:09:25**.
   - **Spend:** 1,643 requests from 07:02 to 16:09, 180 in every full
     hour, 971 of them pages with messages and 672 empty. The probe stopped
     at the close, so the evening tail at 60 an hour was not run; with it
     the day comes to about 1,760, the top of *Feeds and budgets*'
     1,700–1,765.

   **The Monday half (item 2 (iii)) was not run.** U4 merged on 2026-12-22,
   before the first weekend, so the probe refuses, and **U4's live Monday
   record stands in**: U11 records the drains of Sat 2026-12-26 and Mon
   2026-12-28 onward. Until then S5's Monday and long-weekend rows stay
   estimates. The one measured weekday caught up 9 minutes after its
   estimate's latest, so read them at their slower end.
5. **StockTwits' real limit and its key** (IP or cookie). It is still
   unpublished: 180 an hour drew nothing on 2026-09-24, and neither did 61
   in 27 minutes on 2026-12-20. *Changes:* S5's pace, if U4's first live
   days draw a 429.
6. **Deleted and moderated messages.** A message counted and later deleted
   stays counted. A message hidden when the walk passed it, and later
   restored, is missed. **Accepted, not probed:** the count is of what the
   stream showed at the time.
7. **How old a `since` id StockTwits still honours.** AAPL paged back two
   days without trouble, and U0 item 2 (iii) asks once from Friday 18:05's
   id on Monday morning, a 61-hour-old cursor. **The cap alone does not
   bound the age of the id a quiet walk sends** (PR #61's re-review),
   because it is measured from the coverage end; **S4's cursor refresh
   does**, to about 91 hours at most for a caught-up walk under the cap
   (a draining walk's bound is S4's longer one). U0 item 6 asks HD from
   ids about 1, 3.5, 4, 8 and 30 days old, so the refresh's own 91-hour
   worst case is tested. *Changes:* if an id is refused, the cap is lowered
   to the oldest tested age that worked (and the refresh with it);
   meanwhile a refused old cursor makes no-progress polls, which stall the
   walk with a log line and an `incomplete` (`stalled`) reason rather than
   looping (S5).

   **Answered by U0 item 6, Mon 2026-12-21 14:42 ET:** HD was asked from
   ids **39.3, 93.6, 97.0, 234.6 and 724.6 hours old**. Every one answered
   200 with the messages that follow the cursor, in order, and a sensible
   `more` (`true` only for the 30-day id, which has more than a page after
   it). **StockTwits honours a `since` at least 30 days old**, so neither
   the 96-hour cap nor the refresh's 91-hour bound needs lowering. Item 2
   (iii)'s 61-hour Monday ask is covered by these ages and is not needed.
8. **Finnhub's 30-calls-a-second ceiling** is not enforced by the shared
   limiter (parent *Not verified*). The consensus job paces one call every
   5 seconds (S9), so it cannot approach it.
9. **Whether `calendar_earnings` skips its start-up catch-up on alternate
   days** (found while specifying U12; read from the code, not observed).
   `_calendar_catch_up` skips when the newest stored row's `updated_at` is
   under `CALENDAR_CATCH_UP_AFTER` (one day) old. A launch at the same wall
   time every day checks at about the same second each morning, while
   yesterday's rows were stamped some seconds *after* yesterday's check, by
   the sweep itself. So the check can find them 23 h 59 m old and skip, and
   the job's 07:00 slot is already past, so nothing fetches until the next
   day, when the rows are two days old. This predates Q33: under 08:30 it
   applied to earnings, IPOs and dividends alike, and 07:00 narrows it to
   earnings (U12, *What it found*). *How to check, read-only:* `logs/app.log`
   on consecutive weekdays, for `calendar_earnings` skips whose reason reads
   *"less than 1 day ago; the start-up catch-up does not fetch again"*.
   *Changes:* nothing in step 9. It is reported to the coordinator as a
   separate engine fix (U12).

   **Confirmed and fixed, 2026-12-22.** `logs/app.log` showed it on
   2026-12-17: the dividends catch-up checked at 13:30:14Z, found the
   previous sweep's stamp of 2026-12-16 13:30:17Z under a day old, and
   skipped, so dividends were not refreshed that day. The owner chose to
   catch up **when nothing was written since the job's latest slot**, and
   PR #85 (master `6130537`, not a step 9 unit) did it:
   `CALENDAR_CATCH_UP_AFTER` is gone, and `AtTime.last_run` gives each
   calendar job's latest slot at or before the start.
10. **What an empty page looks like** (raised by PR #61's review). The
    probe saw pages of 30 and of 3, never 0, so `cursor.since` on an empty
    page (`null`, `0`, absent, or the request's own `since`) and whether
    `more` is present are unknown. Empty pages will be most polls for quiet
    names. S2 is written to be safe for every one of those shapes: an empty
    page never writes the cursor, and the cursor never moves backwards. U0
    item 5 records the real shape. *Changes:* nothing in S2 unless the
    answer is a shape S2 does not list, such as a non-200 status or a
    missing `messages` array, in which case U1's typed result gains a case
    and S2 says how it is read.

    **Answered by U0 item 5, Mon 2026-12-21 14:41 ET:** both cases (HD from
    its own newest id, and from SPY's) were empty at the first attempt,
    with the same shape: **200 `application/json`, `messages: []`, and
    `cursor` `{more: false, since: null, max: null}`**, no other cursor
    key. That is a shape S2 lists, and U1 reads it as an ordinary page.
    **Nothing changes.** The recordings (`p9_empty_page_hd_own_id.json`,
    `p9_empty_page_hd_spy_id.json`) now serve U1's empty-page tests, in
    place of the hand-built guess, which had the same cursor.

---

## Decisions

Each records what it rules out. "Parent" means
`2026-09-23-phase-3-context-design.md`. **S** numbers are this spec's.

### S1. The social set is the Markets universe plus the paper book's position underlyings, uncapped

The set is decision 10's: the 26 Markets symbols plus the **paper** book's
open-position underlyings, the same `position_underlyings` source the watch
universe reads. It is rebuilt on every request, as `WatchTierPoller`'s
universe is, so a position opened mid-session joins on the next request.
Under Q9 and decision 10 it does not grow with manual watches or discovery
candidates.

- **No cap.** Past ~30 symbols the round-robin slows (S5): each symbol is
  visited every *N* × 20 seconds, which is 11.3 minutes at 34. **No count is
  lost**, because the walk is contiguous (S2). A cap would drop a held name,
  the one name a reader most wants. *Planner assumption.*
- **The Cash book's underlyings are not in the set**, for the reason the
  watch universe gives (cash-session unit 2): they are read for the
  calendar only.
- **A symbol StockTwits does not know** (a 404, `Symbol not found`) is left
  out until the app restarts and logged once with `social_symbol_unknown`,
  and the panel says so on its row. It is not retried each cycle.
- **A symbol that leaves the set** (its position closed) is no longer
  polled or served. Its cursor stays. If it rejoins within 96 hours, its
  walk resumes from that cursor, drains the time it was away, and leaves
  no gap (S4).

*Rejected:*
- **A cap at 30**, the parent's "~30" read as a limit. It drops held
  names.
- **Manual watches and discovery candidates.** The parent's *Out of scope*
  excludes both.
- **The Cash book's underlyings.** They are calendar-only by design.

### S2. One contiguous forward walk per symbol, from a durable cursor

Each request is `GET /api/2/streams/symbol/{SYMBOL}.json?since={cursor}`.
The cursor is the symbol's last-seen id, stored in the database. A response
does three things **in one transaction**, so a crash, or the app being
stopped mid-request (the Saturday app's stop, S5), can neither double-count
nor skip:
- it advances the cursor to **the largest message id on the page**;
- it folds its messages into their buckets (S3);
- it extends the symbol's coverage (S6).

`more: true` means the symbol has a backlog (S5).

**The cursor never moves backwards, and it is computed from the messages,
not read from `cursor.since`** (added after PR #61's review; *planner
assumption*, because an empty page has not been probed, *Not verified*
10):
- **A page with messages** sets the cursor to the largest id on it. When
  `cursor.since` is present it should equal that id; a disagreement is
  logged once per symbol per day at WARNING as
  `stocktwits_cursor_mismatch`, with both ids, and the computed one is
  kept.
- **An empty page** (HTTP 200, a well-formed body, `messages: []`) means
  nothing exists after the cursor at the response time. **The stored cursor
  is kept as it is**, whatever `cursor.since` holds (`null`, `0`, absent or
  a number), no bucket is written, and coverage extends to the response
  time. Empty pages will be most polls for a quiet name such as HD, so this
  is the common case, not an edge. The one exception is an empty page that
  says `more: true`, which would contradict itself: the cursor is kept,
  coverage is **not** extended, the symbol stays behind, and it is logged
  once per symbol per day as `stocktwits_empty_more`. The poll counts as
  **no progress** (S5), so it cannot be chosen again ahead of the others.
- **Coverage extends to the response time** only on an empty page (as
  above) or an explicit `more: false`. On `more: true`, or when `more` is
  absent from a non-empty page, it extends to the newest `created_at`
  counted, and the symbol is treated as behind.
- **A computed cursor at or below the stored one is refused** with the
  whole page (U3's stale-cursor check), so no answer can rewind the walk
  into a recount. A body without a `messages` array is a shape error
  (S15): nothing is written and the cursor is untouched. Both are **no
  progress** polls (S5).
- `last_id` therefore keeps its `CHECK > 0` and never fails it, because an
  empty page never writes it.

This is the probe's result (*Constraints*): `since` returns the 30
messages right after the cursor, so the walk visits every message once.
**A slow walk is a lag, never a loss.** That holds even while the app is
stopped: the cursor waits, and the next start drains what it missed. That
is how Q31's around-the-clock count works without the app running around
the clock.

*Rejected:*
- **Decision 10's page-out to a per-symbol budget, flagged `truncated`.**
  It rested on reading `since` as "the newest 30", which the probe
  disproved.
- **Polling the newest page and paging backwards to the old cursor.** It
  reaches the same messages in reverse at the same cost, but it needs
  bookkeeping to stop at the old cursor, and a crash midway leaves a hole.
- **Storing message ids to de-duplicate.** The cursor already guarantees
  each id is seen once.
- **Storing message text or user fields.** Nothing reads them, and they are
  third-party users' content.

### S3. Every message counts, at all hours, into 30-minute buckets; windows are derived (Q31)

*Main-session choice on the owner's delegation (Q31), with planner
assumptions marked.*

- **A bucket** is a symbol's messages whose `created_at` falls in one
  30-minute interval of the UTC grid. That is the ET grid too
  (*Owner decisions*). Each bucket stores only raw counts: `mentions`,
  `bullish`, `bearish`. A bucket with no messages has no row. Whether an
  empty bucket is a real zero or an unobserved one is answered by coverage
  (S6), not by the row.
- **Every message is counted**, weekends and holidays included. Nothing is
  walked over uncounted.
- **Two windows are derived per session D** from `calendars.py`, and
  neither is stored:
  - **session**, `[open(D), close(D))`: 13 buckets on a full day, 7 on a
    half-day;
  - **overnight**, `[close(previous session), open(D))`. Its length is
    real elapsed time, so a clock change shows. Across the calendar's
    5,280 overnights (checked 2026-12-20):
    - 4,133 are 17.5 hours, 35 buckets, after an ordinary weekday;
    - 888 are 65.5 hours, 131 buckets, over a weekend;
    - weekends with a clock change run 64.5 or 66.5 hours;
    - a holiday makes 41.5, 89.5 or 113.5 hours (the last twice in 21
      years);
    - **every half-day is followed by a weekend or a holiday**, so its
      overnight is 44.5, 68.5 or 92.5 hours, never a plain night.
- **What the overnight window does not exclude.** Weekend and holiday
  buckets sit inside the next overnight window. Nothing is discarded, and
  nothing belongs to two windows.
- **No other window is served yet.** Because windows are derived, a later
  window (extended hours, or Q32 (b)'s same-time comparison) needs no new
  storage and no new forming period.

*Rejected:*
- **Storing per-session totals**, the parent's shape. Totals cannot be
  split back into buckets, so every later window would start forming from
  zero.
- **Storing messages.** See S2.
- **Hardcoded hours.** CLAUDE.md forbids them; the calendar decides.
- **Buckets keyed in local ET time.** The repeated hour when clocks go back
  would collide.

### S4. Where a walk starts, how far it drains, and anchors

Since messages are counted at all hours, a walk normally never jumps: it
drains whatever accumulated while the app was stopped. Three cases start a
walk somewhere other than its own cursor.

**How far behind a walk is** is measured from **the end of its open
coverage interval** (`social_coverage.end_at`, S6), never from the cursor
message's own `created_at` (settled after PR #61's review, *planner
assumption*). The coverage end is the walk's front: after `more: false` or
an empty page it is that response's time, so a quiet name that was polled
and found nothing is current however old its newest message is. HD, at
about 0.2 messages an hour, has a newest message about 5 hours old on a
weekday and a day or more old over a weekend or holiday; measured from
that, a long weekend would give it a false gap. `social_cursor` gains no
column for this: the cursor and the coverage end are written in the same
transaction (S2), so they cannot disagree.

*Rejected:* the cursor message's `created_at` (the false gap above), and
`last_polled_at` (a refused poll would make a walk that has not moved look
current).

1. **The drain cap: 96 hours.** If a symbol's walk is more than **96
   hours** behind, measured as above, when the job starts or when the
   symbol joins the set, the walk does not drain it. It restarts **from the
   anchor (case 2) if there is one, and fresh (case 3) if not**, and the
   time between its old front and the restart point becomes a **gap** in
   coverage (S6). The same rule covers a symbol already in the set and one
   coming back to it, so cases 1 and 2 cannot disagree: case 2 is how a
   restart is placed, and case 1 is when one happens.
   - 96 hours covers the longest ordinary break the launchers leave. A
     Thursday half-day before a Friday holiday (2026-12-24), or a Monday
     holiday, runs 84.9 hours from the 18:05 stop to the 07:00 start (86.4
     to the old 08:30 one), and the Saturday app usually splits it (S5).
     Only the calendar's rare two-holiday break (113.5 hours close to open,
     about 109 stop to start, twice in 21 years) exceeds it, and then only
     if the Saturday run inside it is also missed.
   - A longer outage would spend hours draining days whose figures are
     already past reading. *Planner assumption.*
2. **A symbol joining the set** (a new position, or a symbol coming back
   with no walk or one more than 96 hours behind) starts from an
   **anchor**: the smallest message id stored in any symbol's bucket for
   **the 30 minutes before the previous session's close** (15:30–16:00, or
   12:30–13:00 after a half-day). A symbol coming back within 96 hours
   resumes its own walk instead and leaves no gap (S1).
   - Ids are global and ordered by time, so every message created at or
     after that close has a larger id. The joining symbol's coverage
     therefore starts exactly at the previous close.
   - Both its overnight and its current session can then be complete.
   - This needs no table of its own: each bucket row stores its smallest
     id (`first_id`), and the anchor is their minimum. *Planner
     assumption:* the previous close as the anchor point.
3. **No usable cursor and no anchor** (the very first start, or a restart
   under case 1 when the previous close is itself more than 96 hours ago,
   or no bucket holds that close's last half hour): one plain request (no
   `since`). Its newest message sets
   the cursor, and coverage starts at that message's `created_at`. Windows
   already under way are then `incomplete`: reason `started_late` on a
   first start, and `gap` on a restart, since S6 derives `gap` for a window
   between the old coverage and the new (owner, 2026-12-21: the derivation
   stands and this text follows it).

**How old a `since` id can be: the cursor refresh** (added after PR #61's
re-review, *planner assumption*). Measuring from the coverage end means
the 96-hour cap no longer bounds the age of the id a quiet walk sends: HD
after the 84.9-hour Thursday-half-day break may still hold Thursday
morning's id, and after a quiet fortnight in the set, older. So **at every
job start, a walk that is within the cap has its cursor raised to the
anchor of the latest session close at or before its front** (the smallest
`first_id` in the half hour *before* case 2's bucket: 15:00–15:30 ET on a
full day, 12:00–12:30 on a half-day) **when that anchor is the larger
id.** *Amended 2026-12-21 (owner):* it first read case 2's own bucket, the
last half hour. A thin bucket there could make the anchor a message seconds
before the close, so a slightly late-visible message just before it could
be stepped over; one bucket earlier, anything stepped over predates the
front by at least 30 minutes. *Amended after PR #61's third review:* this was first written
only for a walk whose front is at or after the *previous* close, which
left a hole. HD with its last message Monday 10:00 and the app stopped
Tuesday noon would send Wednesday a ~45-hour-old id, not a ~19-hour one.
Taking the latest close at or before the front closes it, and it is
lossless on the same argument.
- **It is lossless.** The walk's coverage proves the symbol has no message
  between its cursor and its front, and the anchor's messages were
  created before that close, which is at or before the front. So
  `since=anchor` returns exactly what `since=cursor` would.
- **It bounds the age** of every `since` the job sends at start to the
  time since that close plus up to an hour. For a caught-up walk (front at
  or after the previous close) that is, under the cap, at most about 91
  hours (Thursday 12:00 to Monday 07:00 across the half-day break), about
  64 hours on a Monday, and about 16 hours on an ordinary weekday
  morning. For a draining walk (front before the previous close) it is its
  distance behind (at most the 96-hour cap) plus the gap from its front
  back to the close before it, so it can be older. U0 item 6 tests ages
  past both.
- No anchor (the very first start, or no stored bucket in that half
  hour): the cursor is kept.
- U0 item 6 probes ids of several ages on a quiet name (*Not verified* 7).
  If an id is refused, the walk's polls become no-progress polls (S5), it
  stalls with a log line rather than looping, and the cap is lowered to
  the oldest tested age that worked.
- *Rejected:* relying on the probe alone. A probe of today's behaviour
  does not bound what the job sends; the refresh does, structurally.

**So a lost day is handled like this:**
- An app stopped for a weekday night or a weekend loses nothing. The
  morning drain recovers it all, only later (S5).
- An app stopped for more than 96 hours leaves a gap, and every window
  touching the gap is `incomplete` (`gap`).
- Neither kind of incomplete window is a baseline window (S7).

The Modern Standby and crash days that cost step 8 two sessions in
December would cost social nothing but time, as long as the next start
comes within 96 hours.

*Rejected:*
- **Draining any backlog however old.** After a week away the morning
  would go to walking days nobody will read.
- **A fence that skips the night**, this spec's first design under Q31 (a).
  It discarded what Q31 now counts.
- **Searching for an exact id by bisecting `max` requests.** It is more
  requests and more code than an anchor that is already on disk.
- **Backfilling a first start by paging backwards.** It would cost up to a
  day's volume at the moment the app starts up, and nothing before the
  first start has a baseline to compare against anyway.

### S5. Pace, priority, and when the overnight figure is ready

- **The pace.**
  - **One request every 20 seconds** (180 an hour, the parent's budget)
    while any symbol has a backlog, **or from 90% of the overnight window
    until every walk has passed the close**: the stretch in which the
    provisional overnight (S7) and then the session are being formed.
    After a weekday that is 07:45 ET to one cycle after 16:00 (about 9
    minutes at 26 symbols); after a weekend it starts at about 03:00
    Monday, so in practice from the launch. Holding it past the close until
    every walk is through means the panel's session (S7) turns over within
    one 20-second cycle rather than one 60-second one. *Planner
    assumption*, added after PR #61's review.
  - **One every 60 seconds** otherwise, while the app runs: caught up and
    outside that stretch, which is the evening tail, a weekday's few
    minutes between the end of the drain and 07:45, and a weekend run once
    it is caught up (the Saturday app rarely is, below).
    Overnight volume is about 3–8 pages an hour, so 60 an hour keeps up.
    *Planner assumption:* 60 seconds.
  - **Why the 20-second stretch starts at the 90% point, not the open**
    (added for Q33 (b), *planner assumption*). The provisional overnight
    needs each walk caught up to within 30 minutes of now. At 60 seconds a
    full cycle takes one minute per symbol: 26 minutes for the 26 Markets
    names, and past 30 minutes from the 31st symbol, which S1 allows. The
    provisional figure would then flicker on and off between polls before
    an 08:00 read. Under the old 08:30 start the morning drain ran into the
    open at 20 seconds anyway, so this only formalises what it did. *Cost:*
    about 1.75 hours a weekday at 180 rather than 60 an hour, some 210
    requests, plus about 18 for the 9 minutes held past the close, all
    inside the same hourly ceiling.
  - The shared limiter's 200-per-3,600-second bucket is the backstop,
    never the pace. `SOCIAL_REQUEST_INTERVAL` and `SOCIAL_IDLE_INTERVAL`
    are constants.
- **Which symbol next:**
  - A symbol whose walk is behind (its last answer said `more: true`, or
    it has not been polled since starting up) comes first, the **oldest
    `counted_through` first**. So a drain advances every symbol's front
    together, and the quiet names finish early.
  - Otherwise, the least recently polled symbol, ties broken by symbol.
  - **A poll that made no progress does not win the next selection**
    (added after PR #61's re-review, *planner assumption*). Without this,
    a behind symbol whose front cannot move stays the oldest front and is
    chosen on every poll, and every other symbol starves: their fronts
    freeze, the overnight never turns provisional, and the 20-second pace
    never ends.
    - **Progress** means the poll advanced the cursor or extended
      coverage. **No progress** is an empty page with `more: true`, a page
      refused for not advancing the cursor, or a shape error (S2, S15). A
      transport error (timeout, connection reset) is not progress either.
      It counts toward the bound below **only when another symbol's poll
      succeeded since this symbol's previous poll**, so the failure is
      this symbol's and not the network's. *Amended after PR #61's third
      review:* uncounted, a symbol that always times out would rotate but
      never stall, staying "behind" forever, holding the 20-second pace and
      blocking the close condition. A network-wide outage fails every
      symbol, so nothing counts and nothing stalls. Job-wide refusals (429,
      403, HTML) are the **Refusals** rule below and pause every symbol
      alike.
    - **Rotation.** A symbol whose last poll made no progress goes to the
      back: it is eligible again only after every other symbol in the set
      has been polled once since. So it takes at most one request per
      cycle, and the others drain.
    - **The bound: 5 consecutive no-progress polls** (counted in
      `social_cursor.no_progress`, reset by any progress) **stall the
      walk**: `stalled_since` is set to the time of the fifth, when the
      stall is declared (no earlier time is stored, since every poll
      overwrites `last_polled_at`; amended after PR #61's third review),
      one WARNING
      `social_walk_stalled` is logged with the symbol, the cursor, the kind
      of answer and the count, and the walk **leaves "behind"**. A stalled
      walk is polled at most once an hour; it does not hold the 20-second
      pace, and it does not count toward "every walk has passed the
      close".
    - **What the panel says.** The coverage interval is left open, because
      nothing has been skipped: the cursor has not moved. Every window
      ending after the walk's front is `incomplete`, reason **`stalled`**,
      while `stalled_since` is set (derived, S6), and the row says
      *"HD stalled at 09:12: StockTwits returned nothing usable five times
      running"*.
      Settings' StockTwits row reads `degraded`.
    - **Recovery.** The first hourly poll that makes progress clears
      `stalled_since` and the counter and logs `social_walk_resumed`. The
      walk continues from the same cursor, so its windows can still
      complete with no gap.
    - *Rejected:* closing the interval on a stall (it would record a gap
      where nothing was missed), and dropping the symbol until restart
      (a held name would vanish for the day on a vendor hiccup).
- **How the drain shares the budget with in-session polling.**
  - A walk is sequential per symbol, so a symbol's in-session messages are
    reached only after its backlog. The oldest-first rule gives the whole
    budget to the backlog until it is gone.
  - **The overnight window completes first. The session's counts lag
    while it drains**, and the panel says so (*"counted through 09:12"*).
    Then, at the 180 an hour pace against ~40 pages an hour of in-session
    volume, the session catches up at about 140 pages an hour of spare
    capacity.
  - *Rejected:* reserving part of the budget for the session while the
    overnight drains. It delays the one figure that is complete-able, to
    keep current a figure that prints no velocity until the close anyway
    (Q32 (a)).

**The Saturday app (settled after PR #61's review).** `weekly_audit.py`
runs `headless_app`, the full context scheduler, from about 09:45 to about
10:01 ET each Saturday (*Constraints*). **The social job runs in it, like
every other context job.** *Planner assumption.*
- It starts behind, with Friday night's backlog (Fri 18:05 → Sat 09:45,
  15.7 h, about 52–130 pages at 100–250 messages an hour), so it runs at
  the 20-second pace for the app's quarter-hour: **about 45 requests**,
  which drains part or most of it. Oldest-first (below) moves every
  symbol's front together.
- The app's stop cancels the job mid-walk. That is safe: each page commits
  in one transaction (S2), so at most the request in flight is lost and is
  asked again from the stored cursor on Monday. The job logs an INFO
  summary when it is stopped while behind (S13), so the Saturday drain is
  visible in `logs/app.log`.
- **What it costs:** about 45 StockTwits requests from the owner's IP each
  Saturday, at the same 180-an-hour pace as a weekday. Nothing else
  changes: the audit uses neither StockTwits nor the social tables.
- **What it buys:** Monday's backlog is about 45 pages shorter, so the
  weekend overnight is provisional about 15 minutes sooner (the table
  below), and it costs no code.
- *Rejected:*
  - **Excluding the social job from the Saturday app.** Both launchers use
    the one `headless_app`, so it would need a second entry point or a
    launcher flag, and a change to `weekly_audit.py`. A "trading days
    only" rule inside the job would also stop an owner's own weekend
    session from counting. It buys only a simpler Monday estimate, since
    the walk loses nothing either way.
  - **Making the Saturday app wait until the drain catches up.** It would
    hold port 8000 and the machine longer for a figure nobody reads before
    Monday.

**When the overnight figure is ready, under the 07:00 ET launcher (Q33
(b)).** These are estimates: they rest on *Not verified* 4, and U0 item 2
and U11 replace them with measured ones. **U0 measured the weekday row on
2026-12-22** (the row below it gives the measurement beside the
estimate); the Monday and long-weekend rows wait on U11's live records.
The measured weekday caught up 9 minutes after its estimate's latest
(*Not verified* 4).
- **"Provisional"** means printed with its rate so far (S7): the walk is
  within 30 minutes of now and 90% of the window has elapsed, which is
  07:45 after a weekday and about 03:00 Monday after a weekend.
- **"Complete"** means every symbol's walk has passed 09:30 ET. One
  20-second cycle over 26 symbols takes about 9 minutes.

| Case | Backlog at start | Pages (est.) | Caught up | Overnight provisional | Overnight complete | Session counts current |
|---|---|---|---|---|---|---|
| A weekday after a weekday (18:05 → 07:00, 12.9 h) | ~1,300–3,200 messages at 100–250 an hour | ~45–110 | ~07:15–07:40 | **07:45** (the 90% rule, not the drain, sets it) | **~09:40** | ~09:40, with the open |
| *Measured, Tue 2026-12-22* (start 07:02) | about 4,000 messages from 18:05 to the catch-up (at most ~3,940 read by 07:49:04; 5,257 over the whole window to 09:30, pre-market included) | 142 requests to catch up | **07:49:04** | not recorded by the probe; by 07:49 at the latest | **09:40:04** | with the open: in-session lag at most 11 min |
| **Monday, the ordinary week** (Fri 18:05 → Mon 07:00, less the Saturday app's ~45 pages) | ~6,100–9,100 at 100–150 an hour, less ~1,350 | ~160–260 | ~08:00–08:35 | **when caught up, ~08:00–08:35** | **~09:40** | ~09:40 |
| Monday with no Saturday run (60.9 h) | ~6,100–9,100 | ~205–305 | ~08:15–08:50 | **when caught up, ~08:15–08:50** | **~09:40** | ~09:40 |
| **After a long weekend, the ordinary case** (Thu 18:05 → Mon 07:00, or Fri 18:05 → Tue 07:00; 84.9 h, less the Saturday app's ~45 pages) | ~8,500–12,700, less ~1,350 | ~240–380 | ~08:25–09:15 | **when caught up, ~08:25–09:15** | **~09:40** | ~09:40 |
| A long weekend with no Saturday run (84.9 h) | ~8,500–12,700 | ~285–425 | ~08:40–09:30 | **when caught up, ~08:40–09:30** | **~09:40–10:00** | ~09:40–10:10 |

How the numbers are built:
- **Pages** = backlog ÷ 30.
- **Drain time** = pages ÷ 180 an hour, plus about two minutes for the
  server's start and the job's first slot, plus the pre-market messages
  arriving during the drain (about 5–13 pages an hour on a Monday). After
  09:30 the backlog that matters for the overnight figure no longer grows,
  since the overnight window has closed.
- **The Saturday app's share** is its quarter-hour at 180 an hour, about
  45 pages; when Friday night's backlog is smaller than that, it is all of
  it. The figures assume the app is up 09:45–10:01 and that every request
  in it is a full page, so they are a best case for the Saturday drain.
- Every case but the slowest long weekend with no Saturday run finishes
  before the open, so the overnight is complete one cycle after 09:30. That
  one reaches the open still draining and meets the open's burst, hence
  ~10:00.
- **For an 08:00 read:** a weekday's overnight is provisional and current;
  a Monday's or a long weekend's is not yet, and the panel shows the walk's
  *"counted through"* time instead (*Frontend*).

*Superseded, for comparison: the same table under the old 08:30 start
(Q24d).* A weekday: ~50–120 pages, provisional ~08:50–09:10, complete
~09:40. A Monday: ~210–320 pages, complete ~09:45–10:20, session current
~10:00–10:45. A long weekend: ~290–430 pages, complete ~10:10–11:00,
session current ~10:30–11:30. 07:00 moves a weekday's provisional figure
ahead of an 08:00 read, and brings a Monday's completion back to one cycle
after the open.

- **Refusals.**
  - A **429**, or a **403 or HTML answer** (a Cloudflare challenge), pauses
    the job for 15 minutes. It is logged at WARNING as
    `stocktwits_refused`, with the status and content type. The body is
    not logged.
  - **Three refusals within one hour stop the job for the rest of that
    hour plus one** (two hours at most). The panel says *"StockTwits
    refused requests from 14:05 ET; counts resume by 16:05"*. Since the
    walk is contiguous, a refusal only delays.
  - *Planner assumption:* 15 minutes, 3, and the resume rule.
- **Nothing notifies** (S13).

*Rejected:*
- **A cadence proportional to each symbol's rate.** It is cleverness the
  measured headroom does not need.
- **The parent's flat share of ~6 polls per symbol per hour.** It wastes
  pages on HD at 0.2 messages an hour and truncates SPY at about 490.
- **Holding the 20-second pace all night.** It is three times the requests
  the overnight volume needs.

### S6. Coverage decides `complete`; statuses are derived, not stored

Each symbol keeps **coverage intervals** of time its walk has seen
completely: `[start, end]`.
- An interval starts where a walk starts (S4). That is the anchor's
  boundary, or the first message's `created_at` on a fresh start.
- Each page extends the open interval's `end` to its `counted_through`:
  the newest `created_at` counted, or, after a `more: false`, the time of
  that response.
- A jump past the 96-hour cap closes the interval and opens a new one.

A window `[a, b)` for a symbol is:
- **`complete`** when one interval has `start ≤ a` and `end ≥ b`. Its
  empty buckets are then real zeros. HD's typical session is one message,
  and a session of zero is a real zero.
- **`counting`** when the open interval has `start ≤ a` and `end < b`: in
  progress, or still draining.
- **`incomplete`** otherwise, with its reason derived:
  - `started_late`: the window began before the earliest interval;
  - `gap`: the window spans the space between two intervals;
  - `stalled`: the walk is stalled (`social_cursor.stalled_since` set, S5)
    and the window ends after its front. This one clears by itself when
    the walk recovers, because the interval was never closed.

Nothing about a window is stored, so a change to the calendar or to a
window's definition never needs a migration.

*Rejected:*
- **The parent's `truncated`** (S2).
- **A stored per-window status.** It duplicates what coverage and the
  calendar already say, and it would need rewriting if a window changed.
- **Treating absent bucket rows as zeros without coverage.** That would
  read a lost day as a quiet one.

### S7. Two velocities: the session's, per minute, and the overnight's, per hour

**One session and one overnight for the whole panel; every row is pinned
to them** (settled after PR #61's review, *planner assumption*). A row
never shows a figure for a different window from the one the panel's
header names, because a 17.5-hour number under a *"65.5 h"* label is a
wrong number with a confident label, the failure the length labels exist
to prevent.
- **The panel's session** (`asOf`) is the newest session window that is
  `complete` for at least one row. Every row shows **its own figures for
  that session**: `complete` with its velocity, or `counting` or
  `incomplete` with its reason and **no velocity**. It never falls back to
  an older session of its own.
- **The panel's overnight** is chosen from the clock and the calendar,
  not from any row: the overnight **in progress** once 90% of it has
  elapsed and until its open (the provisional stretch), and otherwise the
  **most recent overnight that has ended**, which is the one that ended at
  the latest open. Every row shows its own figures for that window:
  - `complete`, with its velocity;
  - **provisional**, with its rate so far, when the window is in progress
    and that row's walk is within 30 minutes of now (below);
  - `counting` with its front (*"through Sat 09:58"*) and **no number**,
    when its walk has not reached the window's end, or, in progress, is
    more than 30 minutes behind;
  - `incomplete`, with its reason and no number.
- **So during a Monday drain** HD, a quiet name whose one page spans the
  whole weekend and so is caught up early, shows a provisional velocity
  for the 65.5-hour weekend, while AAPL, still draining, shows *"counting ·
  through Sat 09:58"* under the same header. Neither shows Thursday's
  overnight. Under oldest-first (S5) the busy names' fronts advance
  together, so **most busy rows read "counting" until close to the end
  of the drain** and then turn provisional within a cycle or two; only
  the quiet names get ahead. *(Example corrected after PR #61's re-review:
  the first draft had SPY caught up, which oldest-first cannot produce.)*
- *Rejected:*
  - **Per-row window metadata** (each row naming its own window). It makes
    the table compare different windows row against row, which is the
    confusion itself, and every row would need its own length label.
  - **Each row's latest complete window**, as first written. That is the
    contradiction the review found.

**The session velocity** is the headline, regular hours, as the main
session kept it under Q31:
- **The shown session** is the panel's session (`asOf`, above), for every
  row.
- **Its baseline** is the mean, over the **30 most recent `complete`
  sessions before it, found within the 45 sessions before it**, of mentions
  per minute of the window. *Planner assumption:* 45.
- **Velocity** = the shown session's mentions per minute ÷ that mean. On a
  full day this is exactly mentions ÷ mean mentions. On a half-day it
  compares rates, so a short session does not read as collapsed attention.
- The baseline is also served scaled to the shown session's minutes, so
  the panel can print *"780 vs 260"*.

**The overnight velocity** is the figure Q31 added:
- **The shown overnight** is the panel's overnight (above), for every row:
  provisional while it is in progress, complete once the row's walk has
  passed its end.
- **Its baseline** is the mean, over the **30 most recent `complete`
  overnights before it, within the 45 before it**, of mentions **per
  hour**. *Main-session choice:* 30 of 45, to match the session's.
- **Velocity** = the shown overnight's mentions per hour ÷ that mean.
- **Every overnight is labelled with its length:** *"since Wed close,
  17.5 h"*, *"since Fri close, 65.5 h"*.
- **Stated plainly on the panel:** a weekend or holiday overnight includes
  quiet hours, so its per-hour rate reads **lower** than a weeknight's for
  the same attention. About one overnight in five is a weekend, so the
  baseline mixes both, and a weekday overnight reads slightly above 1×
  when nothing is happening. **There is no day-of-week baseline:** at one
  Monday a week it would take 30 weeks to form.
- **The provisional overnight.** Before the open, the overnight in
  progress is printed with its rate so far, marked *provisional until
  09:30*, once both of these hold:
  - its walk has caught up to within 30 minutes of now;
  - at least **90% of the window has elapsed**: from 07:45 ET after a
    weekday, or about 03:00 ET Monday after a weekend.

  The 90% rule keeps an evening's rate, the busiest part of the night,
  from posing as the night's. *Planner assumption:* 30 minutes and 90%.

**For both velocities:**
- **Forming.** Below 30 complete windows, the velocity is not printed. The
  panel says *"baseline forming — 12 of 30"*, adding *"(3 incomplete)"*
  when any were.
- **Losses.** Up to 15 of 45 windows can be lost before a formed baseline
  drops back to forming.
- **No backfill.** Both baselines start empty and form forward.
- **Arithmetic** is `Decimal`, and velocity is quantized to 0.01.

**In-session (Q32 (a)):** today's session so far is served as counts with
`counted_through`, and no velocity. Social chatter is U-shaped through the
day, and a same-time comparison is Q32 (b), which is out of scope but
possible later from the buckets (*Owner decisions*).

*Rejected:*
- **Mean of the last 30 calendar windows, lost ones as zeros.** A laptop
  crash would read as a collapse in attention.
- **Requiring 30 consecutive complete windows.** One lost day would reset
  six weeks.
- **Overnight compared as a raw count.** A 65.5-hour weekend would read
  four times hotter than a 17.5-hour night for the same attention.
- **Day-of-week baselines.** They take 30 weeks to form (see above).
- **Folding the overnight into the session figure.** The owner's choice
  keeps them apart, so sessions compare like with like.

### S8. Sentiment is a bull share over labelled messages, with the count; no direction word

- A message's label is `entities.sentiment.basic`. `"Bullish"` and
  `"Bearish"` count. `null` or an absent object is unlabelled. Any other
  value is unlabelled and logged once per value as
  `stocktwits_unknown_label`. A shape guard is better than a silent zero.
- Stored per bucket: `mentions`, `bullish`, `bearish`. `labeled` is
  `bullish + bearish`, and is derived.
- Served and printed for both windows: the labelled count, and the **bull
  share**, `bullish / labeled`, as an integer percentage. Below **20
  labelled messages** the share is withheld and the cell says *"too few
  labels (11)"*. *Planner assumption:* 20.
- **No `bullish`/`bearish`/`neutral` word.** StockTwits' labels skew
  heavily bullish: 215 to 63 in this spec's sample, 77%. Any fixed
  threshold would print *bullish* on almost every row, which describes the
  platform, not the stock. A share with its count is the aggregate PRD
  §8.3 asks for (*"aggregated only over messages carrying a user label …
  and the labeled count is shown"*). The share is not printed in
  `bullish`/`bearish` colours, because it is a measurement, not a
  direction.
- **Reshares count as messages**, each with its own label, because they
  are messages in the stream. **A multi-symbol message counts once in each
  symbol's stream**, with the same label. *Planner assumption, both.*

*Rejected:*
- **A direction word from a fixed threshold**, for the skew above.
- **A direction relative to each symbol's own baseline bull share.** It is
  the owner's to request.
- **Counting only single-symbol messages.** That is about half the stream.

### S9. Consensus: the current seed's 55 leaders, checked daily, each refetched after 7 days

- **The set** is decision 6's: `seed.leaders(5)` from the **current
  accepted** seed, read through `ContextServices.seed_loader` at run time.
  That is up to 55 symbols. XLC carries both Alphabet classes. Under Q9 the
  set does not grow with discovery candidates or manual watches
  (decision 11).
- **The slot:** `AtTime(08:45 ET, trading_days)`, inside the weekday
  launcher's window and before the open. Each run fetches only the leaders
  whose last *successful* fetch is **7 or more days old, or missing**, or
  **was a no-coverage answer on an earlier ET day** (owner, 2026-12-21:
  such a leader is asked again on any later ET day, weekends included, so a
  returning rating shows the next morning). So the steady state is 55 calls once a week,
  plus one a day per no-coverage leader. A missed day is made up on the
  next one. *Planner assumption:* 08:45 and 7 days.
- **The start-up catch-up runs the same body, at every app start**, and
  under U12 every trading day's start is the 07:00 launch, before 08:45.
  So **in practice the 07:00 catch-up does the fetching**, and the 08:45
  slot usually finds nothing due. The slot is still needed: it retries,
  the same morning, any leader the catch-up failed on (a failure is never
  recorded as a fetch, S10), and it covers a day the app was started
  before 07:00 and kept running. The Saturday app (S5) runs the catch-up
  too, so a week's due leaders may be fetched there, and a Saturday stop
  partway through leaves the rest due for the next start. *Clarified after
  PR #61's review*: this is the catch-up working, not a slot that failed,
  and **the catch-up must not be made a no-op or deferred to 08:45**, which
  would break "a missed day is made up".
- A **seed change** (the Monday 09:00 `spdr_holdings` job, or an amendment
  under Q18) brings new leaders in at the next run after it: the 08:45
  slot if the change lands before it, otherwise the next app start's
  catch-up or the next trading day's slot, whichever comes first.
- **Pacing:** one call every 5 seconds, about 4.6 minutes for all 55. That
  is 12 a minute on top of the watch tier's ≤8.2, under the 60-a-minute
  bucket and far under Finnhub's 30 a second.
- **Leaders that leave the seed** keep their rows, which are not served.
  Nothing is deleted, so a leader that returns next quarter has its history.
- **A Finnhub 403** is logged as `consensus_refused` with the status. The
  panel says the endpoint refused, and the rows already stored stay.

*Rejected:*
- **A fixed weekly slot.** A missed slot waits a week, which this laptop
  makes likely, and a Monday seed change would wait a week.
- **A Saturday slot.** The Saturday launcher exists for the audit and
  stops once the audit is done.
- **A consensus set from the watch universe.** Decision 11 fixes it to the
  leaders.

### S10. Store every period Finnhub returns; remember "no coverage"

- `analyst_consensus` stores **every period a response returns**, upserted
  on `(symbol, period)`: about 4 rows per symbol, about 220 in total. The
  served figure is each symbol's **latest** period, which is decision 11's
  rule. Storing the other three costs nothing, and it means an answer that
  omits a month can never overwrite a newer stored one.
- `analyst_consensus_fetch` records each symbol's last *successful* fetch
  and its outcome: `ok`, or `no_coverage` for an empty answer, whatever
  shape U0 finds that takes. *Amended 2026-12-21 (owner):* a
  `no_coverage` symbol is **re-asked on any later ET day**, weekends included
  (S9), not after 7 days, so a rating that returns is served from the next
  morning, from its newest stored period (the first bullet's rule); while its
  newest answer is no coverage it is dropped from the roll-up with reason
  `no_coverage`, even with older periods stored. **A failure is never recorded as a fetch**, so it is retried on the
  next run: the 08:45 slot the same morning after a 07:00 catch-up, or the
  next start or trading day. This is Q12's rule for Finnhub failures.
- A period whose five counts are all zero is stored and treated as no
  coverage for the roll-up.

*Rejected:* one row per symbol, overwritten (a short answer could replace
a newer period), and caching a failure as an answer (Q12).

### S11. The sector roll-up: each leader's own shares, weighted by fund weight

For one fund:

1. For each leader with coverage, the shares are buy = (`strongBuy` +
   `buy`) ÷ total, hold = `hold` ÷ total, and sell = (`sell` +
   `strongSell`) ÷ total, where total is the sum of the five counts.
2. The sector's shares are **the mean of those shares weighted by each
   leader's fund weight**, renormalised over the leaders with coverage.
   Decision 6 says *"weighted by weight"*. *Planner reading:* each company
   counts by how much of the fund it is, not by how many analysts cover it.
   - **Where the weights come from.** `SpdrSeed.leaders()` returns symbols
     only (`dict[etf, tuple[symbol, ...]]`). The weights are joined back
     from `seed.rows` (`SpdrHolding.weight`, a `Decimal`) by a pure helper
     in `consensus.py`, **`leader_holdings(seed, per_fund=LEADERS_PER_FUND)
     -> dict[str, tuple[SpdrHolding, ...]]`**: keyed by **ETF**, each
     value that fund's leaders as its own `SpdrHolding` rows, heaviest
     first, so each carries its own `etf` and `weight`. It finds each row
     by `(etf, symbol)` while it builds the answer, **never by symbol
     alone**, because a symbol can be held by two funds (`SpdrSeed`'s
     docstring) and would otherwise take the other fund's weight. It calls
     `leaders()` for the membership and order, so the tie rule stays
     `SpdrSeed`'s. *(Type and wording reconciled after PR #61's
     re-review.)* *Planner assumption:* a helper beside the
     roll-up rather than a new `SpdrSeed` method, so the seed module is not
     touched (U7).
3. They are printed as **integer percentages summing to 100**, by largest
   remainder, with ties going to buy, then hold, then sell. *Planner
   assumption.* `net` = buy − sell, in points, and it orders the sectors.
4. Every leader's raw counts, period, weight and exclusion reason are
   served beside the shares.

Alphabet's two classes are two leaders with two weights. They count once
each, which is Alphabet at its combined weight in XLC, exactly what the
fund holds. A sector whose five leaders all lack coverage shows *"no
analyst coverage among its leaders"*, never a 0/0/0 bar.

Arithmetic is `Decimal` from the seed's weights through to the rounding
step.

*Rejected:*
- **Pooling analyst counts across the leaders.** That weights a company by
  how many analysts follow it.
- **An unweighted mean of the five.** Decision 6 says weighted.
- **Percentages that are allowed to sum to 99 or 101.** The bar would not
  close.

### S12. Both as-of dates, the period range, and the fetch date

The panel's meta line carries:
- **The seed's report date:** *"leaders from SPDR holdings as of Jun 30"*.
- **The consensus period:** *"Finnhub, Dec 2026"*, or the range, such as
  *"Nov–Dec 2026"*, when the leaders' latest periods differ. *Owner,
  2026-12-21:* only leaders in the bar count; an all-zero or no-coverage
  leader's month does not widen it.
- **The newest fetch:** *"checked Dec 21"*.

`SpdrSeed.staleness()` sentences show as a warning line, on the 200-day
N-PORT rule.

`period` is a date-only `YYYY-MM-01` and **formats as a month in UTC**.
CLAUDE.md's date-only trap applies: in ET, `2026-12-01` renders as November.

*Rejected:* one per-row as-of, which is what the fixture does. A month
label on each row would hide that the five leaders can sit in different
months.

### S13. Two context jobs, calendar-clocked, never rule 9 producers, and no notification

| Job | Slot | Catch-up at start | Writes |
|---|---|---|---|
| `social_attention` | `SocialCadence`: every 20 s while any walk is behind or from 90% of the overnight window until every walk has passed the close, every 60 s otherwise (S5) | the drain: each walk whose coverage ends within 96 h resumes; one further behind, or a joiner, restarts at the anchor, or fresh with no anchor (S4) | `social_cursor`, `social_coverage`, `social_bucket` |
| `analyst_consensus` | `AtTime(08:45, trading_days)` | the same body, at every start (the 07:00 launch, the Saturday app): stale or missing leaders, and no-coverage leaders last asked on an earlier ET day (S9). On a launcher day it, not 08:45, normally fetches (S9) | `analyst_consensus`, `analyst_consensus_fetch` |

- **`SocialCadence`** is a schedule beside `WatchTierCadence`. It is not a
  grid. Each `next_run` asks the job's state (behind or caught up, and
  whether every walk has passed the latest close) and the calendar
  (whether 90% of the overnight has elapsed, or a session window is open). It gets tests across a
  half-day, a holiday, a weekend, and the clock change.
- **Rule 9.** Both are context jobs (parent decision 1).
  - Neither module imports the runtime, `engine.state`, a socket, or
    anything under `corollary.api`.
  - `context_jobs` lists both, which pulls them into the `risk`-marked
    isolation tests.
  - `ContextServices` gains `stocktwits` (a narrow `Protocol`, `None` when
    the app is built without it) and `finnhub_recommendations` (a
    `Protocol` over the new method, `None` without `FINNHUB_API_KEY`). The
    services walker covers both fields unchanged.
- **Rule 8.** A failure is logged by the scheduler with the job's `rule`
  and `inputs`, which carry host, endpoint and symbol, never a body. Each
  job also logs an INFO summary with its correlation id:
  - social, once per drain that catches up, once per closed session
    window, and **once when the job is stopped while behind** (the Saturday
    app's stop, S5, or any shutdown mid-drain): requests, messages counted,
    windows completed, refusals, and on a stop the oldest front;
  - consensus, once per run: fetched, `no_coverage`, failed.
- **No notification.** Neither panel failing is an alert. Each says so on
  its own panel, which is step 8's C13 reasoning. So there is no
  `notification_route` row and no migration for one.
- **Stale is derived from the rows and the calendar**, never from
  `Scheduler.status()` (step 8 C14).
  - Social is stale when its newest `complete` session is older than the
    latest NYSE session whose close has passed by 2 hours.
  - Consensus is stale when any current leader's last successful fetch is
    more than 14 days old.
  - *Planner assumption:* 2 hours and 14 days.

### S14. The server derives; the client words; fixtures become test-only

Step 8's C10 is the precedent. The routes serve both velocities, the
baseline states, the bull shares, the sector shares, `net`, and **the order
of the rows**. The client prints them through `format.ts` and words them
through `news.ts`, and derives nothing.

- `attentionVelocity`, `labeledShare`, `sortAttention`, `consensusNet` and
  `sortConsensus` leave `news.ts`.
- `SOCIAL_ATTENTION`, `SOCIAL_AS_OF` and `SECTOR_CONSENSUS` leave
  `mockData.ts`.
- Response builders go to `web/src/test/socialFixtures.ts` and
  `web/src/test/consensusFixtures.ts`, test-only like
  `compositeFixtures.ts`.
- **This departs from the parent's *Frontend* line** that *"the existing
  `sortConsensus` / `consensusNet` keep working on the percentages"*. That
  line predates C10.

### S15. The StockTwits vendor file: GET only, keyless, nothing kept but numbers

`corollary/data/providers/stocktwits.py` is the entire StockTwits surface
(CLAUDE.md, one file per vendor). It has one method, `stream(symbol, *,
since=None)`, which returns a typed page: the symbol's messages as `(id,
created_at, label)` plus the cursor.

- It parses through `wire.py`'s aware-UTC decoding.
- It raises typed errors: `UnknownSymbol` (404), `Refused` (429, 403, or
  an HTML or challenge answer), and a shape error for anything else.
- It draws on the shared limiter's `api.stocktwits.com` bucket.
- It sends `httpx`'s default user agent, the one step 0 and this spec
  probed. It sends no browser string and nothing identifying the owner.
- It reads no environment variable, so **`.env.example` gains nothing**.
- Fixtures recorded in U0 are redacted to ids, times, labels, symbols and
  cursors, with no body and no user. That is stricter than step 0's, which
  kept bodies, so U1 replaces step 0's sample with a redacted one.

---

## Design

### Module layout

```
corollary/
├── data/
│   ├── providers/
│   │   ├── stocktwits.py         # S15: one GET, typed page and errors (U1)
│   │   └── finnhub.py            # + recommendations(symbol) (U7)
│   ├── news/
│   │   ├── social.py             # S3, S6–S8: buckets, windows, coverage, baselines, velocities — pure (U2)
│   │   └── social_store.py       # cursors, coverage, buckets; one transaction per page; anchors (U3)
│   └── consensus.py              # S10–S11: latest period, shares, weighted roll-up, largest remainder — pure (U7)
├── db/models.py                  # + SocialCursor, SocialCoverage, SocialBucket (U3); AnalystConsensus, AnalystConsensusFetch (U8)
├── engine/scheduler.py           # + SocialCadence, social_attention (U4); analyst_consensus (U8); ContextServices fields
└── api/
    ├── routes/news.py            # + GET /api/news/social (U5), GET /api/news/consensus (U9)
    ├── routes/settings.py        # StockTwits row (U5); Finnhub row names consensus (U9)
    └── schemas.py                # SocialAttention, SocialRow, SocialWindow (U5); SectorConsensus, ConsensusLeader (U9)
scripts/probe_phase3_step9.py     # U0
web/src/
├── pages/News.tsx                # both panels from queries; FixtureMarker and FIXTURE_DETAIL gone (U6, U10)
├── lib/{api,queries,types,news,format,mockData}.ts   # hooks, types, wording; fixtures and client derivations removed
└── test/{socialFixtures,consensusFixtures}.ts        # test-only response builders
```

`social.py` and `consensus.py` import nothing from the database, the
scheduler, the providers or the API. Their inputs are plain dataclasses of
`int`, `Decimal`, `date` and aware `datetime`, plus the calendar functions
passed in, so each can be tested by hand computation. *Planner assumption:*
`consensus.py` sits beside `calendar.py`, not under `news/`, because
consensus is not news.

### Feeds and budgets

| Feed | Source | Cadence | Bucket | Spend |
|---|---|---|---|---|
| Social | StockTwits `/api/2/streams/symbol/{S}.json?since=`, social set only (S1) | whenever the app runs: every 20 s while a walk is behind or from 90% of the overnight window until every walk has passed the close, every 60 s otherwise; a stalled walk at most hourly (S5) | `api.stocktwits.com` 200 / 3,600 s | **≤180 an hour.** Under the weekday launcher (07:00–18:05, Q33 (b)), about **1,700–1,765 on a full trading day**: the 20-second pace from 07:00 until every walk has passed the close (9 hours plus about 9 minutes at 26 symbols, less up to 30 minutes at 60 an hour between a weekday's drain and 07:45), then about 2 hours at 60 an hour. **About 1,350–1,400 on a half-day**: 20 seconds until about 13:09, then about 5 hours at 60. *(Restated after PR #61's re-review: the 9 minutes past the close add about 18 requests.)* The ceiling, 180 an hour for 11 hours, is about 2,000. **About 45 on a Saturday**, in the audit app's quarter-hour (S5). None on days the app does not run, and that time is drained at the next start. *Superseded:* about 1,400–1,700 under the old 08:30 start |
| Consensus | Finnhub `/stock/recommendation`, current seed's leaders only (S9) | 08:45 ET trading days, stale (≥7 days) or missing leaders only, one call every 5 s | `finnhub.io` 60/min | **55 a week** in steady state, at 12/min for ~4.6 minutes; up to 55 the day after a seed change |

**Real volume against the budget.**
- **In session:** about 40 pages an hour measured mid-session (Fri Dec
  18), so the 180 an hour pace has about 4.5 times headroom before an
  in-session count lags. U0's whole session on Tue Dec 22 averaged 38
  pages an hour, and no walk lagged more than 11 minutes (*Not verified*
  4).
- **Overnight:** about 3.4 pages an hour on a weekend night. On the
  weeknight U0 measured (Mon Dec 21 18:05 to Tue 07:49), about 10 (~290
  messages an hour), and roughly 24–26 in the pre-market from 07:49 to
  09:30 (*Not verified* 4). The morning drains are S5's table.
- **A full trading day, measured:** 1,643 requests from 07:02 to 16:09 on
  Tue Dec 22, 180 in every full hour; with the evening tail at 60 an hour
  that is about 1,760.

**Against the parent's rows.**
- **Social:** *"budgeted round-robin, 180/hr"* becomes paced, backlog-first,
  60 an hour when caught up, and silent while the app is stopped. Q31's
  around-the-clock count comes from draining, not from polling all night.
- **Consensus:** *"weekly, off-hours, spread across the minute"* becomes a
  daily check that fetches what is stale, spread over about 4.6 minutes.
  One minute would put 55 calls on top of the watch tier's ≤8.2 a minute,
  past the 60-a-minute bucket.

On `finnhub.io` the consensus run peaks at 12 + 8.2 + 0.2 = **≤20.4 a
minute**, 34% of the bucket, for under five minutes a week. Nothing on
`data.alpaca.markets` changes.

### Database

Two migrations, one per half, numbered at merge (Q22's rule): the social
one in U3, the consensus one in U8. Every timestamp is `UtcDateTime`, and
no column is money, so no column is `Money`.

`social_bucket` (U3), the raw counts:

| Column | Type | Notes |
|---|---|---|
| `ticker` | `String(16)`, PK | normalised (`BRK.B`) |
| `bucket_start` | `UtcDateTime`, PK | on the 30-minute UTC grid: CHECK via the store (a misaligned start is refused) |
| `mentions`, `bullish`, `bearish` | `Integer` | CHECK each ≥ 0, `mentions` ≥ 1, `bullish + bearish ≤ mentions` |
| `first_id` | `BigInteger` | the smallest message id counted in the bucket; anchors read its minimum across symbols (S4). CHECK > 0 |

`social_cursor` (U3):

| Column | Type | Notes |
|---|---|---|
| `ticker` | `String(16)`, PK | |
| `last_id` | `BigInteger` | the walk's position: the largest id counted, never `cursor.since` and never lower than before; an empty page does not write it (S2). CHECK > 0 |
| `more` | `Boolean` | the last answer's `cursor.more`: behind (S5) |
| `last_polled_at` | `UtcDateTime` | for least-recently-polled; set by every poll, progress or not |
| `no_progress` | `Integer` | consecutive polls that made no progress (S5); reset by any progress. CHECK ≥ 0, default 0 |
| `stalled_since` | `UtcDateTime`, nullable | set when `no_progress` reaches 5, to that fifth poll's time; cleared on progress (S5) |

`social_coverage` (U3):

| Column | Type | Notes |
|---|---|---|
| `id` | `Integer`, PK | |
| `ticker` | `String(16)` | indexed |
| `start_at`, `end_at` | `UtcDateTime` | CHECK `start_at ≤ end_at`. The newest per ticker is open and extends with each page (S6). Its `end_at` is the walk's front, which S4's 96-hour cap is measured from |

- **Size.** At the measured rates (Friday midday for session buckets, the
  weekend night for the rest), about **657 bucket rows a weekday and 589 a
  weekend day** across the 26, **about 230,000 rows a year**, roughly
  15–20 MB with its index. The bound is 34 symbols × 48 buckets × 365 days
  = **595,680 rows a year**, under 50 MB. Coverage is a handful of rows per
  symbol. *Estimates:* the figures rest on *Not verified* 4.
- **A baseline read** touches at most 45 sessions and 45 overnights of one
  symbol's buckets: about 2,200 rows, or about 75,000 for a 34-symbol
  response. The route sums them in Python. Counts are integers, so nothing
  forbids SQL `SUM`, unlike a `Money` column. *Planner assumption:* the
  read sums per window in SQL, grouped by window edges computed in Python
  from the calendar.
- **No retention prune yet.** Every baseline needs ~65 calendar days. A
  prune of buckets older than two years is a later, owner-visible change.
- `analyst_consensus` (U8): `symbol` `String(16)`, `period` `Date` (PK
  together, CHECK day = 1); `strong_buy`, `buy`, `hold`, `sell`,
  `strong_sell` `Integer` CHECK ≥ 0; `fetched_at` `UtcDateTime`.
- `analyst_consensus_fetch` (U8): `symbol` PK; `fetched_at`; `outcome`
  CHECK in `ok`, `no_coverage`; `periods` `Integer` ≥ 0.
- **Raw values only.** Windows, statuses, velocities, baselines, labelled
  counts, bull shares, sector shares and `net` are derived on read, which
  is parent decision 5's rule applied here.
- **No new notification route, audit category or event** (S13).

### API

Both routes are plain `GET`s that depend on no broker, so
`tests/api/test_account_mode.py`'s structural guards apply unchanged.
Velocity and every exact figure serialise through `JsonMoney`, the existing
display-boundary number (step 8's precedent). Shares are `int`, and dates
are `CalendarDate`. Missing data is never a refusal: an empty store answers
200 with a reason.

**`GET /api/news/social`:**

```
asOf: date | null                 # the panel's session: the newest session complete for at least one row (S7); every row's `session` is this one
expectedAsOf: date                # the latest session whose close passed by 2 h (S13)
stale: bool                       staleNote: str | null
overnight: {start: datetime, end: datetime, hours: number,
            afterSessionDate: date, inProgress: bool} | null   # the panel's overnight (S7), from the clock and calendar; every row's `overnight` is this one
inSession: date | null            # today, while the session window is open
refusedUntil: datetime | null     # S5
baselineNeeds: 30                 baselineWindow: 45
rows: [{                          # server order: session velocity desc, then forming, then none; ticker breaks ties
  ticker, reasons: ["markets" | "position"], unknownSymbol: bool,
  session: Window | null,         # this row's figures for `asOf`, whatever its status; null only when `asOf` is null
  overnight: Window | null,       # this row's figures for the top-level `overnight`, whatever its status; null only when that is null
  today: {date, mentions, bullish, bearish, labeled, countedThrough, status} | null,   # Q32 (a): no velocity
  countedThrough: datetime | null # the walk's front: lag is visible
}]
Window = {start, end, unit: "minute" | "hour", length: number,
          mentions, bullish, bearish, labeled, bullShare: int | null,
          status: "complete" | "counting" | "incomplete",
          incompleteReason: null | "started_late" | "gap" | "stalled",
          baseline: {complete: int, incomplete: int, forming: bool, perWindow: number | null},
          velocity: number | null, provisional: bool}
```

- **Rows are pinned to the two panel windows** (S7). A row's `session` and
  `overnight` always carry the top-level windows' `start` and `end`; a
  row whose walk has not reached one has `status: "counting"` with
  `velocity: null`, or `"incomplete"` with its reason. No row carries an
  older window. U5 asserts this, including the Monday mixed case.
- **`provisional`** is per row: true only while the top-level overnight is
  `inProgress` and that row's walk is within 30 minutes of now. Its
  `velocity` is then the rate so far. *Renamed after PR #61's review:* the
  top-level flag is `inProgress`, because whether a *row* is provisional
  depends on its own walk.

**`GET /api/news/consensus`:**

```
seed: {asOf: date, filedDate: date | null, stale: [str]} | null     # null: no accepted snapshot yet
periodFrom: date | null           periodTo: date | null          # S12
fetchedAt: datetime | null        # newest successful fetch among served leaders
stale: bool                       staleNote: str | null
unavailableReason: str | null     # e.g. "no SPDR seed yet", "Finnhub refused /stock/recommendation (403)"
sectors: [{                       # server order: net desc, sectors without coverage last
  sector, etf,
  buy: int | null, hold: int | null, sell: int | null, net: int | null,   # S11, sum to 100
  leadersCovered: int, leadersTotal: int,
  periodFrom, periodTo,
  leaders: [{symbol, weight: number, period: date | null,
             strongBuy, buy, hold, sell, strongSell, analysts: int | null,
             excludedReason: null | "no_coverage" | "not_fetched" | "zero_analysts"}]
}]
```

**`GET /api/settings/sources`:**
- The StockTwits row stops being hard-coded. It reports `connected` once a
  window has completed, `degraded` while refused, stale, any walk is
  stalled (S5), or draining past
  the open, and `disconnected` before the first request, with its detail
  in words.
- The Finnhub row's detail names consensus beside news and the calendar.

### Frontend

- **`SocialAttention`** reads `useSocialAttention()`, polled every 60
  seconds. That is a local read.
  - **Columns:** Ticker, **Vel.** (the session), **O/N** (the overnight),
    Msgs, Lbl., Bull %. Msgs, Lbl. and Bull % are the session's.
    - A velocity cell holds `2.41×`, or *forming 12/30* in words, never a
      number.
    - A provisional overnight carries a dagger, with *"provisional until
      09:30"* in the caption.
    - Velocity ≥ 2 keeps `on-accent-container` in either column.
  - **Row expansion:** a button, so it has a keyboard state. A row expands
    to the overnight's counts, labelled count and bull share, and to
    today's session so far (*"today 412 · through 10:58"*, Q32 (a)).
  - **The meta line** names the overnight window once for the whole panel,
    and every row's O/N cell describes that window and no other (S7):
    *"overnight since Fri close, 65.5 h"*. A weekend or holiday window adds *"includes quiet weekend
    hours, so its rate reads low"* (S7).
  - **Bull %:** shown with the labelled count, or *"too few labels"*. It is
    not coloured `bullish`/`bearish` (S8).
  - **The caption** keeps *"Context, never a trade trigger"*. It adds
    *"Velocity compares regular-session messages per minute, and overnight
    messages per hour, with each name's own last 30"*.
  - **Designed states:**
    - loading: a skeleton;
    - nothing counted yet: *"counting started HH:MM ET; the first session
      completes at today's close"*;
    - draining: *"catching up on messages since Fri 18:05 · counted
      through 07:12"*. Each row's O/N cell says *"counting · through
      Sat 09:58"* in words, with no number, until its own walk reaches
      the panel's window; a caught-up row beside it shows its provisional
      figure. The Vel. column follows the same rule for `asOf`;
    - forming: every row says it;
    - a stalled row (S5): its cells say *"StockTwits has returned nothing
      usable for HD since 09:12"* in words, with no number, in `error`
      text only for that sentence (a vendor failure, not a market move);
    - stale: S13's sentence;
    - refused: S5's sentence;
    - error: the request failed, and it says so;
    - populated.
- **`TopRatedBySector`** reads `useSectorConsensus()`, polled every 15
  minutes.
  - **Rows:** the stacked bar and figures stay, from served integers.
  - **The Lead column** becomes the number of leaders covered (*"4 of 5"*).
    A row expands (a button) to its leaders with their weights, counts and
    periods.
  - **The meta line** is S12's.
  - **Designed states:**
    - loading;
    - no seed: *"sector leaders appear once the SPDR seed is built"*;
    - not fetched yet: *"first fetch at the app's next start, or 08:45 ET
      on a trading day if it is already running"* (S9: the start-up
      catch-up normally fetches first);
    - partial;
    - refused;
    - stale;
    - error;
    - populated.
- **Markers.** Both `FixtureMarker`s come off, and `FIXTURE_DETAIL` is
  deleted. **The News page then carries no fixture marker at all**, which
  meets the parent's *Done when* item 5 for News. `News.test.tsx`'s
  *"marks each panel that is still sample data"* and its sr-only detail
  test are rewritten as *"no News panel carries a marker"*.
- **`types.ts`:** `SocialAttentionItem` and `SectorConsensus` are replaced
  by the API's shapes.
- **`format.ts`:**
  - `formatVelocity` (`2.41×`);
  - `formatPeriodMonth`, which formats `YYYY-MM-01` as *"Dec 2026"*
    **in UTC**;
  - `formatPeriodRange`;
  - `formatWindowLength` (*"65.5 h"*).
- **`news.ts`:** wording only:
  - `overnightLabel`: *"since Fri close, 65.5 h"*, with the weekday taken
    in ET from the window's served `start`;
  - `quietHoursNote`;
  - `baselineNote`;
  - `socialStaleNote`;
  - `drainNote`;
  - `consensusCoverageNote`;
  - `consensusExclusionReason`.

  S14 lists what it loses.
- **Settings' sources** reads the real StockTwits row.

---

## Testing

The pure functions get the careful coverage. They are the only place a
wrong number originates. No unit touches the order path, so `-m risk`
matters only through the context-job isolation tests (U4, U8), which are
already `risk`-marked and pick up the new jobs from `context_jobs`.

**U1, the StockTwits provider** (recorded fixtures, no live calls):
- A page parses to ids, aware-UTC times, labels and the cursor.
- `{"basic": "Bullish"}`, `{"basic": "Bearish"}`, `null` and a missing
  `entities` all parse. An unknown label value parses as unlabelled and is
  reported.
- A 404 `Symbol not found` raises `UnknownSymbol`. A 429, a 403 JSON, and
  a 200 with `text/html` each raise `Refused`. Malformed JSON raises the
  shape error.
- `since` is sent exactly when given. The `max` parameter is never sent.
- **An empty page** parses to no messages with its cursor fields as given:
  U0 item 5's recorded fixture, plus hand-made variants with
  `cursor.since` `null`, `0`, absent, and `cursor` absent altogether. None
  of them raises; a body with no `messages` array raises the shape error.
- The limiter's StockTwits bucket is the one drawn on.
- The redacted fixtures contain no `body` and no `user` key. A test walks
  them.

**U2, `social.py`, pure:**
- **Buckets:**
  - 09:29:59 ET and 09:30:00 ET fall in different buckets, and so do
    15:59:59 and 16:00:00, and 12:59:59 and 13:00:00 on a half-day;
  - bucket starts are on the UTC grid in both EST and EDT;
  - the ET calendar day of the fall clock change (2026-11-01) holds 50
    distinct buckets with no collision, and the spring one (2027-03-14)
    holds 46.
- **Windows**, against `calendars.py`:
  - a full session is 13 buckets, and a half-day (2026-11-27) is 7;
  - overnights are 35 buckets on a weekday and 131 over a weekend
    (65.5 h);
  - the fall clock-change weekend (Fri 2026-10-30 to Mon 2026-11-02) is
    66.5 hours, 133 buckets;
  - the 2026-11-27 half-day into Monday is 68.5 hours, 137 buckets;
  - a Monday holiday weekend is 89.5 hours, 179 buckets;
  - every message belongs to at most one window.
- **Coverage → status:**
  - `complete` exactly when one interval spans the window;
  - `counting` while the open interval's end is inside it;
  - `started_late` when the first interval starts inside it;
  - `gap` across a closed interval and its successor;
  - `stalled` for a window ending after the front while `stalled_since`
    is set, and back to `counting`/`complete` once it is cleared;
  - an empty bucket inside coverage is a zero, and outside it is no
    information.
- **Session baseline:**
  - 29 complete sessions is forming and 30 forms;
  - 30 complete in a 45-session span with 15 lost forms, and with 16 lost
    it is forming;
  - incomplete windows are excluded and counted;
  - a zero-mention complete session is a real zero.
- **Overnight baseline:**
  - the same boundaries over overnights;
  - per-hour comparison: a 65.5-hour weekend at the weekday per-hour mean
    gives velocity 1.00, not 3.74.
- **Provisional overnight:**
  - at 89% elapsed it is not printed, and at 90% it is;
  - a walk 31 minutes behind is not printed, and 30 minutes behind is.
- **Velocity:**
  - a full day is `mentions / mean`;
  - a half-day compares per-minute rates;
  - every value is `Decimal`, quantized to 0.01.
- **Bull share:** 19 labelled is withheld and 20 is shown. The share is an
  integer percentage. `labeled = bullish + bearish`.
- **Panel windows (S7):** before 07:45 on a weekday the overnight is the
  one that ended at the latest open, and from 07:45 the one in progress; on
  Monday it is the weekend's from launch. `asOf` is the newest session
  complete for any row. A row whose walk is behind gets `counting` for
  those windows, never an older one.
- **Determinism:** the same rows in any order give the same output.

**U3, the store:**
- A page's buckets, coverage end and cursor commit together. A raise
  between them leaves none written.
- A page from a stale cursor is refused: the stored cursor is already past
  it.
- **The cursor is the page's largest id, never `cursor.since`**: a page
  whose `cursor.since` disagrees with its messages stores the largest id
  and logs `stocktwits_cursor_mismatch` once.
- **An empty page keeps the cursor** for every `cursor.since` variant U1
  parses (`null`, `0`, absent, a number), writes no bucket, passes
  `CHECK last_id > 0`, commits, and extends coverage to the response time.
  An empty page with `more: true` keeps the cursor and does not extend
  coverage.
- **No rewind:** a page whose largest id is at or below the stored cursor
  is refused whole.
- **No-progress bookkeeping:** a no-progress poll sets `last_polled_at`
  and increments `no_progress` without touching the cursor or coverage;
  the fifth sets `stalled_since` to its own time; any progress resets
  both in the same transaction as the page.
- A misaligned `bucket_start` is refused.
- `first_id` keeps the minimum across pages.
- The anchor is the minimum `first_id` over all symbols in the requested
  bucket, or none.
- Migration up, down, up on a scratch DB, and `alembic heads` shows one
  head.

**U4, the job** (a fake provider, a wound clock):
- **Resuming and starting** (behind is measured from the open coverage
  interval's end, S4):
  - a walk whose coverage ends 62 hours ago drains, and its coverage stays
    one interval;
  - **HD's case:** a walk whose newest message is five days old but whose
    coverage ends 20 minutes ago (an empty page then) resumes with no gap,
    after an 84.9-hour break too;
  - a walk whose coverage ends 97 hours ago, with an anchor at the
    previous close, restarts at the anchor and leaves a gap from its old
    end to that close; with no anchor it starts fresh, and the windows
    from its old end through the restart are `gap` (S6). A symbol already
    in the set and one rejoining take the same path;
  - a joiner with no walk starts at the previous close's anchor, and its
    overnight and session complete;
  - a symbol that left and rejoins within 96 hours resumes its own walk;
  - a first start with no anchor is `started_late`.
- **No progress cannot starve the others** (PR #61's re-review): two
  symbols, A always answering an empty page with `more: true`, B with a
  ten-page backlog. B is polled on every cycle and drains to `complete`;
  A takes at most one request per cycle (it goes to the back); after A's
  fifth consecutive no-progress poll it is stalled, `social_walk_stalled`
  is logged once, A is polled at most hourly, and once B is caught up the
  pace drops to 60 seconds outside the 20-second stretch, and the close
  condition is met without A. The same holds with A's answers replaced by
  a page refused for not advancing the cursor, and by a repeated shape
  error. A transport error on A counts toward the five while B's polls
  succeed (A stalls, and the pace and close condition release), and does
  not count when B's polls fail too (a network-wide outage: neither
  stalls). A's first answer that makes progress clears the stall, logs
  `social_walk_resumed`, and its windows can still complete with no gap.
  `stalled_since` is the fifth poll's time.
- **The cursor refresh** (S4): at start, a walk whose cursor is below the
  anchor of the latest close at or before its front sends `since=anchor`
  and counts exactly what `since=cursor` would on the same fake stream.
  This covers a caught-up walk, and HD with its last message Monday 10:00
  and the app stopped Tuesday noon, which on Wednesday sends the anchor of
  Tuesday's close (or Monday's, if Tuesday's front predates it), not
  Monday 10:00's id. With no anchor the cursor is kept, and a stored last
  half hour alone (case 2's bucket) never raises it (2026-12-21).
- **Stopped mid-drain** (the Saturday app's stop): cancelling the job
  between two pages, and during a request, leaves every committed page
  intact, writes nothing for the request in flight, logs the stopped-while-
  behind INFO summary, and the next start resumes from the stored cursor
  with coverage still one interval.
- **Priority:** the oldest `counted_through` goes first, and an overnight
  completes before the session's counts are walked.
- **Pace:** 20 seconds while behind, and from 90% of the overnight window
  until every walk has passed the close even when caught up (07:45 after a
  weekday, with 07:44 at 60 seconds and 07:45 at 20; 20 seconds at 16:03
  while one walk is still before 16:00, 60 once all are past it); 60
  seconds caught up outside that stretch, including the evening tail and a
  caught-up weekend run.
- **Refusals:** a 429 pauses 15 minutes, and three in an hour stop the job
  until the resume time.
- **Unknown and leaving symbols:** a 404 symbol is dropped and logged once.
  A symbol that leaves and rejoins within 96 hours resumes with no gap.
- **`SocialCadence`** across a half-day, a holiday, a weekend and the clock
  change.
- **Rule 9:** the job is in `context_jobs`, so the existing `risk`
  isolation tests cover it. A raise leaves `engine_state.halted`
  unchanged.

**U5, the social route:**
- Cases from a seeded store: populated, session forming, overnight
  forming, provisional overnight, draining, in-session, stale, refused,
  empty and unknown-symbol.
- The overnight's length and window are served once.
- **Every row is pinned to the panel's windows** (S7): each row's
  `session` and `overnight` carry the top-level `asOf` and `overnight`
  edges, whatever its status.
- **The Monday mixed case:** at 08:10 Monday, HD caught up (provisional,
  rate so far, `provisional: true`) beside AAPL still draining (front Sat
  09:58: `status: "counting"`, `velocity: null`, `provisional: false`),
  both under one 65.5-hour `overnight` with `inProgress: true`. AAPL's row
  carries no Thursday-night figure.
- A row whose `asOf` session is `incomplete` (`gap`) shows that reason and
  no velocity, never its own older complete session.
- A stalled row serves `incompleteReason: "stalled"` for both windows past
  its front, and Settings' StockTwits row is `degraded`.
- The rows come back in the server's order.
- No message text is served, and no route serves a history.

**U7, `consensus.py` and the provider:**
- **The roll-up** against a hand-computed fixture with unequal weights. The
  shares sum to exactly 100 under largest remainder, including the tie
  case.
- **Coverage:**
  - `strongBuy` folds into buy and `strongSell` into sell;
  - a leader with no coverage is excluded and the weights renormalise;
  - an all-zero period counts as no coverage;
  - all five uncovered gives no shares.
- **The XLC case:** GOOGL and GOOG with their two weights equal one
  company at the combined weight.
- **The latest period** is chosen regardless of response order.
- **The provider:** U0's recorded responses, including the no-coverage
  shape and a JSON 403, parse. The symbol form U0 finds for `BRK.B` is
  sent.

**U8, the consensus job:**
- Only leaders that are stale (7 days or more), missing, or last answered
  `no_coverage` on an earlier ET day (weekends included) are fetched.
- **The start-up catch-up fetches the due leaders, and the same morning's
  08:45 slot then fetches none** (on a fake clock: start at 07:00, slot at
  08:45). A leader the catch-up failed on is fetched at 08:45.
- A catch-up stopped partway (the Saturday app's stop) leaves the unfetched
  leaders due for the next run.
- A failure is not recorded and is retried on the next run.
- `no_coverage` is re-asked on the next ET day, and not again the same ET
  day (owner, 2026-12-21; S9, S10).
- A seed change fetches only the new leaders.
- The 5-second spacing is honoured on a fake clock.
- The job sits in `context_jobs`, so the `risk` isolation tests cover it.

**U9, the consensus route:** no seed, not fetched, partial, refused, stale
and populated, with both as-of dates. The rows come back in the server's
order.

**U6, U10, the panels:**
- Each designed state renders from a mocked response.
- Both velocity columns, *forming* text, the provisional overnight
  marking, and the withheld share.
- **The Monday mixed case** from U5's response: one meta line naming the
  65.5-hour window, HD's provisional O/N figure with its dagger, and
  AAPL's O/N cell reading *"counting · through Sat 09:58"* with no number.
- The weekend overnight's quiet-hours note appears exactly when the window
  spans a non-session day.
- The month renders in UTC: `2026-12-01` prints *Dec 2026* under a New
  York `TZ`.
- The row expansions work by keyboard.
- No marker appears on News.
- `npm run typecheck` and `npm run test` pass.

**Before every engine change:** `uv run python scripts/run_tests.py -m risk`,
`uv run python -m mypy corollary`, and the two `npm` commands in `web/`.
**Every unit signs off through `uv run python scripts/gate.py`.**

---

## Doc amendments

Each lands with the unit that makes it true, or in U11. As step 8 did, step
9 applies its own share of the parent's list, and step 10 does not re-apply
it.

- **Parent spec, header, *Owner decisions* and step 9's entry.**
  - Step 9's status points here, and *Depends on* loses the stale Q17
    text (accepted 2026-10-01).
  - A short Q31/Q32 entry points to this spec's *Owner decisions*, as the
    Q27/Q28 entry does.
  - All three were made with this spec, updated 2026-12-20 when Q31 and
    Q32 were answered, and updated again the same day when Q30 and Q33
    were: the header and step 9's note say *released 2026-12-20 (Q30)*,
    and the entry covers Q30–Q33.
  - The status becomes "done" in U11.
- **Parent spec, StockTwits Constraints.** The label is
  `entities.sentiment.basic`, an object or `null`, not a string, and
  `since` returns the 30 messages after the cursor. These are added as a
  dated note (U11).
- **Parent spec, decision 10.** A dated note:
  - the walk is contiguous (S2);
  - every message is counted, at all hours, into 30-minute buckets (S3,
    Q31);
  - `truncated` is replaced by `complete`/`counting`/`incomplete` from
    coverage (S6);
  - the session baseline counts complete sessions only, and an overnight
    velocity with its own baseline sits beside it (S7);
  - *"~6 polls per symbol per hour"* is replaced by S5 (U11).
- **Parent spec, *Feeds and budgets*.** The social and consensus rows are
  amended as dated notes, as in *Feeds and budgets* above (U11).
- **Parent spec, *Database*.** The `social_session_count` line is replaced
  by `social_bucket`, `social_cursor` and `social_coverage`, and the
  `analyst_consensus` line gains `analyst_consensus_fetch` (U11).
- **Parent spec, *Frontend*.** The `sortConsensus` / `consensusNet` line is
  superseded by S14 (U11).
- **PRD §7.**
  - The Analyst consensus row: *"top five holdings of each SPDR sector ETF
    by weight, from the SEC N-PORT seed, rolled up weighted by fund weight;
    Finnhub's latest monthly period, checked daily, each leader refetched
    after 7 days"*. This replaces *"top holding"*. *(Corrected after PR
    #61's review: the draft said "checked weekly", but S9 checks daily.)*
  - The Social attention row: the 200 an hour is unpublished, and 180 an
    hour drew no refusal (2026-09-24, 2026-12-20).
  - Applied in U11.
- **PRD §8.3, Social Attention.** Applied in U11, as a dated amendment
  under the bullet. The wording:

  > *Amended (Phase 3 step 9, Q31, Q32).* Every StockTwits message on the
  > social set is counted, at all hours, weekends and holidays included,
  > into 30-minute buckets. Windows are derived from the market calendar.
  > **The headline velocity is regular-session messages per minute**
  > against the mean of the name's last 30 complete sessions, found within
  > 45. **Beside it, an overnight velocity** compares messages per hour
  > since the previous close against the last 30 complete overnights. Each
  > overnight is labelled with its length, and a weekend or holiday
  > overnight reads low because it includes quiet hours. Neither velocity
  > is printed until its 30 windows exist. A window the app could not see
  > completely is shown as incomplete and left out of the baseline. Today's
  > session shows its count so far with no velocity, and the overnight is
  > provisional until the open. Sentiment is the bull share of labelled
  > messages, shown with the labelled count and withheld below 20, with no
  > direction word.
- **PRD §8.3, Top rated by sector.** Five leaders per sector, weighted by
  fund weight. Counts are shown with derived shares. Both as-of dates
  appear. *"refreshes monthly"* becomes *"Finnhub's monthly figure, checked
  daily and refetched after 7 days"* (S9; corrected after PR #61's
  review). Applied in U11.
- **CLAUDE.md, Layout.** `providers/stocktwits.py`, `data/news/social.py`,
  `data/news/social_store.py`, `data/consensus.py` (U11). **The
  vendor-surface paragraph** naming the Phase 3 vendor files stays step
  10's: it also names files from steps 3 and 4. *Planner assumption.*
- **CLAUDE.md, "Where frontend logic lives."** One line beside the
  composite's: social and consensus are server state, and the client
  derives none of it (U11).
- **Code.**
  - `News.tsx`'s page comment above `FIXTURE_DETAIL` (U10).
  - `routes/settings.py`'s StockTwits detail (U5).
  - `ratelimit.py`'s docstring is still true and is unchanged.
  - `scripts/weekday_session.py`'s docstring and
    `tests/scripts/test_weekday_session.py`: the 07:00 trigger (U12, which
    lists each line).
  - `scripts/backfill_verdicts.py`'s docstring, *"`weekday_session.py`
    (08:30 ET)"*, and the matching test docstring in
    `tests/scripts/test_backfill_verdicts.py` (~line 391): **07:00 ET**
    (U12). The script's behaviour does not depend on the time: it asks
    `/api/health` before each session's refresh whatever launched the app.
  - `corollary/engine/scheduler.py` ~line 3697, the comment *"the next
    start's catch-up (typically Monday 08:30)"*: **Monday 07:00**. Applied
    in **U4**, which is already editing `scheduler.py`, so U12 touches no
    engine file. Comment only.
  - **Left as they are, deliberately:** `scripts/probe_phase3_step8.py`
    line 55 and step 8's spec (~lines 1758 and 1768) describe step 8's
    probes, which ran under the 08:30 start and are finished; changing them
    would rewrite a record. Every other `08:30` in the tree is a release
    time (CPI, the R8 seed, fixtures), not the launcher's start.
- **Q33 (b), the 07:00 start, in the specs (applied in U12).**
  - **`2026-11-09-phase-3-steps-5-7-remainder.md`, Q24d.** A dated note
    directly under the Q24d bullet, ~line 299:
    > *Amended 2026-12-20 (Phase 3 step 9, Q33 (b)):* the weekday trigger
    > is **07:00 local**, `StartBoundary` `YYYY-MM-DDT07:00:00`, so step 9's
    > overnight drain is done before an 08:00 read. Only the start moves:
    > the stop, the runway and the at-logon trigger are as below. See
    > `2026-12-20-phase-3-step-9-social-consensus.md`, U12.

    The same bullet's `StartBoundary` example (~line 310) is covered by
    that note. A one-line pointer to it is added beside each of the two
    later places that name 08:30 as the start: the Q25 drain-rate paragraph
    (~line 423; at 07:00 the pre-open runs are **07:15 through 09:15, nine**,
    and 07:00 only when the scheduler is already up, so **18 or 19 runs** a
    weekday rather than 12 or 13, up to about **1,800–1,900 pairs a trading
    day**), and the `backfill_verdicts.py` paragraph (~line 450). The text
    as written stays, as the record of Q24d.
  - **The parent, its Q24d line** (~line 1202): the same dated note,
    shortened to one sentence.
  - **CLAUDE.md and `PRD.md`:** nothing. Neither names 08:30 as the start;
    CLAUDE.md's command line gives only the stop (checked 2026-12-20).
- **`.env.example`:** nothing. StockTwits is keyless, and Finnhub's key is
  already listed.

---

## Order of work

Each unit gives **Status**, **Depends on**, **Files** and **Done when**, as
the parent and step 8 do, plus its rule 9 position, its rule 8 logging and
its `Decimal` handling where they apply. **A unit's status changes in the
same commit as the thing it describes.** Every unit is one pull request
into `master`, and each is sized for one `corollary-engine-dev` or
`corollary-web-dev` dispatch.

**Released 2026-12-20 (Q30 (a)); nothing is blocked.** The order:
1. **U12 first** (the 07:00 launcher). It shares no code or test file
   with U0–U11 (the specs it touches are ones every unit updates), it
   is the smallest unit, and its last step, the trigger's re-registration,
   has to happen before U4 runs live, so that U4's and U11's recorded
   completion times are 07:00 ones. It can run beside U0 and U1.
2. **The social units, U1–U6**, since the baseline clock is the long pole.
   U0 item 2 runs beside them, keyless.
3. **The consensus units, U7–U10**, beside the social ones, since nothing
   is shared. U7's two pending cases wait on U0 item 1.
4. **U11** last.

**U0. Probes. Operational. Item 1 is launched by the owner.**
- *Status:* ~~not started.~~ **Script built and gated 2026-12-20** on
  `feat/step9-u0-probes`, stacked on U1. ~~**No item has run yet;** each
  *Done when* below is open.~~ **Done 2026-12-22, but for item 2 (iii),
  which passes to U11.** Every item ran, 2026-12-21/22, from the scheduled
  probe tasks:
  - item 1 Mon 18:50 ET (the 18:20 run found no `.env` at its path and
    made no call), items 3, 5 and 6 Mon 14:39–14:42, item 2 (i) Mon
    18:07, items 2 (ii) and (iv) Tue 07:02–16:09, item 4 Tue 16:09;
  - the recordings merged in PR #82, and the results are struck into
    *Not verified* 1–4, 7 and 10, and S5's table;
  - **item 2 (iii) cannot run:** U4 merged on 2026-12-22, before the first
    weekend, so the probe refuses, and U4's live Saturday and Monday
    records stand in (U11).
  *Done by the planning session, 2026-12-20:* the keyless shape and paging
  checks (*Constraints*). Notes on the script:
  - `tests/test_hard_rules.py` treats a call named `stream` under
    `scripts/` as a write verb, so the script sends each GET itself, shaped
    exactly as U1 sends it, and parses with U1's `_read_response`.
  - The after-U4 refusal (`u4_merged()`: `social_attention` appears in
    `scheduler.py` here, on `master` or on `origin/master`) applies to items
    2–6, not only the drain.
  - Item 5 takes 4 requests (12 with retries), because each case first
    asks for its donor id. Item 6 walks at most 8 pages plus 5 `since`
    asks.
  - StockTwits recordings keep the response under `payload`, as U1's
    fixture tests require. A fixture without `payload` is skipped by U1's
    tests, not failed, so keep the key.
  - The drain follows S5: a walk stalls at its fifth no-progress poll, is
    retried hourly, and can recover. A transport error counts only when
    another symbol succeeded since. A refusal pauses every symbol (15
    minutes; after a third within an hour, until the first of the three
    plus 2 h), capped at the stop time. A 404 drops the walk for the run.
    Every drain `RESULT` line names the walks stalled or dropped and the
    snapshot names skipped ("walked N of 26").
  - `u4_merged()` fails closed: if git cannot read both `master` and
    `origin/master`, the items refuse while `/api/health` answers. Run
    `git fetch` first, since a stale `origin/master` cannot be detected.
  - Item 5 also records a 2xx or 3xx answer that U1's decode rejects
    (a malformed 200, a 204, a 304), as `p9_empty_page_hd_shape_*`, since
    that is the shape NV10 asks about. A 4xx or 5xx that is not a refusal
    is asked again and recorded nowhere.
  - A refused write prints the JSON refusal line and exits 9.
  - **One StockTwits item at a time** (PR #67): each takes
    `.claude/scratch/phase3_step9_probe/stocktwits.lock`, and a second one
    refuses with exit 10, naming the lock to delete if no probe is
    running and the holder PID to end if it is a hung probe, and recording
    what the operating system said of the holder. A lock whose process is gone (on Windows, also one whose PID
    now belongs to another process: the lock records its holder's creation
    time), or older than 14 hours when its holder cannot be confirmed, is
    taken over; a confirmed holder is held at any age, and an unreadable
    lock under 60 s old is held. So
    items 3, 5 and 6 cannot run during a drain:
    run them after the 18:05 snapshot finishes, or on a weekend outside
    the Saturday drain.
  - Item 1 also writes the two fixtures U7's skipped tests name,
    `p9_stock_recommendation_brk_b` (when exactly one BRK spelling answered
    with data; it records which) and `p9_stock_recommendation_no_coverage`
    (ZZZZQ's answer, when it is a no-coverage one), or says in a `RESULT`
    line why it wrote neither. *In the event (2026-12-21):* two spellings
    answered, so it wrote no `brk_b`; PR #83 un-skipped U7's BRK test on
    the per-spelling recording `p9_stock_recommendation_brk_dot_b_20261221`
    instead, and its no-coverage test on `no_coverage` (ZZZZQ) and on
    `p9_stock_recommendation_spy_20261221`.
  - After a Saturday drain, the Monday line counts from Saturday's
    cursors and says so.
- *What it does:* `scripts/probe_phase3_step9.py`, GET-only (the vendor
  guard walks `scripts/`), recording redacted fixtures (S15).
  1. **`finnhub`** (keyed, run as `uv run --env-file .env python
     scripts/probe_phase3_step9.py finnhub`, so no agent reads the file).
     - It asks `/stock/recommendation` for every current leader, read from
       the database's accepted seed through the app's loader.
     - It also asks for `SPY`, `TSM`, `ZZZZQ`, and the `BRK.B` spellings
       `BRK.B`, `BRK-B` and `BRK/B`.
     - It records the no-coverage shape, the empty count, and each newest
       `period` against the fetch date.
     - It refuses while `/api/health` answers, as step 8's probe did,
       because Finnhub's 60 a minute is per key.
     - That is 59–61 calls, paced at one every 5 seconds.
  2. **`stocktwits-drain`** (keyless). It is a dry run of S2–S5 over the 26
     Markets names. It writes only a JSON summary and its own cursor file,
     and nothing to the database.
     - **(i)** At 18:05 ET on a weekday, it records each name's newest id.
     - **(ii)** At **07:00 ET** the next weekday morning, the launcher's
       start under Q33 (b), it drains from those ids at S5's pace. It
       records the pages, the time it caught up, the time it passed the
       open, and each name's overnight count. *Planner choice:* 07:00,
       so the probe measures the drain the launcher will actually run,
       whether or not U12's trigger is registered yet.
     - **(iii)** It repeats (i) and (ii) over one weekend **as the
       launchers will actually run it** (corrected after PR #61's review):
       it records ids at Friday 18:05; drains at Saturday **09:45** at S5's
       pace and **stops at 10:01** wherever it is, recording the pages and
       each name's front, as the Saturday app would; then drains the rest
       from Monday **07:00**, recording the pages and the caught-up time
       for S5's "ordinary week" Monday row. It also asks once, for one
       name, from Friday 18:05's id on Monday morning, for *Not verified* 7.
       If the Saturday drain cannot run (the machine asleep), the Monday
       drain is recorded against the "no Saturday run" row instead and
       says so. If U4 has merged before that weekend, the probe refuses
       (below) and U4's live Monday record stands in for (iii).
     - **(iv)** It runs through one full session, and records the peak
       backlog and whether the walk kept up.
     - **It may run while the weekday session runs, until U4 is merged**,
       because the app makes no StockTwits call before then. After that it
       refuses while `/api/health` answers, since two pollers would share
       one IP's limit.
  3. **`stocktwits-filter`:** the plain stream against `filter=all` on
     HD, SPY and RBRK, three pairs.
  4. **`stocktwits-recount`:** after item 2 (iv)'s close, a backward `max`
     walk over one mid-volume name's session (RDDT or AAPL). It must equal
     item 2's forward count for that name. It also re-checks id and time
     order over the day.
  5. **`stocktwits-empty`** (keyless, two requests; added after PR #61's
     review): `since` = HD's own newest id, and `since` = the newest id
     seen on SPY's stream a moment earlier, given to HD. Each should be an
     empty page. It records the full response shape (status, content type,
     `messages`, and every `cursor` field, present or absent) as a
     redacted fixture, `tests/fixtures/stocktwits/p9_empty_page*.json`,
     for U1 and U3. If either is not empty (a message arrived in between),
     it asks again, up to three times.
  6. **`stocktwits-old-cursor`** (keyless, about 7–8 requests; added
     after PR #61's re-review, ages widened after its third review): a
     backward `max` walk on HD (two or three pages) to find ids about 1,
     3.5, 4, 8 and 30 days old, then one `since` request from each. The
     4-day (96-hour) id tests past the refresh's own 91-hour worst case,
     and the 1- and 3.5-day ids give the cap a tested age to fall back to
     if it fails. Each
     should return the 30 (or fewer) HD messages after that id, in order,
     with a sensible `more`. It records, per age, the status, whether the
     first returned id follows the cursor, and the cursor fields
     (*Not verified* 7).
- *Files:* `scripts/probe_phase3_step9.py`, its tests (no network),
  `tests/fixtures/{finnhub,stocktwits}/p9_*`.
- *Done when:*
  - each item's `RESULT` lines are struck into *Not verified* 1–4, 7 and
    10, with S5's drain table re-stated from item 2's measured pages,
    including the Saturday drain's; **done 2026-12-22, but for the
    Saturday drain**, which is item 2 (iii)'s and passes to U11;
  - item 5's empty-page fixture is committed, and if its shape is one S2
    does not list, S2 and U1 are amended before U1 merges; **done**: PR
    #82, and the shape is one S2 lists;
  - item 4's recount equals item 2's count exactly; **done**: RDDT's
    session, 33 backward and 33 forward, the same ids;
  - if item 1 shows a `BRK.B` spelling other than the dot, that spelling
    is recorded for U7; **done**: the dot and the dash both answered (as
    `BRK.A`), and the spelling stays the dot (owner, 2026-12-22).

**U1. The StockTwits provider.**
- *Status:* ~~not started.~~ **Built and gated 2026-12-20** on
  `feat/step9-u1-stocktwits-provider`. The limiter already held
  `api.stocktwits.com`'s bucket and the GET-only guard already walks every
  provider file, so neither `ratelimit.py` nor `test_hard_rules.py`
  changed. The cursor fields are optional and passed through as served; the
  provider decides nothing about them. A timeout or connection failure
  raises `TransportFailed`, which S15 does not name. ~~The hand-built
  empty-page fixture stands until U0 item 5's recording replaces it.~~
  **Replaced 2026-12-22:** the empty-page tests read U0 item 5's two
  recordings, and `hand_u1_since_empty.json` is deleted. Its guessed
  cursor was the recorded one, so no assertion changed.
- *Depends on:* nothing. U0's fixtures replace the hand-built ones when
  they land.
- *What it does:* S15: `stream(symbol, *, since=None)`, its typed page and
  errors, the limiter bucket, and a redacted replacement for step 0's
  fixture. **The typed page carries the cursor fields as optional**
  (`since: int | None`, `more: bool | None`), so an empty page with any of
  them missing parses (S2, *Not verified* 10); the provider decides
  nothing about the cursor, which is the store's job (U3).
- *Rule 9:* a provider. It imports nothing from `engine` or `api`.
- *Rule 8:* errors carry the status, the content type and the symbol,
  never a body.
- *Files:* `corollary/data/providers/stocktwits.py`,
  `tests/data/providers/test_stocktwits.py`, `tests/fixtures/stocktwits/`.
- *Done when:* U1's tests pass, `tests/test_hard_rules.py` passes with the
  new file under the GET-only guard, mypy is clean, and the gate is green.

**U2. Social counting, pure.**
- *Status:* ~~not started.~~ **Built and gated 2026-12-20** on
  `feat/step9-u2-social-counting`, including the panel's two windows
  (`social_panel`) and `stalled`. Choices the spec leaves open, each a named
  constant or a docstring rule:
  - `ROUND_HALF_UP` for the bull share and the 0.01 quantum;
  - only the velocity and the per-window baseline (`perWindow`) are
    quantized to 0.01; the per-minute or per-hour mean behind them stays
    exact, since a quiet name's ~0.003 a minute would round to zero;
  - a formed all-zero baseline prints no velocity;
  - the provisional rate runs to `counted_through`, not to now;
  - `started_late` and `gap` outrank `stalled`;
  - a window wholly before a walk's first coverage predates the walk and
    counts in neither tally. The window the walk began inside is
    `started_late` and counts, so a new name reads *"12 of 30 (3
    incomplete)"*, as S7's example does. Served on its own, a predating
    window still reads `started_late` (S6).

  **For U5:** the API row has no field for the stall time that the row's
  wording needs (*"HD stalled at 09:12"*). `PanelRow` carries
  `stalled_since`.
- *Depends on:* nothing (a typed page is a plain dataclass).
- *What it does:* S3, S6, S7, S8:
  - bucketing on the UTC grid;
  - the session and overnight windows from the calendar;
  - status from coverage, including `stalled` (S5, S6);
  - both baselines and both velocities, including the provisional
    overnight;
  - **the panel's two windows** (S7, added after PR #61's review): the
    `asOf` session from the rows' coverage, the overnight from the clock
    and the calendar, and each row's figures for exactly those two,
    whatever its status. Pure, so U5 only serialises it;
  - the bull share.
- *Decimal:* velocities and baseline means in `Decimal`, quantized to
  0.01.
- *Files:* `corollary/data/news/social.py`,
  `tests/data/news/test_social.py`.
- *Done when:*
  - U2's tests pass, including every boundary listed under *Testing*: the
    09:30, 16:00 and 13:00 bucket edges, both clock changes, the 35-, 131-,
    133-, 137- and 179-bucket overnights, 29/30 and 15/16-lost baselines, the 89/90%
    provisional rule, the 19/20 label threshold, and the panel windows'
    choice (07:44 vs 07:45 for the in-progress overnight, the Monday mixed
    case with every row on one window);
  - the gate is green.

**U3. Social schema and store.**
- *Status:* ~~not started.~~ **Built and gated 2026-12-20** on
  `feat/step9-u3-social-store`: migration `0022` (down to `0021`; the
  number may change at merge), the three models, and `social_store.py`.
  Choices for U4 to honour:
  - The caller owns the transaction, and **begins every write transaction
    with `take_write_lock`** (`BEGIN IMMEDIATE`), so the store's cursor
    reads and its writes are one unit even with a second process on the
    database. **Fetch the page first, then take the lock**, and hold it
    only around the store calls: the watchdog's halt write waits on it
    for 5 s at most. Every read the store makes goes to the database
    (`populate_existing`), never to a row the session cached before the
    lock. Everything checkable is checked before the first write.
    `load_symbol_counts` takes no lock and reads coverage before buckets,
    so a window is never served complete without its last bucket (PR #66).
  - **The caller passes the `since` it sent** (`requested_since`) to
    `apply_page` and `record_no_progress`. If another writer moved the
    cursor meanwhile, the answer is refused (`PageResult.OUTDATED`, or
    `PollBookkeeping.outdated`; rule `social_since_outdated`) and writes
    nothing, empty page or not, so a late answer can neither mark a behind
    symbol caught up nor count toward a stall: re-read the cursor and poll
    again. `STALE` keeps its meaning, a page overlapping the current
    cursor, counted as no progress. Re-read the cursor after `open_walk`
    returns `NEW` or `RESTARTED` and after `refresh_cursor` returns one. A
    plain request sent without `since` (S4 case 3) is not a poll of the
    walk and is never recorded as one.
  - **A page that repeats an id raises `ValueError`** before anything is
    written. U4 checks for a repeated id before opening a transaction and
    records it as a shape error (`record_no_progress`), so it stalls the
    symbol after five rather than blocking it.
  - **`load_symbol_counts(rows_from=...)`** serves only buckets at or after
    the bound, while coverage comes back whole, so a window before the
    bound inside complete coverage would read as zeros. U5 passes the
    earliest start of every window it reads, baseline included, and
    checks it.
  - **Two log lines move to U4.** `stocktwits_cursor_mismatch` and
    `stocktwits_empty_more` are once per symbol per day, and that needs
    state the store does not keep, so the store returns
    `PageOutcome.since_mismatch` and `PageResult.EMPTY_MORE` instead. The
    store itself logs the refused page, the stall and the resume.
  - A no-progress poll for a symbol with no walk yet raises `NoWalk`: the
    cursor row exists only once `open_walk` creates it.
  - `open_walk` never lowers a cursor and returns `WalkStart` (`NEW`,
    `RESTARTED` or `CONTINUED`). A `start_at` at or before the walk's
    front **continues** the walk: no new interval, no gap, stall state
    untouched, and **the cursor never moves**: a larger cursor offered
    there names a message at or before the front that was never counted
    (a late arrival), and `since` is exclusive, so raising past it would
    lose it. The next poll drains from the stored cursor instead. That is S4 case 3 for a symbol that posted nothing since
    its front, which is lossless because ids are time-ordered. Only
    `RESTARTED` records a gap.
  - **A page with any id at or below the cursor is refused whole**, not
    only one wholly below it (S2: no answer can cause a recount).
  - Coverage never moves backwards.
  - An empty page saying `more: true` stores `more = True` (S2: the symbol
    stays behind); every other no-progress poll leaves `more` alone.
  - `close_at_or_before` looks back 10 days, then keeps the cursor.
- *Depends on:* U2's dataclasses.
- *What it does:*
  - the migration (number at merge) for `social_bucket`, `social_cursor`
    and `social_coverage`;
  - the models;
  - `social_store.py`: apply a page (buckets, coverage end and cursor in
    one transaction, under S2's rules: the cursor is the page's largest id,
    an empty page keeps it, nothing rewinds), open a coverage interval,
    read an anchor, read a walk's front (the open interval's end, for S4's
    cap), raise a cursor to the anchor (S4's refresh), record a
    no-progress poll and a stall (`no_progress`, `stalled_since`, S5), and
    load the buckets and coverage a response needs.
- *Rule 9:* imports only `corollary.db`, `corollary.calendars` and the
  pure sibling.
- *Files:* `corollary/db/models.py`, a migration,
  `corollary/data/news/social_store.py`, tests.
- *Done when:*
  - the store tests pass, including the all-or-nothing page and a
    misaligned bucket refused;
  - the migration goes up, down and up on a scratch DB, and `uv run alembic
    heads` shows one head;
  - the gate is green.

**U4. The social job.**
- *Status:* ~~not started.~~ **Built 2026-12-20, fix round 2026-12-21**
  (stacked on U6), on
  `feat/step9-u4-social-job`: `corollary/data/news/social_walk.py` (what
  one slot does), `SocialCadence` and the job in `scheduler.py`, and
  `ServiceRegistry.stocktwits_provider()` in `api/deps.py`, so `:app`,
  `:dev_app` and `:headless_app` all poll StockTwits, as S13 says. Choices:
  - **No separate catch-up body.** A symbol is placed the first time a
    slot sees it (start-up, a joiner, a returner); the first slot comes
    20 s after start. U5 reads "no request yet" as no run, failure or
    skip, and a catch-up placing walks without a request would be one.
  - **One request per slot**, so a refusal pauses the job by moving
    `next_run` (U5's contract). With no provider the job wakes hourly.
  - **The write lock** (`take_write_lock`) begins every write transaction
    and is **never held across a request**: placement commits before the
    request, a page's writes begin after the response. Every request's
    `since` is read from the database just before the fetch and passed as
    `requested_since`; an `OUTDATED` answer neither rotates the symbol
    nor counts toward a stall.
  - A page that repeats an id is recorded as a shape error before any
    transaction opens, so five in a row stall the symbol rather than
    block it.
  - A transport error counts toward the stall only if another symbol's
    request was answered since this symbol's last poll.
  - **A fresh walk's failures are counted in memory.** It has no
    `social_cursor` row, so the walker counts its counted transport errors,
    shape errors and repeated-id pages itself, and the fifth stalls it as
    S5 says: it leaves "behind", it is polled at most hourly, and
    `social_walk_stalled` is logged with `cursor: null` and
    `held_in: "memory"`. Any plain answer the store accepts clears it and
    logs `social_walk_resumed`, an empty one included (the fresh-walk
    `EMPTY`). The stall does not survive a restart or the symbol leaving
    the set. Neither the panel nor Settings can show it, since both read
    the database: a first-start symbol reads `started_late` on the panel
    and is not named in Settings' stalled list. Only the log says it.
  - A fresh walk the store refuses to open goes to the back and is not
    "behind" (rules audit); it is asked once a cycle and never stalls.
  - **One app process at a time** (PR #70's review). Each process's
    limiter is in memory, so a second app on another port beside the
    launcher doubles the rate past the ~200-an-hour limit and both are
    refused (nothing is lost). The documented setups run one process: the
    Vite proxy targets port 8000, and the weekday launcher stands down
    when an app answers there. `:dev_app` keeps polling, so a day the
    owner edits on it still counts; CLAUDE.md states the rule beside the
    entry points.
  - The drain-caught-up summary is logged once per process; the two
    once-a-day lines (`stocktwits_cursor_mismatch`,
    `stocktwits_empty_more`) are WARNING. `ScheduledJob.on_cancel` gives
    the Saturday stop its stopped-while-behind summary.
  - **`gap`, not `started_late`, after a restart** more than 96 h behind
    with no anchor: S6's derivation gives `gap`, the test asserts it, and
    S4 and the Testing list now say so (owner, 2026-12-21). Two processes
    fresh-starting the same never-seen symbol within a few seconds can
    record a small false gap.

  *Live, 2026-12-24:* **the weekday part of the live *Done when* is met**,
  on 2026-12-24, the first weekday after a weekday with a full 07:00
  start (launched 07:00 ET). 2026-12-23 did not count: the app started at
  03:25 ET after a restart, not at 07:00; the machine then slept on a flat
  battery from 08:06 to 13:04 ET, about five hours; and it crashed at
  about 15:39 ET. The three times, for all 27 rows (the 26 Markets symbols
  and AMD, a position), beside S5's 07:00 estimates:
  - the walk caught up at **07:37 ET** (`social_drain_caught_up`, 111
    requests; estimate ~07:15–07:40);
  - every overnight was first provisional at **07:48 ET** (estimate
    07:45). The morning poll runs every two minutes, and at 07:46 the rows
    still missing were quiet names last polled at 07:06–07:09, more than
    30 minutes earlier;
  - every overnight was `complete` at **09:40 ET** (estimate ~09:40).

  Sessions: every walk passed the 13:00 ET half-day close at 13:10 ET
  (`social_session_closed`, 27 symbols), and each symbol's stored coverage
  spans that session. This is from the log and the stored coverage only:
  the app stops at 18:05 ET, so the route has not yet served that session.
  The route did serve 2026-12-23's session `complete` for all 27 rows
  (read 2026-12-24 09:20 ET). **Still open:** the Saturday part
  (2026-12-26) and the Monday part (2026-12-28), which also stands in for
  U0 item 2 (iii).
- *Depends on:* U1, U2, U3.
- *What it does:* S1, S4, S5, S13:
  - `SocialCadence` and the `social_attention` job;
  - its start-up catch-up: the drain, the 96-hour cap measured from the
    coverage end, restarts at the anchor or fresh, joiners, and the cursor
    refresh (S4);
  - the no-progress rule: rotation to the back, the five-poll stall, the
    hourly retry, and the two log lines (S5);
  - its behaviour when cancelled mid-drain (the Saturday app's stop, S5),
    with the stopped-while-behind INFO summary (S13);
  - the set built from Markets ∪ paper positions;
  - the selection rule, the two paces, refusals and unknown symbols;
  - `ContextServices.stocktwits`, wired in the lifespan for `:app`,
    `:dev_app` and `:headless_app`.
- *Rule 9:* a context job, listed in `context_jobs`, so the `risk`
  isolation tests cover it. No socket, no runtime.
- *Rule 8:* a failure is logged with `rule` and `inputs`. One INFO summary
  per caught-up drain and per closed session window, each with its
  correlation id.
- *Files:* `corollary/engine/scheduler.py`, `corollary/api/app.py`
  (wiring), tests.
- *Done when:*
  - the job tests and `-m risk` pass, and the gate is green;
  - **live, on the first weekday after a weekday under the 07:00
    launcher** (U12's trigger registered): every Markets symbol's
    overnight is `complete` (or `started_late`, if that was the first
    start). **Three times are recorded in U4's status**, beside S5's
    07:00 estimates: when the walk caught up (estimate ~07:15–07:40), when
    the provisional overnight first printed (07:45), and when it completed
    (~09:40). Every symbol's session is `complete` by 18:05 ET;
  - **live, on the first Saturday after merge:** the audit app's
    stopped-while-behind summary is recorded in U4's status: requests made,
    and the oldest front at the stop (S5 estimates about 45 requests);
  - **live, on the first Monday:** the weekend overnight is `complete`, and
    the same three times are recorded beside S5's table, against the
    "ordinary week" row when Saturday's drain ran (estimates ~08:00–08:35,
    the same, and ~09:40) and against the "no Saturday run" row when it
    did not (~08:15–08:50), saying which.

**U5. The social route.**
- *Status:* ~~not started.~~ **Built and gated 2026-12-20** on
  `feat/step9-u5-social-route`. Choices:
  - `corollary/api/social.py` is the one reader both the route and
    Settings print from (as `api/composite.py` is for step 8), so the
    panel and the Settings row cannot disagree.
  - **No stall-time field.** A stalled row serves `incompleteReason:
    "stalled"`, and U6 words it from the row's `countedThrough`, the
    front the walk stalled at.
  - **What the route reads from U4** (contract, in `api/social.py`'s
    docstring): `refusedUntil` is `JobStatus.next_run` while a `Refused`
    failure is the job's latest outcome (later than any success or skip);
    "before the first request" is no cursor row and no run; unknown
    symbols come from `app.state.social_unknown_symbols`.
  - Settings, where the spec names no state: after the first request but
    before any window completes is `connected` (a first day is not a
    fault); counts stored but no job scheduled is `degraded` ("not
    polling"); "draining past the open" is a `more = True`, unstalled walk
    whose front is before the latest open that has passed. Symbols
    StockTwits answered 404 for are left out of the stalled and draining
    wording.
  - **The StockTwits row never reads `connected` over a dead job:** a
    stopped job, or a latest outcome that is a failure other than a
    refusal, is `degraded`, naming the error type and the last success.
    The refusal wording gives the last refusal, not when refusals began,
    since `JobStatus` keeps only the newest failure, and a refusal stays a
    refusal after its retry time passes. A failed social read serves a
    `degraded` StockTwits row and logs `social_source_read_failed` with its
    traceback (redacted by `logsetup`); the other sources still answer
    (PR #66). Every engine is built with `hide_parameters=True`, so that
    traceback names the SQL but never a bound value (owner, 2026-12-21).
  - **Finnhub's row is true now:** `connected` with the key, naming what
    it serves (market cap, the news feed, the earnings calendar);
    `disconnected` without it. Sector consensus joins the list with U9.
  - **The rows bound fails loudly** (PR #66): the reader computes the
    earliest window the panel reads (each shown window, the 45 before it,
    today's session) and raises `RowsBoundTooLate` if the rows it loaded
    start later, so a too-late bound is a 500, never a short baseline.
  - With no `asOf`, the panel is stale only if some walk began at or
    before the expected session's open.
  - `NowDep` moved to `api/deps.py`, so no route imports another.

  *Live, 2026-12-24 09:20 ET:* **the weekday part is met.** The route
  served 2026-12-23's session and the overnight after it (2026-12-23
  21:00Z to 2026-12-24 14:30Z, `hours` 17.5), every row with
  `baseline.forming` true and its count on both (AAPL: session 0
  complete; overnight 0 complete, 1 incomplete; `baselineNeeds` 30).
  **Still open:** the Monday part (2026-12-28).
- *Depends on:* U2, U3. It can be built before U4 on a seeded store.
- *What it does:* `GET /api/news/social` (*API*), its schemas, and
  Settings' StockTwits row. **Every row is pinned to the panel's `asOf`
  session and its one overnight window** (S7, *API*): the route takes the
  two windows from U2's pure function first, then each row's figures for
  them, and never a row's own latest complete window.
- *Files:* `corollary/api/routes/news.py`, `corollary/api/schemas.py`,
  `corollary/api/routes/settings.py`, `web/src/lib/types.ts` (the backend
  tests check the API against it), tests.
- *Done when:*
  - the route tests pass, covering every case listed under *Testing*;
  - the gate is green (backend and web parts, since `types.ts` changes);
  - once U4 has run a weekday, the live route serves that session and that
    overnight, each with its forming count, and the overnight window's
    length;
  - **live, on the first Monday morning while a walk is still draining:**
    every row's `overnight` carries the weekend window's edges, the
    draining rows `counting` with no velocity (recorded with one example).

**U6. News: the real Social Attention panel.**
- *Status:* ~~not started.~~ **Built and gated 2026-12-21** on
  `feat/step9-u6-social-panel`: `useSocialAttention()`, the panel's states
  over U5's route, the social fixtures moved to
  `web/src/test/socialFixtures.ts`, and `SocialAttentionItem` deleted.
  Where the API serves no field, the panel words around it rather than
  invent one:
  - the drain note gives no start ("catching up on messages · counted
    through X", X the earliest `countedThrough` still counting);
  - a refusal gives only `refusedUntil` ("counts resume by 16:05 ET");
  - before any session completes: "No session is complete yet; counted
    through X", and when the first one completes;
  - a stalled row reads "Stalled at <front>: StockTwits returned nothing
    usable five times running".
  - Msgs, Lbl. and Bull% show only for a complete session. Stale is
    `caution`; refused and stalled are `error` (a vendor failure). Times
    are 24 h ET, with the weekday when not today.

  *Live, 2026-12-24 09:20 ET:* **the weekday part and "no marker" are
  met**, before the open, on the News page served by a Vite dev server
  proxying to the running app. The meta line read "StockTwits mentions ·
  Session Wed, Dec 23 · overnight since Wed close, 17.5 h". All 27 rows
  were on those two windows, the overnight still provisional, and each
  said "baseline forming — 0 of 30" for the session and "baseline forming
  — 0 of 30 (1 incomplete)" for the overnight (the cell shows "forming
  0/30"; the full sentence is its title and screen-reader text). News
  renders no marker. The evidence is the page's text, not a screenshot:
  the snapshot tool timed out twice. **Still open:** the Monday part
  (2026-12-28).
- *Depends on:* U5.
- *What it does:*
  - `useSocialAttention()` and its fetcher;
  - the panel's columns, expansion and states (*Frontend*);
  - the marker off;
  - `formatVelocity` and `formatWindowLength`;
  - the wording helpers;
  - the social fixtures moved to `web/src/test/socialFixtures.ts`;
  - the client derivations S14 lists, removed.
- *Files:* `web/src/pages/News.tsx`, `web/src/lib/{api,queries,types,news,format,mockData}.ts`,
  `web/src/test/socialFixtures.ts`, `News.test.tsx`, `news.test.ts`.
- *Done when:*
  - typecheck and test pass, and the gate is green;
  - **live, on a weekday morning:** the panel shows its `asOf` session
    and its one overnight window, every row on those two (provisional
    before the open, S7). Every row
    says *"baseline forming — N of 30"* for both, and the meta line names
    the overnight's length;
  - **live, on a Monday:** the quiet-hours note shows, and while any walk
    is still draining its row's O/N cell reads *"counting · through …"*
    under the weekend header, never a weekday-night figure;
  - no marker.

**U7. Finnhub recommendations and the roll-up, pure.**
- *Status:* ~~not started.~~ **Built and gated 2026-12-20** on
  `feat/step9-u7-finnhub-consensus`. ~~**Pending U0 item 1**, each one
  skipped test: the `BRK.B` spelling (`FINNHUB_CLASS_SHARE_SEPARATOR`, read
  only by `finnhub_symbol()`) and the no-coverage shape (`is_no_coverage()`,
  matching `[]` until a recording says otherwise).~~ **U0 item 1 answered
  both on 2026-12-21** (the dot; `[]`), and both tests run on its
  recordings, which also brought the two share-class aliases (*Owner
  decision — 2026-12-22*). The calendar, news and
  consensus reads now share one 401/403/429 refusal helper. Exclusion
  reasons are `no_period` and `all_zero`. The two questions it left for
  U8/U9 were answered on 2026-12-21 (*Owner decisions — 2026-12-21*): a
  no-coverage newest answer drops the leader (`no_coverage`) and it is
  re-asked daily, and the period range covers only the leaders in the
  bar.
- *Depends on:* U0 item 1, for the `BRK.B` spelling and the no-coverage
  shape. It can be built on the AAPL fixture first, with those two cases
  pending.
- *What it does:*
  - `FinnhubProvider.recommendations(symbol)`, returning typed periods, a
    typed `no_coverage`, and the existing JSON-403 refusal;
  - `consensus.py`: the latest period, the shares, the weighted roll-up
    and largest remainder (S10, S11), and **`leader_holdings(seed)`**, the
    join from `SpdrSeed.leaders()`'s symbols back to `seed.rows`' weights,
    keyed by ETF, each fund's leaders as its own rows (S11).
- *Decimal:* weights from the seed are `Decimal`, and the shares stay
  `Decimal` until the integer rounding.
- *Files:* `corollary/data/providers/finnhub.py`,
  `corollary/data/consensus.py`, tests, `tests/fixtures/finnhub/p9_*`.
- *Done when:* U7's tests pass, including the XLC two-class case, the
  rounding tie, and `leader_holdings` on a seed where one symbol is held by
  two funds with different weights (each fund gets its own weight), and
  the gate is green.

**U8. Consensus schema, store and job.**
- *Status:* built 2026-12-21 on `feat/step9-u8-consensus-store`, in two
  commits: `934d5c8` (the schema, the store and the job body,
  `corollary/data/consensus_store.py`), and a second with the
  `analyst_consensus` job, its catch-up and `ContextServices.finnhub_recommendations`.
  Choices made:
  - **The no-coverage rule re-asks on any earlier ET day**, not the
    previous trading day, so the Saturday app's catch-up also re-asks a
    Friday `no_coverage`: one extra call per such leader.
  - **A store-write failure stops the run**: it is the database's, which
    every later symbol would hit too, and every leader stays due.
  - **Any request exception is isolated to its symbol**, logged under rule
    8 and retried at the next run. A 401/403 stops the run.
  - **No overlapping runs, by the scheduler rather than a lock**: one task
    per job awaits the catch-up before it asks for the first slot and each
    run before the next, and the job cannot be woken. A catch-up that
    overruns 08:45 is followed at once by the slot, which finds the leaders
    it fetched fresh (`tests/engine/test_consensus_job.py`).
  - **Finnhub consensus errors carry `status`**, so a 401, a 403, a 429 and
    a 5xx are told apart in the log without quoting the body.
  - The catch-up and the slot share one `ConsensusFailures` per job, and
    their summaries carry the phase `catch_up` or `slot`.

  The tests, `-m risk` and the gate passed on the branch. ~~The **live**
  Done-when below is pending until after merge.~~

  *Live, 2026-12-23 and 2026-12-24:* **the live *Done when* is met; U8 is
  done.** Each run's INFO summary (`analyst_consensus_run`), times ET:
  - 2026-12-23 03:26, `catch_up`, the first start after merge (a 03:25
    restart): 55 of 55 leaders fetched, 55 `ok`, 0 no coverage, 0 failed;
  - 2026-12-23 13:04, `slot`: fetched 0, 55 fresh. This is the 08:45
    slot, run late because the machine was asleep at 08:45;
  - 2026-12-23 15:41, `catch_up`, the restart after the crash: fetched 0;
  - 2026-12-24 07:00, `catch_up`: fetched 0;
  - 2026-12-24 08:45, `slot`: fetched 0.

  Every later run fetched none and failed none, so none of the three
  exceptions was needed (`retried` and `rechecked_no_coverage` empty, no
  leader new to the seed).
- *Depends on:* U7.
- *What it does:*
  - the migration (number at merge) for `analyst_consensus` and
    `analyst_consensus_fetch`;
  - the models and the store;
  - the `analyst_consensus` job at 08:45 ET with its catch-up;
  - `ContextServices.finnhub_recommendations` (S9, S10, S13).
- *Rule 9:* a context job in `context_jobs`.
- *Rule 8:* a failed symbol is logged with `rule` and `inputs`, and one
  INFO summary per run.
- *Files:* `corollary/db/models.py`, a migration, a store module beside
  `consensus.py`, `corollary/engine/scheduler.py`, `corollary/api/app.py`,
  tests.
- *Done when:*
  - the tests and `-m risk` pass, `alembic heads` shows one head, and the
    gate is green;
  - **live** (restated after PR #61's review and re-review): **the first
    run after U8's merge is pulled** (normally the next app start's
    catch-up, at the 07:00 launch or in the Saturday app, or the 08:45 slot
    if the app was already running) **fetches every current leader**, and
    **every later run that day and the next**, catch-ups and slots alike,
    **fetches none, except exactly three kinds of leader, each recorded as
    such:** one the earlier run **failed on**, which S9 retries at the next
    run (the 08:45 slot the same morning); one **new to the seed**, which a
    seed change brings in at the next run after it (a Monday 09:00
    `spdr_holdings` change lands after 08:45, so Tuesday's 07:00 catch-up
    fetches it); and one whose last answer was **no coverage on an earlier
    ET day**, asked again at the next day's first run, weekends included,
    and listed under `rechecked_no_coverage` (owner, 2026-12-21; S9).
    Anything else fetched is a failure of the Done-when. Each
    run's INFO summary is the evidence, recorded with its phase
    (`catch_up` or the slot). A Saturday stop partway is recorded as such,
    with the rest fetched at the next start. The catch-up is not made a
    no-op or deferred to make 08:45 the first fetch (S9).

**U9. The consensus route.**
- *Status:* ~~not started.~~ **Built and gated 2026-12-21** on
  `feat/step9-u9-consensus-route` (`e7a4ea2`, PR #78, stacked on #73):
  `GET /api/news/consensus`, read by `corollary/api/consensus.py`, its
  schemas, and Settings' Finnhub row naming analyst consensus. ~~The live
  Done-when below is pending until after merge.~~ *Live, 2026-12-23 03:32
  ET:* **the live *Done when* is met; U9 is done.** The route served
  eleven sectors, the seed's report date 2026-09-30 and the period range
  2026-12-01 to 2026-12-01. **Owner, 2026-12-21,
  accepted all three choices the build made:**
  - **A Finnhub refusal is remembered for the route.** U8 stores nothing
    when `/stock/recommendation` answers 401/403, so the job records the
    latest refusal and its status in `ConsensusRefusal`
    (`corollary/data/consensus_store.py`, wired through `scheduler.py` and
    `app.py` like the social job's unknown symbols). It is in memory only:
    the next successful fetch or a restart clears it.
  - **Stale means more than 14 days by exact elapsed time**
    (`STALE_AFTER_DAYS`), so a fetch exactly 14 days old is not stale.
    U8's 7-day refetch counts New York calendar days; the two rules differ
    on purpose.
  - **A refusal outranks a missing key** in `unavailableReason`: refusal,
    then missing key, then nothing fetched yet.
- *Depends on:* U8's store and U7's roll-up. It can be built on a seeded
  store.
- *What it does:* `GET /api/news/consensus` (*API*), its schemas, and
  Settings' Finnhub detail.
- *Files:* `corollary/api/routes/news.py`, `corollary/api/schemas.py`,
  `corollary/api/routes/settings.py`, `web/src/lib/types.ts`, tests.
- *Done when:* the route tests pass and the gate is green. **Live:** the
  route serves eleven sectors, with the seed's report date and the period
  range.

**U10. News: the real Top rated by sector panel.**
- *Status:* ~~not started.~~ **Built and gated 2026-12-21** on
  `feat/step9-u10-sector-panel`: `useSectorConsensus()` over U9's route,
  the panel's states and leader expansion, `formatPeriodMonth` and
  `formatPeriodRange` in UTC, the fixture `SectorConsensus` deleted and the
  response type renamed to it, `consensusNet`/`sortConsensus` and
  `SECTOR_CONSENSUS` removed (S14), the builders in
  `web/src/test/consensusFixtures.ts`, `FIXTURE_DETAIL` and the marker
  gone, so News carries no marker. The server's not-fetched reason is
  mirrored in `types.ts` and pinned by `tests/api/test_schema_contract.py`.
  **Owner, 2026-12-21:** a sector none of whose leaders has been fetched
  reads "leaders not fetched yet", and one where only some have reads "no
  analyst coverage among the leaders fetched so far" (S11's sentence claims
  the leaders were asked); the meta line keeps the year ("as of Jun 30,
  2026"), because a stale seed can be from an earlier year. The same commit
  names the Social Attention and "also …" toggles' `aria-controls` only
  while their detail rows exist, as U10's own toggle does.

  *Live, 2026-12-23 13:10 ET, repeated at 13:20:* **the live *Done when*
  is met; U10 is done.** The News page, served by a Vite dev server
  proxying to the running app, showed eleven sectors, each with 5 of 5
  leaders, under "Leaders from SPDR holdings as of Sep 30, 2026 · Finnhub,
  Dec 2026 · checked Dec 23, 2026", and no marker anywhere on News.
- *Depends on:* U9.
- *What it does:*
  - `useSectorConsensus()`;
  - the panel's states;
  - the leader expansion;
  - `formatPeriodMonth`, in UTC;
  - the marker off;
  - `FIXTURE_DETAIL` deleted, if U6 has landed, else here;
  - the consensus fixtures moved to `web/src/test/consensusFixtures.ts`.
- *Files:* `web/src/pages/News.tsx`, `web/src/lib/*`,
  `web/src/test/consensusFixtures.ts`, the tests.
- *Done when:*
  - typecheck and test pass, and the gate is green;
  - **live:** eleven sectors show with both as-of dates, and the panel
    carries no marker. Once U6 has landed too, News carries no marker
    anywhere.

**U11. Live record, doc amendments and statuses.**
- *Status:* ~~not started.~~ **In progress since 2026-12-23.** Its running
  record is kept outside the repo and is written up here at its stop.
- *Depends on:* U4, U6, U8, U10.
- *What it does:*
  - **Records three consecutive `complete` sessions and three consecutive
    `complete` overnights**, one of them a weekend's, for every Markets
    symbol.
    - A day lost to the machine (Modern Standby, a crash, a restart) rather
      than the code does not break the run, as long as the next start comes
      within 96 hours: the drain recovers it, and only the recorded
      completion time moves.
    - A loss beyond 96 hours moves the three later, as step 8's U6 did.
  - **Records, on each of the first ten trading days under the 07:00
    launcher**, weekdays and Mondays apart and beside S5's 07:00
    estimates, the time each day's walk caught up, the time its overnight
    first printed provisionally, and the time it completed. Q33 is
    answered, so this no longer decides the start time; it is what shows
    whether a weekday's overnight is in fact ready for an 08:00 read, and
    re-states S5's table from measurements.
  - Records one session where U0 item 4's backward recount equals the
    job's stored count for that symbol.
  - Records the consensus job's first fetch (whichever run made it, S9)
    and the no-op runs that day and the next.
  - **Records the first four Saturdays' social drains** (requests, the
    oldest front at the stop, from the stopped-while-behind summary) beside
    the following Monday's times, so S5's "ordinary week" Monday row is
    re-stated from measurements. A Monday whose Saturday run did not happen
    is recorded against the "no Saturday run" row.
  - Applies every item under *Doc amendments* and sets the parent's step 9
    to done.
- *Files:* this spec, the parent, `PRD.md`, `CLAUDE.md`.
- *Done when:*
  - the parent's step 9 *Done when* holds (*"both panels are real, the
    baseline says how many sessions it has, consensus shows both as-of
    dates, and both markers are off"*), with the evidence recorded here;
  - **the baselines forming to 30 are not part of step 9's Done when.** The
    parent's *Done when* already says the social baseline needs 30
    sessions. Each completion is a dated note added here when it happens.

**U12. The weekday launcher starts at 07:00 ET (Q33 (b)).**
- *Status:* ~~not started.~~ **Built and gated 2026-12-20** on
  `feat/step9-u12-launcher-0700`: items 1–4 done, plus PR #61's review's two
  minor items. The half-day and EDT launch instants and the half-day
  window test moved to 07:00; the two Good Friday no-session cases stay at
  08:30, as the entry now says. The trigger procedure checks that exactly one
  time trigger matches before changing it, in the docstring and below. The
  one `T08:30:00` left under `tests/scripts/` is the docstring test's own
  `not in` assertion. ~~**Pending:** the trigger's re-registration, the last
  *Done when*, by the main session after merge.~~ **Re-registered, observed
  2026-12-22.** The first 07:00 run's `launching` line in
  `logs/weekday-session.log` is `"at": "2026-12-22T12:00:06.261806+00:00"`,
  07:00:06 ET, for trading day 2026-12-22. The 2026-12-21 launch was still
  at 13:30 UTC (08:30 ET), so the trigger moved between those two runs. A
  read-only read-back the same day shows the time trigger's
  `StartBoundary` as `2026-11-09T07:00:00`, with no offset and weekdays
  unchanged, and the at-logon trigger still present. Every *Done when* is
  met: **U12 is done.**
- *Depends on:* nothing. **It shares no code or test file with U0–U11**
  (only the specs, which every unit updates), so it runs
  first (*Order of work*), beside U0 and U1. Its last step must be done
  before U4 runs live.
- *What it does:* moves the Task Scheduler start from 08:30 to 07:00 local
  and makes every note that names the start say so. **It changes no line of
  logic**, in the launcher or anywhere else, because nothing encodes the
  start time (*What it found*, below). Rule 9: unchanged; the launcher
  still never halts, resumes or relaunches.
  1. **`scripts/weekday_session.py`, docstring only.** The docstring is the
     task's registration note: a stale time there is a stale task at the
     next re-registration, which is why a test pins it.
     - The opening paragraph (~lines 9–12): *"per owner decision Q24d,
       ... at **08:30 local on weekdays**"* becomes *"per owner decisions
       Q24d and Q33 (b), ... at **07:00 local on weekdays**"*, adding the
       reason in one clause: so step 9's overnight social drain is done
       before an 08:00 read.
     - *Stopping it* (~line 79): *"from 08:30 ET"* becomes *"from 07:00
       ET"*. ~Line 93: *"The next 08:30 or logon trigger"* becomes
       *"07:00"*. Both describe when port 8000 is held.
     - *Task Scheduler settings* (~lines 96–107): *"the weekday trigger at
       **08:30**, so the server is up for the 08:40 first attempts"*
       becomes *"at **07:00**, so the server is up well before the 08:40
       first attempts and step 9's overnight drain is done before an 08:00
       read (Q33 (b))"*. Both `StartBoundary` examples become
       ``YYYY-MM-DDT07:00:00``, and *"the 08:30 and at-logon triggers can
       coincide"* becomes *"07:00"*. The no-offset reasoning, the AC-power
       and time-limit settings are unchanged.
     - *Two things the owner should know* (~line 130): *"From 08:30 ET"*
       becomes *"From 07:00 ET"*.
     - *Known limits* (~lines 168–171): *"held from 08:30 ET ... some nine
       and a half hours from the 08:30 trigger"* becomes *"held from 07:00
       ET ... some eleven hours from the 07:00 trigger"*; *"two of them
       after a normal close and five after a half-day's"* is unchanged.
     - **Not changed:** ~line 7's and ~line 56's *"08:30"* (R8's release
       times, not the start), ~line 229's comment (the same), every
       constant, and `decide()`, `stop_at()` and the run loop.
  2. **`tests/scripts/test_weekday_session.py`.**
     - The module docstring (~line 11): *"the docstring naming the 08:30
       trigger"* becomes *"07:00"*.
     - `MON_0830` (~line 51, **22 uses**; corrected after PR #61's review)
       becomes **`MON_0700`** =
       `datetime(2026, 11, 23, 12, 0, tzinfo=UTC)`, its comment *"The 07:00
       ET launch is 12:00 UTC"*, and the parametrize id `monday_0830`
       (~line 118) becomes `monday_0700`; ~line 97's comment likewise. The
       constant names the trigger, so a fixture called 08:30 would describe
       a task that no longer exists. Every assertion against it is relative
       (health windows, the stop), so only the name and instant move.
     - The DST test (~line 152): `time(8, 30)` becomes `time(7, 0)`, and
       its comment *"07:00 New York time on that day"*. It is what proves
       the new trigger still decides `RUN` with the right UTC stop on both
       sides of both clock changes.
     - **Three more 08:30 ET launches that are not named `MON_0830`**
       (found by PR #61's review), each the trigger's own instant on its
       day, so each moves to 07:00 with its comment:
       - the parametrized `half_day` case (~line 111),
         `datetime(2026, 11, 27, 13, 30, tzinfo=UTC)` (08:30 EST), becomes
         `datetime(2026, 11, 27, 12, 0, tzinfo=UTC)`;
       - the parametrized `edt` case (~line 115),
         `datetime(2026, 7, 6, 12, 30, tzinfo=UTC)` (08:30 EDT), becomes
         `datetime(2026, 7, 6, 11, 0, tzinfo=UTC)`, so the EDT case also
         proves the 07:00 trigger's UTC instant moves with the offset;
       - `test_the_half_day_window_ends_at_1805_et_not_its_close_plus_30`
         (~line 518), `World(now=datetime(2026, 11, 27, 13, 30, ...))`,
         becomes 12:00 UTC.

       Their expected stops (`HALF_DAY_END`, 22:05 UTC in July) do not
       change, since the stop does not depend on the start. The implementer
       greps the file for `13, 30` and `12, 30` afterwards, and for any
       `time(8, 30)`, to confirm no other launch-time literal is left.
     - **Left as they are, deliberately** (raised by PR #61's re-review):
       the two Good Friday cases, `datetime(2026, 4, 3, 12, 30,
       tzinfo=UTC)` at ~line 230 (`NO_SESSION`) and ~line 422
       (`not_a_trading_day`), are 08:30 EDT instants but test a day with no
       session, whose outcome does not depend on the hour. They are the
       only `12, 30` hits the grep should leave; the July 3 `13, 0` and the
       November `14, 0` no-session instants are the old 09:00 trigger's and
       stay for the same reason. Moving them would change nothing a test
       asserts, and leaving them keeps U12's diff to the cases that do.
     - The docstring test (~lines 537–544) becomes
       `test_the_docstring_names_the_0700_trigger_and_the_1805_stop`, its
       docstring adding *"Q33 (b) moved it to 07:00, so step 9's overnight
       drain is done before an 08:00 read"*. **Its assertion has to change,
       not just its number:** the new docstring still contains `"08:30"`
       (the release times), so `assert "08:30" in doc` would keep passing
       and pin nothing. It asserts `"T07:00:00" in doc`, `"T08:30:00" not
       in doc`, `"18:05" in doc` and, as now, `"09:00" not in doc`.
  3. **`scripts/backfill_verdicts.py` and `tests/scripts/test_backfill_verdicts.py`,
     docstrings only** (*Doc amendments*): *"(08:30 ET)"* becomes
     *"(07:00 ET)"*. Nothing asserts that text.
  4. **The specs** (*Doc amendments*, *Q33 (b), the 07:00 start*): the
     dated note under Q24d in `2026-11-09-phase-3-steps-5-7-remainder.md`
     and its pointers at the drain-rate and `backfill_verdicts.py`
     paragraphs, and the one-sentence note on the parent's Q24d line.
- *What it found* (read 2026-12-20, at `master` `7957173`; nothing run
  against the live app):
  - **Nothing in the launcher's logic assumes 08:30.** `decide()` reads
    only the calendar's session for the day, `stop_at()` (the later of the
    close + `POST_CLOSE` and `EARLIEST_STOP_ET`, 18:05) and `MIN_RUNWAY`
    (60 minutes). A 07:00 launch is `RUN`, to 18:05 ET, on every session,
    half-days included. Health, the server's exit and the keep-awake are all
    measured from the launch. The keep-awake simply holds 90 minutes
    longer: about 11 hours on a trading day.
  - **R8's first prints are waited for, at no cost.** The job's slots are
    each release + 10 minutes (08:40, 09:25, 10:10) and the 10:00 catch-up.
    Its start-up catch-up is the same body, which asks `is_due` per
    release, and that is false before release + 10 minutes. So a 07:00
    start spends no request until 08:40.
  - **The start-up catch-ups behave the same at 07:00.** The composite's
    prices, FRED, and put/call catch-ups decide from the latest completed
    session (`expected_as_of`) or the session's read window, which give the
    same answer at 07:00 as at 08:30, both before the open. Monday's
    sentiment-audit catch-up runs at about 07:00 instead of 08:30, and the
    tradeability backfill still stands aside until it settles (Q25).
  - **Which morning jobs run on their own slot changes, for the better.**
    Under 08:30 every slot before it was reached through a catch-up. At
    07:00 the server is up for `calendar_ipo` (07:05), `calendar_dividends`
    (07:10) and `asset_directory` (07:30), which now run on their slots.
    `calendar_earnings` (07:00, the trigger's own instant, so the server
    cannot be up for it) and `calendar_central_banks` (06:45, a local file)
    stay on the catch-up path, as before.
  - **A pre-existing defect on that path** (*Not verified* 9):
    `_calendar_catch_up` skips when the newest row is under a day old, and
    a fixed daily launch time makes yesterday's sweep stamp land seconds
    *after* today's check, so the earnings catch-up can skip every other
    day. Q33 does not cause it (under 08:30 it reached IPOs and dividends
    too), and fixing it is an engine change outside U12's files: it is
    reported to the coordinator, not made here. The likely fix is to
    catch up when the newest stamp predates the most recent slot instant
    already passed, rather than "older than one day". An alternative that
    needs no code is a 06:55 trigger, which puts the earnings slot inside
    the run; that would depart from the owner's 07:00 and is not taken.
    **Fixed 2026-12-22 by PR #85**, the likely fix above (owner's option
    (b)): the catch-up now skips only when something was written at or
    after the job's latest slot (*Not verified* 9).
  - **Every interval job runs its off-session cadence 90 minutes longer**,
    read from the constants: about 18 more Alpaca news polls (5 minutes
    off-session), 18 more Finnhub market-news polls, 6 more Massive polls,
    and 6 more `tradeability_refresh` runs (each bounded by
    `MAX_TICKERS_PER_RUN` on `paper-api.`). All are within their existing
    per-minute buckets; none has a daily cap this crosses.
- *Files:* `scripts/weekday_session.py` (docstring),
  `tests/scripts/test_weekday_session.py`, `scripts/backfill_verdicts.py`
  (docstring), `tests/scripts/test_backfill_verdicts.py` (docstring),
  `docs/superpowers/specs/2026-11-09-phase-3-steps-5-7-remainder.md`,
  `docs/superpowers/specs/2026-09-23-phase-3-context-design.md` (the Q24d
  line), and this spec (U12's status).
- *Done when:*
  - `uv run python -m pytest tests/scripts/test_weekday_session.py
    tests/scripts/test_backfill_verdicts.py -q` passes, and the gate is
    green (the backend part: these paths are under `scripts/` and
    `tests/`). *(`backfill_verdicts.py`, its test and `probe_phase3_step8.py`
    were removed on 2026-12-25, their work done, so this command now names a
    missing file. They are in git history.)*;
  - `T08:30:00` appears nowhere under `scripts/` or `tests/scripts/`, and
    every remaining `08:30` in `scripts/weekday_session.py` is a release
    time;
  - the Q24d notes are in both specs;
  - **last, operational, done by the main session after the PR merges, not
    by the implementer:** the weekday task's **time trigger** (not its
    at-logon trigger) is re-registered to 07:00 local, keeping the date
    already in its `StartBoundary` and with **no UTC offset**, never through
    `New-ScheduledTaskTrigger -At`, which writes one:

    ```powershell
    $task = Get-ScheduledTask -TaskName '<the weekday task>'
    $t = @($task.Triggers | Where-Object { $_.CimClass.CimClassName -ne 'MSFT_TaskLogonTrigger' })
    if ($t.Count -ne 1) { throw "expected exactly one time trigger, found $($t.Count); nothing changed" }
    $t[0].StartBoundary = $t[0].StartBoundary.Substring(0, 10) + 'T07:00:00'
    Set-ScheduledTask -InputObject $task
    (Get-ScheduledTask -TaskName '<the weekday task>').Triggers |
        Select-Object @{n='Class';e={$_.CimClass.CimClassName}}, StartBoundary, DaysOfWeek
    ```

    **The count is checked before anything is changed** (corrected after
    PR #61's review, which found the first draft set the trigger and called
    `Set-ScheduledTask` before checking). If the `throw` fires, nothing has
    been written: stop and report, because the task is not the one the
    docstring describes. The read-back shows the time trigger's
    `StartBoundary` as
    `YYYY-MM-DDT07:00:00` with nothing after the seconds, its weekdays
    unchanged, and the at-logon trigger still present. No launcher code
    changes, so this does not wait on the main checkout's pull, but the
    pull goes in the same sitting so the docstring the task runs from says
    07:00. The first 07:00 run's `launching` line in
    `logs/weekday-session.log` (12:00 UTC under EST, 11:00 under EDT) is
    recorded in U12's status with its date.

---

## Out of scope

- **Any consumer of social attention or consensus as an input.** Both are
  context, never a trigger. The scanner is Phase 4.
- **No order path of any kind:** no `submit_order`, no
  `RiskManager.approve()`, no `BrokerExecution`, and no change to the three
  *"Submits to the risk manager"* surfaces (Phase 6).
- **No MCP** anywhere in the data path (rule 3), and **no LLM or Anthropic
  call** (Q1).
- **StockTwits polling or consensus for discovery candidates or manual
  watches** (parent; Q9), and for the Cash book's underlyings (S1).
- **A baseline backfill** by paging backwards (parent decision 10, S7).
- **Q32 (b), a same-time intraday velocity.** It can be added later from
  the stored buckets with no new forming period (*Owner decisions*). It is
  the owner's to ask for.
- **Day-of-week baselines, or any other window** beyond the session and
  the overnight (S3, S7).
- **Any change to the weekday launcher beyond its start time.** Q33 (b)
  moves the start to 07:00 (U12); the stop, the runway, the at-logon
  trigger and the launcher's logic stay as Q24d left them.
- **The `calendar_earnings` catch-up defect** (*Not verified* 9). It
  predates Q33 and is engine code outside step 9's tables; it is reported
  as a separate fix, not made here. *It was fixed outside step 9 by PR #85
  (2026-12-22).*
- **A retention prune of `social_bucket`** (*Database*).
- **StockTwits' own derived figures:** `volume_change`, `sentiment_change`
  and `trending_score` (parent decision 10).
- **Storing message text or user data** (S2).
- **A direction word for social sentiment**, or a relative-to-baseline
  bull share (S8).
- **A notification event, Settings control or audit category** for either
  panel (S13).
- **Finnhub premium**, `/stock/upgrade-downgrade` (premium) and
  `/stock/social-sentiment` (premium).
- **Alpha Vantage** (PRD §7's benched fallback), Reddit and X (PRD §7).
- **The CLAUDE.md vendor-surface paragraph** (step 10).
