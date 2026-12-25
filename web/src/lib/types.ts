/**
 * Shared types, label maps, and enum-ish constants for the mock data layer.
 *
 * Split out of `mockData.ts` so that production code can pull in the shapes
 * the eventual API will return without also bundling every seeded fixture —
 * `mockData.ts` holds the seeded PRNG and the generated data; this file
 * holds everything about their *shape*, including the label/class lookups
 * used to render them. Phase 2 swaps fixtures for TanStack Query hooks; the
 * types here are what both sides agree on.
 */

/** Which Alpaca account's keys are in use. Defined here rather than in the
 * UI store because it keys the fixtures below; the store imports it back.
 * In Phase 2 this keys the API request instead. */
export type AccountMode = 'paper' | 'cash'

export interface PricePoint {
  date: string // ISO date
  value: number
}

/** One point on a price series finer than a day.
 *
 * A second point type rather than a nullable field on `PricePoint`, and the
 * reason is load-bearing: `PricePoint.date` is a **day**, so seventy-eight
 * five-minute points would all share one `date` and a chart keyed on it
 * would draw them at the same x. That looks like working code and is not.
 *
 * `at` is a full ISO instant in UTC, stamped at the interval's **open**.
 * Render it in America/New_York — unlike a bare `YYYY-MM-DD` it carries its
 * own offset, so the date-only trap in format.ts#formatExpiry does not
 * apply here. */
export interface IntradayPoint {
  at: string // ISO instant, UTC
  value: number
}

export type ChartRange = '1D' | '1W' | '1M' | '3M' | 'YTD' | '1Y' | 'All'

export interface Recommendation {
  id: string
  symbol: string
  /** Strike or strike pair, pre-formatted for display: '$235', '$560/$555'. */
  strike: string
  /** Contract structure: 'Call', 'Put', 'Put Credit Spread'. */
  structure: string
  /** Calendar date (YYYY-MM-DD), not an instant — render with
   * format.ts#formatExpiry, which formats in UTC. Formatting this in ET
   * shifts it a day earlier. */
  expiry: string
  /** Setup class from the taxonomy. Drives the confidence base rate
   * (PRD.md §6.3) — not the same thing as the human-readable reason. */
  setup: string
  /** Why this surfaced: the scanner rule that matched, or the LLM's
   * annotation (PRD.md §6.1). */
  reason: string
  confidence: number | null // null renders as "—" — no base rate yet
  unvalidated: boolean
  origin: 'scanner' | 'llm'
}

export type ActivityStatus = 'filled' | 'rejected' | 'pending' | 'canceled'

export const ACTIVITY_STATUS_LABEL: Record<ActivityStatus, string> = {
  filled: 'Filled',
  rejected: 'Rejected',
  pending: 'Pending',
  canceled: 'Canceled',
}

export type ActivityAction = 'BTO' | 'STC' | 'STO' | 'BTC' | 'DEPOSIT' | 'WITHDRAWAL'

/** Order actions keep their standard options abbreviations — BTO/STC/STO/
 * BTC are the jargon, not shorthand to be expanded. Cash movements are
 * not orders and read as plain words. */
export const ACTIVITY_ACTION_LABEL: Record<ActivityAction, string> = {
  BTO: 'BTO',
  STC: 'STC',
  STO: 'STO',
  BTC: 'BTC',
  DEPOSIT: 'Deposit',
  WITHDRAWAL: 'Withdrawal',
}

/** Text color for a rendered activity status.
 *
 * Read by the `full` layout of ExecutionsTable — Activity's Status column.
 * The Dashboard's `summary` layout has no room for one and puts the status
 * on hover instead, so this map is live on one page of the two. Keeping it
 * here rather than beside either table is what lets the two agree.
 *
 * `rejected` takes `error`, not `bearish` — DESIGN.md assigns error to
 * "Rejections, failures", and a rejected order is a system/rule outcome
 * rather than a losing position. Both clear 6.1:1 on surface in light and
 * 10.9:1 in dark; verified. */
export const ACTIVITY_STATUS_CLASS: Record<ActivityStatus, string> = {
  filled: 'text-on-surface-variant',
  rejected: 'text-error',
  pending: 'text-caution',
  canceled: 'text-on-surface-variant',
}

export interface ActivityItem {
  id: string
  time: string // ISO datetime
  contract: string
  action: ActivityAction
  price: number | null
  quantity: number | null
  pnl: number | null
  /** Return on the closed trade as a percentage of cost basis. Null
   * wherever `pnl` is null — an opening fill has realized nothing yet, and
   * a rejection never will. Carried beside `pnl` rather than derived from
   * it: the dollar figure and the percentage answer different questions
   * (how much, how well), and the Activity header averages both
   * separately (PRD.md §8.2). */
  pnlPct: number | null
  /** Signed cash movement for DEPOSIT / WITHDRAWAL — positive in, negative
   * out. Null on trades, which report `pnl` instead. Kept separate from
   * `pnl` on purpose: money you moved into the account is not money the
   * account made, and summing the two would overstate performance. */
  amount: number | null
  status: ActivityStatus
  /** Why the order was refused, in the rule's own words. **The wire sends
   * `null`, not an absent key** — confirmed against `/api/activity` and
   * `/api/account/transfers` — so this is `string | null` as well as
   * optional. Narrowed to `?: string` a null read as "present", and every
   * `rejectionReason &&` guard downstream silently did the right thing for
   * the wrong reason. */
  rejectionReason?: string | null
}

export interface ActivityStats {
  /** Null where the account has no trade of that kind yet — an average
   * over zero trades is not zero, it is unknown, and rendering it as
   * $0.00 would claim a result that does not exist. */
  avgWin: number | null
  avgWinPct: number | null
  avgLoss: number | null
  avgLossPct: number | null
  lifetimePnl: number
  wins: number
  losses: number
  /** How many closings the figures above are missing. 0 on a complete
   * ledger.
   *
   * An adjusted root reaching an OPEXC/OPASN branch is refused rather
   * than guessed: a real GME1 delivers 100 GME *plus* 10 GME.WS while
   * `multiplier` and `size` both report 100, so there is no honest
   * dollar figure to book, and inventing one would suppress a Phase 6
   * `max_daily_loss_pct` halt that should have fired. The contracts
   * still left the book, so the lifetime figure is genuinely incomplete
   * and the page says so beside the cards.
   *
   * This counts closings that produced no realized trade — an
   * arithmetic fact about two tables. It deliberately does not claim
   * each one's *cause*: the rejection rule is logged by the ledger and
   * no Phase 2 table stores it. */
  notBooked: number
  /** The contracts behind `notBooked`, OCC-spelled and sorted. A bare
   * count cannot be reconciled by hand; a symbol can be looked up in the
   * log and in the broker's own history. */
  notBookedSymbols: string[]
}

export type OrderType = 'market' | 'limit' | 'stop' | 'stop_limit'

/** The four order sides, in the jargon. Defined here rather than in
 * orders.ts because `WorkingOrder` below needs it and orders.ts already
 * imports this file — putting it there would make the two circular. */
export type OrderSide = 'BTO' | 'STC' | 'STO' | 'BTC'

export const ORDER_TYPE_LABEL: Record<OrderType, string> = {
  market: 'Market',
  limit: 'Limit',
  stop: 'Stop',
  stop_limit: 'Stop-Limit',
}

/** Day and GTC are the only two an option order accepts — IOC, FOK, OPG
 * and CLS are all rejected. Verified against Alpaca's order-type matrix. */
export type TimeInForce = 'day' | 'gtc'

export const TIME_IN_FORCE_LABEL: Record<TimeInForce, string> = {
  day: 'Day',
  gtc: 'GTC',
}

/** Where an attached exit physically lives. The difference is whether it
 * survives Corollary being down: a broker-side OCO fires regardless, a
 * Corollary-managed exit does not exist while the engine is stopped. The
 * row says which, because that is not a detail. */
export type ExitHolder = 'broker' | 'corollary'

export interface PositionLeg {
  /** OCC format: underlying + YYMMDD + C/P + 8-digit strike ×1000. */
  symbol: string
  strike: number
  right: 'call' | 'put'
  side: 'long' | 'short'
  /** Alpaca requires leg ratios in simplest form — the GCD across a
   * multi-leg order's ratios must be 1, or the order is rejected. */
  ratio: number
}

/** A manual exit attached to a position, modelled on Alpaca's
 * `order_class: oco`: a take-profit limit paired with a stop, where
 * supplying `stopLimitPrice` makes the stop leg a stop-limit.
 *
 * A position holds at most one of these. Editing replaces it in place —
 * cancelling and re-submitting would leave a window with no exit on the
 * position at all, which is the window a fast market runs through. */
export interface AttachedExit {
  takeProfit: number
  stopPrice: number
  stopLimitPrice: number | null
  timeInForce: TimeInForce
  heldBy: ExitHolder
}

/** The exits a strategy manages on its own positions (PRD.md §5.1). These
 * stop applying the moment the position is detached. */
export interface ManagedExit {
  profitTargetPct: number
  stopLossPct: number
  timeStopDte: number
}

export interface Position {
  id: string
  symbol: string
  contract: string
  /** The **contract's** last traded price, not the underlying's — it sits
   * between `bid` and `ask`, which is what anyone reading a row of three
   * price columns already assumes. It held the underlying's price until
   * the Open Positions rework; one row carrying two instruments with
   * nothing in the names to say so was a bug waiting for a chart. */
  last: number
  /** The underlying's price, from the server with the rest of the row. */
  underlying: number
  /** Signed, like `last`, `bid`, `ask`, `value` and `valueHistory`: all are
   * **negative on a short**, because a credit is a liability. So `pnl` is
   * `value - costBasis` whichever the direction, and an order's price comes
   * from `orders.ts#orderQuote`, never from these directly. */
  costBasis: number
  value: number
  quantity: number
  pnl: number
  pnlPct: number
  bid: number
  ask: number
  /** Which side the position is on. Determines how it closes — a long is
   * sold to close at the bid, a short is bought to close at the ask — so
   * Flatten cannot generate a correct execution without it. */
  direction: 'long' | 'short'
  /** More than one leg means multi-leg, which Alpaca will only accept as a
   * limit order. Order-type availability is derived from this, never
   * hardcoded per position. */
  legs: PositionLeg[]
  /** Calendar date (YYYY-MM-DD), not an instant — the single most
   * time-sensitive fact about an option, and until now it existed only
   * inside the contract string and the legs' OCC symbols, where nothing
   * could count it down. Render with `formatExpiry`, which formats in UTC;
   * formatting a date-only value in ET shows the previous day. */
  expiry: string
  /** Which strategy manages this position, or null once detached. */
  strategyId: string | null
  /** Which strategy opened it, or null where nothing here opened it.
   *
   * Never cleared once set, so detaching is reversible: without this,
   * reattaching could only guess, and the obvious guess — whichever
   * strategy happens to be active now — is wrong whenever you've switched
   * strategies since the position was opened.
   *
   * **Null on every live position**, and the server says so: a broker
   * position Corollary did not open has no strategy behind it, and
   * `PositionOut.opened_by_strategy_id` is `str | None` rather than carry a
   * made-up id that resolves to nothing. Widened here to match, which the
   * server schema explicitly asked the frontend dispatch to do. */
  openedByStrategyId: string | null
  managedExit: ManagedExit | null
  attachedExit: AttachedExit | null
  /** Position value over the life of the position. Starts at `costBasis`
   * and ends at `value` — see buildValueHistory. */
  valueHistory: PricePoint[]
}

