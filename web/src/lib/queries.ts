/**
 * TanStack Query hooks over `api.ts` — one hook per endpoint, named for the
 * question it answers.
 *
 * **Every account-scoped key carries the account, and the hook reads it from
 * the store by default.** `['positions', 'paper']` and `['positions',
 * 'cash']` are two cache entries, so switching books refetches instead of
 * rendering the other one for a frame — the same invariant the store keeps
 * by holding `Record<AccountMode, …>` rather than a flattened book.
 * Defaulting from the store rather than taking the account as a required
 * argument is deliberate: a call site cannot forget a parameter it does not
 * pass, and the failure it would cause is misreporting real money.
 *
 * **Nothing here persists.** `theme.ts` is the only state that survives a
 * reload, and that boundary is rule 5: every cold start comes up in Paper,
 * so a cache that restored the selected account would restore Cash without a
 * confirmation.
 *
 * **Live quotes are not here.** A WebSocket push is not a query, and writing
 * `setQueryData` per tick fights the cache's staleness model; `store.tick()`
 * and `store.pollMarkets()` keep the `underlyings` map in Zustand. These
 * hooks cover the things that are *fetched*: balances, the ledger,
 * positions, chains, settings.
 */
import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
  type QueryClient,
} from '@tanstack/react-query'
import { entryGate, type EntryGate } from './entryGate'
import {
  DEFAULT_HISTORY_PERIOD,
  DEFAULT_HISTORY_TIMEFRAME,
  fetchAccount,
  fetchAccountHistory,
  fetchActivity,
  fetchActivityStats,
  fetchApiKeys,
  fetchAuditLog,
  fetchChain,
  fetchDataFeeds,
  fetchDataSources,
  dismissNotification,
  fetchEngineState,
  fetchNotificationRoutes,
  fetchNotifications,
  fetchPositions,
  fetchRiskLimits,
  fetchSentimentAudit,
  startSentimentAudit,
  fetchStocks,
  fetchTransfers,
  fetchUnderlyings,
  fetchWorkingOrders,
  haltEngine,
  markNotificationRead,
  resumeEngine,
  fetchNews,
  fetchNewsMovers,
  fetchWatchList,
  addWatch,
  removeWatch,
  fetchCalendar,
  fetchComposite,
  fetchSocialAttention,
  fetchSectorConsensus,
  fetchMarketPulse,
  addCalendarEntry,
  editCalendarEntry,
  removeCalendarEntry,
  updateDataFeeds,
  updateNotificationRoutes,
  updateRiskLimits,
} from './api'
import type {
  ActivityQuery,
  CalendarWindow,
  ChainQuery,
  DataFeedUpdate,
  HistoryWindow,
  NewsQuery,
  NotificationRouteUpdate,
  PageParams,
  RiskLimitUpdate,
  SeriesWindow,
} from './api'
import { useUIStore } from './store'
import type {
  AccountMode,
  ManualCalendarEntry,
  NewsLookback,
  NewsMovers,
  Notification,
  StockQuote,
} from './types'

/* -------------------------------------------------------------------------
 * Keys
 *
 * The account sits at index 1 on every scoped key, so a prefix invalidation
 * reaches one book and leaves the other alone. Optional parameters are
 * normalised to `null` rather than omitted: a key of a different *length*
 * for the same question is a second cache entry that never gets invalidated
 * with the first.
 * ---------------------------------------------------------------------- */

