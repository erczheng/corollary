# Corollary — Product Requirements

**Version:** 0.1
**Owner:** Eric
**Status:** Living document — Phases 1 and 2 complete, Phase 3 in progress (see §11)
**Last updated:** 2026-12-22

---

## 1. What this is

Corollary is a single-user equity options trading terminal. It runs locally, opens every morning before the bell, and stays open during the trading day. It does four jobs:

1. Shows what happened overnight and what's scheduled today.
2. Surfaces trade candidates generated from testable rules.
3. Executes and manages those trades — automatically or on click.
4. Records everything so the strategies can be measured and improved.

It is built for one person. There is no multi-tenancy, no sharing, no user accounts.

### Non-goals

- Not a product. No other users, ever.
- Not a general-purpose broker UI. Alpaca's own dashboard remains the fallback for anything Corollary doesn't cover.
- Not a fund-transfer tool. Deposits and withdrawals link out to Alpaca.
- Not a stock trading app. Equity options are the instrument; equities appear only as underlyings and context.

### The one-sentence test

If a feature does not help decide a trade, place a trade, manage a trade, or measure a trade, it does not belong in v1.

---

## 2. Operating model

**Runtime.** A persistent Python service (the engine) runs while the laptop is on. The web UI is a thin client over REST + WebSocket. The engine does not depend on a browser being open. Target deployment is local (`127.0.0.1`); a Raspberry Pi is a later possibility and nothing in the design should preclude it.

**Modes.** Two independent switches, living with the rest of the Dashboard controls (§8.1):

| Switch | Values | Meaning |
|---|---|---|
| Account | Paper / Cash | Which Alpaca account keys are in use |
| Execution | Manual / Auto | Whether the engine may place orders unattended |

Paper is the default on every cold start. Switching to Cash requires an explicit confirm dialog that names the account and its balance.

These sat in the persistent app header through early Phase 1 and were moved to the Dashboard deliberately. That left no on-screen indication of the live account on Activity, News, Markets, Research, Account, or Settings. It was acceptable while nothing off the Dashboard rendered account-scoped money, and it stopped being acceptable when Activity started showing per-account positions and P&L.

Two things resolve it, and they do different jobs:

- **A read-only account badge in the header**, on every page — a pill reading Paper or Cash, not a switch. Cash takes `caution`, since real money in play is a reason to read carefully rather than a failure; Paper recedes into `neutral`. This answers "whose money am I looking at" in the same place everywhere.
- **The Paper/Cash switch itself appears on any page whose entire contents are account-scoped.** That is the Dashboard, Activity, and Account. On all three, the toggle sits on the page title line, because it governs everything below it — sending someone to another page to change the scope of the page they're reading is a detour, not a safeguard.

The safeguard was never the switch's location. Cash is entered through the confirm dialog above no matter where the toggle is rendered, it never survives a restart, and every cold start comes up in Paper. That confirm names **buying power first, then cash** — a cash account has no margin and so can spend less than its balance, and quoting cash alone in the dialog that precedes real trading would overstate what can actually be deployed. The difference is stated rather than left to be noticed, and stated without being attributed: see §8.6 on why its cause is not available. Pages that only *display* account context and don't scope their whole contents to it (News, Markets, Research, Settings) get the badge and no switch.

The rule is what decides this, not the list. Account was added to the first group when the page was built: every figure on it — cash, buying power, options buying power, its transfer ledger — belongs to exactly one account, which makes it the most completely account-scoped page in the app. Settings stays in the second group: it displays the badge and scopes nothing to it, apart from the equity figure a risk-limit confirm quotes.

**Controls.** Two distinct actions, never merged:

- **Halt** — stop opening new positions. Existing positions keep their managed exits.
- **Flatten** — close every open position now, then halt.

**Dead-man's switch.** If the engine loses its Alpaca connection, or the risk manager stops heartbeating for 90 seconds, the engine halts itself and fires a critical notification. Recovery requires an explicit resume.

---

## 3. Architecture

```
┌─────────────────────────────────────────────────────────┐
│  React + Vite frontend  (browser, localhost)             │
└──────────────┬──────────────────────┬───────────────────┘
               │ REST                 │ WebSocket
┌──────────────▼──────────────────────▼───────────────────┐
│  FastAPI                                                 │
│  ├── read endpoints (portfolio, positions, news, chains) │
│  ├── command endpoints (halt, flatten, execute, promote)  │
│  └── WS fan-out (quotes, fills, alerts)                  │
└──────────────┬───────────────────────────────────────────┘
               │
┌──────────────▼───────────────────────────────────────────┐
│  Engine (long-running process)                            │
│  ├── Scheduler        pre-market build, refresh, EOD roll │
│  ├── Scanner          deterministic candidate generation  │
│  ├── LLM layer        enrichment + origination (gated)    │
│  ├── Strategy runtime rule evaluation                     │
│  ├── Risk manager     the only path to an order           │
│  └── Execution        BrokerInterface → AlpacaBroker      │
└──────────────┬───────────────────────────────────────────┘
               │
┌──────────────▼───────────────────────────────────────────┐
│  Data layer                                               │
│  ├── SQLite      state, trades, strategies, recs, alerts  │
│  ├── Parquet     historical bars for backtesting          │
│  └── Providers   MarketDataProvider (Alpaca), news, macro │
└───────────────────────────────────────────────────────────┘

  Backtest worker — separate process, SimBroker only,
  no live credentials in its environment, queue concurrency 1
```

**Non-negotiable boundaries:**

- Every order passes through the risk manager. There is no other code path to `submit_order`.
- The backtest worker cannot instantiate `AlpacaBroker` — its environment has no live keys.
- MCP servers are never in the order path or the data pipeline. They exist for the Research chat tab and for Claude Code during development.

---

## 4. Risk management

These are account-level ceilings. Strategies set their own limits **within** them; a strategy can be more conservative, never less.

| Limit | Value | Behavior on breach |
|---|---|---|
| Max risk per trade | 7% of equity | Order rejected |
| Max daily loss | 20% of starting-day equity | Auto-halt, critical alert |
| Max concurrent positions | 8 | New entries rejected |
| Max exposure per underlying | 25% of equity | Order rejected |
| Max net directional exposure | 40% of equity | Order rejected |

All five are editable in Settings. Every change writes to an audit log with timestamp and previous value — when a bad month happens, you need to know whether a limit moved first.

**Order rejections are logged with the triggering rule**, surfaced in Activity, and never silently swallowed.

**Sizing.** Risk per trade is defined as maximum loss at expiry for defined-risk structures, and as premium paid for long options. For undefined-risk structures the engine computes a stress loss at ±2σ of the underlying's 20-day realized vol and sizes against that.

---

## 5. Strategies

### 5.1 Representation

A strategy is a **versioned declarative document** (YAML) validated against a JSON Schema. It may call named indicator functions from a whitelist. It may not contain executable code.

```yaml
name: spx_mean_reversion
version: 4
universe:
  symbols: [SPY, QQQ, IWM]
  min_avg_volume: 5_000_000
entry:
  all:
    - rsi(14, "1d") < 30
    - close < sma(20, "1d")
    - vix() > 15
contract_selection:
  type: put_credit_spread
  short_delta: 0.30
  width: 5
  dte: {min: 7, max: 21}
  min_open_interest: 500
  max_spread_pct: 8
sizing:
  risk_per_trade_pct: 2.0
exits:
  profit_target_pct: 50
  stop_loss_pct: 200
  time_stop_dte: 2
guardrails:
  max_concurrent: 3
  skip_if_earnings_within_days: 3
```

Adding a new primitive to the whitelist is a deliberate code change by the developer. The LLM proposes rules; it never extends the vocabulary.

### 5.2 Lifecycle