export interface UnderlyingQuote {
  symbol: string
  price: number
  /** The **vendor's** observation timestamp for `price` — the quote, print
   * or daily bar the number came from, never a clock on this side of the
   * wire. ISO-8601 with a `Z`, aware UTC, straight from the server.
   *
   * Decision 18's rule 1: one quote map, two writers (this poll and the
   * websocket), and without a stamp the last arrival wins — which on a
   * 400ms poll racing a push means the screen flickers backwards in time.
   * `quotes.ts` merges on it. */
  at: string
  /** Yesterday's close. The daily change is measured from here, not from
   * the first point of the series — a 60-session chart's left edge is two
   * months ago and "today" measured against it is not today.
   *
   * **Null when the feed carried no prior daily bar** — a newly listed name,
   * or one that did not trade the previous session. Anchoring a change to a
   * close nobody measured invents the entire move, so this stays null and
   * the chart's readout says so instead. */
  previousClose: number | null
  /** Daily closes, oldest first, ending at today's live price. Served when
   * the request asks for `timeframe=1D` — the default — and **empty at every
   * other timeframe**, where `intraday` carries the series instead. */
  history: PricePoint[]
  /** The same series at a resolution finer than a day: served when
   * `timeframe` is `1Min`, `5Min`, `15Min` or `1H`, and empty at `1D`.
   *
   * **Never populated at the same time as `history`.** Whichever is
   * non-empty is the answer, which is how the response states its own
   * resolution. Both empty means the window held no session at all — `1D`
   * asked on a Sunday — and the honest answer there is nothing to draw. */
  intraday: IntradayPoint[]
}

/** An order that has been placed and hasn't filled.
 *
 * Only non-market orders appear here: a market order fills, it does not
 * sit and work. Until this existed the terminal had no concept of "an
 * order I placed that hasn't happened yet", which made Activity a record
 * of the past rather than the ledger of record it claims to be.
 *
 * Attached exits are deliberately *not* modelled here. They live on the
 * position, which is where they are edited and cancelled, and duplicating
 * them into a second list would give the same thing two homes that could
 * disagree. */
export interface WorkingOrder {
  id: string
  /** The position this order acts on, or null for an order that opens a
   * new one — at that point there is no position yet, which is the whole
   * difference between the two. Exactly one of this and `contractKey` is
   * set. */
  positionId: string | null
  /** The contract an *opening* order rests against, null once it belongs
   * to a position. A closing order fills from its position mark; an
   * opening one has no position to mark, so it fills from the chain. */
  contractKey: string | null
  /** Denormalised for display, so the list renders without resolving the
   * position — which may have been closed out from under it. */
  contract: string
  side: OrderSide
  orderType: Exclude<OrderType, 'market'>
  quantity: number
  limitPrice: number | null
  stopPrice: number | null
  timeInForce: TimeInForce
  placedAt: string
  /** The pending row this order wrote to the activity feed. Cancelling
   * flips that row to `canceled` rather than appending a second one — the
   * order had one life and the ledger should show it once. */
  activityId: string
}

export type Sentiment = 'bullish' | 'bearish' | 'neutral' | 'unclassified'

/** The word for each label, and the honest account of `unclassified`.
 *
 * Which source produced a label is `SentimentTier`, carried on the item
 * because the sources do not have equal standing and the feed should not
 * pretend they do: `vendor` is Massive's per-ticker insight, published as
 * shipped, and `rules` is a deterministic pattern match on a high-signal
 * event. Settings reports accuracy per source, so a reader comparing that
 * table against a headline has to know which row the headline belongs to.
 *
 * In Phase 3 `Unclassified` means **no source labelled the item for that
 * ticker** — no rule matched the headline, and Massive carried no insight
 * for that ticker on that article. It is not a low-confidence label and not
 * a failure: a Massive `neutral` is a label and reads `Neutral`, never
 * `Unclassified`. An unclassified item is never graded, has no tier, and
 * renders in `caution`, not `error`. Silence beats a wrong label. */
export const SENTIMENT_LABEL: Record<Sentiment, string> = {
  bullish: 'Bullish',
  bearish: 'Bearish',
  neutral: 'Neutral',
  unclassified: 'Unclassified',
}

/** Four characters, for the feed's Sentiment column.
 *
 * A dense ledger has no room for "Unclassified" spelled out on every row,
 * and these are the abbreviations a tape actually uses. The full word stays
 * reachable — the cell carries `SENTIMENT_LABEL` as its title, and the
 * filter dropdown names them in full. */
export const SENTIMENT_SHORT: Record<Sentiment, string> = {
  bullish: 'BULL',
  bearish: 'BEAR',
  neutral: 'NEUT',
  unclassified: 'UNCL',
}

/** Text colour for a sentiment label in a dense row.
 *
 * The parallel of `ACTIVITY_STATUS_CLASS`, and deliberately the same shape:
 * ExecutionsTable already established that a status-like value in a packed
 * table is small coloured text rather than a pill, because a chip per row
 * sets the row height for the sake of a two-word label. Chips stay for
 * places with room to breathe.
 *
 * `unclassified` takes `caution`, never `error` — no source having
 * labelled an item is the system working, not a failure. And
 * `neutral` the token is 4.27:1 and below the text floor, so a neutral
 * label reads in `on-surface-variant` instead. */
export const SENTIMENT_CLASS: Record<Sentiment, string> = {
  bullish: 'text-bullish',
  bearish: 'text-bearish',
  neutral: 'text-on-surface-variant',
  unclassified: 'text-caution',
}

/** Which source produced a label — decision 17.
 *
 * Two members, because Phase 3 has two producers. `'vendor'` was
 * `'provider'`, renamed because the label is sourced from Massive. There is
 * deliberately **no `'llm'` member**, not even reserved for Phase 4: a
 * member with no producer is a member a fixture can claim, and a feed row
 * reading "LLM" in a phase with no model would be a fixture impersonating a
 * tier. Phase 4 adds it back alongside the thing that produces it.
 *
 * Not `Recommendation.origin`'s `'llm'`, which is LLM *origination* and a
 * different question. */
export type SentimentTier = 'rules' | 'vendor'

export const SENTIMENT_TIER_LABEL: Record<SentimentTier, string> = {
  rules: 'Rules',
  vendor: 'Vendor',
}

export const SENTIMENT_TIER_DETAIL: Record<SentimentTier, string> = {
  rules: 'A deterministic headline pattern for a high-signal event.',
  vendor:
    "Massive's per-ticker insight — the score and its reasoning are Massive's, published as-is.",
}

export interface NewsItem {
  id: string
  time: string
  /** A ticker, or `MARKET` for a story about no single name. */
  ticker: string
  headline: string
  sentiment: Sentiment
  /** `null` when the vendor named no publisher. The vendor is provenance,
   * not a publisher, and the server does not substitute it — render a dash,
   * never the string "null". */
  publisher: string | null
  sector: string
  /** Which source produced `sentiment`. **`null` exactly when `sentiment`
   * is `'unclassified'`** — an unclassified item is one no source labelled,
   * so there is no tier to name, and every labelled item names one. The
   * feed renders an em dash for null. A `SENTIMENT_TIER_LABEL[item.tier]`
   * lookup without the null check reads `undefined`. */
  tier: SentimentTier | null
  /** The article itself. Opens in a new tab. */
  url: string
  /** The labelling source that produced `sentiment`; `null` with no label. */
  source: NewsLabelSource | null
  /** That source's audit status (Q22); `null` with no label. **A source is
   * `unaudited` until an audit run first moves it, and a void can put it
   * back** — never read that as "not demoted". The feed's *display only*
   * suffix keys on `'demoted'` alone. */
  sourceStatus: NewsSourceStatus | null
  /** The label that did **not** win display, when both sources labelled the
   * item; `null` otherwise. Shown on hover, never folded into `sentiment`. */
  otherLabel: NewsLabel | null
  /** `tag`: a vendor tagged some copy of the story to `ticker`. `headline`:
   * none did, and a rules label on a company the headline names did — the
   * feed says so, since the vendor never filed it there. */
  attributedBy: NewsAttribution
}

/** `sentiment_label.source` — the two Phase 3 labelling sources. */
export type NewsLabelSource = 'rules' | 'massive'

/** A labelling source's audit status: its `sentiment_source_status` row
 * (decision 13), which only the audit run writes. `unaudited` until a run
 * moves it. */
export type NewsSourceStatus = 'unaudited' | 'active' | 'demoted'

/** Why a feed item is filed under its ticker. */
export type NewsAttribution = 'tag' | 'headline'

/** One stored label, as `NewsItem.otherLabel` carries it. A stored label
 * always has a direction — `unclassified` is the absence of one. */
export interface NewsLabel {
  sentiment: 'bullish' | 'bearish' | 'neutral'
  tier: SentimentTier
  source: NewsLabelSource
  sourceStatus: NewsSourceStatus
  /** The pattern that fired, for a rules label; `null` for Massive. */
  ruleId: string | null
  /** The rules tier's matched phrase, or Massive's own text verbatim. */
  reasoning: string | null
}

/** A discovery reason's direction. `neutral` never qualifies (decision 21). */
export type MoverDirection = 'bullish' | 'bearish'

/** `rules`: at least one rules reason; `massive_only`: none. Rules rows rank
 * first — the server's order, which the panel never re-sorts. */
export type MoverRankGroup = 'rules' | 'massive_only'

/** The three discovery firehoses `/movers` reports freshness for. */
export type DiscoveryFeedName = 'alpaca_news' | 'finnhub_market' | 'massive_news'

/** One article a reason rests on, with that label's own text. */
export interface NewsMoverEvidence {
  articleId: number
  time: string
  reasoning: string | null
}

/** One (source, rule, direction) a mover was flagged by. Conflicting
 * directions are separate reasons, side by side, never netted. */
export interface NewsMoverReason {
  source: NewsLabelSource
  /** That source's audit status (Q22), from the same table `/api/news`
   * serves. The Movers panel's "unaudited" caption reads **this**, never the
   * feed's page: the feed can show no labelled item, or only the other
   * source's, while every row here rests on an unaudited label. */
  sourceStatus: NewsSourceStatus
  tier: SentimentTier
  ruleId: string | null
  /** `earnings`, `guidance`, … for a rules reason; `null` for Massive. */
  family: string | null
  direction: MoverDirection
  /** Newest first. Never empty. */
  articleIds: number[]
  evidence: NewsMoverEvidence[]
  latestAt: string
}