export const queryKeys = {
  account: (account: AccountMode) => ['account', account] as const,
  accountHistory: (account: AccountMode, window: HistoryWindow = {}) =>
    [
      'account',
      account,
      'history',
      window.period ?? DEFAULT_HISTORY_PERIOD,
      window.timeframe ?? DEFAULT_HISTORY_TIMEFRAME,
    ] as const,
  transfers: (account: AccountMode, params: PageParams = {}) =>
    ['account', account, 'transfers', params.page ?? null, params.pageSize ?? null] as const,

  activity: (account: AccountMode, query: ActivityQuery = {}) =>
    [
      'activity',
      account,
      query.page ?? null,
      query.pageSize ?? null,
      query.search ?? null,
      query.status ?? null,
    ] as const,
  activityStats: (account: AccountMode) => ['activity', account, 'stats'] as const,

  positions: (account: AccountMode) => ['positions', account] as const,
  workingOrders: (account: AccountMode) => ['positions', account, 'working'] as const,

  stocks: (symbols?: readonly string[]) => ['markets', 'stocks', symbols ?? null] as const,
  /** The window is **part of the key**. A range control drives the request
   * now, so 1D-at-5Min and 1Y-at-1D are two different answers to two
   * different questions; keyed on the symbols alone every range would
   * collide on one cache entry and the second one clicked would draw the
   * first one's data. */
  underlyings: (symbols?: readonly string[], window?: SeriesWindow) =>
    [
      'markets',
      'underlyings',
      symbols ?? null,
      window?.period ?? null,
      window?.timeframe ?? null,
    ] as const,
  chain: (underlying: string, query: ChainQuery = {}) =>
    [
      'markets',
      'chain',
      underlying,
      query.type ?? null,
      query.expiration ?? null,
      query.maxDte ?? null,
      query.moneynessPct ?? null,
    ] as const,

  engineState: () => ['engine', 'state'] as const,

  notifications: (account: AccountMode) => ['notifications', account] as const,

  riskLimits: () => ['settings', 'limits'] as const,
  dataFeeds: () => ['settings', 'feeds'] as const,
  notificationRoutes: () => ['settings', 'routes'] as const,
  apiKeys: () => ['settings', 'keys'] as const,
  auditLog: (params: PageParams = {}) =>
    ['settings', 'audit', params.page ?? null, params.pageSize ?? null] as const,
  dataSources: () => ['settings', 'sources'] as const,
  sentimentAudit: () => ['settings', 'sentiment'] as const,

  /** Every filter is part of the key, normalised to null — see above. */
  news: (query: NewsQuery = {}) =>
    [
      'news',
      'feed',
      query.lookback ?? null,
      query.scope ?? null,
      query.ticker ?? null,
      query.sector ?? null,
      query.publisher ?? null,
      query.sentiment ?? null,
      query.sort ?? null,
      query.limit ?? null,
      query.offset ?? null,
    ] as const,
  watchList: () => ['news', 'watch'] as const,
  /** The range is part of the key; `['calendar']` is the prefix every
   * manual-entry mutation invalidates. */
  calendar: (window: CalendarWindow) => ['calendar', window.from, window.to] as const,
  /** Under `['news']`, so a watch change — which moves who is off-watch —
   * invalidates it with the feed. */
  newsMovers: (lookback: NewsLookback) => ['news', 'movers', lookback] as const,

  /** Its own root, not under `['news']`: a watch-list change invalidates
   * `['news']`, and nothing about the watch list moves the composite. */
  composite: () => ['composite'] as const,
  /** Its own root, like the composite's: the social set is the Markets
   * universe plus position underlyings, so a watch change moves nothing. */
  social: () => ['social'] as const,
  /** Its own root too: the leaders are the SPDR seed's, not the watch list. */
  consensus: () => ['consensus'] as const,
  marketPulse: () => ['markets', 'pulse'] as const,
}

/** Which book a hook is asking about: the caller's, or the selected one.
 *
 * Exported because a page occasionally needs the same answer for a label. */
export function useAccountScope(override?: AccountMode): AccountMode {
  const selected = useUIStore((s) => s.accountMode)
  return override ?? selected
}

/** Market data refetches faster than balances do — the snapshot poll runs on
 * its own rate-limit bucket (400ms with Markets open, 5s otherwise; see
 * `useMarketPoll`), while the account trio runs at 15s against the trading
 * host's.
 *
 * This is **not** the poll interval and must not be confused with it: the
 * poll fetches unconditionally, and `staleTime` only governs the refetches
 * TanStack does on its own — on mount and on window focus. Two seconds is
 * what makes arriving at Markets re-read rather than present a
 * background-aged row as current. */
const MARKET_STALE_TIME = 2_000

/* -------------------------------------------------------------------------
 * Account
 * ---------------------------------------------------------------------- */

/** Balances, margin class and options entitlement for the selected book.
 *
 * The **paper** read is the one that answers whether Cash is configured:
 * `cashAccountAvailable` and `missingLiveCredentialEnvVars` come back on
 * every account response, so the toggle can disable with a stated reason
 * without first trying the book it cannot read. */
export function useAccount(account?: AccountMode) {
  const mode = useAccountScope(account)
  return useQuery({
    queryKey: queryKeys.account(mode),
    queryFn: ({ signal }) => fetchAccount(mode, { signal }),
  })
}