```
draft → backtest → paper → active → retired
```

Only one strategy is `active` at a time in v1. The intent/arbiter layer is built from the start so multi-strategy is a config change later.

### 5.3 Promotion gate

**Backtest, walk-forward:**

- In-sample: Feb 2024 → T−6mo. Requires **≥200 closed trades**.
- Out-of-sample: T−6mo → today. Requires **≥50 closed trades**.

**Paper:** 50 closed trades.

**Auto-approval requires all three, measured on the paper period:**

- Win rate ≥ 65%
- Profit factor ≥ 1.4
- Max drawdown ≤ 25%

Anything that misses can still be promoted manually. Anything that passes can still be rejected manually. The gate automates the obvious cases; it does not remove the decision.

**Backtest honesty requirements:**

- Alpaca historical options data begins **February 2024** — a vendor limit, not a fact about the world. OPRA history reaches further back and other vendors sell it.
- **Coverage is bars only, in practice.** There is no historical options quotes endpoint at all; quotes are latest-only via snapshot and chain. Trades exist but reach back **7 days**. Anything older than a week is bars and nothing else, so a Feb 2024 → today download yields bars alone.
- This means the spread model cannot be validated against real prints beyond a rolling 7-day window. Every backtest fill price is an estimate, never a measurement, and the UI must say so.
- The backtester therefore uses an **explicit, configurable spread model**, displayed alongside every result. Default: fill at mid ± half the modeled spread, where the spread is estimated from contract moneyness, DTE, and underlying liquidity.
- Every backtest result displays: trade count, win rate, profit factor, max drawdown, average hold time, **and the spread assumption used**.
- Commission and fees are modeled, not ignored.
- No look-ahead: indicators may only reference bars that had closed at decision time.

### 5.4 Editor

Strategies are edited in the Research tab. Hovering a strategy shows its backtest and live statistics side by side, always labeled distinctly — backtested performance and realized performance are never displayed as the same number.

---

## 6. Recommendation engine

### 6.1 Pipeline

```
Scanner (deterministic)
   ↓ candidates
LLM enrichment
   ↓ annotated candidates + LLM-originated ideas
Classifier → setup taxonomy
   ↓
Risk manager
   ↓
Recommended Trades
```

**The scanner** produces candidates from the active strategy's rules plus a standing library of setup classes. It is reproducible: same inputs, same output.

**The LLM layer** may do three things:

1. **Annotate** — add qualitative context (catalysts, filings, news) to a scanner candidate.
2. **Veto** — suppress a candidate, with a logged reason.
3. **Originate** — propose a trade the scanner did not find.

### 6.2 Origination gate

An LLM-originated trade is classified against the setup taxonomy:

- **Maps to a known setup** → normal sizing; confidence = that setup's historical base rate.
- **No match** → capped at **⅓ normal size**, labeled `unvalidated` in the UI, and drawn from a separate daily budget of **max 2 trades / 5% of equity aggregate**.

All account-level risk limits apply identically. Origin never buys an exemption.

### 6.3 Confidence

Confidence is the **backtested hit rate for the setup class**, not a model's self-report. The LLM's qualitative read is a separate displayed field. Where no base rate exists, confidence displays as `—` rather than a number.

### 6.4 Attribution logging

Every recommendation records: scanner output, LLM action (annotate/veto/originate) with reason, final decision, and eventual outcome. LLM-originated trades are tracked in their own P&L bucket. After ~50 of them the standalone contribution is measurable, and a single flag disables origination.

### 6.5 Schedule

- **08:00 ET** — pre-market build.
- **Every 15 min during RTH** — refresh.
- **Manual** — refresh button, rate-limited to one call per 60s.

Recommendations expire at market close and are archived, not deleted.

---

## 7. Data sources