export interface NewsMoverArticle {
  id: number
  time: string
  headline: string
  url: string
  /** `null` when the vendor named none; never substituted. */
  publisher: string | null
}

/** One *Movers in the news* row, in the server's rank order. */
export interface NewsMover {
  ticker: string
  sector: string
  rankGroup: MoverRankGroup
  /** Rules first, then Massive; newest first within a source. */
  reasons: NewsMoverReason[]
  /** Distinct directions among the reasons, sorted. Two means they disagree. */
  directions: MoverDirection[]
  /** Newest first. */
  articles: NewsMoverArticle[]
  articleCount: number
  latestAt: string
  /** Average daily volume, shares, over `advSessions` completed sessions. */
  avgVolume: number
  advSessions: number
  /** **A decimal string** (`"41.20"`) — displayed verbatim, never parsed. */
  lastClose: string
  /** Date-only — format in UTC. */
  tradeabilitySessionDate: string
  tradeabilityCheckedAt: string
}

export interface DiscoveryFeedFreshness {
  feed: DiscoveryFeedName
  job: string
  scheduled: boolean
  lastSuccess: string | null
  lastFailure: string | null
  failing: boolean
  lastIngestedAt: string | null
  stale: boolean
  /** Last time the feed was known good; `null` when not stale, or stale and
   * never delivered. */
  staleSince: string | null
}

export interface DiscoveryEvaluation {
  job: string
  scheduled: boolean
  lastSuccess: string | null
  lastFailure: string | null
  failing: boolean
  lastCheckedAt: string | null
}

/** `GET /api/news/movers`. Two empty states, told apart by `feedsStale`. */
export interface NewsMovers {
  items: NewsMover[]
  lookback: NewsLookback
  /** The lookback's first instant; `null` for `all`. */
  since: string | null
  evaluatedAt: string
  /** Off-watch tickers with a qualifying signal in the lookback. */
  signalled: number
  watchedExcluded: number
  failedTradeability: number
  /** Signalled tickers with no cached tradeability verdict yet. */
  awaitingCheck: number
  feeds: DiscoveryFeedFreshness[]
  feedsStale: boolean
  /** Earliest `staleSince` among stale feeds that have delivered; `null`
   * when none is stale, or every stale feed never delivered. */
  staleSince: string | null
  evaluation: DiscoveryEvaluation
  sectorsAvailable: boolean
}

/** `?lookback` on `GET /api/news` — calendar days in ET, never a trailing
 * 24 hours. Same values as `news.ts`'s `Lookback`. */
export type NewsLookback = 'today' | '3d' | '1w' | '2w' | 'all'

/** `?scope`: the watch universe plus MARKET (the default), or everything. */
export type NewsScope = 'watch' | 'all'

/** One page of `GET /api/news`. Offset pagination; the server is the one
 * sort, so the client never re-sorts `items`. */
export interface NewsFeed {
  items: NewsItem[]
  /** Rows matching the query, not rows on this page. */
  total: number
  limit: number
  offset: number
  hasMore: boolean
  lookback: NewsLookback
  scope: NewsScope
  sort: 'newest' | 'oldest'
  /** The lookback's lower bound as a UTC instant, or null for `all`. */
  since: string | null
  /** False until the SPDR holdings seed is built: every ticker files under
   * `Other` (MARKET still under `Macro`), and the page says why. */
  sectorsAvailable: boolean
  /** Date-only — format in UTC. */
  seedAsOf: string | null
}

/** One active manual watch. */
export interface ManualWatch {
  ticker: string
  addedAt: string
}

/** `GET /api/news/watch`, and the body of every successful watch write. */
export interface WatchList {
  /** Sorted by ticker. Only these are removable. */
  manual: ManualWatch[]
  /** Every symbol the watch tier polls. */
  symbols: number
  /** What the cap counts (Q13): active manual watches, and nothing else —
   * never the sector leaders, the Markets list or positions. */
  manualCount: number
  /** The manual-watch cap. Inclusive — the cap-th manual watch is
   * permitted, one more is a 409. */
  cap: number
  /** Manual watches still addable: `cap - manualCount`, floored at zero. */
  remaining: number
  positionUnderlyings: number
  positionsAsOf: string | null
  /** True until the SPDR seed is built: no sector leaders are in the
   * universe yet, so `symbols` is provisional. The cap is unaffected. */
  seedMissing: boolean
  /** False until the daily asset list has been fetched; until then an add
   * is refused with a 503 rather than accepted unvalidated. */
  assetListAvailable: boolean
  assetListFetchedAt: string | null
}

/** The sector `MARKET` items are filed under. Macro is a sector in the
 * feed's sense — "what is this story about" — even though it is not one in
 * the GICS sense the consensus panel uses. */
export const MACRO_SECTOR = 'Macro'

export type CalendarEventType =
  | 'earnings'
  | 'economic'
  | 'central-bank'
  | 'dividend'
  | 'geopolitical'
  | 'ipo'

export const CALENDAR_TYPE_LABEL: Record<CalendarEventType, string> = {
  earnings: 'Earnings',
  economic: 'Economic',
  'central-bank': 'Central bank',
  dividend: 'Dividend',
  geopolitical: 'Geopolitical',
  ipo: 'IPO',
}

export interface CalendarEvent {
  id: string
  /** The **Eastern** session the event falls on, as a calendar date.
   *
   * Carried separately from `at` rather than derived from it, because
   * deriving it is the bug: `2026-08-12T00:00:00Z` is midnight UTC, which
   * is 8pm ET on **August 11**, so an ex-dividend date stored as an instant
   * groups under the day before the one it is. Grouping runs off this
   * field, and `news.test.ts` pins that every timed event's ET date matches
   * it — the same trap `formatExpiry` documents, one screen over. */
  date: string
  /** The scheduled instant, or `null` when the event is a date rather than
   * a time.
   *
   * An ex-dividend date and a trade-council session have no 8:30am; they
   * are properties of a day. Storing a placeholder midnight for them is how
   * a row ends up reading "7:00 PM" for something that never had a time,
   * and on the wrong day at that. */
  at: string | null
  type: CalendarEventType
  title: string
  ticker: string | null
  /** Where the row came from. Only `manual` rows are `editable`. */
  source: CalendarSource
  /** True only for `source === 'manual'` (decision 9): the only rows
   * `PUT`/`DELETE /api/calendar/manual/{id}` accept. */
  editable: boolean
  /** Earnings only: a **session**, never a time (decision 7). Rendered
   * "Before open" / "After close" / "During market hours". */
  session: EarningsSession | null
  /** The figures are **decimal strings** — the reported digits are the
   * fact, so they render verbatim and are never parsed to float for
   * display. `estimate` is the earnings consensus (Finnhub's). */
  estimate: string | null
  /** On an **economic** row: the release's first print (spec R6/R7),
   * already rounded by the server to the series' display decimals — render
   * the string verbatim, never parse it. `null` unless `valueState` is
   * `'filled'`. */
  prior: string | null
  actual: string | null
  /** Economic rows only, `null` on every other kind (spec R8). */
  valueState: CalendarValueState | null
  /** Economic rows: `'computed from FRED's levels: <SERIES>'` when filled,
   * the reason when unavailable, `null` while upcoming or awaiting. Shown
   * on hover/focus beside the figure. */
  valueNote: string | null
  /** `'unavailable'` on every economic row and `null` on every other kind
   * (Q3): no free source sells a release consensus, and the panel says so
   * in words rather than leaving a blank. */
  consensus: 'unavailable' | null
  /** On an economic row, the series' unit label from the seed — e.g.
   * `'% m/m'`, `'K'`, `'$B'`, `'K SAAR'` (spec R7; R6's "unitLabel"). */
  unit: string | null
  /** IPO only (Q15). Each may be null — a `filed` row is mostly empty. */
  exchange: string | null
  shares: number | null
  priceLow: string | null
  priceHigh: string | null
  ipoStatus: IpoStatus | null
}

export type CalendarSource = 'finnhub' | 'alpaca' | 'fred' | 'seed' | 'manual'

export type EarningsSession = 'bmo' | 'amc' | 'dmh'

export type IpoStatus = 'expected' | 'filed' | 'priced' | 'withdrawn'

/** One Eastern date of `GET /api/calendar`, events in the server's display
 * order (all-day rows first). */
export interface CalendarRangeDay {
  date: string
  events: CalendarEvent[]
}

export type CalendarSeedGapKind = 'no_file' | 'unpublished' | 'partial' | 'unreadable'

/** Something the panel must say about one central bank in one year
 * (decision 8). `bank` is null on `unreadable`: the whole year's file
 * failed validation. `reason` is the server's sentence, shown as is. */
export interface CalendarSeedGap {
  bank: string | null
  year: number
  kind: CalendarSeedGapKind
  reason: string
  /** `partial` only: the first date the seed covers. */
  coversFrom: string | null
}

export type CalendarJobName =
  | 'calendar_earnings'
  | 'calendar_ipo'
  | 'calendar_dividends'
  | 'calendar_releases'
  | 'calendar_central_banks'

export type CalendarJobState =
  | 'scheduler_not_running'
  | 'not_scheduled'
  | 'never_run'
  | 'ok'
  | 'fresh_at_start'
  | 'skipped'
  | 'failing'
  | 'access_denied'

/** One calendar job's freshness. Instants are UTC; `message` is one
 * sentence written for the panel, its times already in ET. */
export interface CalendarJobNotice {
  job: CalendarJobName
  kinds: CalendarEventType[]
  state: CalendarJobState
  accessDenied: boolean
  lastSuccess: string | null
  lastFailure: string | null
  lastErrorType: string | null
  lastSkipped: string | null
  lastSkipReason: string | null
  freshAsOf: string | null
  nextRun: string | null
  /** The last Eastern date the newest known fetch asked about. Dates after
   * it are **not covered** — an empty day there is "not asked", never
   * "nothing scheduled". */
  coveredThrough: string | null
  rowsInRange: number
  message: string
}

export interface CalendarNotices {
  seedGaps: CalendarSeedGap[]
  jobs: CalendarJobNotice[]
}

/** An economic release's first print, derived on read by the server (spec
 * R8), never stored: `upcoming` before the release time, `awaiting` once
 * released with no value yet (within 7 days), `filled` once a value is
 * stored, `unavailable` after 7 days without one — or at once when FRED
 * refuses the series. */
export type CalendarValueState = 'upcoming' | 'awaiting' | 'filled' | 'unavailable'

/** `GET /api/calendar?from&to`: the live rows of an Eastern date range. */
export interface CalendarRange {
  start: string
  end: string
  maxSpanDays: number
  /** Only dates with at least one event, ascending. */
  days: CalendarRangeDay[]
  total: number
  notices: CalendarNotices
}

/** The body of `POST`/`PUT /api/calendar/manual`. `at` carries an offset
 * and its Eastern date must be `date`; omitted, the row is date-only. */