/** The live account the Cash confirm names, read only while the dialog is
 * open.
 *
 * Always re-read on open (`staleTime: 0`): the balance quoted before real
 * trading must be the one the broker reports now, not a cached figure from
 * whenever the Account page last ran. No retry — a dialog that sits on a
 * spinner through a backoff is worse than one that says it could not read
 * the account and offers to try again. Shares `queryKeys.account('cash')`
 * with the Account page, so the two never cache two answers. */
export function useCashConfirmAccount(enabled: boolean) {
  return useQuery({
    queryKey: queryKeys.account('cash'),
    queryFn: ({ signal }) => fetchAccount('cash', { signal }),
    enabled,
    staleTime: 0,
    retry: false,
  })
}

/** The broker's own equity curve, with t₀ marked. Nothing is reconstructed
 * and nothing is stored; `pointsBeforeT0` is how much of the curve predates
 * Corollary, so the chart cannot claim credit for manual trading. */
export function useAccountHistory(window: HistoryWindow = {}, account?: AccountMode) {
  const mode = useAccountScope(account)
  return useQuery({
    queryKey: queryKeys.accountHistory(mode, window),
    queryFn: ({ signal }) => fetchAccountHistory(mode, window, { signal }),
    // The window is a control the reader operates, so switching it must not
    // blank the chart: the previous range stays drawn until the new one
    // lands, with `isPlaceholderData` saying that is what is on screen. An
    // empty plot between two ranges reads as "there is no data", which is a
    // different and much worse claim than "still reading".
    placeholderData: keepPreviousData,
  })
}

/** Deposits and withdrawals, newest first. Not orders. */
export function useTransfers(params: PageParams = {}, account?: AccountMode) {
  const mode = useAccountScope(account)
  return useQuery({
    queryKey: queryKeys.transfers(mode, params),
    queryFn: ({ signal }) => fetchTransfers(mode, params, { signal }),
  })
}

/* -------------------------------------------------------------------------
 * Activity
 * ---------------------------------------------------------------------- */

/** One page of the ledger. `total` on the envelope is every matching row,
 * not the page size — the pager reads it, and no header card does. */
export function useActivity(query: ActivityQuery = {}, account?: AccountMode) {
  const mode = useAccountScope(account)
  return useQuery({
    queryKey: queryKeys.activity(mode, query),
    queryFn: ({ signal }) => fetchActivity(mode, query, { signal }),
  })
}

/** The header cards: lifetime realized P&L, average win, average loss, and
 * what could not be booked. Folded server-side over every trade, which is
 * why they are a separate request from the page of rows beneath them. */
export function useActivityStats(account?: AccountMode) {
  const mode = useAccountScope(account)
  return useQuery({
    queryKey: queryKeys.activityStats(mode),
    queryFn: ({ signal }) => fetchActivityStats(mode, { signal }),
  })
}

/* -------------------------------------------------------------------------
 * Positions
 * ---------------------------------------------------------------------- */

export function usePositions(account?: AccountMode) {
  const mode = useAccountScope(account)
  return useQuery({
    queryKey: queryKeys.positions(mode),
    queryFn: ({ signal }) => fetchPositions(mode, { signal }),
  })
}

export function useWorkingOrders(account?: AccountMode) {
  const mode = useAccountScope(account)
  return useQuery({
    queryKey: queryKeys.workingOrders(mode),
    queryFn: ({ signal }) => fetchWorkingOrders(mode, { signal }),
  })
}

/* -------------------------------------------------------------------------
 * Markets — one price per symbol, and no account in the key
 * ---------------------------------------------------------------------- */

export function useStocks(symbols?: readonly string[]) {
  return useQuery({
    queryKey: queryKeys.stocks(symbols),
    queryFn: ({ signal }) => fetchStocks(symbols, { signal }),
    staleTime: MARKET_STALE_TIME,
  })
}