| Purpose | Source | Notes |
|---|---|---|
| Execution + account | **Alpaca** | Level 3 options approval; paper and live |
| Real-time equities + options | **Alpaca Basic** (free), upgrading at Phase 4 | Equities: IEX for live, SIP free for historical >15 min. Options `indicative` feed. 200 req/min. **Two websocket budgets, not one: 30 equity symbols and 200 option quotes.** |
| Historical options | **Alpaca** | From Feb 2024; bars only beyond 7 days (see §5.3) |
| News | **Alpaca news feed** + **Finnhub** + **Massive** | Ticker-tagged. **Amended 2026-12-23 (Phase 3, decision 21, Q9):** two tiers into one store. *Watch tier:* Finnhub `/company-news`, one symbol per request, for the watch universe: the Markets names, open-position underlyings, the sector leaders and manual watches. *Discovery tier:* Alpaca news untickered (all Benzinga), Finnhub market news, and Massive news untickered. Every article is ticker-tagged and deduplicated across vendors, with each copy's provenance kept. The market-wide sweep is the vendors' own feeds. Nothing scrapes a publisher's site, and a source the feeds miss is a vendor decision (Benzinga Pro, or Marketaux, already deferred below). |
| News sentiment | **Rules** + **Massive** (vendor); LLM tier from Phase 4 | See §9. **Neither Alpaca nor Finnhub ships a score** — probed 2026-09-11, provider tier removed. **Amended 2026-12-23 (Phase 3, decisions 4, 17, 18):** Massive's per-ticker `insights[]` label is the vendor tier, on the free key. The LLM tier is Phase 4's. |
| Economic + earnings calendar | **Finnhub** (earnings, IPOs) · **FRED** (economic releases) | Earnings: Finnhub's EPS estimate and actual. Economic releases: **amended 2026-11-16** — dates from FRED's release calendar (Finnhub's economic calendar is premium, Q3); `actual` and `prior` are the first print computed from FRED's release-day vintage and never revised (§8.3); consensus not available. Supersedes *"Finnhub: consensus, prior, actual"* for economic releases. Release **times** come from a hand-kept per-release table (`econ_release_times.csv`), since FRED publishes dates, not times. |
| Dividends | **Alpaca** corporate actions | Added 2026-12-23 (Phase 3, decision 7): announced cash dividends by ex-date, up to 90 days ahead, date-only. Finnhub's dividends endpoints are premium |
| Central bank dates | **Official sources**, seeded annually | Fed/ECB/BoE/BoJ publish years ahead |
| Geopolitical events | **Manual entry** | No clean API; editorial control preferred |
| Analyst consensus | **Finnhub** `recommendation-trends` | Monthly granularity. Sector leaders = top holding of each SPDR sector ETF (XLK, XLV, XLF, XLY, XLC, XLI, XLP, XLE, XLU, XLRE, XLB). Alpha Vantage benched as documented fallback — not built in v1 |
| Social attention | **StockTwits public API** | Keyless, 200 req/hr per IP |
| Macro series | **FRED** | Free API key |
| Market sentiment composite | **Computed in-house** | See §8.3. Inputs: Alpaca SIP daily bars (SPY, TLT, the SPDR seed's names), SPY's option chain snapshot, and FRED `VIXCLS` and `BAMLH0A0HYM2` |

**Finnhub's free key, checked 2026-09-23 and 2026-09-24 (Phase 3 design).** Finnhub's own OpenAPI document flags as premium the economic calendar, ETF holdings, both dividends endpoints, index constituents and `/news-sentiment`. The economic calendar, ETF holdings and both dividends endpoints answered this project's key with a JSON 403 on 2026-09-24, and `/news-sentiment` answered a 502 on 2026-09-11 (§9). Index constituents is known from the flag alone. The free key carries what Phase 3 uses: company and market news, the earnings and IPO calendars, recommendation trends and company profiles.

**Provider abstraction is mandatory.** All market data flows through a `MarketDataProvider` interface. Swapping Alpaca for ThetaData or Polygon must be a config change, not a refactor.

**Plan upgrade trigger.** Basic carries Phases 1–3: the shell, most read-only views, and all backtesting, since everything older than 15 minutes is available on every feed. **Algo Trader Plus ($99/mo)** becomes necessary at **Phase 4** — pulled forward from Phase 6 on 2026-09-14; the reasoning is decision 19 of the Phase 2 design spec, not restated here. Subscribe then, not before.

**Stream budget.** Basic carries **two** websocket budgets, not one shared pool of thirty: **30 equity symbols** and **200 option quotes**. Every option contract is its own symbol, so the 200 is the budget a position stream spends and the 30 is spent only on underlyings. The live stream is scoped to open positions plus recommended trades; Markets-page chains and scanner universe scans run on polled snapshots. Algo Trader Plus lifts the equity stream to unlimited and the option stream to **1000 quotes** — a higher ceiling, not the absence of one. The polled path should remain the default regardless, so the app degrades gracefully rather than depending on the subscription.

**Dropped from v1:** Reddit (registration gated, ToS-gray third-party access), X/Twitter (cost), LSEG StarMine (institutional-only licensing).

**Deferred, not dropped:** Databento (OPRA historical — the answer if the §5.3 spread model proves too coarse, since Alpaca supplies no historical quotes), Polygon.io (second `MarketDataProvider` implementation, if one is ever needed to prove the abstraction holds), Marketaux (news sentiment supplement).

---

## 8. Pages

### 8.1 Dashboard

The morning page. Answers "what is my state and what should I look at."

- **Header stats:** total balance, 24h volume, strategy win rate (live, validated trades only — excludes LLM-originated `unvalidated` trades, which live in Research).
- **Controls:** account toggle (Paper/Cash), execution toggle (Manual/Auto), strategy dropdown, Halt, Flatten.
- **Performance chart:** portfolio value over time. Ranges 1D / 1W / 1M / 3M / YTD / 1Y / All. **The series is Alpaca's own, from `/v2/account/portfolio/history`, with t₀ — the first time Corollary ran — marked on it.** Amended 2026-09-10: reading the broker's record is not reconstruction, since nothing is simulated and §8.6's principle is that Alpaca is the source of truth. The t₀ marker preserves what *"no pre-Corollary reconstruction"* was actually protecting — this chart sits beside a strategy win rate, and it must not claim credit for trading done by hand before the engine existed. Ranges extending before the account's own history render only the available window and label the start date. Optional benchmark overlay (SPY) in `accent`.
- **Recommended Trades:** scrollable, refresh button, confidence per row, `unvalidated` badge where applicable. "View all" → Research.
- **Recent Executions:** scrollable table, filter, export CSV. "View all" → Activity.

### 8.2 Activity

Scoped to the account whose keys are in use. Paper and Cash are separate books, and the page shows one of them at a time — never a merged view. The Paper/Cash toggle sits on the page title line, since every section below it is account-scoped; the header badge names the account too, as it does everywhere (§3).

- **Header stats:** average win ($ and %), average loss ($ and %), lifetime P&L — three cards in a row, the same treatment the Dashboard gives its header stats. Realized trades only — deposits and withdrawals are money moved, not money made, and are excluded. An average over zero trades renders as an em dash, never as $0.00.
  - **Corollary keeps a realized-P&L ledger, and these three figures come from it.** Amended 2026-09-10: Alpaca returns no realized P&L on any endpoint — there is no P&L field on any activity and no `position_intent` on a fill — so these are Corollary's own arithmetic over the broker's raw record, not a figure read off it. Closing fills are matched against opening fills FIFO per contract symbol, `Decimal` throughout. This is the one place the terminal computes money rather than displaying it, which is why it is the most heavily tested arithmetic in the codebase.
  - **Expiry, exercise and assignment are closing states of that ledger, not absences from it.** A contract that expires worthless is a realized loss of the full premium on a long and the full credit kept on a short; an exercise or an assignment closes at the strike. Alpaca reports each as its own activity type (`OPEXP`, `OPEXC`, `OPASN`) carrying **no price** — the money sits on a paired trade row — so a position that leaves the book without a closing order still has to arrive in these three cards, and arrive correct.
  - The cards still cannot disagree with the rows beneath them, because both read the same matched trades. What changed is where those trades live.
- **Open Positions:** symbol, **days to expiry**, last price (the *contract's*, not the underlying's), cost basis, current value, quantity, unrealized P&L.
  - The column reads `Expired`, `Today`, or a day count, and the fixtures carry one of each — a render path with no fixture behind it is a state nobody can see. An expired contract stays in the book until settlement clears it, and those are exactly the hours you want the row saying so.
  - DTE is flagged in `caution` — never `error`, since running out of time is a deadline rather than a system failure — once the position is inside its strategy's own `time_stop_dte` (§5.1), or inside a week if it's detached. Expiry is the most time-sensitive fact about an option and previously lived only inside the contract string, where nothing could count it down. Each row **expands in place** into a chart and an order ticket; one row at a time, nothing modal, so the rest of the book and the live account stay on screen while you size a trade.
  - **Chart:** *Value since entry* with cost basis as a reference line, so unrealized P&L is the gap; *Payoff at expiry*, computed from strikes and premium, with max profit, max loss and breakevens spelled out; or *Underlying* — the stock behind the option, with yesterday's close and every strike marked, and its price, daily change and previous close stated as text beneath.
  - The underlying's price and its day also appear on the expanded row without opening the chart. The Last column is the *contract's* mark, which is what you close at, so the stock's own move — the thing that actually moved the position — has nowhere else to appear.
  - Underlying quotes are keyed by symbol, not carried per position. Two positions can share an underlying, and a per-position copy would let one stock show two prices on one page.
  - **Ticket:** Close, Add, and Attach/Edit exit. Order types are derived from the position — Market/Limit/Stop/Stop-Limit on a single leg, **Limit only** on a multi-leg, which the ticket says rather than silently offering less. Time-in-force is Day or GTC, the only two an option order takes.
  - The ticket states the expiry in its confirm, and warns when a **GTC order is written on a contract that expires before "canceled" ever arrives** — good-til-canceled is the one phrase on the ticket that reads like a promise, and on a contract days out it is a short one.
  - Enter opens the confirm rather than placing the order: one keystroke should not be able to close a position. Escape collapses the row, and dismissing the ⋯ menu returns focus to the button that opened it.
  - The ticket always names the resolved side. **Adding to a short is a sell to open**, so the control is "Add to position" and the ticket reads `Sell to open (STO)` — a button reading Buy would name the opposite of the order it places.
  - **Close is the order button**, not a fast market sell: it opens the ticket with market preselected, one confirm short of submitting. Closing one position never halts the engine — the same distinction §2 draws between Halt and Flatten.
  - An attached exit is an OCO: a take-profit limit paired with a stop or stop-limit. Attaching one **detaches the position from its strategy**, because two exit regimes on one position double-close when a cancel races a fill. A position carries at most one closing order, and editing replaces it in place rather than cancelling and re-submitting.
  - The row states who is responsible for closing the position, and *where an attached exit is held* — at the broker, where it fires whether or not Corollary is running, or by Corollary, where it does not exist while the engine is down.
- **Working Orders:** orders that are placed and haven't filled — time placed, asset, side, type, price, quantity, and **Cancel** per row. A market order fills immediately and never appears here; a limit, stop or stop-limit works until it fills or is cancelled. Cancelling flips that order's `pending` row in the ledger to `canceled` rather than appending a second row: the order had one life and the feed shows it once.
  - **A multi-leg position can only be closed by working an order**, since Alpaca accepts nothing but limit orders on a spread. The book therefore cannot be emptied from this page — Flatten, on the Dashboard, is the only immediate exit for a spread.
  - Attached exits are deliberately **not** listed here. They live on their position, which is where they are edited and cancelled, and duplicating them into a second list would give one thing two homes that could disagree.
- **Recent Activity:** trades, deposits, withdrawals. **Time, Asset, Action, P&L, Price, Qty, Status.** Searchable by symbol or contract and filterable by status — the two combine rather than replacing each other — and paginated. "Everything I did in AAPL" is the question a fifty-row ledger raises and a status filter cannot answer. The Dashboard shows a recent window of the same feed in a narrower summary layout — Time, Asset/Action, Qty, Price, P&L, with the status on hover because a half-width panel has no room for the column. Both render from one component, so the cell logic can't diverge; only the column set does.
  - P&L percent stays off screen in both. It's in the CSV export, which is what you reconcile against the broker with.
- Rejected orders appear here with their rejection reason **as visible text**, not as a tooltip. This is the page of record for rejections (§4); a reason reachable only by hovering doesn't exist on a screenshot, on a touch device, or to a keyboard.
- **The page is live, not refreshed.** Prices stream while it is open and the header reports the time of the last one. **Contract *and* underlying both move** — a page that streams one while the other sits frozen is only half live, and the payoff chart's "now" marker would never budge.
  - The status pill goes **stale** after 15s without a price. A badge reading "Live" beside a timestamp that stopped moving is a status indicator lying about the one thing it is for. Note the Phase 2 split: going stale is a *display* concern, while going disconnected is an *engine* one — §2's dead-man's switch halts and requires an explicit human resume, and the two must never be collapsed into "it'll come back on its own". There is no Refresh button: the question a positions screen has to answer is "are these numbers current", and prices arriving on their own answer it continuously where a button answers it once. The stream is scoped to the open positions of the account whose keys are loaded — one contract per position, well inside the 200-quote option budget §7 describes on the Basic plan — the equity stream's 30 is a separate budget and is spent on underlyings.
  - Because prices move, **working orders fill and attached exits trigger**. Without that both features are decorative: an order rests forever and an exit never fires.
- **Loading and empty states are designed, not blank.** Loading is a real condition rather than a timer — until the first price arrives there is nothing current to show, which is the state Phase 2 is in while the opening snapshot is in flight. Skeletons cover it, because a stream that hasn't connected and an account with nothing in it mean very different things at 9:31am and a blank panel cannot tell them apart. Empty states say what would appear there and where to go instead — an empty Working Orders list points at the position rows where exits live, rather than implying you have no exits.
- **Detaching is reversible.** A position records the strategy that *opened* it, separately from the one currently managing it, so reattaching returns it to the exit rules it was opened under rather than to whichever strategy happens to be active now.

**Deferred, and deliberately:** rolling a position (Alpaca rejects a roll of a short spread as an uncovered multi-leg leg), trailing stops (absent from the options order-type matrix), and greeks or IV in the ticket.

### 8.3 News

- **Live feed:** each item carries a ticker (or `MARKET`), a sentiment label, and a publisher. Filterable by sector, publisher, sentiment. Sortable by time. Historical lookback supported.
  - **Amended 2026-12-23 (Phase 3, decision 21).** The feed opens on the **watch list**, meaning the watch universe plus `MARKET`, with an **Everything** scope beside it. An item no source labelled reads `Unclassified` (§9), and that is most rows.
- **Movers in the news** (added 2026-12-23, Phase 3 decision 21, Q9–Q13). Off-watch-list tickers carrying a high-signal rules event or a directional Massive label. The list is filtered to names with standard listed options and no adjusted root, at least 1,000,000 shares of 20-session average daily volume on the historical SIP feed, and a last close of at least $5. A recent IPO qualifies from its first completed session once its options list.
  - Each row gives its reason and its articles, plus a one-click **Watch**, which is audit-logged and notifies (§10). Manual watches are capped at 34.
  - The panel surfaces and never triggers. It carries no price move, nothing joins the watch list automatically, and nothing on it is an input to anything.
  - Social attention and analyst consensus are not extended to movers or manual watches. Each keeps its own set.
- **Market Sentiment** (replaces "Global Sentiment"): a 0–100 composite computed in-house from seven components, modelled on CNN's published methodology — momentum (SPX vs 125d MA), strength (52w highs/lows), breadth (advance/decline volume), put/call ratio, volatility (VIX vs 50d MA), safe-haven demand (20d equity minus Treasury return), and junk bond demand (FRED `BAMLH0A0HYM2`). Each z-scored on a trailing window, equally weighted. ~~Component breakdown visible on hover.~~
  - **Amended 2026-12-11 (Phase 3 step 8, `2026-11-17-phase-3-step-8-composite.md`, C2–C8).** As built:
  - **Every component is a stated proxy**, and the panel says which. Momentum is SPY's close against the mean of its 125 closes, standing in for the S&P 500, which this plan cannot read as an index. Strength and breadth are counted over the committed SPDR seed's ~500 names on SIP daily bars, standing in for NYSE highs/lows and advance/decline volume. Put/call is SPY's own option chain, standing in for CBOE's ratio. Volatility is FRED's `VIXCLS` against its 50-observation mean. Safe-haven is SPY's 20-session total return minus TLT's. Junk is the `BAMLH0A0HYM2` spread as published. CNN's exact formulas were never readable, so these are Corollary's definitions, not CNN's.
  - **Its inputs land once a day, after the close** (17:00 ET, or 14:00 on a half-day), with VIX and junk also fetched from FRED at 11:15 ET, when the previous close has usually posted. Only raw values are stored; scores are derived from them on every read, so nothing stored can drift from them. Each is z-scored against the trailing 252 NYSE sessions and scored 0–100. The composite is the mean of the integer scores on screen, so the printed breakdown always recomputes to the printed number.
  - **"N of 7" whenever fewer than seven are averaged.** A component with fewer than 60 sessions in its window is shown *forming*, with its count, and left out rather than guessed. An excluded component names its reason.
  - **Put/call is accumulated forward**: one read of SPY's whole chain after each close, no backfill and no next-morning catch-up. It forms for 60 sessions from its first row. A session missed is a gap.
  - **The breakdown is visible, not hover-only**: each row's proxy, source, value date, raw value, z and window count sit under the gauge's *Sources* control, which a keyboard and a screenshot can both reach.
  - **The as-of rule.** The composite is as of the latest close for which the Alpaca components have values. A component one session behind (VIX and junk every morning before FRED posts) is used, prints its own date, and makes the composite say it is **provisional** and name what it is waiting for. The marker clears when every included component catches up. Anything further behind is excluded as stale.
- **Social Attention** (replaces "Trending Signals"): StockTwits ticker mention velocity against a 30-day baseline. Displays sample size. Sentiment is aggregated only over messages carrying a user label (roughly 30–50% of messages) and the labeled count is shown. Treated as context, never as a trade trigger.
- **Top rated by sector:** consensus buy/hold/sell distribution from Finnhub, rolled up by sector via each sector's largest constituents. Displays an as-of date; refreshes monthly.
- **Market Calendar:** earnings, economic releases, central bank decisions, dividends, and manually entered geopolitical events, with exact scheduled times. Forward-looking only.
  - **An economic release shows its first print.** Amended 2026-11-16 (Phase 3 remainder spec, Q23c): `actual` and `prior` are the release's headline figure as first printed, computed in `Decimal` from **FRED's release-day vintage** of one fixed series per release (CPI as the monthly change, the jobs report as the `PAYEMS` change), with the prior taken from that same vintage. They are kept as printed and never revised afterwards, and each is labelled *computed from FRED's levels* with its series ID, so a 0.1 difference from the agency's printed figure has an explanation on screen. Until the figure lands the row says so in words: awaiting it, or unavailable with the reason, such as Existing Home Sales, which FRED's vintage store refuses under NAR's copyright. Consensus is not available. This supersedes §7's *"Finnhub: consensus, prior, actual"* for economic releases; §7's row was amended to match on 2026-11-16.
  - **Amended 2026-12-23 (Phase 3, decisions 7–9, Q15).**
    - Earnings carry a **session** (before the open, after the close, or during market hours) when Finnhub supplies one, and most rows have none. No time is ever composed from it.
    - Dividends are Alpaca's announced cash dividends on their ex-date, with no time.
    - Central-bank decisions come from a committed seed per year, with a time where the bank publishes one.
    - Economic releases are at the hand-kept table's times (§7).
    - Upcoming IPOs from Finnhub are listed daily. An IPO reaches Movers only through Movers' own checks, never from its calendar row.
    - Manual entries notify (§10). They are kept out of the configuration audit log (decision 9).

    *"Exact scheduled times"* holds where a time is published. Earnings and dividends are dated, not timed.

### 8.4 Markets

- **Options chains:** symbol, strike, expiration, last, change, change %, bid, ask. Filter by underlying, volume, top gainers, top losers, highest IV, highest open interest. Paginated.
  - **Both the IV and open-interest screens survive the Basic plan, but not for the reason first assumed.** Amended 2026-09-10 after a second probe corrected the first. `impliedVolatility` and `greeks` **are** served on the `indicative` feed, for the contracts where Alpaca's own solve succeeds — 19 of 100 on NVDA, 12 of 100 on AAPL, concentrated near the money and on established expiries. Partial, not absent. Corollary therefore **passes vendor analytics through where they exist and derives the rest locally** with Black-Scholes from the mid, and **records which of the two produced any given number**: a chain that silently mixes measured and derived values is worse than one that is wholly either. Deriving is not a workaround — Alpaca's own documentation describes its figures as Black-Scholes output, so the $99/mo plan buys the same arithmetic on someone else's hardware.
  - `open_interest` **is** populated — 98 of 100 NVDA contracts, 79 of 100 AAPL — with `open_interest_date` alongside. The first probe's nulls were newly-listed contracts with no settled interest yet, which is a real absence rather than a plan limit. A null stays null and never ranks; the screen has a ranking key and is built.
  - The honest cost of deriving: greeks computed from a 15-minute-delayed mid are *delayed* greeks. Correct method, stale inputs. Acceptable in a column, unacceptable for sizing — which is the boundary at which the plan gets bought, before Phase 4 rather than before Phase 2.
- **Stocks & ETFs:** symbol, name, price, change, change %, volume, market cap. Filter by most active, top gainers, top losers, new, market cap. Paginated.

### 8.5 Research

- **Chat:** Claude, scoped to this account and its data. Can propose strategies, request additional recommendations, and retrieve market context. Strategy proposals enter as `draft` and must clear §5.3.
  - **Through Phase 3 this is a scripted shell, and it says so on screen.** Replies come from a keyword table; anything unmatched gets a reply admitting there is no answer rather than improvising one. Every other Phase 1 surface is self-evidently a fixture — a table of invented numbers reads as invented — but a fluent sentence reads as a considered answer, which makes an unlabelled scripted chat the one place here that could genuinely mislead. The live model arrives with the LLM layer in Phase 4.
  - **Chat history** sits in the chat's top-right corner, beside the scripted marker. Conversations are titled by their *first user message* — the reply is the shell's words, not yours — and a conversation is either current or archived, never both: opening an archived one files whatever is on screen on the way out, so switching never discards a transcript. Starting a new chat on an untouched one is a no-op, because a history of blank rows is a history nobody opens. Nothing here edits or deletes a conversation; it is a record.
  - A proposal carries its intent as prose, **not** a YAML body. The declarative schema and the indicator whitelist are Phase 4, and printing rules no validator has checked would invite trusting them. Accepting one lands a `draft` and nothing further along — the LLM may propose, it may not promote.
- **Strategies:** scrollable list with an `ACTIVE` badge. Rename, promote along §5.2, retire, and delete inline, each behind the guard it warrants.
  - Statistics appear on **expand, not hover.** §8.5 originally said hover, and hover was wrong for the same reason §8.2 puts rejection reasons on screen as text: a hover-only panel does not exist on a touch device, to a keyboard, or in a screenshot.
  - Backtest and live are **labelled separately and never combined.** A 68% backtest and a 71% live record are claims about different evidence, and a blended figure would be the most misleading number on the page. A strategy that has never traded live says so rather than showing its backtest in the live slot.
  - Each row reports its **§5.3 promotion gate** status and names every threshold it misses. It reports rather than blocks: the PRD is explicit that anything missing the gate can still be promoted manually, so greying out the control would enforce a rule the spec left to a person.
  - Deleting the **active** strategy is refused — retire it first. Deleting the running strategy would leave the positions it opened with nothing managing them.
- **LLM origination panel:** sits with the strategy list. Shows LLM-originated trades as their own bucket — count, win rate, profit factor, standalone P&L, and the validated/unvalidated split. This is the number that answers "is the LLM layer earning its place," and it is deliberately kept off the Dashboard so the headline win rate stays clean.
  - This is also where the Dashboard's excluded trades live. §8.1 scopes that win rate to validated trades, and the unvalidated bucket is account-wide rather than per-strategy — an unvalidated origination has no setup match, which is exactly why it cannot be attributed to a strategy.
- **Market Pulse:** VIX, the in-house sentiment composite, top sector for the session. The composite is **derived** from its seven components, never a stored copy, so it cannot disagree with the breakdown News prints beneath the same number.
  - **Amended 2026-12-11 (Phase 3 step 8, C10, C11).** **VIX is FRED's last close, with its date** (`VIXCLS`), and its change is in points against the observation before. No intraday VIX source exists on this plan. **The composite is the same server-derived figure News prints**, from one server function, with the same "N of 7" and the same provisional note. The client formats it and computes nothing. **The top sector** is ranked from one realtime snapshot request for the eleven SPDR sector funds, cached for 60 seconds, and shows its session and how many of the eleven answered. Each card fails on its own: a missing top sector costs only that card.
- **Recommended Trades (full):** contract, expiry, setup class, reason, origin, confidence, action. Actions: Execute, Dismiss. Export CSV.
  - **Two actions, not three.** An earlier revision put `Queue` between them — staged for the engine to place on its next run, distinct from executed because nothing had reached a broker yet. It was removed deliberately. Accepting a candidate now means submitting it, so there is no state in which the app has said yes and nothing has been sent, and no second disposition to keep straight against the first. The consequence to weigh before reinstating it: there is no way to stage a candidate for the engine, and in Phase 6 every acceptance goes straight through `RiskManager.approve()`.
  - Execute is disabled while the engine is halted; Dismiss is not, since waving off a candidate opens nothing. The command palette applies the same gate — a surface that still offers to open a position while halted is the surface it happens on by accident.
  - Dismissal is shared with the Dashboard's panel rather than local to either. Two views act on one candidate set, and each holding its own copy would disagree the moment you dismissed on one and looked at the other. A refresh restores dismissals and leaves executed rows alone — those are decisions, not things you waved off.
  - The CSV exports the **whole** candidate set, dismissed rows included: it is a record of what the scanner produced this session, not a copy of what happens to be on screen. A null confidence exports empty rather than as the em dash it renders as, because "—" in a numeric column is a parse error.

### 8.6 Account

Replaces "Wallet." Alpaca is the source of truth, and **Corollary keeps no ledger of cash** — deposits, withdrawals and balances are read, never reconstructed. That scope matters: it does *not* extend to realized P&L, where §8.2 now records that Corollary keeps a genuine ledger because Alpaca supplies no such figure to read. Money moved is the broker's record; money made is Corollary's arithmetic.

- Cash, buying power, options buying power. Buying power differs by account and the page says why — **reading the account's own `multiplier` rather than asserting a number in prose.** An earlier revision said *"Paper is a margin account at 2× cash"*; this project's paper account reports `multiplier: 4`, so the sentence was both wrong and the wrong shape. A Cash account has no margin and can spend less than its balance. **Options buying power is never the margin figure** — options are not marginable, and sizing against equity buying power overstates capacity by the multiplier, whatever it happens to be.
  - `options_buying_power` is the figure that actually binds an options trader, it is supplied on both account types, and it is what sizing reads. That also narrows how good a rehearsal paper is for Phase 7 Cash: the two differ in margin class as well as in whose money is at stake, which is more than "which keys are loaded".
  - **Settled vs unsettled was removed deliberately.** An earlier revision put the split on this page. Alpaca does not supply it: `/v2/account` returns `cash`, `buying_power` and `options_buying_power` with no settlement breakdown and no settled-cash field anywhere on the object. Both figures would have been reconstructed from activity dates against a business-day calendar, with deposits, dividends, fees and assignments each clearing on their own schedule and **nothing to validate the result against** — and the error that matters runs in one direction only, telling you money is spendable when it is not. The page therefore states the *gap* between cash and buying power, which is arithmetic over two numbers the broker does supply, and does not attribute it to a cause.
  - The consequence to weigh before reinstating it: on a Cash account, spending unsettled proceeds is a good-faith violation, and the page no longer warns about that in words. What makes the absence safe is that the figure which actually binds an options trader — `options_buying_power` — *is* supplied, and Cash trading does not arrive until Phase 7. That is also the first point at which a derivation could be checked against a real cash account, which is the earliest it should be attempted.
- **Total equity, reconciled on screen:** cash + the market value of open positions. Derived, not a maintained balance. Position value is marked from the price stream, so it carries the live pill and shows a loading state until the first price arrives rather than briefly presenting cost basis as equity.
- **Cash transfers**, filtered out of the account's activity ledger — deposits and withdrawals are not orders. Signed, netted, with a designed empty state.
- Deposits and withdrawals link out to Alpaca. Corollary initiates neither.

### 8.7 Settings

Replaces the user menu. No authentication while bound to `127.0.0.1`. **Amended 2026-12-25:** a browser still sends the API requests from any page that is open, so every request that changes state, and the live feed, is refused to a page that is not this app's own. Without that, another site's page could end a halt (§4).

- API keys (stored in env, never in the repo). **Presence only** — no value, no mask, no last-four. There is no field on the page that could contain key material.
- Risk limits (§4), editable, with the three definitions of "risk" stated on the page — a percentage ceiling is uninterpretable without them. Raising a limit confirms and quotes the consequence in dollars against current equity; lowering one does not. The engine still enforces; this edits what is stored.
- Notification routing (§10) — every cell editable, with the critical-event confirm described there.
- Data source status, and **feed selection**: the three `ALPACA_*_FEED` variables, with values the current plan cannot serve shown as requiring an upgrade rather than silently failing. Historical bars on IEX draws a warning, because every `min_avg_volume` threshold in a strategy is measured against whatever feed produced them.
- Theme (light / dark). The **one** preference that persists across a restart, deliberately — every other piece of session state, the account mode above all, is required to come up fresh.
- **Sentiment accuracy readout** (§9), with the demotion banner when a source falls below the 52% floor in either window.
  - **Amended 2026-12-23 (Phase 3, decision 13, R3, R9).** For each source, the readout shows:
    - its status: `unaudited`, `active` or `demoted`;
    - graded counts and accuracy per window, with the watch/discovery split;
    - how many more labels and sessions it needs to be eligible;
    - both thresholds and the dead band between them;
    - a demoted source's re-promotion progress;
    - the last run, and any voided run.

    The status is the audit's. The page derives nothing that could disagree with it, and there is no manual control over it: its only action is *Run audit now*, which starts an audit run at most once an hour.
- **Configuration audit log** — risk limits, feeds and routing in one log, newest first, each row carrying the value it replaced. One log rather than three: on a bad day the question is simply whether anything changed first.

---

## 9. News sentiment — zero human review

Two tiers, in order:

1. **Rules** — deterministic headline patterns for high-signal events: beat/miss vs estimates, guidance raised/cut, upgrade/downgrade, M&A, secondary offering, buyback, executive departure, FDA action.
2. ~~**LLM** — batched (20 headlines per call), cached by article ID.~~

**Amended 2026-12-23 (Phase 3, decisions 4, 12, 13, 17, 18; remainder R3).** As built, Phase 3 has two sources, and neither is an LLM.
- **Rules**, as above.
- **Vendor: Massive**, reinstated. This is the *bought for $0* case below. Its per-ticker `insights[]` label is published as shipped, with its reasoning. `mixed` is not a label of its own: it is stored as `neutral` and reads Neutral.
- **The LLM tier moves to Phase 4**, with the confidence gating below. Until then, `Unclassified` means no source labelled the item for that ticker. A Massive `neutral` is a label and reads Neutral.

Every source labels every headline it can reach, independently. The feed displays one label, by precedence rules then vendor, and each source is graded on its own.

**A provider-supplied tier was removed 2026-09-11, on evidence.** It read *"Finnhub / Alpaca ship a score. Published as-is"*, and neither of them does. Probed against this project's own keys:

| Endpoint | Result |
|---|---|
| Alpaca `/v1beta1/news` | 200, `source: benzinga`. Fields are `author, content, created_at, headline, id, images, source, summary, symbols, updated_at, url` — **no sentiment field** |
| Finnhub `/company-news` | 200, 245 NVDA articles. Fields are `category, datetime, headline, id, image, related, source, summary, url` — **no sentiment field** |
| Finnhub `/news-sentiment` | **502**, an HTML error page, on three attempts across two symbols |
| Finnhub `/quote` *(control)* | 200 with live data, same key |

**The 502 is a paywall** — confirmed against the Finnhub account on 2026-09-11. The endpoint sits on a paid plan and answers an unentitled request with an HTML gateway error rather than a JSON 403, which is why the probe alone could not distinguish "gated" from "dead". The control had already established that much: the key is valid and the vendor is up, so the failure was specific to that endpoint.

That makes this **the second time in this project a missing field turned out to be priced rather than absent** — the first was OPRA's implied volatility and greeks, which the Phase 2 design found paywalled after the same kind of hunt. Worth stating as a habit: when a documented field does not arrive, check the bill before concluding the data does not exist.

A tier whose two named sources both ship headlines and no score is not a tier, and leaving it written down would have had the pipeline silently start at what used to be tier 2 while the document claimed three. So it is removed — but removed as *unbought*, not as unavailable.

**Restoring it is therefore a purchase decision, not a vendor hunt.** Finnhub Premium ($11.99–99.99/mo) returns the endpoint this section was originally written against.

**But the strongest candidate is free, and was probed on 2026-09-12: Massive (formerly Polygon), `/v2/reference/news`.** `MASSIVE_API_KEY` is in `.env`. On the free tier it returned **5 of 5 articles carrying an `insights[]` array**, each entry holding `ticker`, `sentiment` **and `sentiment_reasoning`**. Three properties make it the right shape for this section specifically:

- **Sentiment is per ticker, not per article.** One Motley Fool story tagging eight symbols scored `VRT` positive, `NVDA` neutral and `AMD` neutral in the same payload. The self-audit below grades a label against *that ticker's* forward return, so a per-article score would be noise by construction.
- **It ships a stated rationale.** `sentiment_reasoning` is prose — *"Nvidia demonstrated strong financial performance with $96.22 billion in quarterly revenue…"*. When the audit demotes a source, that is the difference between diagnosing why and shrugging. No other candidate at any price offers it.
- Publishers observed were **Zacks and The Motley Fool** — a multi-publisher feed, not merely the Benzinga articles Alpaca already supplies.

Two caveats recorded with it. The free tier is **5 requests/minute** — verified, a 429 on the fifth call — which suits a scheduled watchlist poll and not a broad scan; $29/mo removes it. And several reasonings *restate the day's price move* (*"Stock declined 2.4% on Thursday due to rising Treasury yields"*), which describes the past rather than predicting the future. Against forward returns at 1h and 1d that will score near coin-flip and be auto-demoted — the audit working exactly as designed, but a reason not to assume the scores carry alpha because the prose reads well.

Alpha Vantage's `NEWS_SENTIMENT` remains the fallback, for the same auditability reason: it publishes its score thresholds. Its request budget is the obstacle. Marketaux is the roomier alternative and the weaker one.

Either way the rule stands: **probe it before it is written in here.** This section asserted a working provider tier for months on the strength of a plausible-sounding sentence, which is exactly the failure the tier itself was meant to prevent elsewhere.

**Confidence gating.** Tier 2 publishes a direction only above a confidence threshold. Below it, the item displays as `Unclassified`. Silence beats a wrong label.

**Self-auditing.** A weekly job scores every published label against that ticker's realized forward return at 1 hour and 1 day, producing an accuracy figure per source ~~and per tier~~. That figure lives in Settings. If accuracy falls below 52% — coin-flip territory — the system fires a notification and ~~**automatically demotes news sentiment from a scanner input to display-only**~~.

**Amended 2026-12-23 (Phase 3, decisions 12 and 13; remainder R3, Q23b).**
- **Scoring.** A directional label is correct when its sign matches the ticker's return in excess of SPY's over the window. The windows are one hour and one full session (390 minutes) of regular-session time, from the story's earliest publication stamp across its copies. `MARKET` and SPY labels grade raw. An exact zero is incorrect. Neutral labels are excluded from accuracy, and counted.
- **No backfill.** The audit started empty and grades forward.
- **What is graded.** Every label on the watch universe, uncapped, plus at most 250 tradeable discovery tickers a run. Discovery labels count toward the floors. Settings shows the watch/discovery split, and transitions act on the combined figure.
- **Demotion is per source, with hysteresis, and re-promotion is automatic.**
  - *Eligible:* each window holds at least 30 graded directional labels, spanning at least five sessions, over the trailing 28 calendar days.
  - *Promoted or demoted:* an `unaudited` source becomes `active` at 52% or better in both windows. Below 52% in either window demotes it.
  - *Re-promoted:* a demoted source is re-promoted at 66% or better in both windows, with at least 100 graded labels spanning five sessions in each since the demotion.
  - *Dead band:* between 52% and 66% a source keeps its status.
  - The 52% floor is a set threshold, just above a coin flip, not one derived from data.
- **Notification and control.** A demotion or re-promotion notifies (§10). Only the audit changes a status, or a void by script (§10). There is no manual control over a status.
- **Effect.** A demoted source is withdrawn from what the scanner may read (Phase 4) and stays on display.

No article is ever manually reviewed. The system grades itself and reports when it stops working.

---

## 10. Notifications

**Channels:** in-app bell and Discord webhook (routed by severity).

**The table below is the shipped default, not an invariant.** Settings (§8.7) can change any cell, including a bell one — the bell receives all events *by default*, and the routing matrix is what decides thereafter. Three events are marked **critical** (`Order rejected`, `Daily loss halt`, `Engine error / dead-man's switch`): silencing one of those on *every* channel is still permitted, but it passes through a confirm that names what stops arriving, because a rule-9 alert routed nowhere is how the engine ends up halted and silent. Routing changes are audit-logged alongside risk limits.

| Event | Bell | Discord |
|---|---|---|
| Order filled | ✓ | ✓ |
| Order rejected | ✓ | ✓ |
| Stop loss hit | ✓ | ✓ |
| Daily loss halt | ✓ | ✓ |
| Engine error / dead-man's switch | ✓ | ✓ |
| Price alert on a recommended trade | ✓ | ✓ |
| New recommendations ready | ✓ | — |
| Strategy promotion eligible | ✓ | — |
| Sentiment source demoted | ✓ | ✓ |
| Sentiment source re-promoted | ✓ | ✓ |
| Sentiment audit run voided | ✓ | ✓ |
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

The two sentiment rows are the self-audit's transitions (Phase 3 decisions 13 and 14): ~~the weekly audit run~~ an audit run, the Saturday one or one started by hand, withdrawing a labelling source from what the scanner may read, or restoring it *(corrected 2026-12-23: both triggers send these notices, through the scheduler's notice sink)*. A demotion is a **warning**, not critical — the audit working as designed is a degradation report, the same reasoning that makes a stop loss ~~`caution`~~ a `warning` — and a re-promotion is `info`. Both route to both channels, so a withdrawal and its restoration arrive the same way.

**Sentiment audit run voided** (`sentiment_audit_voided`, `info`, belonging to no book) was added 2026-11-16 by the Phase 3 remainder spec (R4). It fires when an audit run is voided by `scripts/void_audit_run.py`: for example, a run graded under a rule the owner had already replaced. It names the run, the reason, and the status each source was restored to. It routes to both channels, like the transitions, because it changes what the scanner may read. It is not sent as a re-promotion, because a void is not one.

**The owner's own actions** (added 2026-12-23; Phase 3 decision 20, Q18, the remainder spec, rule 5). The owner, 2026-09-24: *"any action i do should be put into the discord."*
- Each state-changing operator route notifies once, after its commit. The notification is built from what the route stored (the audit row it wrote, or a calendar entry's own row, which the audit log does not keep) and the server's own reads, never from the request body.
- Halting is a **warning**: nothing opens until someone resumes. The rest are `info`.
- Configuration changes, watch-list changes, manual calendar entries and a manual audit start go to Discord with the bell off.
- Halt, resume and the Cash session go to both, since which book the engine may read is worth the bell.
- *SPDR seed amended* is the weekly holdings job adopting an amended N-PORT filing (Q18), not an operator action. It routes like the configuration changes.
- The watch list, the seed, the calendar and the audit start belong to no book and show in both bells. So do the Cash session's two events: their notices carry no `account`.
- Reading or dismissing a notification never notifies.

**The bell is a panel anchored to the header icon, not a page.** A notification you have to navigate to is one you miss while watching a position, and there is no `/notifications` route among the app's screens. It carries an unread badge scoped to the account on screen, and opening it marks nothing read — clearing is an explicit action, because glancing at a badge is not reading the feed. Each notification belongs to the book it happened in; an engine fault belongs to neither and appears in both.

Severity is a property of the event, and it observes the same split the rest of the interface does: a rejected order, a loss halt and a dead connection are ~~`error`~~ `critical`; a **stop loss firing is ~~`caution`, never `error`~~ a `warning`, never `critical`**, because a stop doing exactly what it was told to do is not a system failure. *(Corrected 2026-12-23: the severities are `critical`, `warning` and `info` (`NotificationSeverity`). `error` and `caution` are the colour tokens the bell renders the first two in.)*

Discord messages use rich embeds — a fill renders as a formatted block with contract, price, quantity, and P&L.

Implemented behind a `Notifier` interface with pluggable channels, so adding SMS or push later is configuration rather than code.

---

## 11. Build order

**Phase 1 — Shell.** Every page renders, navigation works, design system applied, Ctrl+K command palette, light/dark. Mock data. *Done when: you can click through the whole app and it feels real.* **Complete.** All seven pages are built, the palette runs page/recommendation/engine commands, and the notification bell has a feed behind it. Flatten keeps its confirm even when reached by typing three letters into the palette.

An eighth route catches everything else. Without it an unknown URL rendered the header, the account badge and the bell over an empty `<main>` — every control present and nothing beneath them, which on a terminal that otherwise always shows numbers reads as a crash rather than a wrong address. The page says nothing lives there, **says the engine is unaffected**, and lists every real destination. That middle sentence is the reason it is worth designing: a blank screen here should never be ambiguous about whether the engine is still standing. It is neutral, not `error` — mistyping a URL is not a system fault.

**Phase 2 — Read-only, real data.** Alpaca paper connected. Dashboard, Activity, Markets, Account show live values. No execution. *Done when: you'd open it in the morning and learn something true.* **Complete.** Dashboard, Activity, Markets and Account show live values from Alpaca through the API, realized P&L comes from Corollary's own FIFO ledger because Alpaca reports none, and the vendor sockets give rule 9's dead-man's switch its producers. The broker interface gained only its read half, so no order reaches a broker; the last step landed 2026-09-23, per the Phase 2 design spec's order of work.

**Phase 3 — Context.** News, calendar, sentiment composite, social attention, analyst consensus. Self-audit job running.

**Phase 4 — Strategy runtime.** Declarative schema, indicator whitelist, strategy editor, intent/arbiter layer with one strategy.

**Carried forward from Phase 2 — two things that are harmless now and stop being harmless here.** Both were found while migrating the pages onto live data, and both are safe today for the same reason: the recommendation stack reaches no order path. Phase 4 is where that stops being true, so they are listed against this phase rather than left to be rediscovered.

- **Research reads a different halt from every other page.** `Research.tsx` takes `isHalted` from the Zustand fixture store; the Dashboard, the command palette and the order tickets all read `GET /api/engine/state`. So Research can show a halted engine as running. It is bounded while its Execute button is fixture-backed and unbounded the moment it submits anything, which is this phase. The fix is a hook swap to `useEngineState()`. It was deliberately deferred in Phase 2 — the page is rewritten here anyway — but the halt source must not survive the rewrite. **Two halts in one application is the exact divergence that produced four Phase 2 bugs**: a Flatten that confirmed and closed nothing, a Close that did the same on a real position, Halt/Resume writing a flag nothing read, and order tickets quoting risk ceilings Settings no longer wrote. *Resolved 2026-11-17, in Phase 3 step 8 (U10, decision C12):* Research, the chain ticket and the command palette read the engine's halt through one shared gate, in Manual as in Auto, and stay closed while the engine state is unknown. The palette no longer ORs in the fixture flag, and a source-level test keeps the fixture flag out of every production module but the store.
- **Three surfaces say "Submits to the risk manager" and none of them submits.** Research's confirm, the command palette's hint and the Dashboard panel all promise it; Phase 2 has no endpoint behind any of them. It is *consistent*, so it is not the silent-no-op class that the four bugs above were — but it becomes a true sentence only when `RiskManager.approve()` exists in Phase 6, and it is claimed from here. Change all three together or none: a per-surface fix leaves two surfaces making a promise the third has withdrawn.

**Carried forward from Phase 3: what the scanner owes the sentiment audit.**
- The LLM sentiment tier is built here, with §9's confidence gating, as a third source graded like the other two (Phase 3 decision 18).
- The scanner reads each source's audit status once per scan and never uses a `demoted` source's labels. This phase decides what an `unaudited` source means to it (decision 13).
- It reads a tradeability verdict only for today's session, never a backfilled older one as current (remainder spec, Q24a).

**Phase 5 — Backtesting.** Parquet bulk download, DuckDB queries, spread model, walk-forward harness, promotion gate.

**Phase 6 — Execution.** Risk manager, manual execution from Recommended Trades, then auto with all limits enforced. Paper only.

**Carried forward from Phase 2 — the fixture store outlived its readers.** Once all ~~six~~ five pages moved to the API *(corrected 2026-12-22: Phase 2's step 7 moved Account, Activity, Dashboard, Markets and Settings; News and Research still read fixtures then)*, most of `store.ts` became inert: `store.flatten()` has zero production callers, `store.tick()` drives nothing, and `isHalted` is read only by Research. It was left in place deliberately rather than pruned, and the reason is worth stating because it is the opposite of the usual instinct — **`flatten()`'s test is where rule 7's halt-versus-flatten distinction is actually written down**, so deleting the function would take the explanation with it. This phase builds the real order path and is the point at which what the store is still for can be answered rather than guessed. Whatever is removed, the rule-7 distinction keeps a test that exercises something live. *Changed 2026-11-17, in Phase 3 step 8 (U10, decision C12):* no production module reads `isHalted` now. Research and the chain ticket read the engine's halt through `useEntryGate()`, and the command palette through the same `entryGate()` (`web/src/lib/entryGate.ts`); `haltSource.test.ts` fails if any production module but `store.ts` reads the field. The store still holds it, its `halt()`, `resume()` and `flatten()` still set it, and only tests read it. The rule-7 point is unchanged: `flatten()` still has no production caller, and its test in `store.test.ts` still holds the halt-versus-flatten distinction.

**Carried forward from Phase 3 — rule 9 watches the connection, not the data.** Rule 9's connection clock counts a stream of unusable frames as alive: activity is recorded before a frame is decoded (`corollary/sockets.py`), so a socket delivering nothing readable still reads as live. On 2026-09-29 about 25 minutes of rejected option quotes kept the option socket "live" that way. That cause was fixed (68e607f, 2dbe9ea); the class of gap was not. It is harmless while nothing is marked or sized off stream quotes, and this phase is where that stops being true — so this phase adds a **data-freshness signal** beside the connection clock (for example, zero readable quotes in N seconds). Owner decision Q19 of the Phase 3 design spec, 2026-09-30.

**Phase 7 — Live.** Cash trading enabled after a sustained paper period. Small size. Every limit tested deliberately before it matters.

Phases 1–3 are safe to build fast. Phases 6–7 are where mistakes cost money; they get tests before features.

---

## 12. Open questions

- Multi-strategy arbitration rules, deferred but not designed away.
- ~~**Engine and API: one process or two.**~~ **Resolved 2026-09-14 — one process.** `uv run python -m uvicorn corollary.api:app` is the whole app; the scheduler, the streams and `EngineRuntime`'s watchdog are asyncio tasks started in the FastAPI lifespan. SQLite gets a single writer for free, which is what the two-process split would have needed WAL-plus-single-writer discipline to buy — and `database is locked` is still handled explicitly rather than assumed away, since the busy timeout is now a stated 5000 ms rather than an inherited default. More importantly, the code that detects a dropped Alpaca connection is the same process that answers `/api/engine/state`, so there is no window in which the API reports *running* because it has not heard otherwise — which is the one failure §4's dead-man's switch cannot tolerate. `corollary/engine/` and `corollary/api/` stay separate modules, so the two-process split §3 draws remains a deployment change rather than a refactor. Rejected: two processes — real crash isolation, but Basic allows one websocket per account, so the API would have to proxy quotes through the engine; an IPC channel is required either way and the DB contention is not. Side effect worth naming: `uvicorn --reload` restarts the engine on every edit, landing you in halted-Paper, which under rules 5 and 9 is the correct posture and not a cost.
- **Adjusted contracts.** After a split or special dividend, OCC issues a modified root with a numeric suffix and a deliverable that is no longer 100 shares. §4 sizing assumes a 100 multiplier throughout. Either filter them out of the scanner universe or handle the multiplier explicitly — an unhandled adjusted contract makes the risk manager compute max loss wrong, which is the one failure §4 exists to prevent.