export interface ManualCalendarEntry {
  title: string
  date: string
  at?: string | null
}

export interface OptionContract {
  symbol: string
  strike: number
  /** YYYY-MM-DD. A calendar date, not an instant — render it with
   * formatExpiry, which parses UTC. Formatting it in ET shows the
   * previous day. */
  expiration: string
  type: 'call' | 'put'
  /** The last print, else the session's close, else the quote mid. **Null on
   * a contract that has never traded and has no quote** — 26 of 100 on the
   * recorded NVDA page. Not guaranteed to sit inside `[bid, ask]`: a print is
   * a fact about the past and a spread is a fact about now. (A *position's*
   * `last` is a different number with a different invariant.) */
  last: number | null
  /** Yesterday's settle. Carried rather than derived so that `change` stays
   * anchored while `last` moves: a poll that re-marks the contract updates
   * the price and the change follows from this, instead of the two drifting
   * apart into a percentage measured against nothing. */
  previousClose: number | null
  change: number | null
  changePct: number | null
  /** **Null is not a zero bid.** Alpaca documents `bp: 0` as *"the security
   * has no active bid"*, and it is 49 of 100 contracts on a real NVDA page.
   * A mid taken from an invented bid is half the ask, and that mid is the
   * input to a derived IV — an invented number under the word IV. */
  bid: number | null
  ask: number | null
  /** Contracts traded this session. Null before the first print. */
  volume: number | null
  /** **Null means unavailable, and 0 means nobody holds one** — two
   * different facts, so the column renders them differently and never as a
   * blank. Decision 15: OPRA is paywalled on Basic and the one free
   * publisher forbids automated retrieval, so this arrives only where the
   * vendor happened to supply it. The *"highest open interest"* screen is
   * removed rather than ranking on nulls. */
  openInterest: number | null
  /** Implied volatility, vendor-solved where Alpaca's own Black-Scholes
   * succeeded and derived locally where it did not. Null where neither
   * worked. Which of the two a number came from arrives as `ivSource`,
   * which this interface deliberately does **not** declare — it is a
   * documented server-side addition (`tests/api/test_schema_contract.py`),
   * read structurally by `ivSourceOf` in `markets.ts`. */
  iv: number | null
}

export interface ChainSpec {
  symbol: string
  baseIv: number
  /** Scales volume and open interest. SPY trades orders of magnitude more
   * contracts than MSFT, and a chain where every name is equally busy
   * makes "most volume" meaningless. */
  liquidity: number
  seed: number
}

/** Whether the session a figure was measured over had finished.
 *
 * The Volume column means two things and has to say which: during a session
 * it is *traded so far today*, and outside one it is *traded last session* --
 * because a blank column at the weekend answers nobody. A reader who cannot
 * tell them apart compares a partial day against a full one and concludes a
 * stock is quiet when it is mid-morning.
 *
 * The server decides this, from the market calendar. Do not re-derive it from
 * the clock here: `new Date()` is browser-local and every session boundary in
 * this app is a New York one, half-days included. */
export type SessionState = 'in_progress' | 'completed'

export interface StockQuote {
  symbol: string
  name: string
  price: number
  /** The **vendor's** observation timestamp for `price`, exactly as on
   * {@link UnderlyingQuote.at} and from the same server-side helper. This is
   * the payload the shared quote map is polled from, so this is the stamp
   * decision 18's rule 2 orders a poll against a push on. */
  at: string
  /** Yesterday's close — the **basis**, and the only form the daily move
   * takes on this wire. Rule 4 derives `change` and `changePct` from it at
   * read time (`changeOf` / `changePctOf` in `quotes.ts`), because two
   * writers storing a price and a change independently is how a row reports
   * +1.2% beside a price that is down.
   *
   * It is served rather than recovered as `price - change` for a second
   * reason, measured: every money field crosses the wire as an IEEE double,
   * so that subtraction is a third rounding on two already-rounded numbers.
   * On a penny-wide quote the mid lands on a half-cent routinely, and the
   * recovered close then renders a different cent than the server's own —
   * including `+$0.00` in bullish green for a move that really happened.
   *
   * **Null where there is no previous daily bar.** Never 0 — unchanged and
   * unknown are different facts in a column of dollars. */
  previousClose: number | null
  /** Shares traded over the session named by `volumeSession` and
   * `volumeDate`. **Null, not 0**: a zero claims the symbol did not trade. */
  volume: number | null
  /** Which of the two things `volume` means. Null exactly when `volume` is,
   * which is a symbol with no daily bar anywhere in the window. */
  volumeSession: SessionState | null
  /** The trading date `volume` covers, so the column can name the day rather
   * than say "last session". ISO date, parsed as UTC midnight like every
   * other date-only value here — see `formatExpiry`.
   *
   * Per row rather than per table: in the first minutes of a session one
   * symbol can have today's bar while another has not printed yet. */
  volumeDate: string | null
  /** Average daily share volume. Carried per name rather than drawn from
   * one range, because a uniform draw made COST as busy as NVDA and turned
   * "most active" into a reshuffle of the same list.
   *
   * It is also the denominator of relative volume, which is what "trending
   * now" actually means: 4x its usual volume is a stock something is
   * happening to, where raw volume only ever finds the same mega caps. */
  avgVolume: number | null
  /** **Dollars**, as the server sends them (it scales Finnhub's millions
   * exactly), or **null for a fund**. Not billions: the Phase 1 fixtures used
   * billions, and reading live dollars that way printed NVDA as
   * "$5434790884.05T". An ETF has no market
   * capitalisation. Rendering that as 0 would sort SPY below every real
   * company and read as a fund worth nothing, so the column shows an em
   * dash and the ranking sorts nulls last rather than treating them as
   * zero. */
  marketCap: number | null
  /** An exchange-traded fund, from the server's curated universe. Never
   * inferred from a null `marketCap`, which also means a vendor outage or a
   * symbol not fetched yet — only a fund's empty cell reads "ETF". */
  isFund: boolean
}

/** Which of the one quote map's two writers put a price there.
 *
 * Client-side only, and deliberately absent from every REST model: which
 * endpoint a row arrived on is something the caller knows at the call site,
 * and a server-asserted `'poll'` would be a second copy of that fact to
 * disagree with. */
export type QuoteSource = 'stream' | 'poll'

/** One symbol's live price, merged from both writers — decision 18.
 *
 * **This is the live map's entry type, and the live map is empty on a cold
 * start.** A symbol with no entry is a symbol with no live quote; the caller
 * renders whatever its own query row says and never a fixture. (`underlyings`
 * is the Phase 1 fixture map, pre-seeded with invented prices and moved by
 * the mock random walks. It is not this and the two must not be confused —
 * writing real quotes into it would leave every never-polled symbol
 * rendering an invented price indistinguishable from a real one.)
 *
 * `price`, `at` and `source` travel together and describe one observation:
 * `at` is when the vendor saw *this* price and `source` is which writer
 * carried it. The remaining fields are the **poll's** alone — the stream
 * carries a price and nothing else — so a stream write leaves them exactly
 * as it found them.
 *
 * Nothing derived is stored here. See `changeOf` / `changePctOf`. */
export interface LiveQuote {
  symbol: string
  price: number
  /** The vendor's observation timestamp for `price`. The merge orders on
   * this and on nothing else — never on arrival order, never on a clock
   * read on this side of the wire. */
  at: string
  source: QuoteSource
  /** Yesterday's close, and the only basis there is for a change. **Null
   * means there is no basis to measure a move from** — a newly listed name,
   * or one that did not trade the previous session — and the selectors
   * return null rather than a 0.00 that would claim the price was
   * unchanged. Poll-only. */
  previousClose: number | null
  /** Shares traded over the session named by `volumeSession`. Poll-only. */
  volume: number | null
  volumeSession: SessionState | null
  volumeDate: string | null
  /** The denominator of relative volume. Poll-only. */
  avgVolume: number | null
  /** Null for a fund, never 0. Poll-only. */
  marketCap: number | null
}

export type StrategyStatus = 'draft' | 'backtest' | 'paper' | 'active' | 'retired'

export interface Strategy {
  id: string
  name: string
  version: number
  status: StrategyStatus
  backtest: { winRate: number; profitFactor: number; maxDrawdown: number; trades: number }
  /** Closed live trades **this strategy** placed — all of them validated, by
   * construction. A strategy trades its own setups, and a setup match is what
   * *makes* a trade validated (§6.2).
   *
   * This field carried a note asking for a validated/unvalidated split to be
   * added here. It should not be: the unvalidated bucket is LLM-originated
   * trades with **no setup match**, which is precisely why they cannot be
   * attributed to a strategy. They live account-wide in `LLM_ORIGINATION`
   * and nowhere else, exactly as §6.4's "their own P&L bucket" describes.
   *
   * So the Dashboard's figure was already validated-only. What it was missing
   * was *saying so* — §8.1 wants the exclusion named, and the count comes
   * from `LLM_ORIGINATION.unvalidated`, not from here. */
  live: { winRate: number; profitFactor: number; maxDrawdown: number; trades: number } | null
}

export type ChatRole = 'user' | 'assistant'

/** A strategy the assistant offered.
 *
 * Carries no YAML body: the declarative document, its JSON Schema and the
 * indicator whitelist are Phase 4, and a proposal that printed rules the
 * validator has never seen would be inviting someone to trust them. `rules`
 * is prose describing intent, which is all a proposal can honestly be before
 * the schema exists to check it against.
 *
 * Accepting one lands a `draft` — never anything further along. PRD.md §5.3's
 * promotion gate is what moves a strategy past that, and the whole point of
 * the gate is that nothing skips it. */
export interface StrategyProposal {
  name: string
  summary: string
  rules: string[]
}

export interface ChatMessage {
  id: string
  role: ChatRole
  text: string
  at: string
  proposal: StrategyProposal | null
}

/** One scripted reply.
 *
 * **This is a shell, not a model.** Phase 1 is mock data and the LLM layer is
 * Phase 4, so replies are matched from a fixed table and the panel says so on
 * screen. A chat that answered plausibly while being scripted would be the
 * most misleading thing in the app — everything else here is visibly a
 * fixture, but a convincing sentence reads as a considered answer.
 *
 * Keyword-routed rather than sequential so a question gets a relevant reply,
 * and deterministic either way: same input, same output, no PRNG. */
export interface ChatScript {
  /** Tested against the user's message, lowercased. */
  match: RegExp
  reply: string
  proposal: StrategyProposal | null
}

/** A conversation you have finished with.
 *
 * The transcript is stored **verbatim rather than replayed** through
 * `CHAT_SCRIPT`. An archived conversation is a record of what was actually
 * said at the time; regenerating the replies from today's script would
 * quietly rewrite history the next time the table changes, which is the one
 * thing a history is supposed to be proof against.
 *
 * `title` is derived once, on archive, and stored — see `conversationTitle`
 * in `research.ts`. Deriving it at render time would be re-deriving a
 * constant on every paint for no benefit.
 */