/** One turn of the market snapshot poll — the cadence itself lives in
 * `useMarketPoll`, and this is the read it drives.
 *
 * Takes the client rather than being a hook because **the background state
 * has no observer**: Markets is unmounted, nothing is subscribed to
 * `queryKeys.stocks`, and the poll still has to fetch so the page that is
 * not open yet arrives on a warm cache. `fetchQuery` writes into the same
 * cache entry `useStocks` reads, so a mounted table re-renders from it.
 *
 * Two behaviours that are chosen, not incidental:
 *
 * - `staleTime: 0` — the poll *is* the cadence, so a staleTime here would
 *   silently skip reads and make the interval a lie.
 * - Errors are swallowed. A failed poll is not an exception anyone can
 *   handle: it is already written into the cache, where `useStocks` reads
 *   it. An unhandled rejection every 400ms would be noise in the one
 *   console that matters.
 *
 *   **Read that cached error carefully.** TanStack sets `status: 'error'`
 *   on *any* failed fetch and leaves the existing `data` in place, so
 *   `useStocks()` can report an error and a good snapshot at the same
 *   time. Those are two different conditions and a reader must split them:
 *   error *with* data is **staleness** — the last poll failed, the numbers
 *   on screen are the last ones that arrived — while error *without* data
 *   is a failure with nothing to show. `Markets.tsx` does exactly that.
 *   Rendering the error unconditionally strobes the whole 180-row table
 *   between prices and a red panel on one bad poll in ten, which tells an
 *   operator the feed is down while it is not.
 *
 * A fetch already in flight for this key is joined rather than duplicated,
 * so a server slower than the interval degrades to one outstanding request
 * instead of a pile-up.
 *
 * **Resolves with the rows on success and `null` on failure**, which is how
 * the caller tells the two apart without rejecting. `useMarketPoll` needs
 * exactly that distinction twice over: the rows feed the live quote map, and
 * only a success may stamp `store.lastPollAt` — a failed poll that stamped
 * would report a dead feed as healthy. */
export function refetchStocks(
  client: QueryClient,
  symbols?: readonly string[],
): Promise<StockQuote[] | null> {
  return client
    .fetchQuery({
      queryKey: queryKeys.stocks(symbols),
      queryFn: ({ signal }) => fetchStocks(symbols, { signal }),
      staleTime: 0,
    })
    .then(
      (rows) => rows,
      () => null,
    )
}

/** Quoted underlyings and their series.
 *
 * `window` is what a range control resolved to (`windowForRange`), and it is
 * in the key — see `queryKeys.underlyings`. Whether the answer is daily or
 * intraday is read off the response (`quoteSeries`), never inferred from
 * what was asked for. */
export function useUnderlyings(symbols?: readonly string[], window?: SeriesWindow) {
  return useQuery({
    queryKey: queryKeys.underlyings(symbols, window),
    queryFn: ({ signal }) => fetchUnderlyings(symbols, window, { signal }),
    staleTime: MARKET_STALE_TIME,
    // Same reason as the equity curve: a range click is a new key, and
    // without this the chart empties for as long as the request takes.
    placeholderData: keepPreviousData,
  })
}

/** Reads every underlying on screen again. For a caller that has just re-read
 * a price from elsewhere and would otherwise set it beside an older close. */
export function useRefreshUnderlyings() {
  const client = useQueryClient()
  return () => client.invalidateQueries({ queryKey: ['markets', 'underlyings'] })
}

/** One underlying's chain, fetched only once a row is expanded: `null` means
 * nothing is open, and the query stays disabled rather than fetching a chain
 * for a symbol nobody asked about. Three vendor operations hang off this
 * call, so an eager one is not free. */
export function useChain(underlying: string | null, query: ChainQuery = {}) {
  return useQuery({
    queryKey: queryKeys.chain(underlying ?? '', query),
    queryFn: ({ signal }) => fetchChain(underlying as string, query, { signal }),
    enabled: underlying !== null && underlying !== '',
  })
}

/* -------------------------------------------------------------------------
 * Engine
 * ---------------------------------------------------------------------- */

/** How often engine state is re-read: 15s, the Phase 2 frame contract
 * (human decision 2, 2026-09-13). The halt stays off the websocket because
 * rule 9 halts *because* the socket died, so this poll is how a halt the
 * dead-man's switch takes reaches an open page. */
export const ENGINE_STATE_POLL_MS = 15_000

/** Halt state and the t₀ marker. Not account-scoped: one engine, one halt,
 * and a halt found while Cash is selected is the same halt.
 *
 * **Polled, and polled while the window is unfocused.** Until 2026-11-17 it
 * was not polled at all, though the contract above said it was. So a halt the
 * dead-man's switch took left the Dashboard pill reading "Trading On" and
 * Execute enabled until the window was refocused. `refetchIntervalInBackground`
 * is on because a visible, unfocused window is how a trading terminal is
 * watched (`useMarketPoll` makes the same point), and the halt is the one
 * state that must not go stale there. This reads the local engine only, with
 * no vendor budget behind it, which is why polling a hidden tab is acceptable
 * here and not for market data (decision 18). */
