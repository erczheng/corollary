# Phase 3: context

**Date:** 2026-09-23
**Status:** Draft, **unblocked 2026-09-24.** The seven questions the first
draft was blocked on (Q1–Q7) were put to the owner directly on 2026-09-24 and
answered; the answers are recorded under *Owner decisions* and folded into the
decisions below. Two of them differ from the draft's recommendation — Q1 (no
LLM sentiment tier in Phase 3) and Q6 (automatic re-promotion at 66%) — and the
spec is rewritten around them rather than annotated. One sample-size rule in
Q6 is a parent-session assumption the owner can override, and is labelled so.
**Amended 2026-09-24 with Q9** (news scope, answered after step 0): company
news covers the whole watch universe, and a market-wide discovery tier surfaces
off-watch-list names in the news. Decision 21 carries it; decisions 3, 4, 12,
13 and 20 are amended in place, and every detail the owner did not state is
labelled a parent-session assumption.
**Paused 2026-09-30 (Q20)** after step 4's follow-ups: step 5 and beyond wait
on the owner. Q17–Q19, recorded the same day, are under *Owner decisions*.
**Resumed 2026-10-10 (Q22) for steps 5, 6 and 7.** Steps 8 and 9 stay paused
under Q20.
**Resumed 2026-11-17 (Q27) for step 8**, carried by
`2026-11-17-phase-3-step-8-composite.md`. Step 9 stays paused under Q20.
~~**Step 8 built 2026-12-11** (U0–U10 merged); its U11 records the last live
checks and its doc amendments.~~ **Step 8 done 2026-12-18:** U0–U10 merged
2026-12-11, and U11 recorded the last live checks and the doc amendments.
See step 8 under *Order of work*.
**Step 9 scoped 2026-12-20 and released 2026-12-20 (Q30)**, by
`2026-12-20-phase-3-step-9-social-consensus.md`, which carries it as units
U0–U12. Q30 released it from Q20 in full, social units first. Q31 and Q32
were answered the same day: social counts every message at all hours in
30-minute buckets, with a regular-hours velocity and an overnight figure
beside it. Q33 moves the weekday launcher's start from 08:30 to 07:00 ET
(that spec's U12). **Step 10 (doc amendments) has not been released by
name** and stays under Q20 until the owner says so; steps 8 and 9 apply
their own shares of it.
*Amended 2026-12-22:* **Step 10 scoped 2026-12-22, not released**, by
`2026-12-22-phase-3-step-10-doc-amendments.md`, which carries it as units
U0–U7 over a ledger of every item under *Doc amendments* (applied, step 9's,
applicable now, waiting on step 9, or struck). Its Q34 asks whether to
release it, and Q35 asks how §9 words the 52% floor. Until Q34 is answered,
step 10 stays under Q20.
*Amended 2026-12-22, later:* **Step 10 released from Q20 (Q34) and held.**
No unit starts until step 9 is done or the owner says to start. Q35 is (a).
See the Q34/Q35 entry under *Owner decisions*.
*Amended 2026-12-23:* **the owner said to start U0–U5**, in these words:
*"run an corollary orchestrator to run the development of units U0-U5 for
step 10 over night. do not stop until all features are done. use all usage
if necessary. list any questions at the end of your output."* That lifts
Q34's hold for U0–U5 only. U6 and U7 still wait on step 9's U11. Step 10 is
in progress (U0).
**Amended 2026-11-09 (Q23) and 2026-11-11 (Q24)** by
`2026-11-09-phase-3-steps-5-7-remainder.md`, which carries what was left of
steps 5–7. It amends decision 13 (a five-session eligibility floor) and Q6
(a voided run's status changes may be restored by a script). Statuses of
steps 5–7 were brought up to date on 2026-11-16 (the remainder's U7).
**Branch:** the work branches from, and its pull requests target, **`master`**
(fast-forwarded to `d658602` on 2026-09-23; now the GitHub default and PR base).
**Scope:** The backend's context pipeline (`corollary/data/news/`,
`corollary/data/macro/`, new providers, `engine/scheduler.py`), notifications,
and the News page, Research's Market Pulse, and Settings' sentiment readout.
**Phase:** 3 — context. **No order reaches a broker, and nothing built here is
an input to anything that could place one.** The scanner that will read these
outputs is Phase 4's.

---

## Problem

PRD §11 defines Phase 3 in one line: *"News, calendar, sentiment composite,
social attention, analyst consensus. Self-audit job running."* It has no
done-criterion beyond the last sentence. Detail is spread across §7 (the source
table), §8.3 (News), §8.5 (Market Pulse), §8.7 (Settings' accuracy readout and
demotion banner), §9 (the sentiment tiers and the self-audit) and §10
(notifications).

Three things stand between here and a Phase 3 that says true things.

**The source table in PRD §7 names vendors for data they do not sell on the
plan this account holds.** Finnhub's own OpenAPI document marks the economic
calendar, ETF holdings and both dividends endpoints as premium — the same flag
it carries on `/news-sentiment`, which the 2026-09-11 probe found paywalled
behind a 502. Four of the composite's seven components have no named source at
all. See *Constraints*.

**The self-audit is the one Phase 3 deliverable that cannot be demonstrated on
the day it is built.** It grades labels against forward returns at 1h and 1d, so
a label is gradable a trading day after it is published at the earliest, and a
weekly job with a sample-size floor produces its first score that can act a week
or more after that. The owner chose no backfill (Q7) and no LLM tier (Q1), so the
audit starts empty and fills at the rate rules and Massive produce directional
labels. The done-criterion is written around that rather than pretending
otherwise. See *Done when*.

**The alert the self-audit fires has nowhere to go.** `engine/runtime.py` has a
`Notifier` protocol, a `Notification` value and a `LoggingNotifier` — so the
parent dispatch's *"no Notifier interface"* is not quite right — but there is no
`notification` table (Phase 2's Database section listed it; it never landed), no
route that serves one, no Discord sender, and the header bell still reads the
Zustand fixture store. **Rule 9's own critical alert has the same gap today**: a
dead-man's-switch halt reaches a structured log line and nothing else. That is
the most consequential thing in this spec, and it is not news-related at all.

---

## Constraints verified against the vendors

Same convention as the Phase 2 spec: each subsection says which kind of
verified. **Spec** means read from the vendor's published documentation or
OpenAPI document. **Probed** means observed today against the live service.
**No keyed probe was run in this session** — the planning agent cannot read
`.env` (rule 6's deny, by design) — so every keyed claim below is spec, and
step 0 of the order of work turns the ones that matter into probes. **Step 0
ran them on 2026-09-24** (`scripts/probe_phase3.py`, keys through the
launcher's `--env-file`, redacted fixtures under `tests/fixtures/*/p3_*.json`);
each result is marked **Probed, 2026-09-24** in the subsection it belongs to.

### Finnhub marks what it charges for, in its own OpenAPI document

**Spec, 2026-09-23.** `https://finnhub.io/static/swagger.json` carries a
per-operation `premium` field and a `freeTier` field. The flag is trustworthy on
the one endpoint where this project has ground truth: it marks `/news-sentiment`
*"Premium Access Required"*, and the 2026-09-11 probe found exactly that
endpoint paywalled.

| Endpoint | PRD use | `premium` | `freeTier` |
|---|---|---|---|
| `/calendar/economic` | §7 economic calendar | **Premium Access Required** | — |
| `/calendar/earnings` | §7 earnings calendar | — | *"1 month of historical earnings and new updates"* |
| `/etf/holdings` | §7 sector leaders | **Premium required.** | — |
| `/stock/dividend` | §8.3 dividends | **Premium Access Required** | — |
| `/stock/dividend2` | §8.3 dividends | **Premium required.** | — |
| `/stock/recommendation` | §7 analyst consensus | — | — |
| `/company-news` | §7 news | — | *"1 year of historical news and new updates"* |
| `/news` (market) | §8.3 `MARKET` items | — | — |
| `/news-sentiment` | §9 (removed tier) | **Premium Access Required** | — |
| `/stock/social-sentiment` | — | **Premium required.** | — |
| `/index/constituents` | — | **Premium Access Required** | — |
| `/stock/upgrade-downgrade` | — | **Premium Access Required** | — |

Consequences, in order of cost:

1. **PRD §7's economic calendar source does not exist on this plan.** The
   economic calendar's *"consensus, prior, actual"* is the premium half. See Q3.
2. **Sector leaders cannot come from an endpoint.** `/etf/holdings` is premium,
   and so is `/index/constituents`, which would have been the fallback for the
   breadth universe. Decision 6 uses a seed — since Q14, built from the
   trust's SEC N-PORT filings.
3. **Dividends need a different vendor.** Alpaca's corporate actions endpoint is
   the candidate; whether it returns *announced* future ex-dates is unverified.
4. What is free is exactly what Phase 3 needs from Finnhub apart from the above:
   company news, market news, the earnings calendar and recommendation trends.

`EarningRelease` is `{symbol, date, hour, year, quarter, epsEstimate, epsActual,
revenueEstimate, revenueActual}` — `hour` is a session code, not a time (see
*Not verified*). `RecommendationTrend` is `{symbol, buy, hold, period, sell,
strongBuy, strongSell}`: counts of analysts, not percentages, which
`SectorConsensus` in `types.ts` currently models as percentages summing to 100.

**Probed, 2026-09-24, against this project's key.**

- **The premium flags hold, but the failure is a 403, not a 502.**
  `/calendar/economic`, `/etf/holdings`, `/stock/dividend` and
  `/stock/dividend2` each answered **HTTP 403, `application/json`**,
  `{"error":"You don't have access to this resource."}` — not the HTML 502 PRD
  §9 recorded for `/news-sentiment`. A client must read a JSON 403 as "not on
  this plan", distinct from a transport failure.
- **`/calendar/earnings` returns upcoming dates on the free tier.** Today → +21
  days: 295 rows, every one dated on or after today (2026-09-24 → 2026-10-15).
  **`hour` is empty on most rows**: `""` 242, `bmo` 32, `amc` 21 — 82% carry no
  session at all, and no `dmh` was seen. An earnings row states its date, and
  its session only when the vendor has one.
- `/stock/recommendation` (AAPL): 4 monthly periods, integer counts, exactly
  the `RecommendationTrend` shape above.
- **No index quote on the free tier.** `/quote?symbol=^VIX` and `^GSPC` answer
  **200** with `{"error":"Market data subscription required for CFD
  indices."}`; `VIX` answers 200 with an **all-zero quote** (`c: 0, t: 0`) — an
  unknown symbol, not a price. Market Pulse gets no intraday VIX from Finnhub,
  and a zero quote must read as absent, never as a VIX of 0.
- **`/company-news` caps a response at ~250 rows** (248–250 observed for NVDA,
  MSFT, META, AAPL and LLY over 14 days; NVDA alone had 1,261 articles in that
  window). A request that returns the cap is truncated and must be split by
  date.

### Alpaca news: Benzinga only, polled from the data host

**Spec.** `GET https://data.alpaca.markets/v1beta1/news` — `symbols`, `start`,
`end`, `limit` (1–50), `sort`, `include_content`, `exclude_contentless`,
`page_token`. Fields `id, headline, author, created_at, updated_at, summary,
content, images, symbols, source, url` — the same list PRD §9's 2026-09-11 probe
observed, with no sentiment field. History reaches back to 2015, about 130
articles a day, *"all news data is currently provided directly by Benzinga"*.
The reference page states a 100/min limit; it sits on the `data.` host, so the
Phase 2 `HostRateLimiter` bucket for that host meters it regardless of which
number is true.

Alpaca also offers a news **websocket**. Decision 2 declines it.

**Probed, 2026-09-24.** 200, top-level `{news, next_page_token}`, article keys
exactly the list above. Over ten sessions on the 66-name watch universe it
returned 1,564 articles in 32 pages of 50, with no 429.

### Alpaca corporate actions: the fields exist; future dates are undocumented

**Spec.** `GET https://data.alpaca.markets/v1/corporate-actions` — `symbols`,
`types` (including `cash_dividend`), `start`, `end` (dates), `limit` (≤1000),
`page_token`, `sort`. `cash_dividends[]` carries `ex_date` (required),
`record_date`, `payable_date`, `rate`, `special`, `process_date`. The reference
says *"Alpaca has no guarantees on the creation time of corporate actions"* and
**does not say whether an announced dividend appears before its ex-date**. A
calendar that is *"forward-looking only"* (§8.3) needs exactly that. Step 0.

**Probed, 2026-09-24.** `types=cash_dividend`, `start`=today, `end`=today+60d:

- **Announced dividends do appear before their ex-date.** 1,079 rows had an
  `ex_date` strictly after today: median **7 days** ahead, maximum **50 days**,
  44% within the first week. 23 watch-universe names were among them
  (including SPY, QQQ, NVDA, META, JPM). Decision 7's condition is met.
  **The horizon figures are censored by the query window, not a measure of
  how far ahead Alpaca publishes.** The query stopped at `end`=today+60d, so
  every row returned had its window date inside +60 days, which caps the
  visible `ex_date` at roughly 60 days less the ex-to-pay gap. The median of 7
  and the maximum of 50 are both bounded by that; they do not show that a
  dividend rarely surfaces more than five weeks out. Step 7 sizes its query
  window by re-probing with a longer `end`, not from these figures.
- **The `start`/`end` window does not filter on `ex_date`.** 3,580 rows came
  back, most of them with an `ex_date` *before* `start`, and their
  process/payable dates inside the window — the filter appears to be on one of
  those. Filter on `ex_date` client-side.
- **`rate` is a JSON number** (`0.255`), not a string. Parse it from the raw
  text to `Decimal` (`parse_float=Decimal`); never let it pass through a float.
- **The step 0 fixtures are not byte-exact.** Every file the probe recorded
  under `tests/fixtures/` was re-serialised from parsed JSON, so its numbers
  have already been through a float. A test of `parse_float=Decimal` must
  record the raw response text rather than rely on these files for exact
  decimal bytes.

### Alpaca serves no index

**Spec.** Nothing in the `llms.txt` index covers indexes, VIX or SPX. Carried
from the Phase 2 work: the equity endpoints serve ETFs (SPY, TLT, the SPDR
sector funds), not the indexes behind them.

### Alpaca snapshots: `indicative` volume is real session volume, dated

**Probed, 2026-09-24.**

- **Option snapshot, SPY, ≤10 DTE, `feed` from `ALPACA_OPTIONS_FEED`:** one page
  of 1,000 contracts (it paginates — `next_page_token` was set). 896 carry a
  `dailyBar`, every one with `v > 0`, 10.9M contracts in total.
  **`prevDailyBar.v` equalled `/v1beta1/options/bars` 1Day volume exactly on
  5/5 of the most active contracts** (2026-09-22), so it is the same session
  volume the historical bars carry, not an artefact of the indicative feed.
- **But `dailyBar` is the contract's last *traded* session, not today's.** 697
  of the 896 were dated 2026-09-23, the last session. The other 199 were dated
  anywhere from 2026-08-11 to 2026-09-22. A put/call proxy that sums
  `dailyBar.v` without filtering on `dailyBar.t` mixes stale sessions into
  today's ratio.
- **`/v2/stocks/snapshots` shows no cap on `symbols` up to 1,000.** Lists of
  100, 500 and 1,000 all answered 200, returning 93, 476 and 931 entries. The
  cause of the shortfall is **inferred, not verified**: the script recorded
  only counts, not which symbols were missing. Symbols Alpaca does not list
  would explain it, but with `feed=iex` a listed symbol with no IEX trade
  could be missing too, and so could truncation.

### Massive news carries a per-ticker sentiment and a reason

**Spec, plus PRD §9's probe of 2026-09-12.** `GET /v2/reference/news` —
`ticker`, `published_utc.gte`/`.lte`, `limit` (≤1000), `order`, `sort`.
`results[].insights[]` holds `{ticker, sentiment, sentiment_reasoning}`;
`publisher{name, …}`, `tickers[]`, `published_utc`, `article_url`. The docs say
news is *"updated hourly"* and that the free Stocks plan carries **2 years** of
history. The PRD's probe verified **5 requests/minute** (a 429 on the fifth
call). A single untickered request with `limit=1000` returns every recent
article across all tickers, which is what makes 5/min enough for a feed.

**Probed, 2026-09-24.**

- Untickered `limit=1000`: 200, 1,000 articles spanning **5.3 days**, 1,246
  distinct tickers. That is about 190 articles a day (2,663 over 14 calendar
  days), so one call covers several days. `Authorization: Bearer` works, which
  keeps the key out of the URL, and `next_url` is a cursor carrying no key.
  Four calls 13s apart drew no 429.
- **`sentiment` takes four values, not three:** `positive`, `neutral`,
  `negative` and **`mixed`**. `mixed` is rare (3 of 7,843 insights over ten
  sessions) but real, and it is neither directional value. The mapping has to
  say so explicitly. **The recorded Massive fixture contains no `mixed`
  insight**, so nothing on disk exercises it yet. Step 5 must record a fixture
  that contains one.
- Insight keys are exactly `{ticker, sentiment, sentiment_reasoning}`.

### StockTwits: keyless, working, and noisier than the PRD assumes

**Probed, 2026-09-23, no credentials.**

- `GET https://api.stocktwits.com/api/2/streams/symbol/AAPL.json` → **200**,
  JSON, top-level `symbol, cursor, regions, filters, messages, response`.
  `messages` holds **30** items; `cursor` is `{more, since, max}`. A message's
  user label is at `entities.sentiment` (`"Bullish"` / `"Bearish"` / null).
- **6 of 30 messages carried a label** — 20%, below the PRD's *"roughly
  30–50%"*. One sample on one symbol overnight; recorded, not generalised.
- 30 AAPL messages spanned **~4 hours overnight**. A busy ticker intraday will
  exceed 30 per poll, which is what `cursor.more` reports.
- **No rate-limit headers** on the response. PRD §7's *"200 req/hr per IP"*
  cannot be confirmed from the response itself.
- `GET /api/2/trending/symbols.json` → **200**, 30 symbols, each with
  `trending_score`, `sector`, and a machine-written `trends.summary`.
- Each message's `symbols[]` entries carry `sentiment_change` and
  `volume_change` — StockTwits' own derived figures, with no published
  definition. Decision 10 declines them.

**Probed, 2026-09-24 — one hour at the planned cadence.** 180 requests, one
every 20s, round-robin across the 26 Markets symbols, `since=<newest id seen>`,
from 04:36:34 to 05:36:34 UTC, with one `httpx` client keeping its cookies and
the default `python-httpx/0.28.1` user agent:

- **All 180 answered 200 JSON.** No 429, no 403, no HTML, no `cf-mitigated`, no
  challenge.
- **Still no rate-limit headers.** The only `cf-` headers were `cf-ray` and
  `cf-cache-status`. Cloudflare set `__cf_bm` four times across the hour
  (refreshed about every 30 minutes) and `_cfuvid` once. The limit and its key
  (IP or cookie) stay unconfirmed from the response side, but 180/hour drew
  nothing.
- **41.6% of messages were labelled** (371 of 892), inside the PRD's
  "roughly 30–50%", against 20% for the single 2026-09-23 sample.
- **Overnight caveat:** the hour was 00:36–01:36 ET. After the first round only
  112 new messages arrived across 154 polls, so this measured the cadence
  against the limit, not intraday message volume. `cursor.more` was true only
  on the first, cursorless round.

### FRED

**Spec.**

- **120 requests/minute**, 429 beyond (FRED's errors page).
- `VIXCLS` is the **daily close**, published the next morning — the 2026-09-22
  close was published 2026-09-23 at 08:37 CT. A FRED VIX is always yesterday's.
- `BAMLH0A0HYM2`: *"Starting in April 2026, this series will only include 3
  years of observations"*, and ICE's notice reads *"Reproduction of this data in
  any form is prohibited except with the prior written permission"*. Three
  years covers a 252-session z-score window with room. A single-user local
  terminal displaying a derived score is not reproduction in the redistribution
  sense, but the raw series must not be exported (no CSV of it).
- `/fred/releases/dates` returns future scheduled release dates when
  `include_release_dates_with_no_data=true`, and **returns dates only, never a
  time of day**.
- `DGS3MO` is the 3-month bill, which `pricing/blackscholes.py` already names as
  the replacement for its placeholder `DEFAULT_RISK_FREE_RATE = 0.0425`.

**Probed, 2026-09-24.**

- `VIXCLS`, `BAMLH0A0HYM2` and `DGS3MO` all answered 200. Fetched at 04:37 UTC
  on 2026-09-24, the latest observation of each was **2026-09-22** (14.21, 2.68,
  4.16). The 2026-09-23 close was not yet published, consistent with the
  next-morning publication above. Values arrive as strings, so they parse
  straight to `Decimal`, with one exception: FRED marks a missing observation
  with the string `"."`, which means *no observation* and raises in
  `Decimal(".")`. It must be handled before the `Decimal` conversion, not
  caught after it. None appears in these fixtures. `DGS3MO` feeds step 3's
  risk-free rate, so the gap has to be handled there.
- **`/releases/dates` returns dates only, confirmed.** With
  `include_release_dates_with_no_data=true`, today → +30d gave 842 rows, every
  `date` in `YYYY-MM-DD` form. Row keys are `{date, release_id,
  release_last_updated, release_name}`. `release_last_updated` is a timestamp
  of the last revision, not a scheduled time.
- **FRED's key has no header form.** It travels in the query string, so every
  FRED URL carries the key, and nothing may log one unredacted, exception
  messages included (`httpx` errors quote the request URL).

### SEC N-PORT

Added with Q14. **Researched 2026-09-26; recorded live 2026-09-28** (ce8696a,
`tests/fixtures/sec/`).

- **The filer is the Select Sector SPDR Trust, CIK 0001064641.** CIK 1100949
  carries a similar name and is dead. The filing index is
  `https://data.sec.gov/submissions/CIK0001064641.json`; each filing's holdings
  are its `primary_doc.xml` under `https://www.sec.gov/Archives/edgar/data/`.
- **22 NPORT-P filings per quarter**, one per series: the 11 sector funds and
  11 Premium Income funds, series **S000093831–S000093841**, which are
  excluded. A filing is selected by `seriesId`, never by name:

  | Fund | Series | Fund | Series |
  |---|---|---|---|
  | XLB | S000006414 | XLP | S000006409 |
  | XLC | S000062095 | XLRE | S000051152 |
  | XLE | S000006410 | XLU | S000006416 |
  | XLF | S000006411 | XLV | S000006412 |
  | XLI | S000006413 | XLY | S000006408 |
  | XLK | S000006415 | | |

- **Latency: ~58 days.** The recorded filings report **2026-06-30** and were
  filed **2026-08-28**.
- **Holdings are the `assetCat=EC` lines, weighted by `pctVal`.** Per fund, EC
  `pctVal` sums to **99.45–99.93** across the eleven.
- **29 EC lines carry only an ISIN** — foreign-domiciled S&P 500 members, Linde
  among them at 14.06% of XLB — written as `<cusip>000000000</cusip>`. They do
  not resolve through a CUSIP lookup (Q14's open question; OpenFIGI since
  Q17).
- **CUSIP → ticker is Alpaca `GET /v2/assets/{cusip}`, one call per CUSIP.**
  **474 of 474** real CUSIPs resolved, Berkshire as `BRK.B` in the dot form. No
  live 404 was observed. The bulk `/v2/assets` list carries **no `cusip`
  field**, so the per-CUSIP call is the only route.
- **SEC fair access: ≤10 requests per second, with a declared User-Agent**
  (`SEC_USER_AGENT`, never logged).

### Not verified

Carried forward as implementation-time checks, most of them step 0. Step 0 ran
on 2026-09-24. What it resolved is struck through here, with the result moved to
its subsection above. What remains is left standing, with a note on what is
still open.

- ~~**Every Finnhub premium/free flag above, against this project's key.**~~
  Resolved: the flags hold, and the premium answer is a JSON 403, not an HTML
  502. See the Finnhub subsection.
- ~~Whether Finnhub's free `/quote` answers for `^VIX` or any index symbol.~~
  Resolved: it does not ("subscription required for CFD indices"). See the
  Finnhub subsection.
- ~~Whether `/calendar/earnings` returns **upcoming** dates on the free tier,
  and what `hour` holds.~~ Resolved: upcoming dates yes; `hour` is empty on 82%
  of rows and otherwise `bmo`/`amc`. See the Finnhub subsection.
- ~~Whether Alpaca corporate actions returns announced dividends before
  `ex_date`, and how far ahead.~~ Resolved: yes. How far ahead is still open:
  the median of 7 and maximum of 50 days are censored by the probe's +60-day
  window, and step 7 re-probes with a longer `end`. The window does not filter
  on `ex_date`. See the corporate actions subsection.
- ~~StockTwits' real rate limit, whether it is per IP or per session cookie, and
  whether a scheduled poll draws a challenge.~~ Resolved as far as a keyless
  client can see it: an hour at 180/hour drew no 429 and no challenge. The
  response still carries no rate-limit header, so the limit itself and its key
  remain unpublished. See the StockTwits subsection.
  **Still open, a human read: StockTwits' terms of use for automated access to
  the public endpoints.** Decision 15 of the Phase 2 spec is the precedent:
  CBOE's data was free, reachable and forbidden to automate. Terms page:
  `https://stocktwits.com/about/legal/terms/`. No separate API or developer
  terms page is linked from it. Not read for a legal conclusion by any agent.
- ~~Whether `dailyBar.v` on the `indicative` option snapshot is real session
  volume.~~ Resolved: yes, it matches historical bars exactly, but `dailyBar`
  is the last *traded* session, so it must be filtered on `dailyBar.t`. See the
  Alpaca snapshots subsection.
- ~~Whether Massive's `sentiment` takes values beyond
  `positive`/`neutral`/`negative`.~~ Resolved: it also takes `mixed`. See the
  Massive subsection. **Still open, a human read: Massive's terms for the free
  tier.** Terms pages: `https://massive.com/legal/terms-of-service`, with
  `https://massive.com/legal/individuals-terms-of-service` and
  `https://massive.com/legal/website-terms-of-service` linked from it. No
  separate market-data or API acceptable-use page was found. Not read for a
  legal conclusion by any agent.
- ~~**How many directional labels rules and Massive actually produce per
  session on the watch universe, and what share of Massive's insights are
  `neutral`.**~~ Measured over ten sessions: see *Done when*, where the
  measurement replaces the estimates. The rules figure is still an
  **estimate** from draft patterns, and step 5 re-measures it with the real
  ones.
- ~~Whether `/v2/stocks/snapshots` caps the `symbols` list.~~ Resolved: no cap
  up to 1,000, though the cause of the missing entries is inferred, not
  verified. See the Alpaca snapshots subsection.

**Added with Q9 (decision 21), 2026-09-24 — spec-read, not probed.** The
planning session cannot read `.env`, so none of these ran against a key.

*Step 4 measured these on 2026-09-25 (`scripts/measure_phase3_news.py`,
651191c); what it resolved is struck through, with the result stated inline.*

- ~~**How many a day Alpaca `/v1beta1/news` with no `symbols` returns.**~~
  Measured: **639** untickered articles on Fri 2026-09-25 and **741** on Wed
  2026-09-23 — above decision 21's 200–500 assumption. **Still open: whether
  that is every Benzinga article**, which a count cannot show. The reference marks `symbols` optional and says
  the endpoint *"returns the latest news articles across stocks and crypto"*;
  it does not say that omitting `symbols` means the whole feed. Step 0 probed
  only the symbol-filtered form. Its 1,564 watch-universe articles over 14
  calendar days are ~112 a day, which is already close to the *"about 130 a
  day"* the Constraints subsection quotes for the whole feed. The full feed is
  therefore probably larger than 130 a day, and the storage estimate in
  decision 21 assumes 200–500. Crypto tags (`BTCUSD` and the like) will arrive
  too and are dropped at ingest. Step 4 measures the volume.
- ~~**Finnhub `/news?category=general` mostly carries no ticker.**~~
  Confirmed: **0 of 100** market-news rows carried a non-empty `related`, so
  Finnhub market news contributes `MARKET` items and no discovery candidates.
  Finnhub's
  OpenAPI sample response has `"related": ""` on a single-company headline
  (*"Square surges after reporting 64% jump in revenue…"*). If that is typical,
  market news is almost entirely `MARKET` items and **contributes almost no
  discovery candidates**, because a candidate needs a ticker. The endpoint also
  takes `category=merger`, which this spec does not add, since those rows are
  likely untagged as well. Step 4 records the share of rows with a non-empty
  `related`.
- ~~**Finnhub `/company-news` is *"only available for North American
  companies"*** (OpenAPI description).~~ Resolved: **ARM returns rows**, and no
  watch symbol went 30 days without Finnhub rows (among the thinnest over 30
  days: AEP 25, RBRK 42 and TTWO 61 rows). ARM (Arm Holdings, a UK issuer with a US
  listing) is in the Markets universe and may return nothing. Step 4 checks
  each watch symbol returns rows at least once, and logs the ones that never do.
- **Finnhub's 30-calls-per-second ceiling** (OpenAPI *Rate Limits*: *"On top of
  all plan's limit, there is a 30 API calls/ second limit"*) is **not enforced
  by the shared limiter.** A full 60-token bucket admits a 60-call burst. The
  watch tier spreads its requests, so it never bursts. The existing profile2
  cold start (26 calls) sits under 30. Decision 6's weekly consensus job (55
  calls) must stay spread across the minute, as decision 6 already says.
- **Alpaca's `has_options` asset attribute**, read from the assets reference:
  *"The underlying equity has listed options available on the platform"*. It
  does not distinguish an underlying with standard contracts from one whose
  only chains are adjusted. Hence decision 21's second check: a contract with
  `root_symbol` equal to the ticker. That `underlying_symbols` and
  `root_symbol` combine as a filter on one request is **not verified**, and
  step 4's fixture establishes it. ~~Not verified~~ **Resolved in step 4:**
  they combine (the `GME1` fixture). `has_options` comes from one
  `/v2/assets` request's `attributes`. The contracts endpoint defaults
  `expiration_date_lte` to *this week* when it is not given. The
  only optionable name found whose chains are adjusted-only was **AIFU**.
- ~~**Every article-volume and storage figure in decision 21 is an
  estimate.**~~ Measured in step 4: **2,201 articles a day** (Fri 2026-09-25,
  W = 67) against the ~1,500–2,000 estimate — above it but under twice it, so
  **retention stands at 90 days**. The per-feed figures are in step 4's
  status.
  Step 0's per-symbol Finnhub counts were not retained (only the per-session
  label figures were). Step 4 measures the real daily volume per feed, and the
  retention window is revisited if the measurement is more than twice the
  estimate.

---

## Owner decisions — 2026-09-24

The first draft of this spec was blocked on seven questions. The owner answered
all seven directly on 2026-09-24, via the coordinating session. **These are
owner decisions, not assumptions**, and they are the reason the decisions below
read as they do. Where the owner chose something other than the draft's
recommendation, the draft's option is kept here in one line so the reasoning is
not re-run. Q5 and Q6 are the two that reach Phase 4's order path, because they
define when news sentiment is, and stops being, a scanner input.

**Q1 — Sentiment sources: rules + Massive. No LLM tier in Phase 3.**
*Not* the draft's recommendation, which was rules + LLM + Massive. The LLM
sentiment tier arrives with Phase 4's LLM layer, where §8.5 already puts the
live model. Carried through as decisions 4, 17 and 18: two sources, displayed
rules-first; `SentimentTier` becomes `'rules' | 'vendor'`; `ANTHROPIC_API_KEY`
is unused in Phase 3.

**The cost of this answer, stated so nobody is surprised by it later:** fewer
labels. Rules fire only on high-signal event patterns, and Massive labels only
its own articles (Zacks, The Motley Fool and similar — not the Benzinga copies
Alpaca serves). So **most headlines in the feed will read `Unclassified`**, and
the audit fills at the rate those two sources produce *directional* labels on
the watch universe. Combined with Q7's no-backfill, that is what sets the
timings in *Done when*.

**Q2 — The composite: all seven components, via proxies.** As recommended.
Momentum = SPY vs its 125-session MA (Alpaca SIP daily); strength = 52-week
highs minus lows and breadth = advancing minus declining volume, both over the
~500-name S&P 500 universe from decision 6's seed, from SIP daily bars;
volatility = FRED `VIXCLS` vs its 50-session MA; safe haven = 20-session SPY
return minus TLT return (Alpaca); junk = FRED `BAMLH0A0HYM2`; put/call = SPY
chain put/call volume from Alpaca's EOD option snapshots, **accumulated
forward** and shown as *forming* for its first 60 sessions, since Alpaca has no
historical option volume short of Phase 5's bulk download. Every proxy is
labelled as one, and as a proxy of what, on hover.

**Q3 — Economic calendar: FRED release dates + a hand-kept times table;
consensus shown unavailable.** As recommended. FRED `/releases/dates` supplies
the dates automatically; a committed per-release ET time table (~15 rows)
supplies the times; prior and actual come from FRED after release. Finnhub's
economic calendar is premium and is not bought.

**Q4 — Notifications: the `notification` table, the bell API, a Discord
sender, and rule 9's halt alert routed through them.** As recommended.
Decision 14.

**Q5 — A label is correct when its sign matches the ticker's return in excess
of SPY's over the same window; neutral labels are excluded from the accuracy
fraction and reported as a count.** As recommended. `MARKET` labels grade
against SPY's raw return, since SPY's excess over itself is zero.

**Q6 — Demotion is per source, with automatic re-promotion at a higher
threshold.** The owner's own answer, verbatim: *"why is 52% the threshold? lets
do it per source with auto re-promote at a different threshold: 66%"*. *Not*
the draft's recommendation, which made re-promotion a human action.

On *"why 52%"* — the answer given to the owner, recorded here: it is PRD §9's
figure. Random directional labels score 50%, and 52% is a thin margin above
coin-flip. **It has no empirical derivation** — no study, no backtest, no
calibration behind it. It is kept as the floor because the owner kept it, not
because anything proved it.

The rule, written out in decision 13: per source (rules and Massive
independently); **demote** when accuracy is below 52% in *either* window;
**re-promote automatically** when accuracy is at or above 66% in *both*
windows. Between 52% and 66% is a dead band in which a source stays in
whichever state it is already in. Both transitions are audit-logged and both
notify.

**Sample floors — a parent-session assumption, not an owner decision. The owner
can override it.** Demotion requires ≥30 scored labels in the window over the
trailing 28 days (the draft's rule, unchanged). Re-promotion requires **≥100**
scored labels in each window. Reasoning, computed as exact binomial tails and
re-checked when this was written:

| Scored labels | True accuracy | P(scores < 52% → demoted) | P(scores ≥ 66% → re-promoted) |
|---|---|---|---|
| 30 | 50% (coin flip) | 57.2% | **4.9%** |
| 30 | 55% | **35.5%** | 13.5% |
| 30 | 60% | 17.5% | 29.2% |
| 30 | 65% | 6.5% | 50.8% |
| 100 | 50% (coin flip) | 61.8% | **0.09%** |
| 100 | 55% | 24.0% | 1.7% |
| 100 | 60% | **4.2%** | 13.0% |
| 100 | 65% | 0.3% | 46.2% |

Standard error near 50% is ±9.1 points at n=30 and ±5.0 at n=100. At n=30 a
coin-flip source clears 66% on 4.9% of checks, which over 52 weekly checks
would be ~93% likely to happen at least once if the checks were independent.
They are not — trailing windows overlap and the two windows share labels — so
93% is an upper bound, but it is the right order of magnitude to reject n=30 for
re-promotion. At n=100 the same source clears 66% on under 0.1% of checks.

Each row is one window. Demotion fires on *either* window, which makes it
somewhat more likely than the table shows; re-promotion needs *both*, which
makes it somewhat less likely. The two windows are graded on the same labels,
so the effect is smaller than two independent draws would suggest.

**Known risk, recorded rather than changed:** the 52% floor at n=30 will demote
genuinely useful sources often. A source that is truly right 55% of the time —
better than a coin, and plausibly worth reading — is demoted on about a third of
the checks it faces. The hysteresis then makes the demotion sticky: a truly-60%
source re-qualifies on only 13% of checks at n=100. That is the conservative
direction for a scanner input, and it is what the owner chose; it is written
down so that a sentiment source sitting demoted for months is read as the rule
working, not as a bug.

**Amended 2026-11-09 by Q23 (remainder spec, R3 and R4):**
- **Every eligibility check also needs ≥5 distinct sessions in each window**
  (owner decision Q23b), beside the 30 / 100 label floors above. Decision 13
  carries it.
- **The audit is no longer the only writer of the status.** It remains the
  only thing that *decides* one. A run graded under a superseded rule can be
  voided by `scripts/void_audit_run.py` (owner decision Q23a). The void
  restores each source that run moved to the status an earlier, non-voided
  run decided, or to the initial `unaudited`; it can set no status a run did
  not compute. It is a script, never a route or a Settings button, so this
  answer's refusal of a human reinstate control stands.

**Q7 — No backfill.** The audit starts empty. How long that takes to become a
figure that can act is in *Done when*.

**Q8 — Operator actions notify (asked after steps 0–2 landed).** The step-1
report noted that `POST /api/engine/halt` sent no notification. The owner's
answer, verbatim: *"put it on the bell and discord, any action i do should be
put into the discord."* Carried through as decision 20: the manual engine
controls go to the bell and Discord, and every other state-changing request goes
to Discord, with the bell off by default. The exceptions are marking a
notification read and dismissing it, which are excluded because reading the
bell must not page Discord. Every route is editable in the routing matrix like
every other event.

**Q9 — News scope: company news on the whole watch universe, plus a
market-wide discovery tier (asked after step 0).** Step 0 found that the rules
tier clears decision 13's ~1.5 directional labels per session only when Finnhub
`/company-news` covers the whole ~66-name watch universe: 4.2 measured, 3.7 of
it from Finnhub. *Feeds and budgets* had budgeted ~30 symbols. Asked which
scope to use, the owner answered, verbatim: *"realistically I want news for all
companies that I could make money on so having something scrape through and
find articles that could hint at any movements + 66 would be nice."*

Carried through as decision 21. The answer has two parts, and they are handled
separately:

- **"+ 66"**: Finnhub company news is polled per symbol for the whole watch
  universe. That is the configuration step 0 measured, so **decision 13's
  second risk is not triggered as measured**. Step 5 still re-measures with the
  real patterns.
- **"find articles that could hint at any movements"**: a market-wide
  discovery tier, read from the vendor firehoses that already tag tickers
  (Alpaca's untickered Benzinga feed, Finnhub market news, Massive's untickered
  news). It surfaces off-watch-list names with a high-signal event as
  **discovery candidates** on the News page. It does **not** trigger trades.

The owner said *"scrape"*. It is read loosely: **the market-wide sweep goes
through vendor feeds, not a scraper of publisher sites.** Decision 21 records
why. The details the owner did not state are all **parent-session assumptions
the owner can override**, and each is labelled where it appears in decision 21:
the tradeability thresholds, the manual-watch cap, the retention window, the
audit's discovery cap, and the panel's ranking.

**Q10 — Recent IPOs reach discovery (2026-09-26, asked during step 4).** The
owner wants recent IPOs to reach the discovery panel, *"because of the upcoming
big ones."* Decision 21's *"at least 20 sessions of history"* check is dropped.
The owner also gave one rule for the specifics, verbatim: *"Distinguish
'listed recently' (first bar inside the window) from 'bars missing'. If the
provider cannot tell them apart, fail closed and report it to me."* That
fail-closed sentence is **the owner's**. The owner stated the goal and that
rule; the specifics below were chosen by the parent session and are
**parent-session assumptions the owner can override**:

- A ticker needs **at least one completed session** — a real close and a real
  volume. Zero completed sessions still fails, under its own name
  (`no_completed_session`), with no average and never a division by zero.
- **ADV is the mean over the completed sessions that exist in the 20-session
  window**, 1 to 20 of them. A name with a bar *before* the window is
  **established** and is averaged over all 20, exactly as before. A name whose
  first bar is *inside* the window is a **recent listing** and is averaged over
  the window sessions from that first bar on — **since Q12, only when its real
  IPO date says so**. Either way a session with no bar
  counts as zero volume, and the average is floored.
- The ≥1,000,000 ADV, ≥$5 close, `has_options` and standard-root checks are
  unchanged. `has_options` is what gates a fresh IPO until its options list.
- **A partial window is not stale bars.** The staleness check (newest bar must
  be the previous session) holds for both kinds, and an established name with
  missing bars fails exactly as it did. To see which kind a name is, the bars
  request reaches back **252 sessions — one year — before the window** (272 in
  all): a bar in that lookback proves the name was listed before the window,
  so its missing window sessions are zeros in a 20-session average rather than
  a short, kinder one. (The first cut used 40 sessions; an audit showed a
  long-listed name suspended for more than 40 sessions and resumed five
  sessions before the check passing as a five-session listing, so the
  lookback was raised to a year.) The cost: at the refresh's 100-ticker bound
  a 272-session batch is **27,200 points, three 10,000-point pages** — two
  more requests per refresh run than the 20-session design; the provider's
  200-symbol ceiling would be 54,400 points, six pages.
- `ticker_tradeability.sessions_available` is kept and now means **the divisor
  the average was taken over**: 20 for an established name, 1–20 for a recent
  listing, 0 when nothing could be averaged. `/api/news/movers` (step 5) carries
  it, so the panel can say "ADV over N sessions" for a partial window. The
  `insufficient_history` failure token is retired rather than redefined, so a
  stored row never reads under the wrong meaning; rows are per session date,
  and old ones age out.

**Resolved by Q12 (2026-09-26).** What follows was the open owner question
as it was put; the owner answered it with Q12 below — check the real IPO date —
rather than any of (a)–(c). Kept as the record of what was asked.

**Formerly open owner question — the residual case departed from the
fail-closed rule.** The owner's rule was *"If the provider cannot tell them apart, fail
closed and report it to me."* This is that report. Bars alone **cannot**
distinguish a long-listed name that has been silent for longer than the
lookback — no bar anywhere in the 252 sessions before the window, then resumed
inside it — from an IPO whose first bar is inside the window. Nothing else
Alpaca serves separates the two: the asset record carries no listing or
first-trade date among its fields, and its `ipo` attribute marks a name that
is accepting limit orders *before* secondary trading begins, not one that has
since listed. **As built, that residual case is treated as a recent listing**
and judged on the sessions since it resumed, **so it can pass** — which
departs from the literal fail-closed rule. Staleness, `has_options` and the
standard-root check still apply to it, and a test pins the behaviour. The
one-year lookback shrinks the case to a silence of more than a year: any
shorter suspension leaves a bar in the lookback and is judged as established.
**Put to the owner**, with the alternatives:

- **(a) Keep as built.** The residual is a name silent for more than a year
  and then resumed — rarer than any IPO — and it still has to clear
  `has_options`, the standard root, the $5 close, the 1,000,000 ADV over its
  resumed sessions and the staleness check.
- **(b) Fail closed on first-bar-in-window** unless the symbol was first seen
  in a stored asset-list snapshot dated inside the window. That needs
  asset-list history — a migration and a daily snapshot — and **no IPO passes
  until that history spans the window**.
- **(c) Drop IPOs again**: restore decision 21's 20-sessions-of-history check.

**Q11 — Class shares stay excluded (2026-09-26, asked during step 4).** The
owner's answer, verbatim: *"Class shares stay excluded, as built."* OCC writes
a class-share root without the dot — `BRKB` for `BRK.B` — so no contract's
`root_symbol` ever equals the ticker and the standard-root check fails closed.
That exclusion is now a **decided behaviour, not an open carry**. Treating
`BRKB` as `BRK.B`'s standard root remains a mapping to add explicitly, with a
test, if the owner ever reverses this.
*(2026-12-26: positions, the ledger and the option chain now read `BRKB` as
`BRK.B`'s standard root. Discovery excludes class shares by name instead, so
this decision stands.)*

**Q12 — The real IPO date settles a partial window (2026-09-26, the answer to
Q10's open question).** The owner's decision: a partial history window — fewer
than 20 completed sessions in the ADV window — **no longer counts as a recent
listing by itself**. For those tickers only, fetch Finnhub `/stock/profile2`'s
`ipo` field, through `data/providers/finnhub.py` on the shared `finnhub.io`
bucket (the endpoint is already used for market cap, and the swagger shows it
free: `premium` null). Missing, empty, malformed or unfetchable `ipo` — a 403,
a timeout — **fails closed with a stated reason, `ipo_date_unavailable`**;
never assume an IPO, and log each case with its rule. The looked-up date is
cached per ticker, since it does not change, so each partial-window ticker
costs at most one Finnhub call ever. Those rules are **the owner's**. The
specifics below were chosen by the parent session and are **parent-session
assumptions the owner can override**:

- **"Recent" means the ADV window.** A ticker is a recent listing, averaged
  over the sessions it has, only if its `ipo` date falls **on or after the
  window's first session** *(assumption)*. An older date means the gap is
  missing bars: the ticker is judged as an **established** name — 20-session
  divisor, missing sessions zero volume — and fails as it did before Q10
  (low volume, and stale bars where the tape stops early).
- **Which tickers are asked.** Only a partial window: first completed bar
  *after* the window's first session, and no bar in the 252-session lookback.
  The lookback stays — it keeps the question rare, since any name with a bar in
  the past year is established without a Finnhub call. A first bar *on* the
  window's first session is a full window and is not asked about. Nor is a
  ticker that would fail anyway: it is first judged on the kindest reading
  (listed at its first bar), and only one passing that is asked. The IPO date
  is settled before the standard-root check, so a ticker failing on it spends
  no trading-host request.
- **The divisor for a recent listing** runs from the earlier of the IPO date
  and the first bar: a listed session with no bar is zero volume, as it is for
  any listed name. An IPO date **later than the ticker's own first bar** is one
  the tape contradicts, and fails closed as `ipo_date_unavailable`.
- **What is cached.** A new table `ticker_ipo_date(ticker, ipo_date,
  fetched_at)` (migration **0009**) holds **only successfully parsed dates**,
  for good. A profile with no usable `ipo` is never stored there: the ticker's
  `ticker_tradeability` row for that session records `ipo_date_unavailable`,
  and it is asked again the next session. A transport failure, a 403 or a
  timeout stores nothing anywhere — the ticker stays unchecked and is retried
  next cycle, the same rule as any other vendor outage. `ipo_date_unavailable`
  rows carry no average and a divisor of 0.
- **The bound.** At most **20** IPO lookups per refresh run (a third of one
  minute's `finnhub.io` bucket); the rest are deferred, unchecked, to a later
  cycle.
- **The wiring.** `refresh_tradeability` and the poller's
  `refresh_tradeability_cache` take `ipo_dates: IpoDateSource | None = None`;
  `None` fails every partial window closed. The scheduler passes the Finnhub
  provider (the next unit).
- **The fixture.** `tests/fixtures/finnhub/profile2_aapl.json`, recorded live
  in Phase 2, already carries `"ipo":"1980-12-12"`, so no new recording was
  needed; the tests replay it through the real provider.

**Q13 — Manual watches are capped at 34, independent of the seed (2026-09-28,
resolving the 4EG audit's question).** The audit's finding: decision 21's cap
counted the watch universe *before position underlyings*, so with the SPDR seed
not yet built the leaders were absent from that count, and manual watches added
against the smaller universe could push it past 100 once the leaders arrived.
The owner's decision: **replace that ceiling with a fixed cap on manual watches
only**, independent of the seed, the Markets list and open positions.

- **The cap is 34 active manual watches**, `MANUAL_WATCH_CAP` in
  `data/news/watchlist.py` — the 100 − 66 that this spec's own arithmetic gave.
  The owner set the rule; **the number 34 is a parent-session assumption the
  owner can override**, and changing it is a one-constant change.
- **The 34th add is permitted; the 35th is refused** with a 409,
  `watch_cap_reached`, whose message names the ticker and the cap. The refusal
  writes no `watch_symbol` row and no audit row, emits nothing, and is logged
  with the rule, the inputs and the time (rule 8, decision 20).
- **Removing a manual watch frees a slot. Nothing is ever removed
  automatically** — not when the seed arrives, not when it grows.
- **What counts:** active manual watches, whatever else they are. A ticker that
  is only a position underlying and is then added as a manual watch counts (it
  is a manual watch). Position underlyings on their own never count, and never
  block or free a slot. The other add refusals are unchanged and come first: a
  Markets or leader member, an existing manual watch, `MARKET` and a malformed
  symbol are refused as before, whatever the count.
- **`GET /api/news/watch`** reports `manualCount`, `cap` and `remaining`
  (`cap − manualCount`). The old `countBeforePositions` is gone, since nothing
  is capped on it any more; `seedMissing` now qualifies `symbols` only.
- **The watch tier's W is no longer capped as a whole.** It floats with the
  seed's leader count; *Feeds and budgets* carries the arithmetic at the
  ceiling.

**Q14 — The SPDR seed comes from SEC N-PORT, automated (2026-09-26); decision 6
is replaced.** The owner will not download State Street's files, so decision
6's hand-refreshed CSV, built by a script from files the owner downloaded, has
no one to run it. The owner's decision: **build the seed automatically from the
funds' own regulatory filings.** The source is what the owner chose; the
constraints below are recorded in *SEC N-PORT* under Constraints.

- **The source.** The Select Sector SPDR Trust, CIK **0001064641** (CIK
  1100949 is a dead namesake, not the trust). It files **NPORT-P quarterly**,
  public ~58 days after quarter end: **22 filings per quarter** — the 11
  sector funds and 11 Premium Income funds, the sector funds selected by
  `seriesId`. Holdings are the `assetCat=EC` lines, weighted by `pctVal`.
- **Tickers.** N-PORT carries CUSIPs, not tickers. Each CUSIP is resolved
  through Alpaca `GET /v2/assets/{cusip}`, one call per CUSIP.
- **Identity.** SEC requires a declared User-Agent: `SEC_USER_AGENT`,
  `"Name email"`, quoted in `.env` because it contains a space, and **never
  logged**.
- *Parent-session assumptions the owner can override:* snapshots are stored in
  the database and checked **weekly**. A snapshot is **validated whole** — all
  11 funds present, each with at least 5 equities, and each fund's resolved
  weights summing to 90–110 — and one that fails is **refused whole, and the
  previous snapshot is kept**. An amended filing is refused *(replaced by Q18,
  2026-09-30: an amendment is adopted under the same validation)*. **Staleness** is a
  newer filing that has not been loaded, or a report date more than ~200 days
  old; this replaces decision 6's 100-day warning, which was sized to a
  quarterly hand refresh and not to a filing published ~58 days late.
- **Open owner question: the ISIN-only lines.** 29 equity lines carry only an
  ISIN — foreign-domiciled S&P 500 members, such as Linde at 14.06% of XLB.
  N-PORT writes them as `<cusip>000000000</cusip>`, which resolves to nothing.
  With no ISIN resolution, the default, XLB's resolved weights sum to
  **73.36**, below the 90 floor, so **the real 2026-06-30 snapshot is
  refused**: the running system has no sector leaders, and says so. How to
  resolve an ISIN is the owner's call. The hook is a pluggable
  `IsinResolver`, whose default resolves nothing. *(Answered by Q17,
  2026-09-30: OpenFIGI — blocked on rule 1's GET-only guard.)* *(History:
  the 73.36 above is the no-resolver figure and still what `NoIsinResolver`
  gives. **Superseded 2026-10-01** by Q17's rebuild through OpenFIGI: XLB
  resolves to **99.837786585047** and the 2026-06-30 snapshot is accepted.)*

**Q15 — Finnhub's IPO calendar joins step 7 (2026-09-26).** The owner wants the
upcoming IPOs on the calendar. Finnhub `/calendar/ipo` is marked
`premium`/`freeTier` **null** in the swagger document — neither free nor
premium — and is **unverified on this project's key**, so step 7 probes it
first. A premium 403 goes back to the owner rather than being worked around.

- Upcoming IPOs — date, symbol, name, exchange, price range, shares, status —
  land as `calendar_event` rows of a new kind, **`ipo`**, refreshed daily, and
  show as a row in the calendar panel.
- The calendar does not bypass discovery: a listed IPO reaches *Movers in the
  news* only once it clears Q10 and Q12's checks — at least one completed
  session, the real IPO date, and `has_options`.

**Q16 — The risk-free rate is converted to continuous compounding (2026-09-26).**
*Status: done (unit FRED-CC, after step 4).* `DGS3MO` is a bond-equivalent
yield, and the pricing model wants a continuously compounded rate. The owner's
decision: convert it, **`r = ln(1 + y·t) / t` with t = 91/365**, in exact
`Decimal` where the math allows, and correct decision 19's as-built note, whose
"about 8bp at 4%" was worked with annual compounding.

*As built.* `pricing/rates.py` gains `DGS3MO_TERM_YEARS = 91/365` (a 13-week
bill on a 365-day year: FRED titles the series *"… Quoted on an Investment
Basis"* and the Treasury's yield-curve methodology says *"The inputs for the
bills are bid discount rates corresponding to their bond equivalent yields"*,
but neither states a day count, so the owner's t stands) and
`continuous_rate_from_bill_yield`, which `rate_from_dgs3mo` now applies. `ln`
is `Decimal.ln` under an explicit 40-digit context, never a float and never the
caller's ambient context, and the result is rounded to `RATE_QUANTUM = 1E-10`.
At 4.00% the continuous rate is **3.98019%, 1.98bp lower**; FRED's 2026-09-22
print of 4.16% becomes 0.0413857528. `fred_observation` still stores FRED's
quoted percent: the conversion happens where the rate source produces the
pricing rate. **The fallback is read as a quoted yield** — 0.0425 stood in for
the same quantity FRED publishes — and converted by the same rule, so
`FALLBACK_DGS3MO_PERCENT = 4.25` becomes 0.0422764153 and a FRED observation of
4.25% prices identically to the default. **The chain's `riskFreeRate` reports
the continuous rate pricing used**, not the quoted yield; the field set is
unchanged, the convention is stated on `schemas.OptionContract`, and
`tests/api/test_chain_risk_free_rate.py` pins it. Tests hand-compute the
conversion by Taylor series at 60 digits (4%, 0%, 20%, 4.16%, 1%), pin the
greeks to the converted rate rather than the quoted one, and pin the
fallback's convention.

**Q17 — The ISIN-only holdings resolve through OpenFIGI (2026-09-30); Q14's
open question is answered.** *Status: unblocked by Q21 (2026-09-30) — the
provider exists (`corollary/data/providers/openfigi.py`); the live
recording is in (`tests/fixtures/record_openfigi.py`, keyless, 3 requests of
10/10/9 on 2026-10-01 ET (`recorded_at` 2026-10-02T01:03:45Z): all 29 matched, every record Equity / Common Stock, one
ticker per ISIN across every US exchange code, no class share among them);
the resolver, the cache (migration 0012) and the job wiring are in (unit
U3a, `corollary/data/seeds/isin.py`); **done 2026-10-01 (unit U3b): the real
2026-06-30 snapshot is accepted.** Rebuilt from recorded inputs only — the SEC
filings, the CUSIP survey, the real `OpenFigiIsinResolver` over the OpenFIGI
recording batch by batch, and Alpaca's live active-equity rows for the 29
tickers (`tests/fixtures/record_alpaca_isin_assets.py`, one GET on
2026-10-01 ET, `recorded_at` 2026-10-02T02:11:38Z: 14,395 active rows, all 29
present, active, tradable and `has_options`). All 29 ISINs resolve, none is
skipped, 503 holdings are stored, and **XLB's resolved weight is
99.837786585047** (was 73.36 with no resolver). The DB seed loader serves all
11 funds; `tests/data/seeds/test_spdr_real_rebuild.py` pins the sum and every
fund's five leaders with their filed weights, and proves (risk-marked) that a
ticker Alpaca does not list comes out `not_listed` and refuses the snapshot.*
The owner chose **OpenFIGI** as Q14's `IsinResolver`.

- *Parent-session specifics the owner can override:*
  - **Probe first.** Terms and limits are read from OpenFIGI's official pages
    only, and a restrictive term stops the work and goes back to the owner.
  - **A new provider on the shared limiter, with its own bucket**
    (decision 15). `OPENFIGI_API_KEY` is **optional**: unset means the keyless
    limits, not an error.
  - **Acceptance is fail-closed.** A result counts only if it is a US-listed
    equity, it gives **exactly one** ticker, and that ticker is an **active US
    equity in Alpaca's asset list**. Several candidates, no match, or a ticker
    Alpaca does not list leaves the line **unresolved**, logged with fund,
    name, ISIN and weight — never guessed. The resolver is given the ISIN and
    **never the name**: the name is carried for the log line only.
  - Class shares in the dot form, as Q14's CUSIP path already returns
    (`BRK.B`). **The 90–110 band is unchanged** — resolution can lift a fund
    into it; nothing about it moves the floor.
  - **ISIN → ticker is cached in the database**, so each ISIN costs one
    lookup, ever. An unresolved result is not an answer and is retried on the
    next run.
- **The acceptance rule as implemented (unit U3a, the orchestrator's concrete
  reading of the owner's rule; `OpenFigiIsinResolver` /
  `accept_mapping` in `corollary/data/seeds/isin.py`).** Of an ISIN's OpenFIGI
  result, take the records with `exchCode == "US"` (Bloomberg's US composite)
  **and** `marketSector == "Equity"`. The ISIN resolves only if those records
  all carry a ticker and carry **exactly one distinct ticker** after
  normalising class-share separators to the dot form
  (`corollary.data.seeds.normalize_symbol`, `BRK/B` → `BRK.B`), **and** that
  ticker is in the day's `AssetDirectory` (every active US equity Alpaca
  lists). Otherwise it is unresolved, logged (`isin_unresolved`, structured,
  with the ISIN, the fund and a reason code — `openfigi_warning`,
  `openfigi_error`, `no_us_composite_equity`, `missing_ticker`,
  `ambiguous_ticker`, `not_listed`, `cached_not_listed`, `no_directory`) and
  the builder skips the line as `unresolved_isin` with fund, name, ISIN and
  weight. **No directory means unresolved** (fail closed): the builder only
  shape-checks an ISIN answer without one, so the resolver refuses on its own
  and asks OpenFIGI nothing. `securityType` is logged, never filtered on. The
  name never crosses the seam.
  - *Batching:* the builder calls the resolver's optional `prefetch` hook once
    with every ISIN-only ISIN of the build; every uncached one is mapped in
    batches of the provider's `jobs_per_request` (29 keyless = 3 requests).
    Any OpenFIGI `ProviderError`, `RateLimitedError` included, aborts the build
    (`isin_lookup_failed`) with nothing stored.
  - *Cache (`isin_ticker`, migration 0012):* `isin` (PK), `ticker`,
    `composite_figi`, `source` (`openfigi`), `resolved_at` (aware UTC). Only
    accepted answers are written. A cached ticker is re-checked against the
    directory on every use; one the directory no longer lists is unresolved
    for that run and its row deleted, so the next run asks OpenFIGI afresh.
  - *Wiring:* `ContextServices.openfigi` (optional, like SEC), built by the
    registry from `OpenFigiProvider.from_env` (keyless when
    `OPENFIGI_API_KEY` is unset) and closed with it. Without a provider the
    `spdr_holdings` job uses `NoIsinResolver` and says so at INFO.
- **Probe result (2026-09-30): the terms do not restrict this use.** The
  [terms of service](https://www.openfigi.com/docs/terms-of-service) (updated
  2018-11-27) §1 dedicates FIGI identifiers to the public domain — they *"may
  be freely reproduced, distributed … by anyone for any purpose, commercial or
  non-commercial"*. The related descriptions — ticker, name, `exchCode` — are
  provided *"AS IS"* (§3, liability capped at $50) and are **not** expressly
  public-domain, but no use restriction is stated; committing tickers as
  fixtures redistributes those descriptions, which the text does not forbid.
  [The API page](https://www.openfigi.com/api): *"free to use without daily,
  weekly or monthly limitations"*. Limits, per the
  [documentation](https://www.openfigi.com/api/documentation): keyless **25
  requests/minute × 10 jobs**, keyed **25 requests/6 s × 100 jobs**, the key
  in header `X-OPENFIGI-APIKEY`, and a **429** carrying `ratelimit-*` headers.
  The endpoint is **`POST https://api.openfigi.com/v3/mapping`**, one job per
  ISIN (`idType: "ID_ISIN"`). The 29 lines are three keyless requests
  (10/10/9) or one keyed.
- **Blocked (resolved by Q21): the mapping endpoint is POST-only.**
  `tests/test_hard_rules.py::test_nothing_on_the_vendor_surface_issues_a_non_get_request`
  — rule 1's structural guard — forbids a non-GET call in
  `tests/fixtures/record_*.py`, `scripts/*.py`, `corollary/data/providers`,
  `corollary/engine/execution` and `corollary/sockets.py`. So **neither the
  recorder nor the provider can exist** without an owner decision: (a) a
  narrow, named exemption keyed on the file *and* the exact URL, with a test
  pinning the request body's shape, or (b) another route. The guard is not
  weakened, and not evaded by a POST spelled some other way, in the meantime.
  Until then **the sector snapshot stays refused** (XLB **73.36**), and step
  4's sector leaders and sector column wait. *(History. **Superseded
  2026-10-01**: Q21 unblocked it, and the rebuild below accepts the snapshot
  at XLB **99.837786585047**.)*
- **The 29 ISIN-only lines** (2026-06-30 filings, `tests/fixtures/sec/`),
  issuer name for the record only:

  | Fund | ISIN-only lines |
  |---|---|
  | XLB | Amcor JE00BV7DQ550, CRH IE0001827041, Linde IE000S9YS762, Smurfit Westrock IE00028FXN24, LyondellBasell NL0009434992 — together **~26.5%** of XLB |
  | XLF (6) | Aon IE00BLP1HW54, Arch Capital BMG0450A1053, Everest BMG3223R1088, Invesco BMG491BT1088, Willis Towers Watson IE00BDB6Q211, Chubb CH0044328745 |
  | XLI (5) | Allegion IE00BFRT3W74, Eaton IE00B8KQN827, Johnson Controls IE00BY7QL619, Pentair IE00BLS09M33, Trane IE00BK9ZQ967 |
  | XLK (5) | Accenture IE00B4BNMY34, Seagate IE00BKVD2N49, TE Connectivity IE000IVNQZ81, NXP NL0009538784, Flex SG9999000020 |
  | XLP (1) | Bunge CH1300646267 |
  | XLV (2) | Medtronic IE00BTN1Y115, STERIS IE00BFY8C754 |
  | XLY (5) | Carnival BMG2004J1036, Aptiv JE00BTDN8H13, Norwegian Cruise Line BMG667211046, Garmin CH0114405324, Royal Caribbean LR0008862868 |
  | XLC, XLE, XLRE, XLU | none |

**Q18 — N-PORT amendments are adopted, and notified (2026-09-30); replaces
Q14's "an amended filing is refused".** *Status: done (commit:
05b652b).* When an **NPORT-P/A** arrives for a report period already loaded, it
is loaded under the **same validation** as an original. If it passes, it
becomes the current snapshot; if it fails, it is **refused whole and the
current snapshot is kept**, the refusal recorded like any other. Adoption — and
only adoption — emits a new **`info`** notification, **`spdr_seed_amended`**.
*Parent-session assumption the owner can override:* it routes on decision 20's
terms for info events, **bell off, Discord on**.

**Q19 — Rule 9's data-freshness gap is a Phase 6 carry-forward (2026-09-30).**
*Status: no code in Phase 3; recorded in PRD §11 under Phase 6.* Rule 9's
connection clock counts a stream of **unusable** frames as alive: activity is
recorded before a frame is decoded (`corollary/sockets.py`), so a socket that
delivers nothing readable still reads as live. That happened on 2026-09-29,
when ~25 minutes of rejected option quotes kept the option socket "live". The
cause was fixed (68e607f, 2dbe9ea); the class of gap remains. It is harmless
while nothing is marked or sized off stream quotes, and Phase 6 is where that
stops being true — so Phase 6 adds a **data-freshness signal** (for example,
zero readable quotes in N seconds) beside the connection clock.

**Q20 — Scope pauses after step 4's follow-ups (2026-09-30).** Step 4's
follow-ups finish; **step 5 and everything after it is not started until the
owner says so.**

**Q21 — OpenFIGI's mapping POST is exempted from rule 1's GET-only guard
(2026-09-30); resolves Q17's blocker and the open part of Q14/Q20.** *Status:
guard and provider done (synthetic tests; no live call yet).* The owner chose
**option A** of Q17's blocker: a narrow exemption in the guard itself.

- **Reasoning (the owner's).** The guard's stated purpose is *"nothing reaches
  Alpaca with a verb that changes anything"*. OpenFIGI is not a broker host,
  and the exemption keeps that purpose while changing its wording — from "no
  write verb on the vendor surface" to "none except this one, which cannot
  reach a broker". A mapping job is a lookup that happens to be spelled POST.
- **Scope: one file, one URL, one call site.** The exemption lives in
  `tests/test_hard_rules.py` as named constants (`OPENFIGI_EXEMPT_PATH`,
  `OPENFIGI_EXEMPT_URL`, `OPENFIGI_EXEMPT_VERB`,
  `OPENFIGI_EXEMPT_MAX_CALL_SITES`): in `corollary/data/providers/openfigi.py`
  only, one `self._client.post(...)` whose URL argument is the **inline string
  literal** `https://api.openfigi.com/v3/mapping` — never a name, since a
  module global can be rebound at runtime (audit 2026-10-01) — and whose
  keywords are **exactly** `json`, `headers` and `follow_redirects=False`
  (the literal `False`), so a redirect can never carry the key header to
  another host. No wildcard, no host-only match. A module constant, an
  f-string, a concatenation, a `url=` keyword, a missing or extra keyword, a
  `**kwargs` splat, any other receiver, or a second call site (even to the
  same URL — which voids the exemption for both) still fails, as does any
  reference to `globals`/`vars`/`setattr`/`exec`/`eval`/`locals` in that
  file. The provider builds its own `httpx.AsyncClient(timeout=…,
  transport=…)` exactly once and accepts only a test `transport=`, never a
  client, so no injected `base_url`, default headers, hooks or auth can ride
  along; a guard test pins that construction, and pins every later use of
  `*._client` in that file to the exempt post and a called `.aclose()` — no
  attribute store or `del` on it (`event_hooks`, `auth`, `_transport`), no
  alias, no passing it out, no other method (audit OF-U1b). The transport
  itself must be `None` or a plain `httpx.MockTransport` (not a subclass);
  anything else is a `TypeError` at construction, through `from_env` too.
  Rule 1's write-verb set also gained `stream` (httpx's method-taking
  `client.stream("POST", …)`), the transport layer's `handle_async_request`
  / `handle_request`, and httpx 0.28's private `_send_single_request` /
  `_send_handling_auth` / `_send_handling_redirects`. Across the whole vendor
  surface the guard refuses: a write verb *referenced* without a direct call
  (`f = client.post`, `functools.partial(client.post, …)`); any by-name
  lookup (`getattr`/`inspect.getattr_static`/`attrgetter`/`methodcaller`/
  `__getattribute__`) any of whose names is non-literal or has a write verb
  as a dotted segment (every `attrgetter` argument is checked); any
  `from httpx import …`, any `from m import <write verb>` and any
  `import *`, plus every use of a name so imported; any reference to
  `__dict__`, `vars`, `getmembers`/`getmembers_static`, `exec`, `eval` or
  the bare builtin `compile`; any `httpx.Request(…)`/`build_request(…)`
  whose method is not the inline literal `"GET"`; and any store to a
  `.method`. The positive guard (`self._client` calls are `get`/`aclose`
  only) subtracts the same one site by the same predicate. **Stated
  limits** (written out in `_write_verb_offenders`' docstring): it is a
  per-file static check, so it does not see a write verb arriving as a value
  from a caller off the surface, `setattr`/`object.__setattr__` on a
  request's `method` outside the OpenFIGI file, or an HTTP stack other than
  httpx's spellings (`urlopen(url, data=…)` imported by name, a raw socket,
  a private sender a later httpx adds under a new name). The surface uses
  none of these today.
- **Proven on synthetic source**, through the same pure checker the real-tree
  gate calls: the guard still trips on (a) a POST to an Alpaca host from that
  same file, (b) a POST to any other OpenFIGI path (`/v3/search`,
  `/v3/mapping/`, `http://…`, built at runtime), (c) a POST to the exact
  mapping URL from any other file (`finnhub.py`, a `record_openfigi.py`,
  `scripts/`, path near-misses), plus `.request("POST", …)`, `.send(…)` and
  `.put(…)` in the exempted file. A further test pins that the real tree uses
  the exemption at exactly one site.
- **The exempted file cannot reach the broker.** A guard test parses
  `openfigi.py` and the transitive closure of its `corollary.*` imports
  (parent packages included) and refuses any import of
  `corollary.engine.execution*`, the `alpaca` SDK, or
  `corollary.data.providers.alpaca`, including relative imports and
  `importlib.import_module`/`__import__` (a non-literal argument is refused
  outright); and refuses any string literal or identifier in the file
  containing `alpaca` in any case — which makes an `ALPACA_*` environment
  read or a broker host unspellable there. Stated limit: a name assembled at
  runtime from fragments is a deliberate evasion this does not catch.
- **The body is pinned:** a JSON list of `{"idType": "ID_ISIN", "idValue": …}`
  and nothing else — no `exchCode`; acceptance filters to US listings on the
  response side (Q17), and a request-side filter would hide the
  multi-listing evidence that refusal depends on. The recorder (next unit)
  calls the provider's `map_isins` rather than POSTing itself, so no second
  file needs an exemption.
- **Bucket:** `api.openfigi.com` at **12 per 60 s** in the shared limiter —
  worst rolling minute `C + r·T` = 24 against the keyless 25; worst 6 s 13.2
  against the keyed 25. One bucket under whichever ceiling applies; the key
  buys batch size (100 jobs, not 10), not rate.

**Q22 — Steps 5, 6 and 7 resume (2026-10-10); Q20 is lifted for them only.**
The owner's answer, verbatim: *"yes start on all 3 steps."* Steps 8 and 9 stay
paused under Q20 until the owner says otherwise.

- **The four parent-session numbers step 6 and step 5 rest on were explained
  to the owner the same day:** the 250-ticker discovery audit cap (decision
  12), the ≥100 re-promotion floor (Q6), transitions acting on the combined
  figure rather than the watch-only one (decision 12), and the Movers ranking
  (decision 21). **The owner confirmed all four as written the same day**
  (*"let them stay as written"*), so they are now owner decisions rather than
  assumptions. Each one is a single constant or a single `scope` value, so a
  change after step 6 lands is still cheap.
- **Step 5 owns decision 13's second-risk check.** Its re-measurement is the
  trigger. If the rules tier's watch-universe rate is below 1.5 directional
  labels per session, step 5 still lands. The choice between a longer
  demotion lookback and a permanently `unaudited` rules source goes to the
  owner before step 6's transitions are merged.

Two sequencing rules, supplied by this spec because steps 5 and 7 now run in
parallel. Neither is an owner decision.

- **Migration numbers are assigned when a step merges, not when it branches.**
  Steps 5 and 7 each add a migration on `0012`, and two revisions sharing a
  `down_revision` give Alembic two heads. Whichever step merges second
  renumbers its migration to the next free number, re-points `down_revision`
  at the head it lands on, and shows one head in `uv run alembic heads` before
  merging. Step 6 follows the same rule. *Rejected:* an Alembic merge revision
  (an empty revision whose only job is to hide that two branches raced), and
  pre-assigning `0013` to step 5 and `0014` to step 7 (step 7 would then wait
  on step 5's merge for no reason).
  *Amended 2026-11-16 — final numbers:* step 5 `0013_sentiment_label`, step 6
  `0014_sentiment_audit`, step 7 `0015_calendar_event`. The remainder spec's
  units took `0017`–`0020` by the same rule.
- **Until step 6 exists, a label's source reports `unaudited`, never "not
  demoted".** The API section's *"whether that source is demoted"* on
  `GET /api/news` is carried as the source's status, `unaudited | active |
  demoted`. Step 5 serves `unaudited` for both sources, and step 6 replaces it
  with `sentiment_source_status`. The *display only* suffix keys on `demoted`,
  so it cannot appear before step 6 runs a real audit. *Rejected:* a boolean
  `demoted: false` in step 5. It would tell the page a source had passed an
  audit that has never run, which is the claim Settings' *insufficient sample*
  state exists to avoid.

**Q23 — What is left of steps 5–7 (2026-11-09).** Carried in full by
`2026-11-09-phase-3-steps-5-7-remainder.md`. It **amends decision 13**: every
eligibility check also needs ≥5 distinct sessions in each window (Q23b). It
**amends Q6**: a voided run's status changes are restored by a script, which
may restore only a status an earlier run decided, never set a new one (Q23a).
The first real audit, run 2 (2026-11-09), graded under the reference rule the
owner replaced on 2026-10-22, before that change merged. It is voided and
re-graded. Economic-release actuals take FRED's release-day vintage through a
fixed series map (Q23c). Central-bank seed verification is deferred (Q23d).
The engine was resumed on the owner's instruction (Q23e). Step 5's
mean-versus-median question is closed on evidence (planner resolution P1).

**Q24 — Four owner decisions taken while the remainder ran (2026-11-11).**
Recorded in full, with the owner's words, under *Owner decisions — 2026-11-11
(Q24)* in `2026-11-09-phase-3-steps-5-7-remainder.md`. In short:
- **Q24a:** an off-watch label with no tradeability verdict on or before its
  session gets one backfilled by the audit, computed only from sessions
  before it (`audit.py` decision 27). A label no verdict reaches is written
  `off_watch_unverdicted`, never `off_watch_untradeable`. This backfills
  *verdicts*, not labels or grades: Q7's "no backfill" of the audit stands.
- **Q24b:** a twin group is graded from its earliest `published_at`
  (`audit.py` decision 26).
- **Q24c:** a void restores `changed_at` to the earlier run's `started_at`,
  exactly as that run wrote it (amends the remainder's R4).
- **Q24d:** the weekday runner runs from 08:30 ET to the later of the close +
  30 minutes and 18:05 ET, so economic first prints are fetched on their
  release day. *Amended 2026-12-20 (Phase 3 step 9, Q33 (b)):* it now starts
  at 07:00 ET (`StartBoundary` `YYYY-MM-DDT07:00:00`) so step 9's overnight
  drain is done before an 08:00 read, with the stop, the runway and the
  at-logon trigger unchanged (`2026-12-20-phase-3-step-9-social-consensus.md`,
  U12).

**Q27 and Q28 — Step 8 is released, and its as-of rule is set (2026-11-17).**
Recorded in full, with the owner's words, under *Owner decisions — 2026-11-17
(Q27, Q28)* in `2026-11-17-phase-3-step-8-composite.md`, which carries step 8.
In short:
- **Q27** lifts Q20 for step 8. Its unit U10 comes first: decision 16's
  real halt on Research, the chain ticket and the command palette, plus the
  Manual-mode Execute gap. The rest of step 8 follows U10. Step 9 stays
  paused under Q20.
- **Q28:** the composite is as of the latest close. VIX and junk, which FRED
  posts mid-morning, may lag it by one session, and each prints its own date.
  While any component lags, the composite says it is provisional.

**Q30–Q33: Step 9 is released, its social count and mid-session display
are set, and the weekday launcher starts at 07:00 (2026-12-20).**
Recorded in full, with the owner's words, under *Owner decisions —
2026-12-20 (Q30, Q33)* and *(Q31, Q32)* in
`2026-12-20-phase-3-step-9-social-consensus.md`, which carries step 9. In
short:
- **Q30:** *"yes step 9 right now"*: step 9 is released from Q20 in full,
  U0–U12, social units first.
- **Q31** was delegated by the owner and chosen in the main session.
  Every StockTwits message is counted, at all hours, into 30-minute ET
  buckets, and windows are derived from the calendar. The headline
  velocity is regular hours. An overnight figure (previous close to open,
  per hour, with its own baseline) sits beside it.
- **Q32:** option (a). Today's session shows its count so far with no
  velocity. A same-time velocity stays out of scope, and the buckets mean
  it could be added later without a new forming period.
- **Q33:** *"yes on q33"*: the weekday launcher starts at **07:00 ET**
  instead of 08:30, so the overnight social figure is ready before an
  08:00 read on a weekday. This supersedes Q24d's start time only; the
  stop (the later of close + 30 minutes and 18:05 ET) is unchanged. The
  launcher's logic does not change; its docstring, its tests and the Task
  Scheduler trigger do (that spec's U12).

**Q34 and Q35: Step 10 is released and held, and §9 states the 52% floor
as a judgement (2026-12-22).** Recorded in full, with the owner's words,
under *Owner decisions — 2026-12-22 (Q34, Q35)* in
`2026-12-22-phase-3-step-10-doc-amendments.md`, which carries step 10. In
short:
- **Q34:** *"yes release it from the pause, but dont start anything until
  step 9 is fully done/I say so"* (the owner wrote "Q32", read as Q34).
  Step 10 is released from Q20, and every unit is held until step 9 is done
  or the owner says to start. The release is read as the owner's go-ahead
  for that spec's CLAUDE.md text.
- **Q35:** option (a). PRD §9 says the 52% floor is a set threshold, just
  above a coin flip, not one derived from data. The owner added that every
  hand-set cutoff may need re-setting through backtesting or validation.
  That is recorded there as intent, and no step or phase has been given it.

---

## Decisions

Taken by this spec on evidence, on a stated default, or on an owner decision
above — each one that rests on an owner decision names it. Each records what it
rules out.

### 1. Context jobs run in the engine's scheduler, in the one process — and are never a rule-9 producer

`engine/scheduler.py` stops being a stub. It becomes the asyncio task set,
started in the FastAPI lifespan beside the sockets and the watchdog, that runs
every Phase 3 job on a market-calendar clock (`corollary/calendars.py`, never a
hardcoded 09:30–16:00). Phase 4's pre-market build and 15-minute refresh are
added to it later; the docstring's two Phase 4 items stay Phase 4's.

**No context job calls `EngineRuntime.record_message` or any watchdog input,
and no context failure halts the engine.** A news vendor being down is not an
Alpaca connection loss, and a halt log full of *"Finnhub 502"* is the log
nobody reads the morning it matters — the same argument CLAUDE.md makes for
`dev_app`. This holds even for the Alpaca news and corporate-actions calls,
which reach the same vendor: the watchdog's producers are the three vendor
sockets and nothing else, per `routes/ws.py`'s documented rule. A test pins it.

A context job failure is logged with its rule and inputs (rule 8's spirit) and
surfaced on the page it feeds as *stale since HH:MM ET* — never as silence.

Rejected: a separate context-worker process. It buys crash isolation for jobs
that cannot place an order, and costs the IPC the one-process decision (PRD §12)
already declined. Also rejected: running jobs on request from the API — the
self-audit's weekly clock and the composite's EOD computation have no request
to hang off.

### 2. News is polled, never streamed

Alpaca's news websocket would be a fourth vendor socket. Every socket in this
process is a rule 9 input by construction (`engine/sockets.py`), and a news
socket dropping must not halt trading; carving an exception into the watchdog
is exactly the sort of special case rule 9 is weakest against. Headlines are
not quotes: *"a headline published at 10:04 is the same headline at 10:05"*
(`News.tsx`'s own comment on its 15s poll).

Rejected: the news websocket with a watchdog exemption. Also rejected: polling
the websocket's REST twin at quote-like cadence — see *Feeds and budgets*.

### 3. One article store across vendors, deduplicated, with provenance kept

Every vendor's article lands in `news_article`, keyed `(vendor, vendor_id)`, so
re-polling is idempotent. Cross-vendor duplicates — Benzinga on Alpaca and the
same story via Finnhub — link to one canonical row by normalised URL, falling
back to normalised headline within ±10 minutes. The feed shows the canonical
row once, naming its publisher; the duplicates remain, because a Massive label
arrives on the Massive copy and must still reach the article.

Tickers are a child table (`news_article_ticker`), because Massive tags one
story to eight symbols and labels each separately. `MARKET` is a ticker value,
per `types.ts`.

**Sector for filtering** comes from decision 6's seed (ticker → SPDR sector);
a ticker outside the seed files under `Other`; `MARKET` under `Macro`
(`MACRO_SECTOR`, already in `types.ts`).

**Provenance includes the feed.** `news_article.feed` records which poll
fetched the row: `alpaca_news`, `finnhub_company`, `finnhub_market` or
`massive_news`. A vendor has more than one feed after Q9, and *"Finnhub"* alone
no longer says whether the story came from a watch-tier poll or the market-wide
one.

**Retention: amended by Q9 (decision 21).** The first draft said *keep
everything* at ~500 articles a day. Under Q9's scope the store takes an
estimated **1,500–2,000 articles a day**, so that figure no longer holds.
Decision 21 sets the retention rule: full rows for 90 days, then only what the
audit or the watch universe needs is kept. Labels and outcomes are never
pruned. The UI's lookbacks (`today` / `3d` / `1w` / `2w` / `all`, in
`lib/news.ts`) read from the store. After Q9, `all` means *everything
retained*.

Rejected: dedupe on headline alone (wire services retitle), and keeping only
the canonical row (orphans vendor labels).

### 4. Two sources label independently, rules first; the audit grades both

Owner decision Q1: rules and Massive, no LLM tier.

Every headline in the store is labelled by every source that can reach it: the
rules tier on every headline, and Massive on the articles it carries an
`insights[]` entry for. Each label is its own `sentiment_label` row. The first
draft limited labelling to the watch universe (decision 12). **Q9 removes that
limit.** The discovery tier needs labels on off-watch tickers to find anything,
and rules labels are free to compute. Which ticker a rules label attaches to
follows step 5's attribution rule, extended to off-watch names in decision 21. The feed displays one, by precedence **rules → vendor**: a deterministic
match on *"guidance cut"* outranks a vendor's read of the same story. The
self-audit grades every row, which is what produces §9's *"accuracy per source
and per tier"* rather than accuracy for whichever label happened to win display.

**What `Unclassified` means in Phase 3.** §9's confidence gating (*"publishes a
direction only above a confidence threshold. Below it, the item displays as
`Unclassified`"*) is written for the LLM tier, and neither Phase 3 source has a
confidence to gate: a rule either matches or does not, and Massive ships no
score. So in Phase 3 **`Unclassified` means no source labelled the item for
that ticker** — no rule matched the headline, and Massive carried no insight for
that ticker on that article (which is the usual case for Alpaca's Benzinga
copies and Finnhub's aggregation, since Massive labels only its own
publishers). A Massive `neutral` is a label and displays `Neutral`, not
`Unclassified`; it is excluded from accuracy per Q5, and counted. Confidence
gating returns with the LLM tier in Phase 4 (decision 18). `Unclassified` is
never graded, and renders in `caution`, not `error`, as the fixtures'
`SENTIMENT_CLASS` already does.

Expect most of the feed to read `Unclassified`. That is the honest outcome of
two narrow sources, and §9's own rule — *"silence beats a wrong label"* — is
the reason it is acceptable.

Rejected: a cascade that stops at the first source to answer, which is how §9's
*"in order"* reads. It would grade Massive only on stories rules had not already
caught — the hard remainder — so the two accuracies would not be comparable.
This matters more, not less, when the LLM joins in Phase 4.

### 5. The composite stores raw inputs and derives everything else; it is computed once a day

`composite_component_value(date, component, raw_value, source)` holds each
component's **raw** daily value — SPY's distance from its 125-session MA, the
highs-minus-lows count, and so on — loaded from price history on first run
where the source has history (market prices, not labels; Q7's no-backfill
governs the sentiment audit only). The z-scores, the 0–100 component scores and the
composite are **derived on read**, never stored. That is §8.5's requirement
(*"derived from its seven components, never a stored copy, so it cannot
disagree with the breakdown"*) applied one level further down: a stored score
can drift from the window it was computed over.

- **Window:** trailing 252 sessions. A component with fewer than **60**
  observations is *forming*, shown with its count, and excluded.
- **Score:** Φ(z) × 100, each component oriented so that higher means greed
  (VIX above its MA is fear, so it enters negated). Bounded and monotone, with
  no clipping constant to argue about.
- **Composite:** the mean of the components not forming, with *"6 of 7
  components"* printed beside it whenever it is not seven. A composite over
  fewer inputs is a different claim and has to say so.
- **Cadence: once a day, after the close,** stamped *as of* that session. The
  inputs are daily closes (FRED publishes VIX the next morning), and on the
  Basic plan the only intraday equity data is IEX, which is 2.5% of volume — an
  intraday breadth reading over it would mean nothing. Revisit at Phase 4's
  plan upgrade. Not asked as a question because nothing on this plan could make
  intraday honest.

Which components exist, and from where, is owner decision Q2.

Rejected: storing the composite (drifts from its breakdown); a fixed z clip at
±3 rescaled linearly (an arbitrary constant with a visible kink at the ends);
renormalising weights silently when a component is missing.

### 6. Sector membership and leaders come from a committed seed of SPDR holdings

*(Replaced by Q14, 2026-09-26, as to the source.)* The seed is built
automatically from the trust's SEC N-PORT filings and stored as database
snapshots, not a committed CSV refreshed by hand; the 100-day warning becomes
Q14's staleness rule. What the seed is *for* — sector, the ~500-name universe,
the top-five consensus — is unchanged. The text below is the original
decision, kept so the reasoning is not re-run.

`/etf/holdings` and `/index/constituents` are premium. State Street publishes
each Select Sector SPDR's full holdings, with weights, as a downloadable file.
Phase 3 commits one CSV built from the eleven funds' files —
`corollary/data/seeds/spdr_holdings.csv`, columns `etf, sector, symbol, weight`,
with the as-of date in a header row — **refreshed by hand**, quarterly, via a
small script the owner runs against files the owner downloaded.

One seed does three jobs: ticker → sector for the news filter, the ~500-name
universe for Q2's breadth and strength components (the eleven funds together
are the S&P 500), and the consensus roll-up below.

**Consensus: the top five holdings by weight in each fund, weighted by weight.**
§7 says *"top holding"* (singular) and §8.3 *"largest constituents"* (plural).
Plural is right: XLK's top holding alone would make *"Technology"* a single
analyst consensus on one company. Five per fund is 55 Finnhub calls, refreshed
weekly, spread across a minute of a 60/min bucket. PRD §7 is amended to match.
Not asked, because top-1 and top-5 differ by a constant.

The panel shows the seed's as-of date beside the consensus as-of date, and
warns once the seed is more than 100 days old.

Rejected: Finnhub premium for this alone; a scheduled scrape of State Street's
site (terms not checked, and the Phase 2 CBOE finding is the reason not to
assume); a hardcoded Python list (the as-of date gets lost, and a list in code
reads as permanent).

### 7. Earnings from Finnhub; dividends from Alpaca if announced dates exist

The free earnings calendar supplies earnings for the watch universe, with
estimate and actual. Its `hour` field is a session (`bmo`/`amc`/`dmh`), not a
time: the row renders *"Before open"* / *"After close"* rather than inventing a
07:00 — a placeholder time is how a calendar row reads *"7:00 PM"* for
something that never had one, per `CalendarEvent.at`'s own comment.

Dividends come from Alpaca corporate actions **if step 0 shows announced
ex-dates arrive before the ex-date**. If they arrive only at or after it,
dividends leave the forward-looking calendar and the legend says why. A
dividend is date-only (`at: null`).

Rejected: Finnhub's dividend endpoints (premium); deriving dividends from price
gaps (after the fact, which is useless forward).

### 8. Central-bank dates are a committed seed per year

PRD §7 already says it: *"seeded annually — Fed/ECB/BoE/BoJ publish years
ahead"*. `corollary/data/seeds/central_banks_2026.csv` and `_2027.csv`, with ET
times where the bank publishes one (FOMC statements at 14:00 ET). A calendar
with no seed for the coming year says so on the panel rather than going quietly
empty on 1 January.

### 9. Geopolitical events are entered by hand on the News calendar, and are not config

A small add/edit/remove form on the calendar panel, writing
`calendar_event` rows with `source = 'manual'`. Removal is a soft delete. The
rows carry `created_at`/`updated_at`.

**Not in the configuration audit log.** That log answers *"did anything that
governs the engine change before the bad day"* (§8.7); a note that a summit is
on Thursday governs nothing. Putting it there would dilute the log it is for.

Rejected: entry in Settings (the calendar is where you look when you want to
know what is on Thursday); audit-logging it.

### 10. Social attention counts messages itself, on a small watch set

For each symbol in the social watch set — the Markets universe (26) plus open
position underlyings — the job polls the symbol stream with `since=<cursor>`,
counts new messages and labelled ones per Eastern session, and pages while
`cursor.more` is true until the per-symbol share of the hourly budget is spent.
A session whose count hit the budget is flagged `truncated` and says so.

The 30-day baseline is the mean of the preceding 30 sessions' counts. **It
forms over the first 30 sessions and says so** (*"baseline forming — 12 of 30
sessions"*); velocity is not printed until then. Sentiment is aggregated only
over labelled messages, and the labelled count is shown, as §8.3 requires — the
probe's 6-of-30 is the reason that count is not decoration.

Context only, never a trigger: nothing in Phase 3 or the Phase 4 plan reads it
as an input.

**The social watch set does not grow with Q9.** It stays the Markets universe
plus open-position underlyings. Discovery candidates are not polled on
StockTwits, and neither are decision 21's manual watches. 180 requests an hour
over ~30 symbols is ~6 polls per symbol per hour, and every symbol added thins
that for all the rest.

Rejected: StockTwits' `volume_change`/`sentiment_change` (undocumented
definitions — a number we cannot explain is not one we should print as a
velocity); `trending_score` (a ranking, not a rate); backfilling the baseline
by paging backwards (~hundreds of requests per busy symbol against 200/hr).

### 11. Analyst consensus is Finnhub's latest period, refreshed weekly

`/stock/recommendation` returns monthly periods. The job keeps the latest per
symbol and refreshes weekly (monthly source, weekly check, so a new month is
picked up within a week). The panel shows counts rolled into buy / hold / sell
(`strongBuy` into buy, `strongSell` into sell) and the period as-of.
`SectorConsensus`'s percentages are derived from counts at the API, not stored.
The consensus set stays decision 6's 55 sector leaders under Q9. Discovery
candidates and manual watches get no consensus call.

### 12. The self-audit's mechanics

**What is graded — amended by Q9.** Two sets:

1. **Every** directional label (`bullish` / `bearish`) on a ticker in the
   **watch universe**, uncapped. The watch universe is the Markets universe ∪
   open-position underlyings ∪ decision 6's sector leaders ∪ decision 21's
   manual watches ∪ `MARKET`.
2. **Discovery labels, capped**: directional labels on off-watch tickers that
   pass decision 21's tradeability filter, for **at most 250 tickers per run**.
   The 250 are taken in order of that run's directional label count,
   descending, with ties broken by symbol so the choice is deterministic. *The
   250 is a parent-session assumption the owner can override*; the arithmetic
   is in *Feeds and budgets*. Restricting to tradeable tickers keeps the graded
   set to names an options trader could act on. It also keeps it to names
   liquid enough to have a clean SIP minute bar at the reference instant.

A label outside both sets is stored and displayed, **never silently dropped
from the audit**. It gets a `label_outcome` row with a `skip_reason`
(`off_watch_untradeable` or `discovery_cap`) and no prices, so the run records
what it did not grade and does not queue the label again. `neutral` labels are
graded for the record and excluded from accuracy, with their count reported
(owner decision Q5).

**Discovery labels count toward a source's ≥30 / ≥100 floors** and are graded
exactly as watch labels are: the same reference price, windows and
excess-return rule. They are that source's labels, and a per-source accuracy
that left out most of the source's output would describe a different source.
**Transitions act on the combined figure.** `sentiment_accuracy` also stores
the watch-only and discovery-only splits, and Settings shows them. That way a
source dragged down by small-cap noise off the watch list is visible as such
before anyone reads the demotion as a verdict on the names Phase 4 will scan.
*Acting on the combined figure rather than the watch-only one is a
parent-session assumption the owner can override.*

**What is correct** (owner decision Q5). A label is correct when its sign
matches the sign of the ticker's return **in excess of SPY's** over the same
window. `MARKET` labels grade against SPY's raw return. Scoring against raw
return would credit beta — in a rising week every bullish label looks right —
and the floor would then be measuring the market, not the source.

**The reference price** is the last SIP trade at or before publication if it was
published during the regular session; otherwise the next regular-session open,
which is the first price anyone could have acted on. SPY's reference is taken at
the same instant.

**The windows are in regular-session minutes**, from `calendars.py`: **1h** is
the reference plus 60 session minutes; **1d** is the reference plus 390 session
minutes. A label published at 15:30 has its 1h window end at 10:00 the next
session, not at 16:30 in an empty market. Half-days are real, and a session-minute
clock is the only definition that treats them correctly.

**Prices** come from Alpaca SIP historical minute bars, free because every
window is more than 15 minutes old when graded (CLAUDE.md: historical is SIP
even on Basic).

**Schedule.** Saturday 10:00 ET, plus `POST /api/settings/sentiment/audit`
limited to once an hour. Each run grades every label whose window has matured
and was not yet graded, writes the outcome, computes each source × window's
accuracy, and then applies decision 13's transitions. A Friday afternoon
label's 1d window ends Monday, so it is graded the following Saturday — correct,
not late.

**No backfill** (owner decision Q7). The first run grades nothing it did not
see published live, so no label in the audit was produced with knowledge of its
own outcome.

Rejected: grading at raw clock offsets (a 1h window over a closed market grades
nothing); grading every tagged ticker uncapped (minute bars for over a thousand
symbols a week — Massive alone tagged 1,246 distinct tickers in 5.3 days — with
no bound on the Saturday run); grading only the watch universe, as the first
draft did (Q9 makes discovery labels a product surface, and a label shown to the
owner that is never graded is one whose source's accuracy says nothing about
it); computing accuracy over only the week just graded (a quiet week with nine
labels would swing the figure across the floor).

### 13. Per-source demotion with 52/66 hysteresis and automatic re-promotion

Owner decision Q6, plus one parent-session assumption (the ≥100 re-promotion
floor) and two rules this spec had to supply to make the owner's rule complete,
each marked.

**The state.** `sentiment_source_status(source, status, changed_at, reason,
audit_run_id)`, one row per source — `rules` and `massive` — with `status` ∈
`unaudited | active | demoted`. Every source starts `unaudited`. The weekly
audit run is the **only** writer; there is no human route to change it.
*Amended 2026-11-09 by Q23 (remainder spec R4):* the audit is the only thing
that **decides** a status. Voiding a run, through a script only, may restore
the status an earlier non-voided run decided, or `unaudited`, and nothing
else. There is still no route and no button.

**The transitions**, evaluated per source, per run, after grading:

| From | To | When |
|---|---|---|
| `unaudited` | `demoted` | eligible to demote (below) **and** accuracy < 52% in **either** window |
| `unaudited` | `active` | eligible to demote **and** accuracy ≥ 52% in **both** windows — *spec-supplied rule* |
| `active` | `demoted` | eligible to demote **and** accuracy < 52% in **either** window |
| `demoted` | `active` | eligible to re-promote (below) **and** accuracy ≥ 66% in **both** windows |
| any | unchanged | otherwise — including every run where a source is not eligible |

**Eligible to demote:** ≥30 graded directional labels in *each* window over the
trailing 28 calendar days. Accuracy for the demotion check is computed over that
same trailing window.

**Eligible to re-promote:** ≥100 graded directional labels in *each* window,
counted over **the labels graded since the demotion**, and accuracy for the
re-promotion check is computed over those same labels. The ≥100 is the
parent-session assumption recorded under *Owner decisions*, Q6, with its
binomial table. *Since the demotion* is this spec's rule, not the owner's or the
parent's: a trailing-28-day window would make re-promotion structurally
impossible for any source producing fewer than ~5 directional labels a session
— which on step 0's estimates is likely the rules tier — and would turn the
owner's automatic re-promotion into a permanent demotion for exactly the
low-volume source, without anyone deciding that. Counting from the demotion also
keeps the labels that caused it out of the evidence for undoing it.

**Amended 2026-11-09 by Q23b (remainder spec R3): both eligibilities also
need ≥5 distinct sessions in each window.**
- **A label's session** is the regular session containing its reference
  instant. An after-close story counts toward the next open, and a half-day
  is a session.
- **What is counted:** sessions per source, window and basis, over exactly
  the labels the label floor counts.
- **Where it lives:** `MIN_ELIGIBLE_SESSIONS = 5` in `audit.py`.
  `sentiment_accuracy.sessions` (migration 0017) stores the figure a
  transition acted on. A NULL row, written before Q23b, is never eligible.

The reason: in run 2 both sources cleared the 30-label floor on one news
cycle, so one day's market could have set the flag.

**The dead band.** Between 52% and 66% a source stays in whatever state it is
in. That is the point of two thresholds: one threshold would flap a source
sitting near it in and out of the scanner week to week on noise alone.

**Why 52%.** It is PRD §9's figure — random directional labels score 50%, and
52% is a thin margin above that. **It has no empirical derivation.** It stays
because the owner kept it; the 66% re-promotion bar is the owner's.

**Both transitions are audit-logged and both notify.** The configuration audit
log gains a `sentiment` category; a transition writes `field` = the source,
`previous_value` and `new_value` = the statuses, and the reason carries the two
accuracies and their sample sizes. `demoted` emits `sentiment_demoted`
(`warning`); `active` from `demoted` emits `sentiment_repromoted` (`info`). The
first `unaudited → active` transition is logged and emits nothing — nothing was
withdrawn or restored.

**Automatic re-promotion is deliberately unlike rule 9.** Rule 9 never resumes
itself, because resuming into an unverified position state is how a bot doubles
a position it already holds. None of that applies here: the flag is not an
order path, it changes no position, and re-promotion is itself an act of
verification — it happens only on a larger sample, at a higher bar, than the
demotion it reverses. The asymmetry that rule 9 protects is preserved in a
different form: getting out is easy (30 labels, 52%), getting back in is hard
(100 labels, 66%).

**What Phase 4 must honour** (carried, not built here): the scanner reads the
flag **once, at the start of each scan**, and a state change takes effect at its
next scan — never mid-decision. A candidate half-evaluated with sentiment as an
input and half without is a decision nobody made. Phase 4 also decides whether
an `unaudited` source may be a scanner input at all; the conservative reading is
no.

**In Phase 3 nothing consumes the flag as an input**, because nothing consumes
sentiment as an input. Settings renders the banner from it, and the feed marks
labels from a demoted source with a quiet *"display only"* suffix so the
demotion is visible where the labels are.

**Known risk, recorded rather than changed** (from the Q6 table): at n=30 a
source that is truly right 55% of the time is demoted on about a third of
checks, and at n=100 a truly-60% source re-qualifies on only 13%. A useful
source sitting demoted for months is the rule working conservatively, not a bug.

**A second known risk — resolved by Q9, not triggered as measured:** trailing
28 calendar days is about 19–20 sessions, so a source producing fewer than ~1.5
directional labels per session **can never become eligible to demote** and
stays `unaudited` indefinitely. The rules tier was the candidate. Step 0
measured it at 4.2 per session, but only with Finnhub `/company-news` across the
whole 66-name watch universe. At the ~30 symbols then budgeted it was
unmeasured, and an Alpaca-only rules tier measured 1.2. **Owner decision Q9
puts company news on the whole watch universe** (decision 21), which is the
measured configuration, so the risk is not triggered. Discovery-tier labels
count toward the floor too (decision 12), and they can only add to the count.
**Step 5 still re-measures** with the real patterns, and if the watch-universe
rules rate alone falls below 1.5, the choice between a longer lookback and a
permanently unaudited source goes back to the owner. The owner's
trailing-28-day rule is kept as given.

Rejected: a boolean on a config row (loses the reason and the run that caused
it); deriving the state from the latest accuracy on read (a transition must be
an event with a timestamp, and hysteresis needs the previous state, which a
read-time derivation does not have); a single threshold (flaps); human-only
re-promotion (the draft's recommendation, not chosen).

### 14. Notifications land for real, and rule 9's halt alert goes first

Owner decision Q4.

- The `notification` table Phase 2's Database section described:
  `notification(id, at, event, severity, account, title, body, correlation_id,
  read_at, dismissed_at)`. `account` is null for engine and audit events, which
  per `notifications.ts` show in both books.
- `DbNotifier` writes the row; `DiscordNotifier` posts a rich embed (§10) when
  the event's `discord` route is on. Both implement the existing
  `engine/runtime.py` `Notifier` protocol; a `FanoutNotifier` holds the list.
- **Discord delivery is asynchronous.** `emit` is synchronous by design so the
  halt path stays testable, and a webhook is an HTTP call that can hang: the
  Discord notifier enqueues and returns, and an asyncio task delivers with a
  timeout, one retry on 5xx or 429 (honouring `retry_after`), and a logged
  failure — never a raise into the halt path. A failed delivery is recorded
  in `notification_delivery(notification_id, channel, status, attempted_at,
  detail)`, because an alert that silently did not arrive is the rule 9 failure
  the routing confirm exists to prevent.
- **The webhook URL is a secret** — it embeds its token. It is read for
  presence by `runtime.py` today and for use only inside the Discord notifier;
  `wire.vendor_detail`-style scrubbing covers any error body that could echo
  it. Rule 6.
- `GET /api/notifications` (account-scoped, per the bell's rules),
  `POST /api/notifications/{id}/read`, `…/dismiss`. Polled at 15s — the frame
  contract of 2026-09-13 keeps notifications off the socket, because rule 9
  halts *because* the socket died.
- The bell moves from `useUIStore` to a query. **The routing gate stays at
  emit time**, now in the engine rather than in `store.tick()`: CLAUDE.md's rule
  that unchecking a route must not retroactively erase notifications already
  received carries over unchanged.
- **Two new events.** `sentiment_demoted`, severity `warning` — the audit
  working as designed is a degradation report, not a system failure, the same
  reasoning that makes `stop_loss_hit` a warning. `sentiment_repromoted`,
  severity `info` — nothing is wrong. Seeded routes for both: bell on, Discord
  on, because each changes what Phase 4's scanner may read and the two should
  arrive on the same channels. PRD §10's table gains both rows. The frontend's
  `NotificationEvent` union, label map and severity map gain them too.

Rejected: sending Discord inline from `emit` (a hung webhook stalls the halt
path); a second, news-only notifier (two paths to the same channel, and the
second one is the one that drifts); routing `sentiment_repromoted` to the bell
only, the way `recommendations_ready` is (a restoration you hear about on one
channel and a withdrawal on two is an asymmetry nobody would design on purpose).

### 15. Every new host gets a bucket in the shared limiter

`corollary/ratelimit.py` gains `api.massive.com` at **5/min**,
`api.stlouisfed.org` at **120/min**, and `api.stocktwits.com` at **200/hour**.
`TokenBucket` is per-minute today; StockTwits needs a per-hour window, so the
bucket learns a window length rather than StockTwits getting a private limiter
— *"two limiters against one server-side ceiling over-spend by double and look
fine locally"* (`finnhub.py`). Budget 180/hour for the poll, leaving 20 for
retries. No Anthropic bucket: nothing in Phase 3 calls it.

### 16. Research and the chain ticket read the real halt, in this phase

PRD's Phase 4 carry-forward: *"the halt source must not survive the rewrite."*
Phase 3 edits `Research.tsx` for Market Pulse, so the swap to
`useEngineState()` happens here, in `Research.tsx` **and**
`ChainOrderTicket.tsx` — the 2026-09-16 re-verification found both reading
`useUIStore((s) => s.isHalted)`. Swapping one leaves two halts in one
application, which is the divergence behind four Phase 2 bugs. The third
carry-forward — *"Submits to the risk manager"* on three surfaces — stays
Phase 6's: it becomes true only when `RiskManager.approve()` exists, and
changing one surface without the others is the failure the PRD warns about.

### 17. `SentimentTier` becomes `'rules' | 'vendor'`

Owner decision Q1. The Phase 2 carry-forward resolves as follows:

- `SentimentTier = 'rules' | 'vendor'`. `'provider'` is renamed `'vendor'`,
  because the tier returns sourced from Massive (restored as *bought for $0*,
  the case PRD §9 anticipated).
- **`'llm'` is removed from the type**, not kept for Phase 4. A member with no
  producer is a member a fixture can claim, and a feed row labelled *"LLM"* in a
  phase with no model would be a fixture impersonating a tier — the same
  invented-number failure §8.5 exists to prevent. It returns, with its detail
  string, when Phase 4 builds the tier; adding a union member then is a
  one-line change the typechecker walks through every `Record<SentimentTier,…>`.
- `SENTIMENT_TIER_DETAIL.vendor` names Massive and says the score and its
  reasoning are Massive's, published as-is. `SENTIMENT_TIER_DETAIL.rules` loses
  its *"Tier 2"* numbering. The comment above `SENTIMENT_LABEL` that says
  *"an unlabelled item is always tier 3 falling below its confidence
  threshold"* is rewritten to decision 4's meaning of `Unclassified`.
- **`NewsItem.tier` becomes `SentimentTier | null`, and it is null exactly
  when `sentiment` is `'unclassified'`.** Under decision 4 an unclassified item
  is one *no source labelled*, so there is no tier to name; today every item
  carries a tier because unclassified meant "the LLM declined". The feed's tier
  cell renders an em dash for null. `news.test.ts:219`'s *"only ever leaves an
  LLM-tier item unclassified"* inverts into *"an item is unclassified if and
  only if its tier is null"*.
- Fixtures, counted 2026-09-24: **8** `tier: 'provider'` become `'vendor'`;
  **10** `tier: 'llm'` become `'rules'` or `'vendor'` where the item carries a
  direction, and `tier: null` where it is `sentiment: 'unclassified'` (four
  news items are); the **15** `'rules'` stay. `news.test.ts:210`'s
  *"covers all three classification tiers"* becomes two tiers plus the null
  case.
- Not to be confused with `Recommendation.origin: 'scanner' | 'llm'` in
  `types.ts` — LLM *origination*, a Phase 4/6 concept, which this decision does
  not touch.
- The backend's `tier` column carries the same two values, CHECK-constrained,
  so adding `llm` in Phase 4 is a migration — deliberately.

### 18. The LLM sentiment tier is deferred to Phase 4

Owner decision Q1. Recorded here so Phase 4 inherits the design rather than
re-deriving it; **none of it is built in Phase 3**:

- Direct Anthropic API over HTTPS, never MCP (rule 3). One vendor file,
  `corollary/llm/anthropic.py`, behind a `LanguageModel` protocol in
  `corollary/llm/interface.py` — top-level, because both `data/news/` and
  `engine/llm/` would use it and `data/` must not import from `engine/`.
- The model name is configuration, never a literal — a
  `COROLLARY_SENTIMENT_MODEL` variable, failing loudly when unset.
- Batched 20 headlines per call, cached by article ID (§9); strict JSON output;
  a batch that fails validation leaves every item unlabelled rather than
  partially or speculatively parsed.
- Confidence gating: below a configured threshold (the draft proposed 0.70) the
  label is stored with its confidence and displayed `Unclassified`, and the
  audit reports accuracy by confidence decile so the threshold is tuned on
  evidence.
- The LLM tier becomes a third audited source under decision 13's rules, and
  starts `unaudited`.

**In Phase 3:** `ANTHROPIC_API_KEY` is unused; nothing is added to
`.env.example`; `corollary/llm/` is not created.

### 19. FRED replaces the risk-free placeholder while it is here

`pricing/blackscholes.py`'s `DEFAULT_RISK_FREE_RATE = 0.0425` is documented as a
placeholder for FRED `DGS3MO`. Phase 3 builds the FRED client anyway, so
`AlpacaProvider` takes the latest `DGS3MO` observation, falling back to the
placeholder only when FRED is unreachable, and the chain's derived greeks
record which one they used — the same *measured versus derived* discipline
decision 10 of the Phase 2 spec set for IV.

*As built (step 3):* "unreachable" is read as **no observation ever stored**.
During a FRED outage the latest stored observation keeps being used, and its
date travels with the rate, so staleness is visible rather than replaced by
the placeholder. The placeholder is no longer a default argument anywhere in
`pricing/`: it exists once, as `pricing/rates.py`'s `FALLBACK_RISK_FREE_RATE`,
labelled `default`, and every pricing entry point requires a rate. `DGS3MO` is
a bond-equivalent yield, and since owner decision Q16 it is converted to
continuous compounding before Black-Scholes sees it:
`r = ln(1 + y·91/365) / (91/365)`, which at 4% is 3.98019% — **1.98bp lower**,
not the "about 8bp" this note first stated (that figure used annual
compounding and was wrong). The fallback is converted by the same rule, and
the chain's `riskFreeRate` serves the converted, continuous rate. See Q16.

### 20. Every operator action notifies; the engine controls reach the bell too

Owner decision Q8. Five new events, emitted through decision 14's one path
(`_channels_for` → `FanoutNotifier`), never a second notifier. Decision 21 adds
a sixth, `watchlist_changed`, on the same terms as the three config events:
`info`, bell off, Discord on, emitted by `POST`/`DELETE /api/news/watch/{ticker}`.

| Event | Severity | Bell | Discord | Emitted by |
|---|---|---|---|---|
| `operator_halt` | warning | ✓ | ✓ | `POST /api/engine/halt` |
| `operator_resume` | info | ✓ | ✓ | `POST /api/engine/resume` |
| `risk_limits_changed` | info | — | ✓ | `PUT /api/settings/limits` |
| `data_feeds_changed` | info | — | ✓ | `PUT /api/settings/feeds` |
| `notification_routes_changed` | info | — | ✓ | `PUT /api/settings/routes` |

- **Severity.** A human choosing to halt is `warning`, not `error`. `error` is
  for faults, by the same reasoning that keeps `bearish` and `error` apart.
  Resume is `info`. It is rule 9's human recovery step, and notifying on it is a
  record of that step, not a mechanism. `_clear_halt` keeps its one caller, and
  nothing resumes automatically. None of the five joins PRD §10's three
  critical events, so silencing any of them needs no confirm.
- **Never delays, blocks or fails the action.** The notification is emitted
  only after the action commits, as a background task that runs after the
  response is sent. Discord delivery stays asynchronous, and no emit failure
  can turn a successful response into an error. An action that was refused
  (4xx) emits nothing.
- **The notice is best-effort; the audit log and `engine_state` are the record.**
  The notice exists only in memory between the commit and the task. A process
  stop in that window (a shutdown, a crash, a `--reload` after a save) loses
  it, and so does a response that fails after the commit. This is the cost of
  never delaying the action, and it is accepted. The durable record of every
  change is the `audit_log` row or the `engine_state` row, which is committed
  before any notice exists. The rule-9 halt is not affected: it emits inline
  from the runtime.
- **Log level follows severity.** The logging sink logs each notice at its own
  severity, so an `info` settings change is never a CRITICAL log line. A log
  alert keyed on CRITICAL must keep meaning rule 9.
- **The config events are built from the audit rows.** They are emitted where
  the audit row is written and carry the same stored old → new values (rule 4),
  so the audit log and Discord cannot disagree. Each request produces one
  notification listing every change it made. A request that changed nothing
  emits nothing. No key, secret or webhook URL appears in any message (rule 6).
- **The routing change is gated by the routing it produces.** The gate is
  applied at emission, after the change commits. Switching Discord off for
  `notification_routes_changed` therefore means that one change is not posted.
  The audit log still records it.
- `account` is null on all five: engine state, limits, feeds and routes belong
  to no book, so they show in both bells.
- **Excluded: `POST /api/notifications/{id}/read` and `…/dismiss`.** Reading the
  bell must not page Discord, and doing so would loop. This is a
  coordinating-session assumption, and the owner can override it.
- **No server route yet, so nothing to emit:** flatten (rule 7 keeps it a
  separate control, and it arrives with Phase 6's execution path as its own
  event with its own title, `warning`, bell and Discord); the Paper/Cash
  switch (the book is a per-request `?account=` parameter, so the server holds
  no mode to change); the execution-mode toggle (client state only);
  recommendation Execute/Dismiss and the order tickets (fixture-backed). Each
  one notifies when it gains an endpoint. None of them is faked client-side.

Also fixed with this decision: `api/routes/engine.py` logged prose under
`rule`, so grouping `engine_halted` by `rule` returned enums for automatic halts
and sentences for manual ones. Its prose now lives under `policy`, as it does in
`runtime.py`.

Rejected: emitting from the client (the server is where the action happened, and
the bell's routing gate is server-side); notifying on bell reads (it loops); one
event for every config change (the owner could not route a risk-limit change
differently from a feed change).

### 21. News in two tiers: targeted company news on the watch universe, and a market-wide discovery surface

Owner decision Q9. Every threshold, cap and window below that the owner did not
state is marked *(assumption)*: a parent-session assumption the owner can
override. The budget arithmetic is in *Feeds and budgets*.

**Watch tier: targeted.** Finnhub `/company-news`, one request per symbol, for
the whole watch universe (decision 12's definition, which now includes manual
watches below). At launch that is the 26 Markets names ∪ the step-4 SPDR
seed's sector leaders ∪ open-position underlyings. That comes to about the 66
names step 0 measured, which used a hand-written approximation of the seed.
Each request asks for the previous calendar day through today, which covers
any date boundary in Finnhub's `from`/`to`.

- **Cadence.** Every 15 minutes from 06:00 ET until one hour after the
  calendar's close on trading days, and hourly otherwise *(assumption: the
  06:00 start is there to catch before-open earnings releases, and the close
  comes from `calendars.py`, so half-days are right)*.
- **Round-robin, never a burst.** One symbol every 900/W seconds: every 13.6 s
  at W = 66. That keeps the tier far under Finnhub's 30-per-second ceiling,
  which the shared limiter does not enforce (*Not verified*).
- **A response at the ~250-row cap** (step 0) is re-requested for today alone.
  If today alone is still at the cap, the overflow is lost for that symbol and
  day. Finnhub's dates cannot be split finer than a day, so this is logged with
  the symbol and date rather than retried. Alpaca and Massive may still carry
  those stories.

**Discovery tier: market-wide.** The vendor firehoses already tag tickers
across the whole market, so three requests' worth of feeds reach it:

- Alpaca `/v1beta1/news` with no `symbols` filter (all of Benzinga), already
  in *Feeds and budgets* at 60 s. Q9 changes what is kept, not what is polled.
- Finnhub `/news?category=general`, with the `minId` cursor, every 5 minutes.
- Massive `/v2/reference/news`, untickered, `limit=1000`, every 15 minutes.

Every article lands in decision 3's one deduplicated store, with its vendor,
feed and every tag. Tags that are not active US equities in Alpaca's asset list
(crypto pairs, for one) are dropped at ingest. An article left with no tag at
all is `MARKET`, which is what most Finnhub market news will be (*Not
verified*: its `related` field is usually empty). **The rules tier labels
every article**, and Massive's per-ticker insights are applied as they arrive,
for every ticker they name (decision 4, as amended).

**Attribution off the watch list** *(assumption)*. A rules label attaches to a
ticker under step 5's rule: the headline names the ticker. The draft's
evidence is why vendor tags alone are not enough (Finnhub returned Oracle and
Grab headlines for ALAB, and a ten-ticker roundup is a label on none of them).
Off the watch list there is no hand-kept company-name table, so:

- **Company names** come from the asset list's `name`, normalised by stripping
  legal and share-class suffixes (*Inc.*, *Corporation*, *Common Stock*,
  *Class A*, and so on).
- **An article that carries exactly one equity tag** from a feed that tags per
  article (Alpaca `symbols`, Massive `tickers`) attributes to that ticker.
- **That single-tag rule never applies to `finnhub_company` rows**, whose tag
  is the queried symbol, not the vendor's reading of the article.
- **Massive insights need no attribution rule**, because each one names its
  own ticker.

**What makes a discovery candidate.** "Find articles that could hint at any
movements" becomes a **discovery surface, not a trade trigger.** A ticker is a
candidate, over the page's lookback, when all three hold:

1. **It is outside the watch universe**, at read time.
2. **A high-signal article names it.** Either a rules label from a
   discovery-flagged pattern family is attributed to it, or a Massive
   `positive` or `negative` insight names it. The eight flagged families are
   earnings beat/miss, guidance raised/cut, analyst upgrade/downgrade, M&A,
   secondary offering, buyback, executive departure, and FDA
   approval/rejection. A pattern step 5 adds later is unflagged until someone
   flags it. `neutral` and `mixed` Massive insights never qualify.
3. **It passes the tradeability filter**, which exists because the owner
   trades options. All five checks must hold:
   - Alpaca's asset list carries `has_options` for it (one daily request,
     `GET /v2/assets?status=active&attributes=has_options`).
   - **It is not an adjusted root, and it has standard contracts.** The ticker
     fails `instruments.py`'s adjusted-root detection, **and** a contract with
     `root_symbol` equal to the ticker and `size` 100 exists. `has_options`
     alone is not enough here: an underlying whose only listed chains are
     adjusted after a reverse split is exactly the kind of name
     secondary-offering headlines produce, and CLAUDE.md's `AAPL1` warning
     applies. **Class shares fail this check by decision (Q11):** OCC writes
     `BRKB` for `BRK.B`, so the root never equals the ticker, and class shares
     stay out of discovery.
   - **Average daily volume ≥ 1,000,000 shares** over the trailing 20
     completed sessions *(assumption)* — or, for a recent listing, over the
     completed sessions it has in that window, 1 to 20 *(Q10;
     parent-session assumption)*. A name with a bar in the 252 sessions before
     the window is established and is averaged over all 20; a window session
     with no bar counts as zero volume in either case. **A partial window is a
     recent listing only on a real IPO date (Q12):** Finnhub's
     `/stock/profile2` `ipo` on or after the window's first session; an older
     date is missing bars, judged over all 20; no usable date fails closed as
     `ipo_date_unavailable`.
   - **Last close ≥ $5** *(assumption: it keeps the panel from filling with
     sub-dollar offering news; drop it and only the ADV gate remains)*.
   - **At least one completed session** — a real close and a real volume
     *(Q10, 2026-09-26: this replaced "at least 20 sessions of history" so
     recent IPOs reach discovery; the floor of one is a parent-session
     assumption)*. `has_options` gates a fresh IPO until its options list.
     The newest bar must still be the previous session's, for a recent
     listing as for any other name.

   Volume and close come from **daily bars on the historical feed**
   (`ALPACA_STOCK_FEED_HISTORICAL`, `sip` on this plan), never the realtime
   `iex` feed and never snapshot volume. CLAUDE.md's `min_avg_volume` warning
   is the reason: an IEX-computed 1,000,000 would be filtering on a fortieth of
   real volume.

**Candidates are derived on read, never stored.** They are a query over labels,
tickers and a stored tradeability cache. A ticker the owner watches leaves the
panel at once, and there is no candidate table to drift from its inputs.
`ticker_tradeability` caches one row per ticker per session date:

- It is filled lazily, **only for off-watch tickers that already carry a
  qualifying signal**, which is what bounds the cost.
- The `has_options` list refreshes daily at 07:30 ET.
- The standard-root check and the ADV run once per ticker per session date.
- A failure is cached for the session too, so a failing ticker is not
  re-checked every cycle.
- A partial window's IPO date (Q12) is cached **per ticker, for good**, in
  `ticker_ipo_date` — only a parsed date is stored, so an empty answer is
  re-asked next session and a failed request next cycle.

**The panel: "Movers in the news"** on the News page. Each row carries:

- the ticker and its sector (`Other` for most, per decision 3)
- each reason as a named rule family or a Massive direction with its
  `sentiment_reasoning`, and each reason's direction. **Conflicting directions
  are shown side by side, never netted.**
- the article count, the latest article's time, the ADV and the number of
  sessions it was taken over (`sessions_available`, so a recent listing reads
  "ADV over N sessions" — Q10)
- links to the articles
- a **Watch** button

**Ranking** *(assumption)*: rows with at least one rules event come first and
Massive-only rows after, newest qualifying article first within each group.
Rules events outrank Massive-only labels because Massive's directional insights
skew 88% positive (step 0), and at ~400 a session market-wide (estimate below)
they would bury the rules events. The API returns the ranking and the client
does not re-rank, the same one-sort rule `lib/markets.ts` follows.

**The panel carries no price move.** Its caption says the rows are *flagged by
news, not confirmed by price*. A move column would mean snapshot requests for
arbitrary names in session, answered from IEX on this plan, and Phase 3 does
not add it *(assumption: one batched snapshot call per refresh would be cheap,
and is the owner's to ask for)*. The panel follows the page's lookback control.

**The feed's default scope narrows** *(assumption)*. With the firehose in the
store, the main feed defaults to watch-universe tickers plus `MARKET`, with a
scope toggle to *everything*. Otherwise the owner's own names drown in a
market-wide stream the discovery panel already summarises.

**Social attention and consensus stay on their own sets** (decisions 10 and
11). Candidates get no StockTwits poll and no Finnhub recommendation call.

**One-click watch, manual and audit-logged. No automatic promotion.**

- **The routes.** `POST /api/news/watch/{ticker}` adds a manual watch, and
  `DELETE` removes one. Only manual watches are removable: seed, Markets and
  position members are not. The ticker must be an active US equity in the
  asset list.
- **The cap.** *(Amended by Q13, 2026-09-28.)* At most **34 active manual
  watches** (`MANUAL_WATCH_CAP`; the number is a parent-session assumption the
  owner can override), counted on manual watches alone — independent of the
  seed, the Markets list and positions. One past the cap is refused with a 409
  that names the ticker and the cap. Removing a watch frees a slot; nothing is
  ever auto-removed. This replaced the draft's "at most 100 symbols before
  position underlyings", which a missing seed could let manual watches
  overrun once the leaders arrived.
- **Audit-logged**, under a new `watchlist` category in the configuration
  audit log. Decision 9 kept calendar notes out of that log because they govern
  nothing. A watch is different: it changes what is polled and graded, grading
  feeds decision 13's transitions, and those govern what Phase 4's scanner may
  read.
- **It notifies** `watchlist_changed` (decision 20's terms: `info`, bell off,
  Discord on). Q8 is *"any action i do should be put into the discord"*.
- **Removal keeps everything already stored.** The ticker's later labels are
  simply discovery labels.

**Why nothing is promoted automatically:**

- **The universe would grow without bound.** Massive alone tagged 1,246
  distinct tickers in 5.3 days, and every watched symbol costs a Finnhub
  request every 15 minutes. The bucket's absolute ceiling at that cadence is
  900 symbols with nothing else running, and auto-promotion would reach it in
  about a week.
- **The graded set would change without anyone deciding it**, and with it the
  figure decision 13 acts on.

**Surfaces, never triggers.** Nothing in Phase 3 reads a candidate as an input.
Deciding what *"could make money"* is Phase 4's scanner's job. Whether the
scanner ever reads candidates, or the watch universe, is also Phase 4's to
decide. The conservative reading is that the scanner reads only its own
universe. **Rule 3: no MCP anywhere in this path.** Ingest, labelling,
tradeability, the audit and the panel all talk to vendors over REST, through
the vendor files and the shared limiter.

**No web scraping of publisher sites.** The owner said *"scrape"*. The
market-wide sweep is done through the vendor firehoses above, and that is a
deliberate choice, not a stand-in:

- **Publishers' terms.** Automated collection is commonly restricted, and the
  Phase 2 CBOE finding (free, reachable, forbidden to automate) is the
  precedent for not assuming otherwise.
- **Fragility.** A scraper breaks silently on every site redesign, and a
  context job that fails quietly is decision 1's *stale since* failure made
  permanent.
- **No gap to fill.** The vendor feeds already cover the whole market by
  ticker, tagged, timestamped and deduplicable.

If the owner later wants a source the feeds miss, that is a **vendor
decision** (Benzinga Pro, or Marketaux from PRD §7's deferred list), made and
paid for deliberately, not a scraper.

**Storage and retention.** The planning estimates, with step 4's measurement
beside them (Fri 2026-09-25, W = 67, `scripts/measure_phase3_news.py`):

| Feed | Articles a day (estimate) | Measured | Basis |
|---|---|---|---|
| Finnhub watch tier | ~1,000 | **1,399** rows summed over symbols (858 distinct articles) | NVDA ran ~90 a day and five names reached the 250 cap in 14 days (step 0). Per-symbol counts were not retained. Measured max: NVDA 169/day; no symbol hit the cap. |
| Alpaca, whole feed | 200–500 | **639** (741 on Wed 2026-09-23) | The watch-filtered slice alone was ~112 a day. |
| Massive | ~190 | **131** | Measured. |
| Finnhub market news | ~100 | **~32**, extrapolated (~45–50 on a weekday, from partial data) | Estimate. |
| **Total** | **~1,500–2,000** | **2,201** | About three times decision 3's first-draft 500. |

The measured total is above the estimate but under twice it, which is the
threshold *Not verified* set for revisiting retention, so **the 90-day rule
below stands**. The storage figures that follow are the estimate's and were
not re-derived.

Around that, ~3 ticker rows per article, and ~1,000–1,200 labels a day
(Massive's ~780 insights a session market-wide, from step 0's 7,843 over ten
sessions, ~400 of them directional at the measured 47% neutral share, plus
rules). At ~1 KB per article with its indexes, ~50 B per ticker
row and ~300 B per label (Massive's reasoning is a sentence), that is ~2.7 MB a
day.

The rule *(assumption: 90 days)*:

- **Full rows for 90 days.** That is ~240 MB rolling, and it covers every UI
  lookback and every audit window many times over.
- **Then a nightly job at 03:00 ET** nulls `summary` on every article older
  than 90 days, and deletes every **canonical group** of which no member
  carries a label. A group goes as a unit, so no `canonical_id` dangles and no
  labelled duplicate loses its canonical row.
- **Labels, outcomes, audit runs and every labelled article's headline, URL,
  publisher and time are kept indefinitely.** The audit needs them.

That retained remainder grows ~0.3 GB a year, so the database stays under ~1 GB
after the first year. SQLite handles that comfortably. It is the same file the
ledger lives in, so backups grow with it. Deleted pages are reused by later
inserts, so the file plateaus rather than shrinking. **No `VACUUM` is
scheduled**: it rewrites the whole file under a lock, and the engine is
running. The prune job is a context job, so it is never a rule-9 producer
(decision 1).

Rejected:

- **Scraping publisher sites** (above).
- **Finnhub `/company-news` market-wide.** It is per symbol: 900 symbols per
  15 minutes is the whole bucket, and the firehoses reach the market in three
  requests.
- **A candidate on any label, or without the tradeability filter.** Neutral
  labels hint at nothing. Unfiltered, the panel fills with names that list no
  options or trade too thin to fill an options order.
- **ADV from IEX or snapshot volume** (CLAUDE.md).
- **Storing candidates** (they would drift from the labels and the watch list
  that define them).
- **Automatic promotion to the watch list** (above).
- **Social and consensus on candidates** (their budgets are decisions 10 and
  11's).
- **Candidates as a Phase 3 or automatic Phase 4 scanner input.**
- **Keeping every article forever at this volume.** ~1 GB a year into the
  ledger's file, for rows nothing reads.
- **Buying Benzinga Pro or Marketaux now.** Nothing yet shows the free feeds
  miss anything.

---

## Design

### Module layout

```
corollary/
├── data/
│   ├── seeds/
│   │   ├── nport.py              # decision 6 / Q14: N-PORT snapshots, validated whole
│   │   ├── central_banks_2026.csv
│   │   ├── central_banks_2027.csv
│   │   └── econ_release_times.csv  # Q3: per-release ET times, human-kept
│   ├── providers/
│   │   ├── interface.py          # + NewsProvider, CorporateActionsProvider
│   │   ├── alpaca.py             # + news(), corporate_actions(), optionable assets,
│   │   │                         #   standard-root check (decision 21) — Alpaca's surface
│   │   ├── finnhub.py            # + company_news, market_news, earnings, recommendations
│   │   ├── massive.py            # untickered news (step 4) and its insights (Q1)
│   │   ├── stocktwits.py
│   │   └── fred.py               # series + release dates (Q3)
│   ├── news/
│   │   ├── ingest.py             # both tiers: poll, normalise, dedupe → news_article
│   │   ├── watchlist.py          # the watch universe: seed ∪ Markets ∪ positions ∪ manual
│   │   ├── tradeability.py       # decision 21's filter — pure — plus its cache refresh
│   │   ├── discovery.py          # candidates, derived on read, ranked — pure
│   │   ├── retention.py          # the nightly prune (decision 21)
│   │   ├── rules.py              # the rules tier: deterministic headline patterns — pure
│   │   ├── vendor.py             # Massive insights → sentiment_label
│   │   ├── audit.py              # grading and transitions — pure — plus a runner
│   │   └── social.py             # StockTwits counting
│   ├── macro/
│   │   ├── components.py         # raw component computations — pure
│   │   └── composite.py          # z-score, Φ, mean — pure, on read
│   └── calendar.py               # earnings, dividends, central banks, releases, manual
├── engine/
│   ├── scheduler.py              # the job set, calendar-clocked
│   └── notify.py                 # DbNotifier, DiscordNotifier, FanoutNotifier
└── api/routes/
    ├── news.py                   # feed, movers, watch, composite, social, consensus
    ├── calendar.py               # read + manual geopolitical CRUD
    └── notifications.py
```

`engine/notify.py` implements the protocol `engine/runtime.py` already defines;
the protocol stays where it is so the halt path's imports do not move. No
`corollary/llm/` in Phase 3 (decision 18).

### Feeds and budgets

| Feed | Source | Cadence | Host bucket | Spend |
|---|---|---|---|---|
| Company news — **watch tier** (Q9) | Finnhub `/company-news`, per symbol, previous day → today | every symbol every 15 min, 06:00 ET → close + 1h on trading days; hourly otherwise; round-robin, one request every 900/W s | `finnhub.io` 60/min (and 30/s, unenforced) | **4.4/min** at W = 66; **7.2/min** at W = 108 (66 + 34 manual + 8 positions); **≤8.2/min** at the W = 123 ceiling (Q13); 1.1–1.8/min overnight |
| Benzinga headlines — **discovery tier** | Alpaca `/v1beta1/news`, untickered | 60s in session, 5 min otherwise | `data.alpaca.markets` 200/min | ≤1/min, a few pages after a burst |
| Market news — **discovery tier** | Finnhub `/news?category=general`, `minId` cursor | 5 min | `finnhub.io` | 0.2/min |
| Vendor-scored news — **discovery tier** | Massive `/v2/reference/news`, untickered, `limit=1000`, from the last `published_utc` seen | 15 min | `api.massive.com` 5/min | 4/hr = 0.07/min (1.3% of the bucket) |
| Tradeability: optionable list (decision 21) | Alpaca `GET /v2/assets?status=active&attributes=has_options` | daily 07:30 ET | `paper-api.alpaca.markets` 200/min | 1/day |
| Tradeability: standard root | Alpaca `/v2/options/contracts`, `underlying_symbols` = `root_symbol` = ticker, `limit=1` | once per newly signalled off-watch ticker per session | `paper-api.alpaca.markets` | est. ≤100/day, paced by the limiter |
| Tradeability: ADV and last close | Alpaca daily bars, `ALPACA_STOCK_FEED_HISTORICAL` (`sip`), 272 sessions — the 20-session window plus Q10's 252-session (one-year) listing lookback — multi-symbol, ≤200 symbols a request (≤100 per refresh run: 27,200 points, three 10,000-point pages; 54,400 and six pages at the 200 ceiling) | every 15 min, for tickers not yet checked this session | `data.alpaca.markets` | ≤0.2/min (3 pages per 15-min run) |
| Tradeability: IPO date (Q12) | Finnhub `/stock/profile2`, the `ipo` field — only for a partial ADV window that would otherwise pass, and only when no date is cached | with the tradeability refresh, ≤20 a run | `finnhub.io` | **≤ once per partial-window ticker, ever**, once a date comes back; an empty answer re-asks once a session, a failure once a cycle |
| Social | StockTwits symbol streams — social watch set only (decision 10) | budgeted round-robin | `api.stocktwits.com` 200/hr | 180/hr |
| Earnings | Finnhub `/calendar/earnings`, 3-week window | daily 07:00 ET | `finnhub.io` | 1/day |
| Consensus | Finnhub `/stock/recommendation` — sector leaders only (decision 11) | weekly, off-hours, spread across the minute | `finnhub.io` | 55/week |
| Dividends | Alpaca corporate actions | daily | `data.alpaca.markets` | ≤2/day |
| FRED series and release dates | `VIXCLS`, `BAMLH0A0HYM2`, `DGS3MO`, `/releases/dates` + per-release observations | daily 10:00 ET, and ~10 min after each scheduled release for its actual. *Amended 2026-12-11 (step 8, U11):* `VIXCLS` and `BAMLH0A0HYM2` are fetched at **11:15 ET**, not 10:00, because junk posts mid-morning; they are fetched again with the close-hour composite run | `api.stlouisfed.org` 120/min | ≤20/day |
| Composite prices | SPY, TLT, sector ETFs, ~500-name universe daily bars | EOD, 16:30 ET. *Amended 2026-12-11 (step 8, U11):* **close + 60 min** (17:00 ET; 14:00 on a half-day), not 16:30 | `data.alpaca.markets` | ~1–2 pages/day; ~26 pages once, on the first run's history load. *Amended 2026-12-11 (step 8, U11):* **~15 a day, ~27 once.** Each recomputed session's strength needs the 252-session lookback for every name, and step 8 stores no bars |
| Put/call | SPY chain snapshots | EOD. *Amended 2026-12-11 (step 8, U11):* close + 60 min, once per session, no catch-up | `data.alpaca.markets` | ~9 pages/day. *Amended 2026-12-16 (step 8, U11):* **~13 a day.** Every read from Nov 27 to Dec 16 was 13 pages of 1,000 (12,288–12,968 contracts). Under the weekday launcher a failing evening is read at most 5 times, the 17:00 read included (17 on a half-day), so at most 4 retries (16) |
| Audit prices | SIP 1Min bars, the week: watch universe (uncapped) + ≤250 tradeable discovery tickers (decision 12) | Saturday | `data.alpaca.markets` | ~40 pages watch + ≤~150 discovery ≈ **≤190 pages/week** |
| Retention prune | local only | nightly 03:00 ET | — | none |
| Top sector (Pulse) | sector ETF snapshots | with the Markets poll's cadence when Research is open. *Amended 2026-12-11 (step 8, U11):* per `GET /api/markets/pulse`, cached 60 s, polled at 60 s while Research is open | `data.alpaca.markets` | shares the Markets request. *Amended 2026-12-11 (step 8, U11):* **one request for the eleven funds, not shared**: the Markets universe holds only one of them |

**Massive at 5/min is not the binding constraint on label volume.** One
untickered call every 15 minutes returns every article Massive published in
that interval — its news is *"updated hourly"* anyway — so the 5/min budget is
~1% spent. What bounds the vendor source's labels is how many articles Massive's
publishers write about watch-universe tickers, which step 0 measures.

**The data bucket is the one that matters.** Decision 18 of the Phase 2 spec
spends 150/min of it on the Markets poll at 400ms, leaving ~49/min. Phase 3
adds ≤~1.2/min in session: news plus the ADV batch. The EOD composite pages and
the Saturday audit run outside the session, when the Markets poll is
backgrounded or stopped, and wait on the bucket rather than refusing, which is
how `HostRateLimiter` already behaves. Nothing here reprices a Phase 2 cadence.

**Q9's arithmetic, one line per bucket** (decision 21):

- **`finnhub.io`, 60/min.** Watch tier 66/15 = **4.4/min** + market news
  0.2/min = **4.6/min sustained in the window** (8% of the bucket). Since Q13
  the manual watches are capped at 34 on their own, so W = |Markets ∪
  leaders| + ≤34 manual + ≤8 position underlyings, and **W floats with the
  seed's leader count** rather than being held to a total. At the measured 66
  that is W ≤ 108: 108/15 = 7.2/min, **7.4/min with market news (12%)**, one
  request every 8.3 s — the same figure the old 100-before-positions ceiling
  gave. The seed can hold at most 11 funds × 5 = 55 leaders, so |Markets ∪
  leaders| ≤ 26 + 55 = 81 even if none overlapped, and the ceiling is W ≤ 81
  + 34 + 8 = **123: 8.2/min, 8.4/min with market news (14% of the bucket)**,
  one request every 7.3 s — still far under both the 60/min bucket and the
  30-per-second ceiling. On top of that sit profile2's 26 a day (Phase 2's
  daily cache, a sub-30 burst on the first Markets load), Q12's IPO lookups —
  at most 20 a refresh run, at most once per partial-window ticker ever once a
  date is cached, so near zero in steady state — earnings at 1 a day,
  and consensus at 55 a week, spread and off-hours. Overnight the watch tier
  drops to 1.1–1.8/min. The 30-per-second ceiling is met by spreading
  requests, not by the limiter (*Not verified*).
- **`data.alpaca.markets`, 200/min (~49 left after the Markets poll).**
  In session: untickered news ≤1/min + ADV ≤0.2/min. Saturday: the audit's
  ~0.6 pages per symbol-week of 1Min bars (Phase 2's ~40 pages ÷ 66 symbols)
  × (66 watch + ≤250 discovery) ≈ **≤190 pages**. That is ~4 minutes against
  the 49/min remainder, or ~1 minute against the whole bucket with the market
  shut.
- **`paper-api.alpaca.markets`, 200/min.** 1 optionable-list request a day +
  est. ≤100 standard-root checks a day, spread through it: well under 0.1/min
  on average.
- **`api.massive.com`, 5/min.** 4 untickered calls an hour = 0.07/min. One
  call holds up to 5.3 days of articles (step 0), so a 15-minute cadence cannot
  leave a gap.

**Why the watch tier is 15 minutes, not the first draft's 10.** At 66 symbols,
10 minutes would be 6.6/min, and it would stop fitting comfortably once manual
watches and the ceiling come in. Headlines on the watch set also arrive through
Alpaca's 60-second firehose. Finnhub's per-symbol poll adds its aggregated
publishers, and step 0 showed those are what the rules tier's volume rests on.
It is not a latency path.

The composite's one-time history load is a load of *market prices* for the
z-score window, not a backfill of labels — Q7's no-backfill governs the
sentiment audit only.

### Database

Migrations **0005** onward, one per step that introduces tables. Money-like
prices and returns use `corollary.db.types.Money` (TEXT, exact `Decimal`, SQL
comparison refused); every timestamp is `UtcDateTime`.

- `news_article(id, vendor, vendor_id, feed, canonical_id, url, headline,
  summary, publisher, published_at, ingested_at)`, UNIQUE `(vendor, vendor_id)`.
  `feed` ∈ `alpaca_news | finnhub_company | finnhub_market | massive_news`,
  CHECK-constrained (decision 3). `summary` is nulled after 90 days (decision
  21).
- `news_article_ticker(article_id, ticker)`.
- `watch_symbol(ticker, added_at, removed_at)` — manual watches only (decision
  21). The rest of the watch universe is derived from the seed, the Markets
  universe and positions, and is not copied here.
- `ticker_tradeability(ticker, session_date, has_options, standard_root,
  avg_volume_20d, last_close, sessions_available, passes, checked_at)`,
  UNIQUE `(ticker, session_date)`. `last_close` is `Money`. `avg_volume_20d`
  is an integer share count.
- `ticker_ipo_date(ticker, ipo_date, fetched_at)`, `ticker` the primary key,
  `ipo_date` `NOT NULL` — migration **0009** (Q12). The vendor's IPO date for a
  partial-window ticker, cached for good; only a parsed date is ever written.
- `sentiment_label(id, article_id, ticker, source, tier, direction, reasoning,
  rule_id, labeled_at)`, UNIQUE `(article_id, ticker, source)`. `direction` ∈
  `bullish | bearish | neutral`; `tier` ∈ `rules | vendor`, CHECK-constrained.
  No `confidence` column — neither Phase 3 source has one; Phase 4 adds it with
  the LLM tier. An item with no row displays `Unclassified` (decision 4); the
  table stores labels, not their absence.
- `label_outcome(label_id, window, reference_at, reference_price,
  outcome_at, outcome_price, benchmark_return, excess_return, correct,
  skip_reason, audit_run_id)`, UNIQUE `(label_id, window)`. `correct` is null
  for a neutral label (Q5). `skip_reason` ∈ `off_watch_untradeable |
  discovery_cap`, or null when graded. A skipped row carries no prices
  (decision 12).
- `audit_run(id, started_at, finished_at, trigger, status, detail)`. `detail`
  carries the count of labels and tickers skipped by the discovery cap.
- `sentiment_accuracy(audit_run_id, source, window, basis, scope, graded,
  correct, neutral)` — `basis` ∈ `trailing_28d | since_demotion`, so the figure
  a transition acted on is the figure stored. `scope` ∈ `all | watch |
  discovery`. Transitions act on `all`, and the splits are for display
  (decision 12). Counts only; the percentage is derived on read.
- `sentiment_source_status(source, status, changed_at, reason, audit_run_id)`,
  plus the transitions themselves in `audit_log` (decision 13).
- `calendar_event(id, kind, source, title, ticker, date, at, estimate, prior,
  actual, unit, vendor_id, created_at, updated_at, deleted_at)`. `date` and `at`
  are separate columns for the reason `CalendarEvent` documents: an ex-date
  stored as an instant groups under the previous day. `estimate` stays null on
  economic releases (Q3: consensus unavailable).
- `composite_component_value(date, component, raw_value, source)`, UNIQUE
  `(date, component)`.
- `fred_observation(series_id, date, value)`. Not exported, per ICE's notice.
- `social_session_count(ticker, session_date, mentions, labeled, bullish,
  bearish, truncated, cursor)`.
- `analyst_consensus(symbol, period, strong_buy, buy, hold, sell, strong_sell,
  fetched_at)`.
- `notification(...)`, `notification_delivery(...)` — decision 14.
- `AUDIT_CATEGORIES` gains `sentiment` and `watchlist`; `notification_route`
  gains the `sentiment_demoted`, `sentiment_repromoted` and `watchlist_changed`
  rows. Both are CHECK-constrained, so both are migrations — which is the point:
  a typo does not create a category.

### API

All read routes are plain `GET`s depending on no broker; the structural guards
in `tests/api/test_account_mode.py` apply unchanged.

- `GET /api/news` — `lookback`, `scope` (`watch`, the default, or `all`),
  `ticker`, `sector`, `publisher`, `sentiment`, `sort`, paginated. Each item
  carries its displayed label, the tier and source that produced it, and
  whether that source is demoted.
- `GET /api/news/movers?lookback=` — decision 21's discovery candidates,
  ranked server-side. Each carries its reasons, their directions, its articles,
  ADV and last close, and the tradeability check's session date.
- `GET /api/news/watch`; `POST`/`DELETE /api/news/watch/{ticker}` — manual
  watches. The routes are audit-logged, emit `watchlist_changed`, and return
  409 past the cap. They depend on no broker: the asset list they validate
  against is the cached one.
- `GET /api/news/composite` — per component: raw value, z, score, source,
  whether it is a proxy and of what, forming count, as-of; the composite and how
  many components it averages.
- `GET /api/news/social`, `GET /api/news/consensus`.
- `GET /api/calendar?from&to`; `POST`/`PUT`/`DELETE /api/calendar/manual/{id}`
  for geopolitical rows only — a vendor or seeded row is not editable.
- `GET /api/markets/pulse` — VIX (with its as-of and whether intraday), the
  composite, the top sector ETF by session change.
- `GET /api/settings/sentiment` — per source: status and since when, the
  accuracy per window with its graded count and basis, whether the source is
  eligible to demote or re-promote and how many more labels it needs, last and
  next run. `POST /api/settings/sentiment/audit` (hourly limit). **No
  reinstate route** — the audit is the only writer of the status (Q6).
  *Amended 2026-11-09 by Q23:* the audit is the only thing that decides the
  status. A void restores an earlier run's status through
  `scripts/void_audit_run.py` only, never a route. The readout adds sessions
  and `voidedRuns`, and its last run is the latest non-voided one.
- `GET /api/notifications`, `POST /api/notifications/{id}/read`,
  `POST /api/notifications/{id}/dismiss`.
- `GET /api/settings/sources` — each Phase 3 source moves from *"nothing reads
  it yet"* to its real status as its step lands.

### Frontend

- **News:** the feed, composite, social, consensus and calendar move from
  `mockData` to query hooks, **one panel at a time**, and `FixtureMarker` comes
  off each panel as it goes real — decision 8 of the Phase 2 spec, applied in
  reverse. The page's marker moves from the title to the panels while the page
  is mixed, as Settings already does.
- **News — discovery (decision 21):** a *Movers in the news* panel beside the
  feed, captioned *flagged by news, not confirmed by price*. It shows rows in
  the server's order, each reason named, conflicting directions side by side,
  article links, and a **Watch** button. There is no confirm on Watch, because
  it is additive and reversible. `settings.ts` confirms only the risky
  direction for the same reason: nagging on the safe one trains dismissal.
  The panel has
  designed empty states: *"no off-watch-list name passed the filter since
  HH:MM"* differs from *"discovery feeds stale since HH:MM"*. The feed gains a
  *watch list / everything* scope toggle, defaulting to the watch list, and
  a manual watch can be removed from a small list on the same page.
- **`SectorConsensus`** changes to counts plus derived percentages; the
  existing `sortConsensus` / `consensusNet` keep working on the percentages.
- **Calendar:** earnings rows carry a session label rather than a time;
  economic releases show prior and actual with consensus as an explicit
  *"not available"*; the manual-entry form is the one write control on the page.
- **Research:** Market Pulse from `/api/markets/pulse`; `isHalted` from
  `useEngineState()` in `Research.tsx` and `ChainOrderTicket.tsx` (decision 16).
  Research's own marker narrows to what is still fixture (recommendations,
  strategies, origination, chat).
- **Settings:** the accuracy table becomes two rows (rules, Massive) with `n`
  per cell and an *"insufficient sample — N of 30"* state below the eligibility
  floor, rendered as a sample-size fact, not a caution colour. It states both
  thresholds (52% to demote, 66% to re-promote) and the dead band between them
  in words. The demotion banner reads from `sentiment_source_status`; a demoted
  source shows its re-promotion progress (*"since demotion: 41 of 100 in the
  1h window"*). There is **no re-promote button** (Q6). Each cell can be
  expanded into its watch and discovery split (decision 12), labelled as
  display only, since transitions act on the combined figure. `settings.ts`'s
  `demotedSources` stops computing demotion from accuracy — the status is the
  server's, and a client-side recomputation is how the page and the engine would
  come to disagree; a `SENTIMENT_REPROMOTE` constant joins `SENTIMENT_FLOOR`.
- **Bell:** `NotificationBell` reads the query; unread and account scoping stay
  in `notifications.ts`, which gains the two new events.

---

## Testing

Phase 3 is PRD-rated *safe to build fast*, and the testing weight follows the
blast radius: the context pipeline cannot place an order, so it gets the
standard coverage; the two things that can hide a real failure — notifications
and the audit's transitions — get the careful coverage.

**Backend.**

- Providers: recorded vendor responses as fixtures, no live calls, redaction
  that sees into prose (the Phase 2 recorder's lesson). One recorded premium
  refusal per vendor, so a paywall is a tested path rather than a surprise.
- `rules.py`: every pattern has a positive and a negative headline; the
  rule set is deterministic — same headline, same label.
- `vendor.py`: one Massive article tagging several tickers yields one label
  per ticker with its own direction; an article with no insight for a ticker
  yields no row for it.
- Dedupe: two vendors' copies of one story collapse; two different stories
  with the same headline an hour apart do not.
- **Discovery (decision 21), pure:**
  - **What is never a candidate:**
    - a watch-universe ticker, and a ticker that leaves the panel the moment
      it is watched
    - a ticker whose only signal is a Massive `neutral` or `mixed`
    - a ticker failing any one tradeability check: no `has_options`, an
      adjusted root, no standard-root contract, ADV at 999,999, a close at
      $4.99, or **zero completed sessions** (Q10)
    - an established ticker with missing bars: stale bars still fail, and
      missing window sessions count as zeros over 20 — a lookback bar keeps
      it from being read as a recent listing
  - **The boundaries pass:** ADV at exactly 1,000,000, a close at exactly $5,
    and **one completed session** when every other check holds. **19
    sessions — the old boundary — passes** on a 19-session average (Q10).
  - **The residual ambiguity is settled by the IPO date (Q12):** a name with
    no bar in the 252-session lookback and bars inside the window fails closed
    with no IPO date, fails on volume with an old one, and is a recent listing
    only with one inside the window. A name suspended 120 sessions and resumed
    five sessions before the check is established and fails on volume, with no
    IPO lookup.
  - **Q12's five, the owner's:** a recent `ipo` passes with one session; an old
    `ipo` plus a partial window fails as missing bars; a missing or malformed
    `ipo` fails closed (`ipo_date_unavailable`, for the session only); a
    Finnhub failure (403, timeout) fails closed and is **not** cached as a
    permanent answer; the cache prevents a second call. Plus the boundaries —
    an `ipo` on the window's first session permits, one the session before
    rejects — and a ticker failing on anything else is never asked.
  - **Class shares:** `BRK.B` has no standard-root contract (Q11).
  - **Ranking:** a rules event outranks a Massive-only row regardless of
    recency; within a group, newest first. The same inputs give the same order.
  - **Attribution:** a single-tag Alpaca or Massive article attributes to its
    tag; a single-tag `finnhub_company` row does not.
- **ADV reads the historical feed.** A test asserts the bars request carries
  `ALPACA_STOCK_FEED_HISTORICAL`'s value, and fails if it ever carries the
  realtime feed's.
- **Watch routes:**
  - add, remove, and refusal to remove a non-manual member
  - the manual-watch cap (Q13): the 34th add succeeds and the 35th is a 409
    naming the cap; a refused add writes no `watch_symbol` row and no audit
    row, and emits nothing; removing a watch frees a slot (the next add
    succeeds); the cap is the same with and without the seed, and position
    underlyings neither block nor free a slot
  - exactly one `audit_log` row and one `watchlist_changed` emit per change
  - nothing emitted on a refused request
- **Retention:**
  - a labelled article is never deleted, and neither is any member of its
    canonical group
  - an unlabelled group older than 90 days is deleted as a unit
  - `summary` is nulled, not the row
  - re-running the prune is a no-op
- **Audit cap:** 251 eligible discovery tickers grade 250, chosen by label
  count with symbol tie-break, and the 251st's labels get
  `skip_reason = discovery_cap`. An untradeable off-watch label gets
  `off_watch_untradeable`. Discovery labels count toward the floors.
- **The watch tier's cap handling:** a response at the cap re-requests today
  alone, and a second capped answer is logged, not retried.
- Rule 3 needs no new test. `tests/test_hard_rules.py`'s
  `test_no_module_imports_or_invokes_an_mcp_client` scans every module under
  `corollary/`, so the new `data/news/` modules are covered the moment they
  exist, and it must stay green.
- `components.py` / `composite.py`: each component against a hand-computed
  fixture; orientation (VIX up ⇒ lower score); a forming component is excluded
  and counted; the composite equals the mean of the scores the endpoint prints
  (§8.5's cannot-disagree invariant, asserted rather than trusted).
- `audit.py` grading, pure: reference price in session and out; the 1h window
  across a close lands in the next session; a half-day; excess return vs SPY;
  a `MARKET` label against SPY raw; neutral excluded and counted; re-running a
  completed audit is a no-op.
- `audit.py` transitions, pure, **one test per row of decision 13's table and
  one per boundary**: 29 labels at 40% does not demote; 30 at 15/30 (50%)
  demotes; 30 at 16/30 (53.3%) does not; below 52% in the 1d window alone
  demotes; a demoted source at 99 labels and 80% does not re-promote; 100 at
  66/100 in both windows re-promotes; 100 at 66% in one window and 65% in the
  other does not; a source at 60% stays in its current state from both sides of
  the dead band; re-promotion counts only labels graded after the demotion;
  `unaudited` goes to `active` at ≥52% in both windows.
- Transitions write exactly one `audit_log` row and emit exactly one
  notification each; `unaudited → active` emits none.
- **Rule 9 isolation:** a context job raising — including an Alpaca news
  failure — leaves `engine_state.halted` unchanged and never touches the
  watchdog. Marked `risk`, since it guards the dead-man's switch.
- Notifications: `emit` returns without awaiting Discord; a hung webhook does
  not delay a halt; a failed delivery is recorded; the webhook URL appears in no
  log line or error body; routing is read at emit time; the halt alert reaches
  both sinks. Marked `risk`.
- Scheduler: jobs fire on a calendar clock across a holiday and a half-day.
- `uv run python -m pytest -m risk` still collects and passes; `mypy` clean.

**Frontend.**

- Each migrated panel renders loading, empty, stale and populated from mocked
  API responses; a forming component and a forming baseline render their counts.
- The `SentimentTier` change (decision 17) moves the fixtures and
  `news.test.ts` together, and the typechecker proves no `'llm'` or
  `'provider'` survives.
- Settings renders unaudited, active, demoted-with-progress and
  insufficient-sample states, and offers no re-promote control.
- The movers panel renders loading, both empty states, stale and populated. It
  keeps the server's order, and Watch removes the row on success.
- Research and the chain ticket disable Execute from the engine-state query,
  not the store.
- `npm run typecheck` and `npm run test` pass.

---

## Doc amendments

To land with the step that makes them true, not before. `PRD.md` is not edited
by this spec; these are the amendments it owes.

- **PRD §7** —
  - Economic calendar: **FRED release dates plus a hand-kept per-release time
    table, with prior and actual from FRED; consensus unavailable** — not
    Finnhub. *(Applied 2026-12-23 by step 10, U1: the time table. The dates,
    the first print and "consensus not available" were applied 2026-11-16 by
    the remainder's U7.)*
  - Sector leaders become plural: *"the top five holdings of each SPDR sector
    ETF, weighted by fund weight, from a committed seed of the funds' published
    holdings"*. *(Since Q14 the seed is built from the funds' SEC N-PORT
    filings; step 10 words the PRD line to match.)* *(Step 9's (its U11);
    step 10 confirms in U6. Step 9's spec now carries this row's wording,
    so step 10 does not write it. Marked 2026-12-23 by step 10, U0.)*
  - A note that Finnhub's economic calendar, ETF holdings, both dividends
    endpoints, index constituents and `/news-sentiment` are premium, verified
    from Finnhub's own OpenAPI document (`premium` field) on 2026-09-23, and
    confirmed against the key in step 0. *(Applied 2026-12-23 by step 10,
    U1.)*
  - Dividends from Alpaca corporate actions (or removed, per step 0).
    *(Applied 2026-12-23 by step 10, U1, as a new §7 row. Built in step 7, so
    the "or removed" branch is moot.)*
  - News sentiment row: *Rules + Massive (vendor); LLM tier from Phase 4*.
    *(Applied 2026-12-23 by step 10, U1.)*
  - **News row, two tiers** (Q9, decision 21): *watch tier:* Finnhub
    `/company-news` per symbol for the watch universe. *Discovery tier:*
    Alpaca news untickered (all Benzinga), Finnhub market news, and Massive
    news untickered. Everything is ticker-tagged and deduplicated into one
    store. Add the note that the market-wide sweep is through vendor feeds, and
    that there is no scraping of publisher sites. A source the feeds miss is a
    vendor decision (Benzinga Pro, or Marketaux, which is already on the
    deferred list). *(Applied 2026-12-23 by step 10, U1.)*
- **PRD §8.3** — the composite's proxies stated, its daily cadence and *"N of 7
  components"* *(applied 2026-12-11 by step 8, U11, with its as-of rule)*; social baseline forms over 30 sessions *(step 9's (its U11);
  step 10 confirms in U6)*; earnings carry a
  session, not a time *(applied 2026-12-23 by step 10, U1, in §8.3's Market
  Calendar sub-bullet, with found item F1)*; consensus as counts *(step 9's (its U11); step 10
  confirms in U6)*; economic releases show no
  consensus *(applied 2026-11-16 by the remainder's U7, in §8.3's
  first-print sub-bullet)*. *(Marked 2026-12-23 by step 10, U0.)*
  - **Live feed** defaults to the watch list plus `MARKET`, with an
    *everything* scope. *(Applied 2026-12-23 by step 10, U1.)*
  - **A new *Movers in the news* bullet.** It lists off-watch-list tickers
    with a high-signal rules event or a directional Massive label, filtered
    to names with standard listed options, ≥1M shares SIP ADV and a ≥$5
    close. Each row gives its reason and its articles, plus a one-click,
    audit-logged Watch. The panel surfaces and never triggers, it carries no
    price move, and nothing is promoted to the watch list automatically.
    *(Applied 2026-12-23 by step 10, U1.)*
  - Social attention and consensus stay on their own sets. *(Applied
    2026-12-23 by step 10, U1, inside the Movers bullet.)*
- **PRD §8.5** — VIX on Market Pulse is the last close unless an intraday
  source is confirmed in step 0. *Applied 2026-12-11 by step 8 (U11), with
  Pulse's other two cards.*
- **PRD §8.7** — the accuracy readout carries sample sizes and eligibility,
  both thresholds and the dead band, and re-promotion progress for a demoted
  source. *(Applied 2026-12-23 by step 10, U2.)*
- **PRD §9** —
  - The vendor tier is **reinstated, sourced from Massive** (the *bought for
    $0* case §9 already anticipated), labelling per ticker with its reasoning.
    *(Applied 2026-12-23 by step 10, U2.)*
  - The **LLM tier moves to Phase 4**, with its confidence gating; the Phase 3
    meaning of `Unclassified` is decision 4's. *(Applied 2026-12-23 by step
    10, U2.)*
  - Sources label independently and are graded independently; display is
    rules first (decision 4). *(Applied 2026-12-23 by step 10, U2.)*
  - Scoring is sign vs return in excess of SPY; neutral excluded and counted.
    *(Applied 2026-12-23 by step 10, U2.)*
  - Demotion becomes **per source, with 52/66 hysteresis and automatic
    re-promotion**: below 52% in either window demotes (≥30 labels, trailing 28
    days); at or above 66% in both windows re-promotes (≥100 labels since the
    demotion); the dead band holds state. §9's *"demotes news sentiment"* reads
    as all of it and is replaced. The 52% floor is stated as PRD-given with no
    empirical derivation. *(Applied 2026-12-23 by step 10, U2, with R3's
    five-session floor (Q23b), and the floor's provenance worded as Q35 (a).)*
  - No backfill; the audit starts empty. *(Applied 2026-12-23 by step 10,
    U2.)*
  - What is graded: the watch universe uncapped, plus ≤250 tradeable
    discovery tickers a run. Discovery labels count toward the floors. The
    watch/discovery split is displayed, and transitions act on the combined
    figure (decision 12). *(Applied 2026-12-23 by step 10, U2.)*
- **PRD §10** — a `Watch list changed` row (bell off, Discord ✓, info),
  decision 21. *(Applied 2026-12-23 by step 10, U3, as the row Settings
  labels "News watchlist changed".)* Then two rows: `Sentiment source
  demoted` (bell ✓ Discord ✓, warning) and `Sentiment source re-promoted`
  (bell ✓ Discord ✓, info).
  *(Applied 2026-10-13 by step 6, with the routes themselves (`4ee9925`,
  merged in #7): both rows and their severity paragraph are in §10.)*
  Five more, from decision 20: `Engine halted by operator` (bell ✓ Discord ✓,
  warning), `Engine resumed by operator` (bell ✓ Discord ✓, info), `Risk limits
  changed`, `Data feeds changed` and `Notification routing changed` (each bell
  off, Discord ✓, info). Add the note that bell reads and dismissals never
  notify. And from Q18: `SPDR seed amended` (bell off, Discord ✓, info).
  *(Applied 2026-12-23 by step 10, U3: the five rows, the note and the Q18
  row, with a dated paragraph on the owner's own actions.)*
- **PRD §11** — Phase 3's done-criterion (below). And under Phase 4: the LLM
  sentiment tier (decision 18), and the scanner reading the demotion flag once
  per scan (decision 13). *(The Phase 4 items applied 2026-12-23 by step 10,
  U2, as one carried-forward paragraph that also carries found item F3:
  tradeability verdicts read for today only (Q24a), and what `unaudited`
  means to the scanner.)* Under Phase 6, rule 9's data-freshness signal
  (Q19) — *applied 2026-09-30*, with the owner decision.
- **CLAUDE.md, Working with market data** — one sentence beside the
  `min_avg_volume` warning: decision 21's discovery ADV filter is the first
  consumer of that rule, and it reads `ALPACA_STOCK_FEED_HISTORICAL`.
  *(Applied 2026-12-23 by step 10, U4.)*
- **CLAUDE.md, Layout** — `data/news/`, `data/macro/`, `data/seeds/`,
  `data/calendar.py`, `engine/notify.py`, `engine/scheduler.py` no longer a
  stub, and the new routes. *(Applied 2026-12-23 by step 10, U4, with found
  item F5. `data/news/` and `data/macro/` were already listed and the
  scheduler carried no stub marker; `stocktwits.py` is step 9's.)*
- **CLAUDE.md, Working with market data** — the vendor-surface paragraph
  names the Phase 3 vendor files (`massive.py`, `stocktwits.py`, `fred.py`)
  with the same one-file-per-vendor rule. *(Applied 2026-12-23 by step 10,
  U4, naming all seven vendor files (T6).)*
- **CLAUDE.md, frontend — `web/src/lib/settings.ts` entry** — demotion is
  server state, not recomputed client-side; the 66% re-promotion bar.
  *(Applied 2026-12-23 by step 10, U4.)*
- **`corollary/data/news/__init__.py`** — its docstring still says *"Three-tier
  news sentiment pipeline: provider-supplied, rules, LLM"*. Rewritten with
  step 5 to *rules and vendor, LLM in Phase 4*.
- **`.env.example`** — nothing added. No StockTwits key (it is keyless), no
  sentiment-model variable (decision 18). *(Struck 2026-12-23 by step 10,
  U0: "nothing added" is false as worded, since Phase 3 added
  `SEC_USER_AGENT` (`c7aa382`, Q14) and `OPENFIGI_API_KEY` (`bb4b099`, Q17,
  Q21). Its substance holds: there is no StockTwits variable and no
  sentiment-model variable. Nothing to apply.)*
- **Phase 2 spec, carried items** — the `SentimentTier` follow-up is closed by
  decision 17; the Research/`isHalted` item by decision 16. *(The
  `isHalted` half applied 2026-11-17 by step 8's U10.)* *(The `SentimentTier`
  half applied 2026-12-23 by step 10, U2: a closure note on the Phase 2
  spec's paragraph, citing `80775f6`.)*

---

## Order of work

Same form as the Phase 2 list: each entry gives **Status**, **Depends on**,
**Files**, and **Done when**. Every step branches from, and its pull request
targets, **`master`**. **A step's status changes in the same commit as the
thing it describes** — the Phase 2 spec records why that rule exists.

Nothing below is blocked on an owner question any longer. The one question
step 0 could send back — the rules tier's volume against the demotion window
(decision 13's second known risk) — was put to the owner as Q9 and answered:
company news covers the whole watch universe, and a discovery tier is added
(decision 21). ~~Step 5's re-measurement can still reopen it.~~ *Closed
2026-12-22:* it did not. The re-measurement's mean (2.4) and median (1.5)
are neither below 1.5, P1 settled which governs (Q23), and step 5 reads
done.
*Since 2026-09-30 two things wait on the owner again:* step 4's sector leaders
and sector column wait on Q17's guard decision, and Q20 pauses step 5 and
everything after it until the owner says to go on. *Since 2026-10-10 (Q22):*
the sector leaders landed with step 4 (Q21, Q17), and steps 5, 6 and 7 are
released. Steps 8 and 9 remain paused under Q20. *Since 2026-11-17 (Q27):*
step 8 is released, U10 first. Step 9 remains paused under Q20. *Since
2026-12-18:* step 8 is done (U11). *Since 2026-12-20 (Q30):* step 9 is
released in full, carried by `2026-12-20-phase-3-step-9-social-consensus.md`
as U0–U12, U12 (the 07:00 weekday launcher, Q33) and the social units
first. Step 10 has not been released by name and remains under Q20; step
9, like step 8, applies its own share of step 10's list. *Since 2026-12-22
(Q34):* step 10 is released from Q20 and held, carried by
`2026-12-22-phase-3-step-10-doc-amendments.md` as U0–U7. No unit starts
until step 9 is done or the owner says to start. *Since 2026-12-23:* the
owner said to start U0–U5, so the hold is lifted for those units only. U6
and U7 still wait on step 9's U11.

**0. Keyed probes.** One script, run with the launcher's `--env-file .env` so no
agent reads the file, recording redacted fixtures. Checks: Finnhub's premium
flags on `/calendar/economic`, `/etf/holdings`, `/stock/dividend`; the free
earnings calendar returns upcoming dates and what `hour` holds;
`/stock/recommendation` shape; `/quote?symbol=^VIX` on the free tier; Alpaca
news shape; Alpaca corporate actions — does an announced dividend appear before
its ex-date; `indicative` option snapshot `dailyBar.v` for SPY; Massive's
untickered `limit=1000` call and its `sentiment` values; a StockTwits poll
sequence at the planned cadence for one hour, watching for a 429 or a
challenge; FRED `VIXCLS`, `BAMLH0A0HYM2`, `DGS3MO`, `/releases/dates`. **And a
label-volume measurement:** over at least five sessions of recorded headlines,
how many directional labels per session the rules patterns and Massive's
insights produce on the watch universe, and Massive's neutral share. Plus a
human read of StockTwits' and Massive's terms for automated access.
- *Status:* **done 2026-09-24.** The two human terms reads (StockTwits,
  Massive — URLs in *Not verified*) were done by the owner on 2026-09-24, who
  raised no objection to either source. All probes ran, including the full
  one-hour StockTwits poll (180 requests, no 429, no challenge), and the label
  volume is measured over ten sessions. Decision 13's second-risk condition
  was checked and is **not triggered as measured**: the strict rules estimate
  is 4.2 labels per session, of which Finnhub `/company-news` supplies 3.7 —
  measured across the whole 66-name watch universe. It therefore holds only if
  step 4 ingests Finnhub company news for that whole universe — which, after
  Q9, it does: *Feeds and budgets* budgets the watch tier over the whole watch
  universe (W = 66 at 4.4/min, ≤7.2/min at W = 108, and after Q13 W ≤ 123 in
  the worst case), not the ~30 symbols an earlier draft budgeted. An
  Alpaca-only rules tier, at 1.2, would trigger it, and would go back to the
  owner.
  *Depends on:* nothing.
- *Files:* `scripts/probe_phase3.py`, `tests/fixtures/{finnhub,alpaca,massive,stocktwits,fred}/`.
- *Done when:* every *Not verified* item above is struck through or moved to
  Constraints with its result, the estimates in *Done when* are replaced by the
  measured volumes, and — if the rules tier measures below ~1.5 directional
  labels per session — decision 13's second risk has gone back to the owner.

**1. Notifications land; rule 9's halt alert is delivered.**
- *Status:* **done 2026-09-30** (45171a1 backend, 787fe80 bell; the code was
  done 2026-09-24, and the forced watchdog halt was the last live check).
  Hung-webhook-does-not-delay-halt, failed-delivery recording and webhook
  redaction are pinned in `risk` tests. **Live checks on `:app`, 2026-09-24,
  against a scratch database, at the owner's request:** a test embed through
  `DiscordNotifier` was delivered (`HTTP 204`); a manual halt and resume
  (decision 20) each landed on the bell and in Discord (`HTTP 204`).
  **The forced watchdog halt, done in session, twice.** A first attempt,
  overnight, froze the process for 120 s and correctly fired nothing: outside
  a session the sockets are closed and the connection condition is unarmed
  (the session gate in `engine/sockets.py`). So both live runs were in
  regular trading hours:
  - **2026-09-29:** `:app` from this worktree, port 8765, a scratch database
    at 0010. Cold start came up halted; `POST /api/engine/resume` at
    18:48:10Z landed an `operator_resume` bell entry. The process was
    suspended (`NtSuspendProcess`) at 18:48:29Z; the host then slept and lost
    its network, and the process was released at 19:13:36Z — ~25 minutes
    rather than the planned 120 s. At 19:13:41Z the engine halted itself,
    rule `stream_closed` (`equity_quotes` could not connect, `getaddrinfo`
    failed), and a `critical` `engine_error` bell entry landed. **Discord was
    not delivered** (`ConnectError`, the network being down); the failure was
    recorded and the halt was not delayed by it. It never auto-resumed.
  - **2026-09-30:** `:app` from a clean detached worktree at ce8696a, port
    8765, a fresh scratch database at 0009. Cold start halted; resume at
    19:03:44Z landed on the bell and in Discord (`HTTP 204`).
    `NtSuspendProcess` on the server PID from 19:03:49Z to 19:05:49Z —
    exactly 120 s. At 19:05:54.50Z the engine halted itself, rule
    `stream_closed` (*"The equity_quotes stream closed (no close frame
    received or sent) and has since reconnected… the halt does not clear
    without an explicit resume"*). The bell entry was delivered at
    19:05:54.503Z and **Discord at 19:05:54.788Z (`HTTP 204`)**. The socket
    reconnected and the engine stayed halted; it was stopped still halted.

  Both live halts came from the **connection** condition (`stream_closed`),
  not `HEARTBEAT_STALE`. The heartbeat path is covered by `risk` tests only;
  no live run has exercised it. *Depends on:* nothing.
- *Files:* `corollary/engine/notify.py`, `corollary/engine/runtime.py` (wire
  the notifier), `corollary/db/models.py`, migration 0005,
  `corollary/api/routes/notifications.py`, `web/src/components/NotificationBell.tsx`,
  `web/src/lib/{api,queries,notifications,types}.ts`.
- *Done when:* a forced watchdog halt on `:app` produces a bell entry and a
  Discord embed, the halt path is not delayed by a hung webhook in test, and
  `pytest -m risk` passes. First, because it closes a rule 9 gap that exists
  today.

**2. Scheduler and rate-limit hosts.**
- *Status:* **done 2026-09-24** (9f659f5 rate-limit windows and hosts, a898760
  scheduler). The rule 9 isolation tests are `risk`-marked and run the
  shipped job set. *Depends on:* nothing.
- *Files:* `corollary/engine/scheduler.py`, `corollary/ratelimit.py`,
  `corollary/api/app.py`.
- *Done when:* a calendar-clocked no-op job runs in the lifespan across a
  holiday fixture, the per-hour bucket works, and the rule 9 isolation test
  passes.

**3. FRED client; risk-free rate from `DGS3MO`.**
- *Status:* **done 2026-09-24.** Derived chain analytics carry
  `riskFreeRate` / `riskFreeRateSource` (`fred_dgs3mo` | `default`) /
  `riskFreeRateDate`, and use the latest stored `DGS3MO` observation whenever
  one exists; `fred_observation` is migration 0007. A refresh that fetches
  nothing (no `FRED_API_KEY`, gaps only, table current) is recorded by the
  scheduler as a skip, never a success. The FRED job and its startup catch-up
  run inside the `risk`-marked rule 9 isolation test. *Depends on:* 2.
- *Files:* `corollary/data/providers/fred.py`, `corollary/data/providers/alpaca.py`,
  `corollary/pricing/blackscholes.py`, migration for `fred_observation`.
- *Done when:* the chain's derived greeks state which rate they used and use
  FRED's when it is reachable.

**4. News ingestion, both tiers: watch and discovery, deduplicated, served;
tradeability and the watch list.**
- *Status:* **done 2026-10-01**, the sector leaders and the feed's sector
  column included. Those two waited on Q17's ISIN-only lines; Q21's exemption
  unblocked OpenFIGI, and the real 2026-06-30 snapshot now builds and is
  accepted (XLB **99.837786585047**, all 29 ISINs resolved, 503 holdings, all
  11 funds served by the DB seed loader — see Q17). Commits: 5ea4064 the
  OpenFIGI recording, 30ec897 the recorder follow-ups, 62fd7a8 the resolver,
  cache and wiring, and `9f0809b` the Alpaca asset recording and the rebuild test.
  **This unit built from recorded inputs and did not touch the app
  database**, so the running system picks the snapshot up at its next weekly
  `spdr_holdings` slot (Monday 09:00 ET, with the day's asset directory
  already held), and until then still serves whatever its database last
  recorded. **The startup catch-up will not do it:** it builds only when the
  latest attempt is over 7 days old, and the 2026-09-30 refusal counts; and
  when it does run it reads the asset directory before that day's fetch has
  landed, so every ISIN fails closed (`no_directory`), XLB is refused at
  73.36 again, and that refusal suppresses the next week of catch-ups. Fail
  closed, nothing wrong stored — but leaders can stay absent a week. Carried
  to the owner (the catch-up should wait for the directory, or skip with a
  reason while it is absent). **Resolved 2026-10-07:** a missing
  precondition is never stored. With no asset directory the job skips
  (`JobSkipped`, nothing fetched). With no ISIN source the build aborts under
  `isin_source_unavailable` before any CUSIP lookup, and the job returns that
  as a skip. An OpenFIGI or CUSIP outage aborts, as it already did. The
  catch-up asks the 7-day gate first, then waits up to `SPDR_DIRECTORY_WAIT`
  (5 min, polled every 5 s on the scheduler's sleeper) for the directory. If
  none arrives it skips with nothing stored. Only accepted snapshots and
  refusals that are facts about the filing are recorded, so only those
  suppress the catch-up.
  *(History: done 2026-09-30 except the sector leaders and sector column,
  which waited on Q17's guard decision while the snapshot job recorded the
  real snapshot's refusal at XLB 73.36 — superseded as above.)* Q18's
  amendment handling landed as a follow-up (commit: 05b652b).
  Commits: 6ac3746 tradeability and watch universe (pure), d72d912 schema
  0008, a8bf4f3 Alpaca's reads, c87d40a Finnhub and Massive news, e7c473c the
  article store, 616cab7 retention, e7a90ce the tradeability cache, 95cb4b6
  and 41e58c0 recent IPOs (Q10, Q12), 87505c0 routes, 9527a98 pollers, 068a0c5
  the feed panel, 8247852 the manual-watch cap (Q13), c9c772a scheduler
  wiring, 696b1ec the SEC provider, ce8696a the SEC fixtures, 35500d6 N-PORT
  snapshots (Q14), 651191c the measurement, and `c3887e9` the snapshot
  job's wiring. *Depends on:* 0, 2.

  **The measurements** (`scripts/measure_phase3_news.py`, Fri 2026-09-25,
  W = 67):
  - Finnhub watch tier **1,399** rows summed over symbols (**858** distinct
    articles); Alpaca untickered **639** (**741** on Wed 2026-09-23); Massive
    **131**; Finnhub market news **~32**, extrapolated (~45–50 on a weekday,
    from partial data). **Total 2,201 a day** — above the ~1,500–2,000
    estimate but under twice it, so **retention stands at 90 days**.
  - **0 of 100** Finnhub market-news rows carry a `related` ticker.
  - **No watch symbol went 30 days without Finnhub rows** (AEP 25, RBRK 42,
    TTWO 61 over 30 days); ARM returns rows.
  - **No symbol hit the cap**; the maximum was NVDA at 169 a day.

  **Established by fixture:** Alpaca's `underlying_symbols` and `root_symbol`
  combine on one contracts request (`GME1`); `has_options` comes from one
  `/v2/assets` request's `attributes`; the contracts endpoint defaults
  `expiration_date_lte` to *this week*; and the only adjusted-only optionable
  name found was **AIFU**.

  **A live bug found and fixed on the way** (68e607f, follow-up 2dbe9ea): option-stream msgpack
  timestamps were being rejected, so **no live option quote had ever been
  applied from the stream**. They decode now.
- *Files:*
  - `corollary/data/news/{article,assets,ingest,pollers,watchlist,tradeability,retention}.py`
  - `corollary/data/providers/{alpaca,finnhub,massive}.py`: Massive moves here
    from step 5 for article ingestion, and its insights stay step 5's;
    `alpaca.py` also gains the per-CUSIP asset lookup (Q14)
  - `corollary/data/providers/sec.py` (N-PORT, on a shared SEC bucket in
    `corollary/ratelimit.py`) and `corollary/data/seeds/nport.py` (snapshots,
    validated whole) — replacing the committed `spdr_holdings.csv` and its
    State Street builder, `scripts/build_spdr_seed.py`, which is removed (Q14)
  - `tests/fixtures/record_sec.py` and `tests/fixtures/sec/`
  - `tests/fixtures/record_alpaca_isin_assets.py` and
    `tests/fixtures/alpaca/p4_assets_active_isin_tickers.json` (Q17's directory
    evidence), and `tests/data/seeds/test_spdr_real_rebuild.py` (the rebuild)
  - migrations **0008** (`news_article*` with `feed`, `watch_symbol`,
    `ticker_tradeability`, the `watchlist` audit category and the
    `watchlist_changed` route), **0009** (`ticker_ipo_date`, Q12) and
    **0010** (the SPDR holdings snapshots, Q14)
  - `scripts/measure_phase3_news.py` (counts only)
  - `corollary/api/routes/news.py` (feed with `scope`, and the watch routes),
    `corollary/engine/scheduler.py` (the poll set, the nightly prune and the
    weekly N-PORT snapshot check)
  - News feed panel and the manual-watch list, `web/src/lib/notifications.ts`
    (the new event)
- *Done when:*
  - **The feed.** It shows today's real headlines with ticker, publisher and
    sector, on the watch list by default and everything on toggle. Lookbacks
    work, and the feed panel's marker is off. Every label reads
    `Unclassified` until step 5, honestly.
  - **The watch tier** polls Finnhub `/company-news` for the whole watch
    universe, at least 66 symbols, round-robin at 15 minutes, and no symbol
    goes unpolled.
  - **All three discovery feeds** land with provenance.
  - **The tradeability cache** fills for signalled tickers, which in this step
    means any off-watch ticker, since labels arrive in step 5. It is tested at
    every boundary against recorded fixtures, including a `has_options`
    underlying with only adjusted contracts.
  - **The measurements.** Step 4 records each feed's real articles per day, the
    share of Finnhub market-news rows with a non-empty `related`, and every
    watch symbol that never returns Finnhub rows (*Not verified*).
  - **The watch routes** round-trip with their audit row and Discord notice.
  - **The prune** runs on a fixture.
  - *The discovery panel itself is step 5's.* A candidate needs a label, and
    labels land in step 5.

**5. Sentiment labelling: rules and Massive; `SentimentTier` resolved; the
discovery panel.**
- *Status:* **code landed 2026-10-13; ~~the re-measurement is borderline and
  with the owner~~.** Commits: 80775f6 and 65e5512 `SentimentTier`
  `rules|vendor`, c03b4d2 and 67a1c0a the Massive labeller, 400aff1 the rules
  labeller, 9ae662d `sentiment_label` (migration 0013, provisional under
  Q22; *final, amended 2026-11-16*) with labels at ingest, 5f14d6c the earnings single-tag exclusion,
  27df165 discovery, `GET /api/news/movers` and feed labels, 9194e6e the feed
  labels and the panel, 07e27fa Finnhub's Benzinga clock, and the
  re-measurement script in the commit before this status. Every source is
  served `unaudited` (Q22).
  **The re-measurement** (`scripts/measure_phase3_rules.py`, ten sessions
  2026-09-28..10-09, 67-symbol watch universe, real patterns and NameBook):
  watch-universe rules directional labels, deduplicated by canonical group,
  **mean 2.4 a session, median 1.5, range 0-9; 5 of 10 sessions below 1.5**,
  the last six averaging 1.17; distinct (ticker, direction) 1.3. Per vendor:
  Finnhub 2.4, Alpaca 0.8, Massive 0.2. Including off-watch: 29.8. Massive's
  watch directional labels: 120.6 a session, neutral share 0.441. Against
  step 0's draft (4.2 deduplicated; 3.7 / 1.2 / 0.2) the narrowed patterns
  label less, by design (silence beats a wrong label). **By the mean the
  gate holds (>= 1.5), so step 6's transitions are not blocked by the letter
  of Q22; by the median it sits exactly on the line.** Which statistic
  governs is the owner's call.
  **Found on the way:** Finnhub stamped Benzinga stories in Eastern wall time
  as UTC, four hours early, which defeated decision 3's cross-vendor dedup
  (07e27fa; linked duplicates in the measurement went 569 -> 1950).
  *Corrected 2026-12-24:* the skew is a constant four hours, not Eastern wall
  time. It did not move to five hours in EST, so from 2026-11-01 the
  correction stored these rows an hour late, or four hours early when its
  future guard fired. The decoder now adds four hours all year, and
  `scripts/repair_benzinga_clock.py` repaired the stored rows that day. *(It,
  `measure_phase3_news.py`, `measure_phase3_rules.py` and
  `probe_phase3_step7.py` were removed on 2026-12-25, their work done; they are
  in git history.)* A second
  constant offset remains: Finnhub "Yahoo" against Massive "The Motley Fool"
  twins sit exactly 20 minutes apart (575 pairs a fortnight, no third vendor
  to say which is right), outside the +/-10 minute window. It does not move
  the watch figure.
  *Amended 2026-11-16:* **the mean-versus-median question is closed**
  (remainder spec, planner resolution P1). Transitions act on the combined
  figure, which gave rules 39 graded labels from one session in run 2, and
  eligibility is now bounded by sessions (Q23b), not by a watch-universe rate
  per session. The 20-minute Motley Fool twins are linked by
  `SYNDICATION_SKEWS` at ingest (`phase3-fixes`, merged in PR #13) and in the
  store by the remainder's re-link (92 links, 2026-11-10), and since Q24b a
  twin group is graded from its earliest stamp.
  *Amended 2026-12-22:* **done.** Every *Done when* is met. The labels and
  the Movers panel landed in the commits above; `SentimentTier` is
  `'rules' | 'vendor'` (`web/src/lib/types.ts`), and no panel on News
  carries a fixture marker. The re-measurement ran, and its condition for
  sending decision 13's second risk back to the owner is a watch-universe
  figure *below* 1.5. Neither statistic is below it: the mean is 2.4 and the
  median 1.5. Which one governs was closed by planner resolution P1 (the
  2026-11-16 note above, and Q23). The owner may still override P1, but
  either answer leaves this step done. *Depends on:* 4.
- *Files:* `corollary/data/news/{rules,vendor,discovery}.py`,
  `corollary/data/providers/massive.py` (insights), migration for
  `sentiment_label`, `GET /api/news/movers`, the *Movers in the news* panel,
  `web/src/lib/{types,mockData}.ts`, `web/src/lib/news.test.ts`,
  `corollary/data/news/__init__.py`.
- *Done when:*
  - **Labels.** The feed carries real labels from both sources, each naming
    its tier, rules taking display precedence, everything else honestly
    `Unclassified`. Rules and Massive label every article in the store, not
    only the watch universe, with decision 21's off-watch attribution. No
    `'llm'` or `'provider'` survives the typecheck.
  - **The panel is real.** It lists off-watch tickers with a flagged rules
    event or a directional Massive label, **only those passing the
    tradeability filter**, each with its reason and articles, ranked
    rules-first. Its marker is off.
  - **The re-measurement.** The rules tier's per-session volume is
    re-measured with the real patterns, on the watch universe and in total.
    If the watch-universe figure alone is below 1.5, decision 13's second risk
    goes back to the owner.

**6. The self-audit and the demotion state.**
- *Status:* **code landed 2026-10-15; ~~"the run" waits on the first real
  Saturday (2026-10-17 at the earliest)~~.** Commits: 4ee9925 the schema
  (migration 0014, provisional under Q22, *final, amended 2026-11-16*:
  `label_outcome`, `audit_run`,
  `sentiment_accuracy`, `sentiment_source_status`, the `sentiment` category,
  the two transition routes and `sentiment_audit_requested`), 8bf9fb1
  session-minute arithmetic, 0df3f8f the pure grader, fde658f accuracy and
  decision 13's transitions, 63a9b7e and 06e92e0 the Saturday 10:00 ET runner,
  b0333b4 and e3797f2 `GET`/`POST /api/settings/sentiment` with the feed and
  Movers reading the stored status, c576d67 and the commit after it the
  Settings readout. **Done-criteria:** Settings, the transitions (every row
  and boundary of decision 13's table, with its audit row and notice) and
  the marker are met in code and test; *the run* is not, until a real
  Saturday run writes its row. Step 5's re-measurement held the Q22 gate on
  its mean (2.4 a session; median 1.5), so the transitions are not held
  back by Q22's letter. **Decisions taken in this step, for the owner:**
  `label_outcome.skip_reason` gained `price_unavailable` and
  `duplicate_copy` beyond decision 12's two, and `label_outcome.scope`
  (watch/discovery) is stored so a later watch-list change cannot rewrite
  an old split; one label is graded per story, ticker and source, so a
  syndicated story is not counted once per vendor; the reference instant is
  `published_at` -- **owner decision 2026-10-22: graded from publication even
  for a story Corollary fetched late, so a source whose story drove a move is
  credited for it** -- falling back to `labeled_at` only when the vendor stamp
  is over 15 minutes after it (an impossible stamp); audit prices are
  dividend- and split-adjusted; a fallback first trade is bounded
  at 30 minutes and SPY is taken at that same instant; an exact-zero excess
  is incorrect; a discovery label is graded on the tradeability verdict
  dated on or before its own session; missing prices wait 7 days (28 for a
  transient fetch failure) before `price_unavailable`; a degraded watch
  universe (positions never or not recently read, seed missing or
  malformed) skips the run; a manual run answers 202 and notifies Discord
  (decision 20), limited to one an hour from the database.
  *Amended 2026-11-16 — the run happened, was voided, and was re-graded:*
  - **Run 2** (2026-11-09 23:02Z, the catch-up for Saturday Nov 7) was the
    first real run. It graded under the reference rule the owner replaced on
    2026-10-22, before that change had merged, and moved rules to `active`
    and Massive to `demoted`. It was **voided** under Q23a on 2026-11-11
    00:59:52Z, with both sources restored to `unaudited`.
  - **"The run" is met by run 3,** the re-grade (2026-11-11, the start-up
    catch-up of the voided slot, trigger `scheduled`). It wrote its run row
    and graded both scopes (watch 1,012, discovery 970, in a live read-only
    count on 2026-11-11), recording the rest
    with their `skip_reason` (138 `discovery_cap`). Both sources stayed
    `unaudited`, below the new five-session floor. *Not checked here:* the
    run's bar-request count against the data bucket.
  - **Run 4** (2026-11-15 03:52Z, a start-up catch-up) moved rules to
    `active` and Massive to `demoted`, under the pre-Q24 rules. A void of runs
    4 and 3 and a re-grade under Q24 is planned (remainder spec, U5).
  *Amended 2026-12-22:* **done.** Every *Done when* is met. Read from the
  live database (opened read-only) and `logs/weekly-audit.log`:
  - **Run 3 no longer stands.** The planned void ran on 2026-11-16: run 4 at
    23:49:53Z, then run 3 at 23:50:04Z (remainder spec, U5). **Run 5**
    (23:50:56Z, trigger `scheduled`) re-graded under Q24 and stands. It
    graded the watch universe (3,797 outcomes) and 250 discovery tickers
    (3,758), and recorded 6,476 with their `skip_reason`.
  - **The data bucket**, not checked above, held on every run. Every
    `audit_run` row has `fetch_aborted` null and no bar faults. Run 5 made
    1,313 bar requests in 12 provider requests.
  - **The Saturday slot itself:** run 9 started at 10:00 ET on 2026-12-12
    (15:00:00Z) and run 10 at 10:00 ET on 2026-12-19, with 8 and 11 provider
    requests, no faults and 250 discovery tickers each. Runs 5 to 10 all
    `succeeded`, and none is voided.
  - Settings, the transitions and the marker were already met in code and
    test (above).
  *Depends on:* 1 (for the two alerts), 5.
- *Carries:* Q5 (excess-return scoring, neutral excluded), Q6 (per source,
  52/66 hysteresis, automatic re-promotion, ≥30 / ≥100 floors), Q7 (no
  backfill) — all decided. Q9 widens what is graded (decision 12: discovery
  labels, capped at 250 tickers a run, counted toward the floors).
- *Files:* `corollary/data/news/audit.py`, `corollary/engine/scheduler.py`,
  migrations for `label_outcome`, `audit_run`, `sentiment_accuracy`,
  `sentiment_source_status`, the `sentiment` audit category and the two
  notification routes, `corollary/api/routes/settings.py`,
  `web/src/pages/Settings.tsx`, `web/src/lib/settings.ts`.
- *Done when:*
  - **The run.** The Saturday job has run once for real and written a run
    row. It graded the watch universe and ≤250 tradeable discovery tickers,
    recorded the rest with their `skip_reason`, and stayed within the data
    bucket without refusing.
  - **Settings** shows each source's status, graded counts per window, its
    watch/discovery split, and how many more labels each needs to become
    eligible.
  - **The transitions.** Every transition in decision 13's table is exercised
    in test with its audit row and notification.
  - **The marker.** The readout's marker is off.
  - **It is not a done-criterion that a score exists** — see *Done when*.

**7. Calendar: earnings, dividends, central banks, economic releases, manual
geopolitical.**
- *Status:* **code landed 2026-10-10; ~~one done-criterion waits on the owner~~.**
  Commits: df39145 probes, e910173 seeds, 17a602e seed-test baselines,
  2298e11 `calendar_event` (migration 0013, provisional under Q22; *amended
  2026-11-16:* final number **0015**, renumbered at merge), 67afd97
  Finnhub earnings and IPOs, 3fe10c1 Alpaca dividends, 48b507c FRED release
  dates, 0eb299f and 2bdbb21 window replacement and row hygiene, e739926 the
  five scheduler jobs, c3aa8eb `GET /api/calendar` and manual CRUD, 9c982df
  the panel.
  **Q15's probe:** Finnhub `/calendar/ipo` answers HTTP 200 on the free key,
  so `ipo` rows land daily. **Dividends:** Alpaca lists announced cash
  dividends ahead of their ex-date (median 13 days, p99 157 over a +365-day
  probe). The endpoint filters on process/payable date, so the job requests
  +180 days and keeps ex-dates within +90.
  **Open:** *"actuals filled after release"* is not met. The spec does not
  say which FRED series and transform is each release's headline figure
  (CPI as level, MoM or YoY; Employment Situation as the `PAYEMS` change or
  `UNRATE`). That is with the owner, so prior and actual are served empty
  with that reason stated.
  *Amended 2026-11-16:* **actuals come through the remainder spec** (Q23c;
  its R6–R8, unit U6, merged in PR #15). Each release's headline is a fixed
  FRED series and transform from `econ_release_series.csv`: CPI as the
  monthly change, Employment Situation as the `PAYEMS` change. The figure is
  the **first print**, computed in `Decimal` from FRED's release-day vintage
  and stored once in `econ_release_value` (migration 0019), never in
  `calendar_event`, whose daily refresh rewrites prior and actual. The open
  item above is closed. Its live done-when checks are recorded under the
  remainder's U6.
  **Seeds to verify by hand:** ECB 2026 is seeded
  only from 2026-10-10, because its calendar no longer lists earlier
  meetings. ECB "14:15 CET" is read as Frankfurt local time. BoE and BoJ rows
  are date-only, shown as the bank's local date. *(Hand verification
  deferred by the owner, Q23d, 2026-11-09.)* *Verified 2026-11-20, at the
  owner's request:* each bank's official calendar page was read against
  `central_banks_2026.csv` and `central_banks_2027.csv`, and **no date
  differs**. ECB, Dec 2026 to Dec 2027: all nine decision days match; the
  2026-10-29 row has left the page because it is past, and the page's own
  sidebar confirms that meeting. BoE: all sixteen match, and both years are
  headed "confirmed dates". BoJ: all sixteen meetings match on both days.
  The ECB calendar page itself states no time. The 14:15 comes from the
  seed's separate `time_source_url`, as its note says.
  *Amended 2026-12-22:* **done 2026-11-17.** The status above left one
  criterion open, actuals filled after release, and it is met: the
  remainder's U6 records every past release in the stored window `filled`
  or stating why not, and the first releases after deploy (Retail Sales,
  Import and Export Prices, then G.17) filled on their day, verified
  2026-11-17 against the live database. A start-up catch-up gap found
  later, a day's earnings or dividends sweep skipped under the launchers,
  is fixed in PR #85 (merged 2026-12-22). It reopens no criterion.
  *Depends on:* 0, 2, 3, all
  done, so it runs in parallel with step 5 under Q22's migration rule.
- *Carries:* Q15 (Finnhub's IPO calendar). **Probe `/calendar/ipo` on this
  project's key first**: its swagger flags are null, and a premium 403 goes
  back to the owner before any of the IPO work is built.
- *Files:* `corollary/data/calendar.py`, `corollary/data/seeds/` (including
  `econ_release_times.csv`), `corollary/api/routes/calendar.py`, migration for
  `calendar_event` (including the `ipo` kind), `corollary/data/providers/finnhub.py`
  (`/calendar/ipo`), a recorded `tests/fixtures/finnhub/` IPO-calendar fixture,
  the calendar panel.
- *Done when:* the next two weeks show real earnings (with sessions), the next
  FOMC with its time, economic releases on FRED's dates at the table's times
  with consensus shown unavailable and actuals filled after release, dividends
  or a stated reason they are absent, and a manual entry round-trips. **And
  (Q15):** the probe's result is recorded; if the endpoint answers on the free
  key, upcoming IPOs — date, symbol, name, exchange, price range, shares,
  status — land daily as `ipo` `calendar_event` rows and show in the panel, and
  a listed IPO reaches Movers only through Q10 and Q12's checks and
  `has_options`, never from the calendar row; if it answers 403, it has gone
  back to the owner.

**8. Composite and Market Pulse.**
- *Status:* not started. *Depends on:* 2, 3, the holdings seed from 4 —
  which has no accepted snapshot until Q17's guard decision lands. Paused by
  Q20.
  *Amended 2026-11-17:* **scoped, not started.** The work is broken into
  units U0–U11 by `2026-11-17-phase-3-step-8-composite.md`, which is blocked
  on two owner questions: Q27 (does it release step 8 from Q20?) and Q28
  (which close the composite describes before FRED posts). The seed
  dependency above is stale: the 2026-06-30 N-PORT snapshot was accepted on
  2026-10-01 (Q17), so the only block is Q20.
  *Amended 2026-11-17, later:* **released.** Q27 lifts Q20 for step 8, with
  U10 first, and Q28 sets the as-of rule. Nothing is blocked on a question.
  *Amended 2026-12-11 (U11):* **built.** U0–U10 are merged (#25–#58), and
  News and Research printed the same live composite side by side on
  2026-12-11. What remains is live evidence, not code: U6's first three
  17:00 put/call rows (Dec 14–16) and U0 item 1's check of the 17:00 read
  against the evening chain. Step 8 reads done when U11 records them.
  `2026-11-17-phase-3-step-8-composite.md` is its record.
  *Amended 2026-12-18 (U11):* **done.** U6 wrote three consecutive 17:00
  put/call rows, for Dec 16, 17 and 18. Dec 14 and 15 were lost to the
  laptop (Modern Standby, then power-offs), not the code, so the three
  moved two sessions later under that spec's rule. U0 item 1 closed on
  Dec 16: the 17:00 row equals the evening chain's read exactly, value and
  member count, so the 17:00 slot holds the whole session. The record is
  `2026-11-17-phase-3-step-8-composite.md` (U6, *Not verified* 1).
- *Files:* `corollary/data/macro/{components,composite}.py`, migration for
  `composite_component_value`, `/api/news/composite`, `/api/markets/pulse`,
  `SentimentGauge`, `web/src/pages/Research.tsx`,
  `web/src/components/ChainOrderTicket.tsx` (decision 16).
- *Done when:* News shows the composite with all seven components, every
  proxy stated, put/call shown forming with its count; Research's Pulse agrees
  with it to the digit; and both Research and the chain ticket read the real
  halt.

**9. Social attention and analyst consensus.**
- *Status:* not started. *Depends on:* 0 (the StockTwits terms read can stop
  the social half), 2, the holdings seed (no accepted snapshot until Q17's
  guard decision lands). Paused by Q20.
  *Amended 2026-12-20:* **released 2026-12-20 (Q30), not started.** The
  work is broken into units U0–U12 by
  `2026-12-20-phase-3-step-9-social-consensus.md`. Q30 released it from
  Q20 in full, social units first. Q31 and Q32 were answered the same day
  (see *Owner decisions* above): every StockTwits message is counted at
  all hours into 30-minute buckets, the headline velocity stays regular
  hours, and an overnight figure with its own baseline sits beside it.
  Q33 moves the weekday launcher's start to 07:00 ET (U12, which runs
  first). The seed dependency above is stale: the 2026-06-30 N-PORT
  snapshot was accepted on 2026-10-01 (Q17), and the weekly
  `spdr_holdings` job keeps it current, so the only block was Q20, now
  lifted.
  The StockTwits terms read is done (step 0, 2026-09-24). That spec amends
  decision 10 on evidence probed for it and on Q31: `since` returns the 30
  messages after the cursor, so the walk is contiguous, and `truncated`
  becomes `complete`/`counting`/`incomplete`, derived from coverage. It
  also corrects the label shape in *Constraints*
  (`entities.sentiment.basic`).
- *Files:* `corollary/data/providers/stocktwits.py`,
  `corollary/data/news/social.py`, `corollary/data/providers/finnhub.py`,
  migrations, `/api/news/{social,consensus}`, the two panels,
  `web/src/lib/types.ts` (`SectorConsensus`).
- *Done when:* both panels are real, the baseline says how many sessions it
  has, consensus shows both as-of dates, and both markers are off.

**10. Doc amendments.** Last, so they describe what was built.
- *Status:* not started. *Depends on:* 1–9.
  *Amended 2026-12-11:* **step 8's share is already applied**, by its own
  U11: PRD §8.3's composite bullet and §8.5's Market Pulse, the four
  composite rows of *Feeds and budgets* above (as dated notes), CLAUDE.md's
  `data/macro/` layout entry, and the Research/`isHalted` carried item
  (with U10, 2026-11-17). Step 10 does not re-apply them.
  *Amended 2026-12-22:* **scoped, not released.** The work is broken into
  units U0–U7 by `2026-12-22-phase-3-step-10-doc-amendments.md`, which
  checks each item below against the tree. 6 are already applied, 3 are
  step 9's (confirmed, never re-applied), 28 can be applied now, 1 waits on
  step 9, and 1 is struck. That spec adds six items the list missed. U0–U5
  describe merged code and can run while step 9 finishes. U6 and U7 wait
  on step 9's U11. It is blocked on Q34 (release, which is also the owner's
  go-ahead for its CLAUDE.md text), with one clause blocked on Q35.
  *Amended 2026-12-22, later:* **released (Q34), held, not started.** No
  unit starts until step 9 is done or the owner says to start. Q35 is (a).
  *Amended 2026-12-23:* **in progress (U0).** The owner said to start
  U0–U5 on 2026-12-23 (*"run an corollary orchestrator to run the
  development of units U0-U5 for step 10 over night. do not stop until all
  features are done. use all usage if necessary. list any questions at the
  end of your output."*), which lifts the hold for those units only. U6 and
  U7 still wait on step 9's U11. U0 marked the list below: notes on two of
  the six items already applied (the §8.3 no-consensus item and §10's two
  sentiment rows; the other four already named where), step 9's three, and
  the struck `.env.example` item.
- *Files:* `PRD.md`, `CLAUDE.md`, this file.
- *Done when:* every item under *Doc amendments* is applied or struck with a
  reason.

**Can start now, in parallel:** 0, 1, 2. Then 3 and 4; 5 after 4; 6 after 1 and
5; 7, 8 and 9 once 0 and 2 are in.

---

## Done when

*You open it at 08:00 and learn something true about the day ahead, and the
system tells you whether its own sentiment is worth reading yet — or, on day
one, exactly how far it is from being able to say.*

Concretely, on a trading-day morning against the live paper account:

1. The calendar shows today's and this week's scheduled events — earnings
   with their session, central-bank decisions with their time, economic
   releases at their scheduled time with consensus shown unavailable, dividends
   or a stated absence — and nothing on it is a placeholder time.
2. The feed shows overnight headlines on your names, labelled by rules or
   Massive where either has something to say, and honestly `Unclassified`
   everywhere else — which will be most rows.
3. The composite prints as of yesterday's close with every component's
   source, proxy and forming status stated, and Research's Pulse agrees with it.
4. Settings shows the self-audit's last run and, per source, its status, its
   graded counts per window and how many more it needs to be eligible — plus an
   accuracy figure once one exists.
5. No panel on News, Pulse or the accuracy readout carries a fixture marker
   unless it is still a fixture.
6. A forced halt reaches the bell and Discord.
7. **The News page surfaces off-watch-list movers with their reason** (Q9,
   decision 21). Overnight and this morning's names outside the watch list
   carry a high-signal rules event or a directional Massive label, and appear
   only if they have standard listed options, ≥1M shares of SIP average volume
   and a ≥$5 close. Each row names why it is there and links its articles. One
   click watches a name, and the audit log and Discord both record it. Nothing
   joins the watch list on its own, and nothing on the panel is an input to
   anything.

**On day one, *"self-audit job running"* means the job runs on schedule and
Settings shows n and eligibility — not a score.** The audit starts empty (Q7),
and a label is gradable a trading day after publication at the earliest.

**How long until it can act — measured by step 0, 2026-09-24.** Trailing 28
calendar days holds ~19–20 sessions, and every graded label is graded in both
windows, so the binding count is directional labels per session per source.
Measured from history over the **ten completed sessions 2026-09-10 → 2026-09-23**.
An article counts toward the first session whose close is at or after its
publication, with session boundaries taken from `calendars.py`. The watch
universe was **66 tickers**: the 26 Markets names ∪ a **hand-written
approximation** of decision 6's sector-leader seed, which does not exist until
step 4. Open-position underlyings were omitted, and `MARKET` contributed
nothing, since no vendor tags it and the draft patterns are company events.

| Source | Measured directional labels / session on the watch universe | First run eligible to demote (≥30 in each window, trailing 28 days) | First possible re-promotion after a demotion (≥100 since) |
|---|---|---|---|
| Massive (vendor insights) | **71.4** mean (37–132). **Neutral share 47.1%** (63.6 neutral per session), and `mixed` is excluded. Directional labels skew **88% positive** (627 : 87). | Even the slowest session clears 30, so it is eligible at the **first Saturday audit** after launch that has one full session's 1d windows matured | ~2 sessions (at most 3 on the slowest days) → the **first Saturday audit after the demotion** |
| Rules — **draft-pattern estimate**, credited only where the headline names the ticker, deduplicated across vendors by normalised headline | **4.2** mean (1–7). Counted as distinct (session, ticker, direction) events, **2.9** (1–4). A hand read of the matches put precision at ~85–90%, i.e. ~3.6 true labels | ~7–11 sessions → the **second or third Saturday** after launch (~1.5–2.5 weeks). ~82 labels in a trailing 28 days, well clear of 30 | ~24–35 sessions → **~5–7 weeks** after the demotion |
| Rules — **draft-pattern estimate**, credited to every vendor-tagged ticker (upper bound) | 8.4 (article, ticker) pairs, 7.0 articles (4–14) | ~4 sessions → the **first or second Saturday** | ~12 sessions → **~2.5 weeks** |

These figures were measured on 2026-09-24 by `scripts/probe_phase3.py labels
--sessions 10`. The raw output behind them was not retained; re-running that
command reproduces the measurement, and step 5 re-measures anyway.

**Against decision 13's second risk (1.5 directional labels per session): the
rules estimate is above it**, under both attributions, and above it on nine of
the ten sessions under the strict one (the minimum was 1, on 2026-09-17).
**That depends on ingesting Finnhub `/company-news` for the watch universe.**
Per vendor, the strict estimate is Finnhub 3.7, Alpaca 1.2 and Massive's own
headlines 0.2. An Alpaca-only rules tier would sit **below 1.5**. **Owner
decision Q9 settles the configuration:** company news covers the whole watch
universe (decision 21), which is what was measured, so the risk is **not
triggered as measured**. The rules figures are an estimate from draft regexes
in `scripts/probe_phase3.py`, not step 5's patterns, and **step 5 must
re-measure** them.

**What discovery labels do to this table** (decision 12: they count toward the
floors and are graded identically). The table above counts watch-universe
labels only, so every figure in it is a floor. Discovery labels can only move
eligibility earlier.

- **Massive** changes nothing that matters. It is already eligible at the
  first Saturday audit. Market-wide it produces ~400 directional labels a
  session against ~71 on the watch universe, so its ≥100 re-promotion floor is
  reached within one session of a demotion.
- **The rules tier** is where it shows. Its market-wide volume is unmeasured,
  because step 0 applied the draft patterns to watch-universe tickers only.
  With the discovery tier's per-article attribution it will plausibly clear 30
  graded labels in each window within the first week. That would move the
  **first eligible demotion check from the second or third Saturday to the
  first**, and re-promotion after a demotion from ~5–7 weeks to plausibly 2–3.
  **Step 5's re-measurement replaces these estimates**, reported separately
  for the watch universe and in total.
- **The caveat.** The ≤250-ticker audit cap bounds how many discovery labels
  are graded a week. At ~400 Massive directional labels a session, the cap
  binds for Massive and not for rules.
- **What it costs.** A source's combined accuracy is then mostly off-watch
  names. Settings shows the split for exactly that reason.

The social baseline needs 30 sessions and the put/call component 60. *"Self-audit
producing a figure that can act"* is a later, dated event per source, and
Settings says when it happened.

---

## Out of scope

No order path of any kind: no `submit_order`, no `RiskManager.approve()`, no
`BrokerExecution`. **No consumer of sentiment, the composite, social attention
or consensus as an input** — the scanner is Phase 4, and so are its obligations
under decision 13 (read the flag once per scan; decide the `unaudited` case).
**No LLM sentiment tier and no Anthropic call of any kind** (owner decision Q1;
decision 18 records the design for Phase 4). No Research chat model: the chat
stays a scripted shell until Phase 4 (§8.5). No manual re-promotion or
demotion control (Q6). No label backfill (Q7). No Algo Trader Plus, no
plan-dependent cadence changes (Phase 2 decision 20). No put/call backfill from
historical option bars — Phase 5's Parquet download is where that becomes cheap.
No Alpha Vantage, Marketaux, Reddit or X (PRD §7). No change to the three
*"Submits to the risk manager"* surfaces (Phase 6). No purchase of Finnhub
premium.

From Q9 (decision 21):

- **No web scraping of publisher sites.** The market-wide sweep is the vendor
  firehoses, and a missing source is a vendor decision. No Benzinga Pro or
  Marketaux purchase.
- **No automatic promotion to the watch list.** Watching is one manual,
  audit-logged click, capped at 34 manual watches (Q13).
- **No discovery candidate is a trade trigger or a scanner input** in Phase 3,
  and none becomes one in Phase 4 without Phase 4 deciding it.
- **Nothing extra for candidates:** no price-move column on the movers panel,
  no StockTwits polling or analyst consensus for candidates or manual watches,
  and no Finnhub `/company-news` beyond the watch universe.
- **No `VACUUM` job.**