export interface ArchivedChat {
  id: string
  title: string
  /** When the conversation was archived, not when it started. */
  at: string
  messages: ChatMessage[]
}

export interface Trend {
  changePct: number
  comparedTo: string
}

/** Everything that belongs to the *account* rather than to the strategy.
 * Paper and Cash are two different accounts holding different money, so the
 * Paper/Cash toggle has to move all of it — rendering paper's balance, or
 * paper's positions, while Cash is live misreports real money.
 *
 * Win rate is deliberately absent: it's a property of the selected
 * strategy, and it comes off STRATEGIES.live (see the Dashboard).
 *
 * Positions and activity are keyed here as of the Activity page. They were
 * previously a single shared set, which meant Flatten in either mode
 * cleared both books — fine while nothing rendered a per-account position
 * list, wrong the moment Activity did. Note the tradeoff PRD.md §3 calls
 * out: Activity has no Paper/Cash switch on it, so the header carries a
 * read-only account badge to say which book is on screen.
 *
 * The balance fields landed here with the Account page rather than becoming
 * a second account-keyed map beside this one. They are account-scoped for
 * exactly the reason everything else here is, and a parallel
 * `ACCOUNT_SUMMARY[mode]` would be a second place to forget to update. */
export interface AccountSnapshot {
  portfolioHistory: PricePoint[]
  volume24h: number
  balanceTrend: Trend
  volumeTrend: Trend
  positions: Position[]
  activity: ActivityItem[]
  workingOrders: WorkingOrder[]
  /** Total cash in the account, whatever its settlement state.
   *
   * There was a `settled`/`unsettled` split here, removed deliberately:
   * **Alpaca's account endpoint publishes no settlement breakdown**, so both
   * numbers would have been derived from activity dates with nothing to
   * validate them against. See PRD.md §8.6 before adding it back. */
  cash: number
  /** What the broker will let you spend. Paper is a margin account, so this
   * is 2× cash; the Cash account has no margin, so it is *less* than cash.
   * The gap is whatever the broker is holding — the account endpoint reports
   * the figure, never its composition. */
  buyingPower: number
  /** Always ≤ `buyingPower`: **options are not marginable**, so on the
   * margin account this is cash rather than twice it. Sizing an option
   * order against equity buying power overstates capacity by 2× — which is
   * why the two are separate fields instead of one number the caller
   * halves.
   *
   * This is the figure that actually binds an options trader on a margin
   * account, which is why its absence would matter and the settlement split's
   * does not. */
  optionsBuyingPower: number
}

export const ACCOUNT_LABEL: Record<AccountMode, string> = {
  paper: 'Paper',
  cash: 'Cash',
}

/** One of the five ceilings in CLAUDE.md rule 4 / PRD.md §4.
 *
 * `min` and `max` are the editable range, not the enforced one — the engine
 * enforces (rule 4) and this range only stops the *field* from accepting a
 * value no ceiling could sensibly take. They are per-limit rather than one
 * shared 0–100 because `max_concurrent_positions` is a count and the rest
 * are percentages, and a count of 100 concurrent option positions on this
 * account is not a limit, it is the absence of one. */
/** The five keys, as a union rather than a bare string.
 *
 * Both order tickets look a ceiling up by key. A typo in that lookup returns
 * "no limit configured", which is indistinguishable from a real absence at
 * runtime — so it is worth making it a compile error instead. */
export type RiskLimitKey =
  | 'max_risk_per_trade_pct'
  | 'max_daily_loss_pct'
  | 'max_concurrent_positions'
  | 'max_exposure_per_underlying'
  | 'max_net_directional_pct'

export interface RiskLimit {
  key: RiskLimitKey
  label: string
  /** The configured ceiling, or **null when no ceiling is configured**.
   *
   * Nullable because the server declares it nullable (`JsonMoney | None` in
   * `schemas.py`), and the nullability is the point rather than an
   * oversight. Null is not zero, not the shipped default, and not an omitted
   * row — the key is still served, because a page cannot say "no ceiling
   * configured" about a row it never received.
   *
   * Never substitute a number for it. The two order tickets once did this
   * lookup themselves with different fallbacks, `?? 7` in one and `?? 0` in
   * the other, so one reported a ceiling nobody had set and the other
   * reported every trade as over-limit. `riskLimitFor` returns
   * `number | null` for the same reason. */
  value: number | null
  unit: '%' | 'count'
  min: number
  max: number
  /** What this ceiling actually constrains, in one line. The Settings page
   * renders it beside the field: "25%" tells you nothing about whether it
   * is measured against equity or against the position. */
  help: string
}

/** Which kind of setting an audit row describes.
 *
 * PRD.md §4 asks for an audit log on the five risk limits. Feed and
 * notification changes are in the same log rather than in logs of their
 * own, because all three answer the same question at 3pm on a bad day —
 * "did someone change something first?" — and three separate logs is three
 * places to look.
 *
 * Feed changes belong here specifically: switching historical equity bars
 * from SIP to IEX silently reinterprets every `min_avg_volume` in every
 * strategy YAML, since IEX is ~2.5% of US volume (CLAUDE.md). Nothing about
 * that is visible in the strategy document afterwards.
 *
 * `watchlist` (Phase 3 decision 21) is a manual watch added or removed via
 * `POST`/`DELETE /api/news/watch/{ticker}`. It belongs here rather than
 * beside calendar notes because a watch changes what is polled and graded,
 * and grading governs what the scanner may read.
 *
 * `sentiment` (Phase 3 decision 13) is a source's audit status changing —
 * `field` the source, the two values its old and new status. Only the weekly
 * audit run writes it; there is no human route to change a status. Mirrors
 * `AuditCategory` in `corollary/api/schemas.py` and `AUDIT_CATEGORIES` in
 * `db/models.py`. `account` (rule 5) is a Cash session confirmed or ended —
 * `field` `cash_session`, values `inactive` or `active ••••1234`. */
export type AuditCategory = 'risk' | 'feed' | 'notification' | 'watchlist' | 'sentiment' | 'account'

export interface AuditLogEntry {
  id: string
  time: string
  category: AuditCategory
  /** The stored field key — `max_risk_per_trade_pct`, not "Max risk per
   * trade". Resolved to a label for display by `auditFieldLabel` in
   * settings.ts, so the log stays a record of what changed rather than of
   * how it was worded on the day. */
  field: string
  previousValue: string
  newValue: string
}

/** The routable events: PRD.md §10's eight, six operator events, one engine record
 * (`spdr_seed_amended`, owner decision 2026-09-30: an NPORT-P/A adopted into the
 * SPDR sector seed — emitted by the `spdr_holdings` job, not by a human action),
 * and the self-audit's two transitions (`sentiment_demoted`,
 * `sentiment_repromoted`, Phase 3 decisions 13 and 14 — emitted by the weekly
 * audit run when a source's status changes). `sentiment_audit_voided` records
 * a run voided by `scripts/void_audit_run.py` and the statuses it restored
 * (remainder spec R4) -- never a re-promotion. `sentiment_audit_requested` is
 * the seventh operator event: an audit run started by hand from Settings.
 *
 * The owner's call: "any action i do should be put into the discord". So a
 * human halt or resume, and every change to risk limits, data feeds or the
 * routing matrix itself, is an event too — and so is adding or removing a
 * manual news watch (`watchlist_changed`, Phase 3 decision 21, on the same
 * terms as the config events), and so is adding, editing or removing a
 * manual calendar entry (`calendar_changed`, Phase 3 decisions 9 and 20 —
 * notified, though never audit-logged). Only actions that reach the server
 * notify — client-only toggles gain an event when they gain an endpoint.
 *
 * A key, not the display string. The routing matrix, the severity map and
 * the emitted notifications all have to agree about which event this is,
 * and agreeing on `'engine_error'` survives someone rewording the label —
 * which the table in PRD.md §10 has already done once, curly apostrophe
 * included. */
export type NotificationEvent =
  | 'order_filled'
  | 'order_rejected'
  | 'stop_loss_hit'
  | 'daily_loss_halt'
  | 'engine_error'
  | 'operator_halt'
  | 'operator_resume'
  | 'price_alert'
  | 'recommendations_ready'
  | 'strategy_promotion'
  | 'risk_limits_changed'
  | 'data_feeds_changed'
  | 'notification_routes_changed'
  | 'watchlist_changed'
  | 'spdr_seed_amended'
  | 'sentiment_demoted'
  | 'sentiment_repromoted'
  | 'sentiment_audit_voided'
  | 'sentiment_audit_requested'
  | 'calendar_changed'
  | 'cash_session_confirmed'
  | 'cash_session_ended'

export const NOTIFICATION_EVENT_LABEL: Record<NotificationEvent, string> = {
  order_filled: 'Order filled',
  order_rejected: 'Order rejected',
  stop_loss_hit: 'Stop loss hit',
  daily_loss_halt: 'Daily loss halt',
  engine_error: 'Engine error / dead-man’s switch',
  operator_halt: 'Engine halted by operator',
  operator_resume: 'Engine resumed by operator',
  price_alert: 'Price alert on a recommended trade',
  recommendations_ready: 'New recommendations ready',
  strategy_promotion: 'Strategy promotion eligible',
  risk_limits_changed: 'Risk limits changed',
  data_feeds_changed: 'Data feeds changed',
  notification_routes_changed: 'Notification routing changed',
  watchlist_changed: 'News watchlist changed',
  spdr_seed_amended: 'SPDR seed amended',
  sentiment_demoted: 'Sentiment source demoted',
  sentiment_repromoted: 'Sentiment source re-promoted',
  sentiment_audit_voided: 'Sentiment audit run voided',
  sentiment_audit_requested: 'Sentiment audit started by operator',
  calendar_changed: 'Calendar entry changed',
  cash_session_confirmed: 'Cash session confirmed',
  cash_session_ended: 'Cash session ended',
}

/** Routing per channel.
 *
 * These are **defaults**, not invariants. PRD.md §10's table describes the
 * shipped state; Settings may change any cell, including a bell one. That
 * is a deliberate decision — see the critical-event confirm in
 * `isCriticalEvent` (settings.ts), which is what stops a rule-9 dead-man's
 * switch alert from being routed silently to nowhere. */
export interface NotificationRoute {
  event: NotificationEvent
  bell: boolean
  discord: boolean
}

/** How loud a notification is. Stored by the engine **as raised**, so a later
 * change to the frontend's event→severity map cannot recolour history — see
 * `severityFor` in `notifications.ts` for which one wins. */
export type NotificationSeverity = 'critical' | 'warning' | 'info'