export function useEngineState() {
  return useQuery({
    queryKey: queryKeys.engineState(),
    queryFn: ({ signal }) => fetchEngineState({ signal }),
    refetchInterval: ENGINE_STATE_POLL_MS,
    refetchIntervalInBackground: true,
    staleTime: ENGINE_STATE_POLL_MS - 1_000,
  })
}

/** Whether a new position may open now, read from the engine's halt and
 * closed while that is unknown (spec decision C12, `entryGate.ts`). The same
 * query as `useEngineState`, so it is one request. */
export function useEntryGate(): EntryGate {
  return entryGate(useEngineState())
}

/** Halt the engine, with a reason. Stops new entries; closes nothing. */
export function useHaltEngine() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (reason: string) => haltEngine(reason),
    onSuccess: (state) => {
      client.setQueryData(queryKeys.engineState(), state)
    },
  })
}

/** End a halt.
 *
 * **Call this from a human action and nowhere else.** Rule 9: the engine
 * never auto-resumes, so this must not be reachable from an effect that
 * notices a reconnect, from a retry, or from anything that runs on its own.
 * Reconnecting into an unverified position state is how a bot doubles a
 * position it already holds. */
export function useResumeEngine() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: () => resumeEngine(),
    onSuccess: (state) => {
      client.setQueryData(queryKeys.engineState(), state)
    },
  })
}

/* -------------------------------------------------------------------------
 * Notifications
 * ---------------------------------------------------------------------- */

/** How often the bell re-reads. 15s, the same cadence as engine state: the
 * frame contract keeps notifications off the websocket (rule 9 halts
 * *because* the socket died), so a poll is the delivery path, not a
 * fallback. */
export const NOTIFICATION_POLL_MS = 15_000

/** The bell feed for the selected book.
 *
 * The server scopes it (this book plus `account: null`), and the bell still
 * runs `visibleNotifications` over it — scoping lives in `notifications.ts`,
 * and a cache entry that ever held the other book's rows must not show them.
 *
 * **No routing filter here, or anywhere on the read path.** The routing gate
 * is applied when the engine emits; unchecking a route in Settings must not
 * retroactively erase notifications already received.
 *
 * `staleTime` sits under the interval so a refocus after a background spell
 * re-reads immediately rather than waiting out the remainder of a tick.
 *
 * **Polled while the window is unfocused**, like engine state (owner
 * decision, 2026-11-20, delegated: "whatever makes the most sense"). The
 * bell is how a rule 9 halt reaches this screen, and a visible, unfocused
 * window is how the terminal is watched. The read is local, with no vendor
 * budget behind it. */
export function useNotifications(account?: AccountMode) {
  const mode = useAccountScope(account)
  return useQuery({
    queryKey: queryKeys.notifications(mode),
    queryFn: ({ signal }) => fetchNotifications(mode, {}, { signal }),
    refetchInterval: NOTIFICATION_POLL_MS,
    refetchIntervalInBackground: true,
    staleTime: NOTIFICATION_POLL_MS - 1_000,
  })
}

/** Put the server's copy of one notification into the cached list — or take
 * it out, for a dismissal. The answer is the server's row, so the badge moves
 * on what was stored rather than on what was asked for. */
function writeNotification(
  client: QueryClient,
  mode: AccountMode,
  item: Notification,
  remove: boolean,
): void {
  client.setQueryData<Notification[]>(queryKeys.notifications(mode), (list) => {
    if (!list) return list
    return remove
      ? list.filter((n) => n.id !== item.id)
      : list.map((n) => (n.id === item.id ? item : n))
  })
}

/** Mark notifications read — one id or several, one POST each (the API has
 * no bulk endpoint). "Mark all read" passes the unread ids **visible in this
 * book**, so reading Paper's bell never clears a Cash notification nobody
 * has seen. */
export function useMarkNotificationsRead(account?: AccountMode) {
  const mode = useAccountScope(account)
  const client = useQueryClient()
  return useMutation({
    mutationFn: (ids: readonly string[]) =>
      Promise.all(ids.map((id) => markNotificationRead(id, mode))),
    onSuccess: (items) => {
      for (const item of items) writeNotification(client, mode, item, false)
    },
    onSettled: () => {
      void client.invalidateQueries({ queryKey: ['notifications'] })
    },
  })
}