/** One delivered bell notification — the shape `GET /api/notifications`
 * serves (`NotificationItem` in `corollary/api/schemas.py`, mirrored by
 * `tests/api/test_schema_contract.py`; keep the names exact).
 *
 * `title` is the **engine's own heading**, which is not always the event
 * label: a halt recorded after its fault cleared is titled so. The event
 * label (`NOTIFICATION_EVENT_LABEL`) is what the routing matrix and the
 * accessible names use; the title is what the row reads.
 *
 * `account` is the book the event happened in, or **null** for an event
 * that belongs to no book: an engine error is not paper's or cash's, and
 * hiding it because the other account is selected would hide the one class
 * of event you most need to see. Everything else is account-scoped for the
 * same reason positions are — a paper fill announcing itself while Cash is
 * live misreports which money moved. */
export interface Notification {
  id: string
  /** ISO-8601 UTC. Displayed in America/New_York through `format.ts`. */
  time: string
  event: NotificationEvent
  severity: NotificationSeverity
  title: string
  /** The specifics: which contract, what price, which rule rejected it.
   * The title says what kind of thing happened; this says what happened. */
  detail: string
  read: boolean
  account: AccountMode | null
  /** Traces the event back through scan → risk → order → fill (CLAUDE.md's
   * structured logging). Not rendered as prose; carried so a notification
   * can be matched to its log lines. */
  correlationId: string
}

export interface DataSourceStatus {
  name: string
  status: 'connected' | 'degraded' | 'disconnected'
  detail: string
}

/** Which Alpaca data plan the account is on.
 *
 * This is a *fact* about the account, not a preference — you cannot select
 * your way onto OPRA. It is here because it gates which feed values are
 * legal, and because the numbers it determines (equity stream symbols,
 * option stream quotes, requests per minute) are the reason this app has a
 * 400ms stream scoped to open positions *and* a separate 2s poll across
 * everything else. */
export type DataPlan = 'basic' | 'algo_trader_plus'

export interface DataPlanCaps {
  label: string
  monthlyUsd: number
  /** The **equity** websocket's symbol cap, or null for unlimited.
   *
   * Deliberately named for the stream it governs: the websocket cap is *two*
   * budgets and not one, and `optionStreamQuotes` carries the other. Anything
   * rendering either must say which stream it means — "capped at 30 symbols"
   * was on three screens before `56e7041`, and it was describing a pool that
   * does not exist. */
  streamSymbols: number | null
  /** The **option** websocket's quote budget. Never null: unlimited is an
   * equities-only sentinel, and the paid plan raises options from 200 to
   * 1,000 rather than removing the ceiling (CLAUDE.md's Alpaca specifics;
   * decision 17 of the Phase 2 design). Every leg of every open position
   * spends one quote, which is why a book of positions streams and a page of
   * chains is polled. */
  optionStreamQuotes: number
  reqPerMin: number
}

export const DATA_PLANS: Record<DataPlan, DataPlanCaps> = {
  basic: {
    label: 'Basic (free)',
    monthlyUsd: 0,
    streamSymbols: 30,
    optionStreamQuotes: 200,
    reqPerMin: 200,
  },
  algo_trader_plus: {
    label: 'Algo Trader Plus',
    monthlyUsd: 99,
    streamSymbols: null,
    optionStreamQuotes: 1000,
    reqPerMin: 10_000,
  },
}

export type FeedKey = 'options' | 'stockHistorical' | 'stockRealtime'

/** A feed setting, mirroring one env var read only inside
 * `data/providers/alpaca.py`. Feed names are configuration and never
 * literals (CLAUDE.md), which is exactly why they are selectable here:
 * upgrading the plan sets all three and changes nothing else in the code. */
export interface DataFeed {
  key: FeedKey
  envVar: string
  label: string
  value: string
  help: string
}

/** Presence of one credential, and nothing else about it.
 *
 * There is no `value`, no `masked`, and no last-four, deliberately: rule 6
 * says the UI never renders a key, and `PK••••4F2A` renders four characters
 * of one. Presence is the entire answer the page is allowed to give, and it
 * happens to be the only one worth having — you cannot fix a wrong key by
 * squinting at its suffix.
 *
 * `optional` is what keeps the page from crying wolf: the live keys are
 * *meant* to be absent until Phase 7, so their absence renders as a plain
 * fact rather than a warning. */
export interface ApiKeyPresence {
  envVar: string
  purpose: string
  present: boolean
  optional: boolean
}

/* -------------------------------------------------------------------------
 * Wire responses
 *
 * Shapes that exist only at the API boundary — an envelope, a stated error,
 * a balances read — rather than things the pages model in their own right.
 * They live here with the rest of the contract so there is one home for
 * "what the server sends", the same reason `mockData.ts` was split in the
 * first place.
 *
 * None of these are in `tests/api/test_schema_contract.py`'s `MIRRORED` map
 * yet, which is why they can be added at all: that test pins the twenty
 * interfaces and ten unions above field-for-field against
 * `corollary/api/schemas.py`, and renaming one of those breaks a Python
 * test. These were written from the same file by hand and match it as of
 * step 7; adding them to `MIRRORED` later is a Python-side change and needs
 * no edit here.
 * ---------------------------------------------------------------------- */

/** One page of a long list.
 *
 * `total` is **rows matching the query**, not rows on this page, and the
 * Activity header cards are folded over every trade server-side rather than
 * over `items` — a lifetime figure computed from a window means something
 * narrower than the word. `page` is **zero-based**, which `usePagination`
 * (1-based, client-side) is not; the two are different objects. */
export interface Page<ItemT> {
  items: ItemT[]
  total: number
  page: number
  pageSize: number
  hasMore: boolean
}

/** The stated condition behind every non-2xx, including FastAPI's own 404
 * and 422. `code` is stable and machine-readable — branch on it, never on
 * the prose, which is written for a human and may be reworded. */
export interface ApiErrorBody {
  code: string
  message: string
}

/** How the broker classifies the account's margin. `pdt` is a pattern-day-
 * trader account at 4× intraday; `cash` has no leverage at all. */
export type MarginClassName = 'cash' | 'reg_t' | 'pdt' | 'unknown'

export interface MarginSummary {
  multiplier: number
  marginClass: MarginClassName
  label: string
  note: string
}

/** `GET /api/account` — balances, margin class and options entitlement for
 * one book.
 *
 * `derivedEquity`, `equityReconciles` and `equityDifference` are the
 * server's own arithmetic against the broker's `equity`, not something to
 * recompute in the browser: client-side money arithmetic is display-only,
 * and a second derivation that disagreed would have no way to say which one
 * is right.
 *
 * `cashAccountAvailable` is what the account toggle reads. When it is false
 * the Cash control disables with `cashAccountUnavailableReason` stated —
 * the same condition that answers `?account=cash` with a 409 rather than
 * with paper's numbers under the other book's name. */
export interface AccountResponse {
  account: AccountMode
  status: string
  currency: string
  cash: number
  equity: number
  lastEquity: number
  dayChange: number
  balanceTrend: Trend | null
  buyingPower: number
  optionsBuyingPower: number | null
  longMarketValue: number
  shortMarketValue: number
  netPositionValue: number
  grossPositionValue: number | null
  derivedEquity: number
  equityReconciles: boolean
  equityDifference: number
  margin: MarginSummary
  optionsApprovedLevel: number | null
  optionsTradingLevel: number | null
  tradingBlocked: boolean
  accountBlocked: boolean
  transfersBlocked: boolean
  cashAccountAvailable: boolean
  cashAccountUnavailableReason: string | null
  missingLiveCredentialEnvVars: string[]
  /** `••••1234` — the last four characters of this account's number, the only
   * form the server ever sends (rule 6). `null` when the broker reported no
   * number long enough to mask. The Cash confirm shows it and posts it back
   * to `/api/account/cash-session` as `accountNumber`. */
  accountNumberMasked: string | null
}

/** `GET` / `POST /api/account/cash-session` — rule 5's server-checked Cash
 * session, held in engine memory only, so a restart has none. `POST` takes
 * `{ accountNumber }`: the masked number (`••••1234`) the confirm dialog
 * showed, which the server checks against the live account it reads itself.
 * Inactive means every other field is null. `balance` is the live equity as
 * the server read it at confirmation — a **decimal string**, not a number. */
export interface CashSessionState {
  active: boolean
  accountNumberMasked: string | null
  confirmedAt: string | null
  balance: string | null
}

/** One point on the broker's own equity curve. Every figure is nullable:
 * Alpaca returns nulls for sessions it has no record of, and a zero there
 * would draw a crash that never happened. */
export interface EquityCurvePoint {
  at: string // ISO datetime
  equity: number | null
  profitLoss: number | null
  profitLossPct: number | null
}

/** `GET /api/account/history` — Alpaca's equity curve, with t₀ marked.
 *
 * `t0` is when Corollary first ran, written once and never rewritten, and
 * `pointsBeforeT0` is how much of this curve predates it. `null` there is
 * *unknown*, not zero: zero would claim the whole curve as Corollary's,
 * which beside a strategy win rate is a claim about who made the money. */
export interface PortfolioHistoryResponse {
  account: AccountMode
  period: string
  timeframe: string
  baseValue: number | null
  baseValueAsof: string | null // ISO date
  points: EquityCurvePoint[]
  t0: string | null // ISO datetime
  pointsBeforeT0: number | null
}

/** `GET /api/engine/state` — the halt state and the start marker.
 *
 * `halted` is the cold-start default: the engine comes up halted until its
 * opening snapshot succeeds, and rule 9 requires an explicit human resume
 * out of any halt. Nothing in the client may call resume automatically. */
export interface EngineStateResponse {
  halted: boolean
  haltedReason: string | null
  haltedAt: string | null // ISO datetime
  t0: string | null // ISO datetime
}

/* -------------------------------------------------------------------------
 * `/api/ws` — the live socket's wire shapes
 *
 * Mirrors `corollary/api/schemas.py`'s `Ws*` models, camelCase as
 * `ApiModel`'s alias generator emits them. The parsing lives in
 * `liveSocket.ts`; these are only the shapes.
 *
 * **Three server kinds, discriminated on `type`, and a fourth is a decision
 * rather than an addition.** Engine halt state and notifications are polled
 * at 15s and must not migrate here: rule 9 halts *because* the socket
 * closed, so a halt announcement cannot ride the thing whose closure caused
 * it, and a broken client socket has to stay distinguishable from a halted
 * engine or a human presses Resume on an engine nobody halted.
 * ---------------------------------------------------------------------- */

/** A best bid and offer as it leaves the vendor stream.
 *
 * **There is no `mid` on the wire and the client may not invent one.** The
 * midpoint is a derivation, and the judgement worth keeping — a crossed
 * quote has *no* midpoint, because a bid above an ask is a data error rather
 * than a tradeable market — lives in one place on each side. Here that place
 * is `liveSocket.ts#midOf`. */
export interface WsQuote {
  /** OCC for a contract, a plain ticker for an underlying. This socket
   * carries both; which vendor socket it arrived on is not the browser's
   * business. */
  symbol: string
  /** **Null when that side of the book is empty.** Alpaca sends `0`, which
   * it documents as "the security has no active bid"; a zero here would
   * claim someone is bidding nothing. */
  bid: number | null
  ask: number | null
  bidSize: number
  askSize: number
  /** The **vendor's** observation timestamp — never the server's receive
   * time and never this client's clock. The quote map's merge orders on it
   * and on nothing else. */
  at: string // ISO datetime
}

/** One `trade_updates` event: what the broker says happened to an order.
 *
 * Not a notification and not engine state. This is the broker reporting on
 * an order we placed; a *halt* is Corollary reporting on itself, and that
 * goes out on the 15s poll. */
export interface WsTradeUpdate {
  /** The vendor's event name — `new`, `fill`, `partial_fill`, `canceled`,
   * `rejected`, `expired` and a dozen more. A free string deliberately: the
   * vendor's set is open, and a union that has not heard of `calculated`
   * turns a real fill notice into a parse failure. */
  event: string
  at: string // ISO datetime
  orderId: string
  /** Empty on an `mleg` parent, where the parent is the structure and the
   * legs are the instruments. */
  symbol: string
  /** The order's status *after* this event. Free string, same reasoning as
   * `event`. */
  status: string
  /** Resolved server-side from the vendor's position intent. **Null on an
   * `mleg` parent**, which carries no intent at all — guessing one there is
   * how a buy-to-close gets booked as a new lot. */
  action: OrderSide | null
  quantity: number | null
  filledQuantity: number
  fillPrice: number | null
  fillQuantity: number | null
  /** **Signed on an `mleg` parent**: a negative average fill price is a net
   * credit. The sign is the fact, not a presentation choice. */
  filledAvgPrice: number | null
  /** The resulting position size, signed, as the broker sees it. */
  positionQuantity: number | null
}

export interface WsQuoteFrame {
  type: 'quote'
  quote: WsQuote
}

export interface WsTradeUpdateFrame {
  type: 'trade_update'
  update: WsTradeUpdate
}

/** A stated condition on a socket that has no status code to carry one.
 *
 * `ApiErrorBody` in the same position it occupies in the HTTP envelope, so
 * `api.ts#errorBodyOf` reads both. **A refusal does not close the socket and
 * is not fatal** — closing on one would make a rejected subscription look
 * exactly like a dead connection. */
export interface WsErrorFrame {
  type: 'error'
  error: ApiErrorBody
}

export type WsServerFrame = WsQuoteFrame | WsTradeUpdateFrame | WsErrorFrame

/** The delivery filter for **this connection only**. It does not reach the
 * vendor sockets.
 *
 * `symbols` has no default: `null` means every symbol the fan-out publishes
 * and spells itself, which reads differently from a forgotten field.
 * Applied whole or not at all — one malformed entry refuses the message and
 * the previous filter stands. */
export interface WsSubscribeMessage {
  type: 'subscribe'
  symbols: string[] | null
}

/** The Markets viewport hint — decision 18, and the producer is step 15 (b).
 *
 * Equity tickers only; an OCC contract here is a caller bug and is refused.
 * Not nullable: an empty list is *nothing is on screen*, which is what
 * scrolling away or leaving the page means. Bounded server-side at 64. */
export interface WsMarketsVisibleMessage {
  type: 'markets_visible'
  symbols: string[]
}

export type WsClientMessage = WsSubscribeMessage | WsMarketsVisibleMessage

// ---------------------------------------------------------------------------
// GET /api/settings/sentiment, POST /api/settings/sentiment/audit
// (Phase 3 step 6; mirrored from `corollary/api/schemas.py`)
// ---------------------------------------------------------------------------

/** `sentiment_accuracy.window`. */
export type SentimentWindow = '1h' | '1d'

/** `trailing_28d` is what demotion is judged on, `since_demotion` what
 * re-promotion is judged on (decision 13). */
export type SentimentAccuracyBasis = 'trailing_28d' | 'since_demotion'

export type AuditRunTrigger = 'scheduled' | 'manual'

export type AuditRunStatus = 'running' | 'succeeded' | 'failed'

/** `demote` for an unaudited or active source, `repromote` for a demoted one. */
export type SentimentEligibilityKind = 'demote' | 'repromote'

/** One `sentiment_accuracy` row's counts. **No percentage on the wire** —
 * derive it here, from `correct / graded`; `neutral` is in neither (Q5). */
export interface SentimentCounts {
  graded: number
  correct: number
  neutral: number
  /** Distinct sessions the graded directional labels span (R3). `null` on a
   * row written before the five-session floor existed: it carries no count,
   * so say so in words, and never read it as meeting the floor. */
  sessions: number | null
}

/** One window on one basis. `combined` is the figure transitions act on;
 * `watch` and `discovery` are decision 12's display-only split. */
export interface SentimentWindowAccuracy {
  window: SentimentWindow
  basis: SentimentAccuracyBasis
  combined: SentimentCounts
  watch: SentimentCounts
  discovery: SentimentCounts
}

/** `needed` more graded labels to reach the floor; `0` once reached.
 * `sessionsNeeded` more distinct sessions to reach `sessionFloor`; `0` once
 * reached. Both session fields are `null` together, exactly when the row
 * predates the session floor (R3). */
export interface SentimentWindowProgress {
  window: SentimentWindow
  graded: number
  needed: number
  sessions: number | null
  sessionsNeeded: number | null
}

/** Eligibility as of the last run. `asOfRunId: null` means nothing has been
 * counted on this basis yet, and every window reads `graded: 0`. */
export interface SentimentEligibility {
  kind: SentimentEligibilityKind
  basis: SentimentAccuracyBasis
  floor: number
  /** Distinct sessions each window needs (R3), from the server. Never
   * hardcode 5. `eligible` is the server's and already includes it. */
  sessionFloor: number
  eligible: boolean
  windows: SentimentWindowProgress[]
  asOfRunId: number | null
}

/** One source. `changedAt` is `null` exactly while unaudited: say "never
 * audited" (`neverAudited`), never show a date. `statusMissing` is `true`
 * when the source has no status row at all (a damaged database): `status`,
 * `changedAt` and `neverAudited` are then a display fallback, not a record,
 * so say the status is missing rather than "never audited". */
export interface SentimentSourceAudit {
  source: NewsLabelSource
  status: NewsSourceStatus
  changedAt: string | null
  neverAudited: boolean
  statusMissing: boolean
  reason: string | null
  accuracy: SentimentWindowAccuracy[]
  eligibility: SentimentEligibility
}

export interface AuditRunSummary {
  id: number
  trigger: AuditRunTrigger
  status: AuditRunStatus
  startedAt: string
  /** `null` exactly while `running`. */
  finishedAt: string | null
}

/** One audit run voided by `scripts/void_audit_run.py` (remainder spec R4).
 * `reason` is the operator's, as given. Display only: there is no control
 * that voids, demotes or re-promotes anywhere in the UI (R4, parent Q6). */
export interface VoidedAuditRun {
  id: number
  voidedAt: string
  reason: string
}

/** `GET /api/settings/sentiment`. `lastRun` is the newest **non-voided** run
 * in any state, and `accuracyRun` the newest non-voided succeeded one, which
 * every source's figures come from. A voided run never appears in either; it
 * is listed in `voidedRuns`, newest void first, and is empty when nothing has
 * been voided. `manualAvailableAt` is display only — the server enforces the
 * hourly limit (rule 4), and a voided manual run still holds it. */
export interface SentimentAuditStatus {
  sources: SentimentSourceAudit[]
  lastRun: AuditRunSummary | null
  accuracyRun: AuditRunSummary | null
  voidedRuns: VoidedAuditRun[]
  nextRunAt: string | null
  manualAvailableAt: string | null
}

/** `POST /api/settings/sentiment/audit`'s 202: the run committed its
 * `running` row (`runId`); read its outcome from `lastRun`. */
export interface SentimentAuditStarted {
  status: 'started'
  trigger: 'manual'
  runId: number
  requestedAt: string
}

/* -------------------------------------------------------------------------
 * The sentiment composite and Market Pulse (Phase 3 step 8, U7)
 *
 * Mirrors `corollary/api/schemas.py`'s `CompositeSummary`, `Composite`,
 * `CompositePrevious`, `CompositeComponent`, `MarketPulse`, `PulseVix`,
 * `PulseTopSector` and `PulseUnavailable`. Every number here is **display
 * only**: exact values arrive as JSON numbers (JsonMoney) and the server
 * computed them. Dates (`asOf`, `valueDate`, `date`, …) are bare
 * `YYYY-MM-DD` — format them in UTC; `computedAt` is an ISO instant.
 * ---------------------------------------------------------------------- */

/** C1: which way a higher raw value points. */
export type CompositeOrientation = 'greed_up' | 'fear_up'

/** Why a component is not in the average (rule 8: never silence). */
export type CompositeExclusion = 'forming' | 'stale' | 'no_variance' | 'no_value'

/** No Alpaca row at all, or rows but nothing usable. */
export type CompositeUnavailableCode = 'no_rows' | 'no_usable_components'

/** The composite's head (C10): the four fields News and Pulse both print,
 * built by one server function for both routes, so Pulse agrees with the
 * gauge to the digit. `Composite` extends it; Pulse embeds it bare. */
export interface CompositeSummary {
  /** Date-only — format in UTC. `null` when there is no composite. */
  asOf: string | null
  /** 0-100, or `null` when unavailable. */
  composite: number | null
  componentsAveraged: number
  componentsTotal: number
}

/** C9: the composite as of the session before `asOf`. */
export interface CompositePrevious {
  /** Date-only — format in UTC. */
  asOf: string
  composite: number | null
  componentsAveraged: number
}

/** One of the seven components, always present (rule 8). It replaced the
 * Phase 1 fixture's `SentimentComponent` in U8. */
export interface CompositeComponent {
  key: string
  name: string
  /** What the row is a proxy of, in a sentence (C2). */
  description: string
  /** The thing the component stands in for — C2's *Proxy of* column. */
  proxyOf: string
  /** What is actually measured, on this plan's data. */
  proxy: string
  /** The stored row's source, e.g. `alpaca_daily:sip` or `fred:VIXCLS`. */
  source: string | null
  /** The **latest** raw value, display only — never a series. `null` with
   * `no_value`. */
  rawValue: number | null
  rawLabel: string | null
  /** Date-only — format in UTC. */
  valueDate: string | null
  /** 0 or 1 when averaged; a `stale` component reports its actual lag. */
  lagSessions: number | null
  observations: number
  formingNeeds: number
  forming: boolean
  /** Unoriented, rounded for display; the score was computed unrounded. */
  z: number | null
  score: number | null
  orientation: CompositeOrientation
  /** `null` when the component is averaged. */
  excludedReason: CompositeExclusion | null
  /** The server's words for the exclusion. `null` when averaged. */
  excludedDetail: string | null
  members: number | null
  /** Date-only — format in UTC. */
  universeAsOf: string | null
}

/** `GET /api/news/composite`: the head (C10), the as-of rule (C8, C14),
 * C9, and seven rows. */