/** Dismiss one notification from the bell. `account: null` rows are shared
 * by both books, so the invalidation reaches both cache entries. */
export function useDismissNotification(account?: AccountMode) {
  const mode = useAccountScope(account)
  const client = useQueryClient()
  return useMutation({
    mutationFn: (id: string) => dismissNotification(id, mode),
    onSuccess: (item) => writeNotification(client, mode, item, true),
    onSettled: () => {
      void client.invalidateQueries({ queryKey: ['notifications'] })
    },
  })
}

/* -------------------------------------------------------------------------
 * Settings
 *
 * Config is the one thing this phase writes, so these are the only
 * mutations. Each edit writes an audit row server-side, which is why every
 * one of them invalidates the log as well as its own list.
 * ---------------------------------------------------------------------- */

export function useRiskLimits() {
  return useQuery({
    queryKey: queryKeys.riskLimits(),
    queryFn: ({ signal }) => fetchRiskLimits({ signal }),
  })
}

export function useUpdateRiskLimits() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (updates: readonly RiskLimitUpdate[]) => updateRiskLimits(updates),
    onSuccess: (limits) => {
      client.setQueryData(queryKeys.riskLimits(), limits)
      void client.invalidateQueries({ queryKey: ['settings', 'audit'] })
    },
  })
}

export function useDataFeeds() {
  return useQuery({
    queryKey: queryKeys.dataFeeds(),
    queryFn: ({ signal }) => fetchDataFeeds({ signal }),
  })
}

export function useUpdateDataFeeds() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (updates: readonly DataFeedUpdate[]) => updateDataFeeds(updates),
    onSuccess: (feeds) => {
      client.setQueryData(queryKeys.dataFeeds(), feeds)
      void client.invalidateQueries({ queryKey: ['settings', 'audit'] })
    },
  })
}

export function useNotificationRoutes() {
  return useQuery({
    queryKey: queryKeys.notificationRoutes(),
    queryFn: ({ signal }) => fetchNotificationRoutes({ signal }),
  })
}

export function useUpdateNotificationRoutes() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (updates: readonly NotificationRouteUpdate[]) =>
      updateNotificationRoutes(updates),
    onSuccess: (routes) => {
      client.setQueryData(queryKeys.notificationRoutes(), routes)
      void client.invalidateQueries({ queryKey: ['settings', 'audit'] })
    },
  })
}

/** Which credentials are configured. Presence only — never a value. */
export function useApiKeys() {
  return useQuery({
    queryKey: queryKeys.apiKeys(),
    queryFn: ({ signal }) => fetchApiKeys({ signal }),
  })
}

export function useAuditLog(params: PageParams = {}) {
  return useQuery({
    queryKey: queryKeys.auditLog(params),
    queryFn: ({ signal }) => fetchAuditLog(params, { signal }),
  })
}

/** What is live and what is still a fixture. */
export function useDataSources() {
  return useQuery({
    queryKey: queryKeys.dataSources(),
    queryFn: ({ signal }) => fetchDataSources({ signal }),
  })
}

/* -------------------------------------------------------------------------
 * The sentiment self-audit (Phase 3 step 6)
 * ---------------------------------------------------------------------- */

/** How often the audit readout re-reads **while a run is open** (`lastRun`
 * is `running`). A run takes minutes and the readout has nothing new to
 * say until it closes, so this is a check-in, not a stream; with no run open
 * nothing changes between Saturdays and the query does not poll at all. */
export const SENTIMENT_AUDIT_RUNNING_POLL_MS = 10_000

export function useSentimentAudit() {
  return useQuery({
    queryKey: queryKeys.sentimentAudit(),
    queryFn: ({ signal }) => fetchSentimentAudit({ signal }),
    refetchInterval: (query) =>
      query.state.data?.lastRun?.status === 'running' ? SENTIMENT_AUDIT_RUNNING_POLL_MS : false,
  })
}

/** Start a manual run. On a 202 the readout is re-read, so `lastRun` shows
 * the run that just opened and `manualAvailableAt` the hour it now costs.
 * A refusal writes no row, but it is re-read too: a 409 means a run the
 * readout may not know about yet is open, and a 429 means `manualAvailableAt`
 * is due a refresh. The page renders the `ApiError` itself. */
export function useStartSentimentAudit() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: () => startSentimentAudit(),
    onSettled: () => {
      void client.invalidateQueries({ queryKey: queryKeys.sentimentAudit() })
    },
  })
}

/* -------------------------------------------------------------------------
 * News (Phase 3 step 4)
 * ---------------------------------------------------------------------- */

/** How often the feed re-reads. Fifteen seconds, the cadence the fixture
 * poll had, and deliberately slower than either price feed: a headline
 * published at 10:04 is the same headline at 10:05. TanStack pauses the
 * interval while the tab is hidden, which is what `useNewsPoll` did by
 * hand. */
export const NEWS_POLL_MS = 15_000

/** One page of the feed. The server filters and sorts; the caller renders
 * `items` in the order given. The previous page stays on screen while the
 * next one loads, so paging does not flash the skeleton. */
export function useNewsFeed(query: NewsQuery = {}) {
  return useQuery({
    queryKey: queryKeys.news(query),
    queryFn: ({ signal }) => fetchNews(query, { signal }),
    refetchInterval: NEWS_POLL_MS,
    placeholderData: keepPreviousData,
  })
}

/** *Movers in the news* for the page's lookback. Polled with the feed: the
 * candidates are derived per request from what the feed ingested, so they
 * move on the same cadence. A failed refetch keeps the last rows — the
 * panel says they may be stale rather than blanking them. */
export function useNewsMovers(lookback: NewsLookback) {
  return useQuery({
    queryKey: queryKeys.newsMovers(lookback),
    queryFn: ({ signal }) => fetchNewsMovers(lookback, { signal }),
    refetchInterval: NEWS_POLL_MS,
  })
}

/** A watched name is not a mover by definition, so a successful add drops
 * it from every cached movers list at once — the row leaves on success, not
 * a poll later. The invalidation that follows (`['news']`) refetches the
 * list, which reconciles with the server's own answer.
 *
 * **The counts move with the row.** A dropped mover was one of the
 * `signalled` off-watch names and is now a watched one, so `signalled` falls
 * and `watchedExcluded` rises by one. Leaving them, watching the last mover
 * showed an empty state built from stale counts — "3 signalled: 1 failed"
 * with a third name unaccounted for — until the refetch landed. A ticker not
 * in the list changes nothing, counts included. */
function dropFromMovers(client: QueryClient, ticker: string) {
  const symbol = ticker.toUpperCase()
  client.setQueriesData<NewsMovers>({ queryKey: ['news', 'movers'] }, (old) => {
    if (old === undefined) return old
    const items = old.items.filter((m) => m.ticker !== symbol)
    if (items.length === old.items.length) return old
    return {
      ...old,
      items,
      signalled: Math.max(0, old.signalled - 1),
      watchedExcluded: old.watchedExcluded + 1,
    }
  })
}

export function useWatchList() {
  return useQuery({
    queryKey: queryKeys.watchList(),
    queryFn: ({ signal }) => fetchWatchList({ signal }),
  })
}

/** A watch change moves the watch universe, so the feed's `watch` scope is
 * a different answer afterwards: both the list and every cached feed page
 * are refreshed. The change is audit-logged server-side, so the log is too. */
function onWatchChanged(client: QueryClient) {
  void client.invalidateQueries({ queryKey: ['news'] })
  void client.invalidateQueries({ queryKey: ['settings', 'audit'] })
}

export function useAddWatch() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (ticker: string) => addWatch(ticker),
    onSuccess: (list, ticker) => {
      client.setQueryData(queryKeys.watchList(), list)
      dropFromMovers(client, ticker)
      onWatchChanged(client)
    },
  })
}

export function useRemoveWatch() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (ticker: string) => removeWatch(ticker),
    onSuccess: (list) => {
      client.setQueryData(queryKeys.watchList(), list)
      onWatchChanged(client)
    },
  })
}

/* -------------------------------------------------------------------------
 * Calendar (Phase 3 step 7)
 * ---------------------------------------------------------------------- */

/** How often the calendar re-reads. A minute: its jobs run daily, so this
 * is not about new rows arriving — it is about a job's notice moving from
 * "never run" to "ok" (or "failing") without the reader having to reload,
 * and about a manual entry made in another tab showing up. */
export const CALENDAR_POLL_MS = 60_000