export interface Composite extends CompositeSummary {
  /** Date-only — format in UTC. */
  expectedAsOf: string
  /** C14: `asOf` is older than `expectedAsOf`. */
  stale: boolean
  /** C8: an averaged component lags `asOf` by one session. */
  provisional: boolean
  /** Names each lagged component and its date. `null` when not provisional. */
  provisionalNote: string | null
  /** Why there is no composite, in words. `null` when there is one. */
  unavailableReason: string | null
  /** The same, as a code to branch on. */
  unavailableCode: CompositeUnavailableCode | null
  previous: CompositePrevious | null
  /** Points, only when both days average the same component set (C9). */
  change: number | null
  /** `"component set changed"` when they do not. */
  changeNote: string | null
  /** ISO instant: the newest `computed_at` among the rows in `asOf`'s windows. */
  computedAt: string | null
  /** Always seven. */
  components: CompositeComponent[]
}

/** A Pulse card with nothing to show, and why. */
export interface PulseUnavailable {
  unavailableReason: string
}

/** C11: the newest non-missing VIXCLS close. `intraday` is always false —
 * this plan has no intraday VIX source, so the card says *last close*.
 * `previousClose` and `change` are `null` with only one observation. */
export interface PulseVix {
  close: number
  previousClose: number | null
  change: number | null
  /** Date-only — format in UTC. */
  date: string
  intraday: false
  source: string
}

/** C11: the best of the eleven sector funds today. `answered` of `of` funds
 * had a price and a previous close. `feed` is the configured snapshot feed,
 * never a literal. */
export interface PulseTopSector {
  etf: string
  sector: string
  changePct: number
  /** Date-only — format in UTC. */
  sessionDate: string | null
  answered: number
  of: number
  feed: string | null
}

/** `GET /api/markets/pulse`: three cards, each independently available. */
export interface MarketPulse {
  vix: PulseVix | PulseUnavailable
  /** The same type and the same server function as News's head (C10). */
  composite: CompositeSummary
  topSector: PulseTopSector | PulseUnavailable
}

/** Narrow a Pulse card: true when it carries nothing but a reason. */
export function isPulseUnavailable<T extends object>(
  card: T | PulseUnavailable,
): card is PulseUnavailable {
  return 'unavailableReason' in card
}

/* -------------------------------------------------------------------------
 * Social attention (Phase 3 step 9, U5)
 *
 * Mirrors `corollary/api/schemas.py`'s `SocialAttention`, `SocialRow`,
 * `SocialWindow`, `SocialBaseline`, `SocialOvernight` and `SocialToday`:
 * `GET /api/news/social`. The server derives every figure, the row order
 * included (S14); the client words them and derives nothing. Exact figures
 * (`velocity`, `perWindow`, `hours`, `length`) arrive as JSON numbers and are
 * **display only**. Dates are bare `YYYY-MM-DD` (format in UTC); instants
 * are ISO UTC. No message text is ever served.
 * ---------------------------------------------------------------------- */

/** S6's derived window status. */
export type SocialWindowStatus = 'complete' | 'counting' | 'incomplete'

/** S6's reasons for `incomplete`. */
export type SocialIncompleteReason = 'started_late' | 'gap' | 'stalled'

/** S7: a session compares per minute, an overnight per hour. */
export type SocialWindowUnit = 'minute' | 'hour'

/** S1: why a symbol is in the social set. */
export type SocialReason = 'markets' | 'position'

/** S7's baseline for one shown window. */
export interface SocialBaseline {
  /** Complete windows the mean uses, at most 30. */
  complete: number
  /** Windows of the 45 that were not complete (never ones predating the walk). */
  incomplete: number
  forming: boolean
  /** The mean scaled to the compared span (*"780 vs 260"*); `null` while
   * forming or when no velocity is compared. */
  perWindow: number | null
}

/** One row's figures for one of the panel's two windows. `start`/`end` are
 * always the panel's window, whatever the status (S7). */
export interface SocialWindow {
  /** ISO instant. */
  start: string
  /** ISO instant. */
  end: string
  unit: SocialWindowUnit
  /** In `unit`s: 390 minutes, 17.5 hours. */
  length: number
  mentions: number
  bullish: number
  bearish: number
  labeled: number
  /** S8: integer percentage of labelled messages; `null` below 20 labelled. */
  bullShare: number | null
  status: SocialWindowStatus
  incompleteReason: SocialIncompleteReason | null
  baseline: SocialBaseline
  /** `null` unless complete (or a provisional overnight) with a formed baseline. */
  velocity: number | null
  /** The overnight's rate so far, before its open (S7). */
  provisional: boolean
}

/** Q32 (a): today's session so far — counts only, no velocity. */
export interface SocialToday {
  /** Date-only — format in UTC. */
  date: string
  mentions: number
  bullish: number
  bearish: number
  labeled: number
  /** ISO instant: the walk's front. */
  countedThrough: string | null
  status: SocialWindowStatus
}

/** The panel's one overnight, from the clock and the calendar (S7). */
export interface SocialOvernight {
  /** ISO instant. */
  start: string
  /** ISO instant. */
  end: string
  /** Real elapsed length: 17.5 on a weeknight, 65.5 over a weekend. */
  hours: number
  /** Date-only — the session whose close starts it (*"since Fri close"*). */
  afterSessionDate: string
  /** From 90% elapsed until its open. */
  inProgress: boolean
}

/** One symbol, pinned to the panel's two windows. A stalled row is worded
 * from `countedThrough`, the walk's front; there is no stall-time field. */
export interface SocialRow {
  ticker: string
  reasons: SocialReason[]
  /** StockTwits answered 404 for it (S1). */
  unknownSymbol: boolean
  /** `null` only when `asOf` is. */
  session: SocialWindow | null
  /** `null` only when the top-level `overnight` is. */
  overnight: SocialWindow | null
  today: SocialToday | null
  /** ISO instant: the walk's front, so lag is visible. */
  countedThrough: string | null
}

/** `GET /api/news/social`. */
export interface SocialAttention {
  /** Date-only: the newest session complete for at least one row (S7). */
  asOf: string | null
  /** Date-only: the latest session whose close passed by 2 h (S13). */
  expectedAsOf: string
  stale: boolean
  staleNote: string | null
  overnight: SocialOvernight | null
  /** Date-only: today, while the session window is open. */
  inSession: string | null
  /** ISO instant: while StockTwits' refusal pauses counting, when it resumes (S5). */
  refusedUntil: string | null
  baselineNeeds: number
  baselineWindow: number
  /** In the server's order: session velocity desc, then forming, then none. */
  rows: SocialRow[]
}

/* -------------------------------------------------------------------------
 * Analyst consensus (Phase 3 step 9, U9)
 *
 * Mirrors `corollary/api/schemas.py`'s `SectorConsensus`, `ConsensusSector`,
 * `ConsensusLeader` and `ConsensusSeed`: `GET /api/news/consensus`, read by
 * News' Top rated by sector panel (U10). The app keeps no consensus fixture;
 * the test builders are in `web/src/test/consensusFixtures.ts`.
 *
 * The server derives every share, `net`, exclusion reason and sector order
 * (S14); the client words them and derives nothing. `weight` arrives as a
 * JSON number (display only; roll-up arithmetic is `Decimal`). Dates are
 * bare `YYYY-MM-DD` (format in UTC); `period` is `YYYY-MM-01` (format as a
 * month in UTC). Instants are ISO UTC.
 * ---------------------------------------------------------------------- */

/** The server's `unavailableReason` before the first fetch
 * (`corollary.api.consensus.NOT_FETCHED_REASON`), restated so News' panel can
 * tell "not fetched yet" from a refusal or a missing key without guessing
 * (U10). `unavailableReason` is a sentence rather than an enum: every other
 * value is printed verbatim, and this one is replaced by
 * `CONSENSUS_FIRST_FETCH_NOTE` (`news.ts`), which says when the fetch runs.
 * `tests/api/test_schema_contract.py` pins it to the server's constant. */
export const CONSENSUS_NOT_FETCHED_REASON = 'Analyst consensus has not been fetched yet.'

/** How the server's `unavailableReason` begins when Finnhub refused
 * `/stock/recommendation` (`corollary.api.consensus.refused_reason`, which
 * appends ` (403)` or the like when it has a status). Restated so the panel
 * can print a refusal in `error` — a vendor failure, as Social Attention's
 * refusal on the same rail is — while the no-key and not-fetched notices
 * stay `on-surface-variant`. Matched as a prefix, never guessed;
 * `tests/api/test_schema_contract.py` pins it to the server's function. */
export const CONSENSUS_REFUSED_PREFIX = 'Finnhub refused /stock/recommendation'

/** Why a sector leader is excluded from its fund's weighted roll-up (S10, S11). */
export type ConsensusExcludedReason = 'no_coverage' | 'not_fetched' | 'zero_analysts'

/** The current accepted SPDR seed behind the consensus leaders (S12). */
export interface ConsensusSeed {
  /** Date-only: the seed's report date (format in UTC). */
  asOf: string
  /** Date-only: N-PORT filing date, if known (format in UTC). */
  filedDate: string | null
  /** `SpdrSeed.staleness()` warning sentences; empty when fresh. */
  stale: string[]
}

/** One leader in a fund's sector roll-up (S11 step 4). */
export interface ConsensusLeader {
  symbol: string
  /** This fund's own holding weight (display only). */
  weight: number
  /** Date-only `YYYY-MM-01` (format as a month in UTC), or `null` when unserved. */
  period: string | null
  strongBuy: number | null
  buy: number | null
  hold: number | null
  sell: number | null
  strongSell: number | null
  analysts: number | null
  excludedReason: ConsensusExcludedReason | null
}

/** One SPDR sector fund's weighted consensus roll-up (S11, S12). */
export interface ConsensusSector {
  sector: string
  etf: string
  /** Integer percentages summing to 100; `null` when no leader has coverage. */
  buy: number | null
  hold: number | null
  sell: number | null
  /** `buy - sell` in points; `null` when no leader has coverage. */
  net: number | null
  leadersCovered: number
  leadersTotal: number
  /** Date-only `YYYY-MM-01` spanning covered leaders only (owner, 2026-12-21). */
  periodFrom: string | null
  /** Date-only `YYYY-MM-01` spanning covered leaders only (owner, 2026-12-21). */
  periodTo: string | null
  leaders: ConsensusLeader[]
}

/** `GET /api/news/consensus`. */
export interface SectorConsensus {
  seed: ConsensusSeed | null
  /** Date-only `YYYY-MM-01` spanning covered leaders only (owner, 2026-12-21). */
  periodFrom: string | null
  /** Date-only `YYYY-MM-01` spanning covered leaders only (owner, 2026-12-21). */
  periodTo: string | null
  /** ISO instant: newest successful fetch among served leaders. */
  fetchedAt: string | null
  stale: boolean
  staleNote: string | null
  unavailableReason: string | null
  /** Server order: `net` desc, sectors without coverage last, sector name asc. */
  sectors: ConsensusSector[]
}