export function useCalendar(window: CalendarWindow) {
  return useQuery({
    queryKey: queryKeys.calendar(window),
    queryFn: ({ signal }) => fetchCalendar(window, { signal }),
    refetchInterval: CALENDAR_POLL_MS,
  })
}

/** Every manual-entry change refreshes **every** cached range: the row may
 * have moved into or out of any of them. */
function onCalendarChanged(client: QueryClient) {
  void client.invalidateQueries({ queryKey: ['calendar'] })
}

export function useAddCalendarEntry() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (entry: ManualCalendarEntry) => addCalendarEntry(entry),
    onSuccess: () => onCalendarChanged(client),
  })
}

export function useEditCalendarEntry() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: ({ id, entry }: { id: string; entry: ManualCalendarEntry }) =>
      editCalendarEntry(id, entry),
    onSuccess: () => onCalendarChanged(client),
  })
}

export function useRemoveCalendarEntry() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (id: string) => removeCalendarEntry(id),
    onSuccess: () => onCalendarChanged(client),
  })
}

/* -------------------------------------------------------------------------
 * The sentiment composite and Market Pulse (Phase 3 step 8, U8 and U9)
 * ---------------------------------------------------------------------- */

/** How often the composite and Market Pulse re-read: a minute, the spec's
 * cadence for Pulse (U9). The composite is a daily number, so this is not
 * about new figures arriving every minute; it is about a page left open
 * across the 17:00 ET job showing the new close without a reload, and about
 * VIX and the top sector, which do move. TanStack pauses the interval while
 * the tab is hidden (`refetchIntervalInBackground` stays off): unlike the
 * engine's halt, nothing here has to reach an unwatched screen. */
export const COMPOSITE_POLL_MS = 60_000

/** `GET /api/news/composite`: the composite, its seven rows, and the as-of
 * rule's verdicts. Every figure is the server's; the gauge formats it and
 * derives nothing (spec C10). */
export function useComposite() {
  return useQuery({
    queryKey: queryKeys.composite(),
    queryFn: ({ signal }) => fetchComposite({ signal }),
    refetchInterval: COMPOSITE_POLL_MS,
  })
}

/** How often the Social Attention panel re-reads: a minute (step 9,
 * *Frontend*). A local read of stored counts — the walk itself paces
 * StockTwits, not this — so a minute keeps a drain's *"counted through"*
 * moving on an open page without costing a vendor request. Paused while the
 * tab is hidden, like the composite: nothing here must reach an unwatched
 * screen. */
export const SOCIAL_POLL_MS = 60_000

/** `GET /api/news/social`: both velocities, the baseline states, the bull
 * shares and the row order, all served (S14); the panel words them. */
export function useSocialAttention() {
  return useQuery({
    queryKey: queryKeys.social(),
    queryFn: ({ signal }) => fetchSocialAttention({ signal }),
    refetchInterval: SOCIAL_POLL_MS,
  })
}

/** How often the Top rated by sector panel re-reads: fifteen minutes (step
 * 9, *Frontend*). A local read of stored ratings that the job refreshes once
 * a trading day (08:45 ET, or the start-up catch-up), and Finnhub publishes
 * monthly, so a tighter poll would only re-read the same rows. Fifteen
 * minutes still carries a refusal or the morning's fetch to an open page
 * within the quarter hour. Paused while the tab is hidden, like the others. */
export const CONSENSUS_POLL_MS = 15 * 60_000

/** `GET /api/news/consensus`: the sector shares, `net`, each leader's counts
 * and exclusion reason, both as-of dates and the sector order, all served
 * (S14); the panel words them. */
export function useSectorConsensus() {
  return useQuery({
    queryKey: queryKeys.consensus(),
    queryFn: ({ signal }) => fetchSectorConsensus({ signal }),
    refetchInterval: CONSENSUS_POLL_MS,
  })
}

/** `GET /api/markets/pulse`: VIX, the composite's head and the top sector.
 * Each card is independently available; narrow with `isPulseUnavailable`.
 * The composite is built by the same server function as `useComposite`'s,
 * so the two agree to the digit without the client reconciling them. */
export function useMarketPulse() {
  return useQuery({
    queryKey: queryKeys.marketPulse(),
    queryFn: ({ signal }) => fetchMarketPulse({ signal }),
    refetchInterval: COMPOSITE_POLL_MS,
  })
}
