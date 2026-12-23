/**
 * Filtering, ranking and derivation for the News page (PRD.md §8.3). Pure
 * functions with no React in them, so the rules can be tested without
 * rendering a feed — the same split `markets.ts` and `orders.ts` use.
 *
 * None of these mutate their input. The feed is one array that every filter
 * reads, so an in-place `.sort()` would leave the last view's ordering
 * behind in the data itself.
 */

import {
  MACRO_SECTOR,
  type CalendarEvent,
  type Composite,
  type CompositeComponent,
  type DiscoveryEvaluation,
  type DiscoveryFeedName,
  type NewsItem,
  type NewsLabelSource,
  type NewsLookback,
  type NewsMover,
  type NewsMovers,
  type NewsMoverReason,
  type NewsSourceStatus,
  type ConsensusExcludedReason,
  type ConsensusSector,
  type SocialAttention,
  type SocialBaseline,
  type SocialIncompleteReason,
  type SocialOvernight,
  type SocialRow,
  type SocialWindow,
} from './types'
import {
  formatClockET,
  formatDateTimeET,
  formatSessionDateTimeET,
  formatSessionDay,
  formatTimeET,
  formatWindowLength,
} from './format'

// ---------------------------------------------------------------------- //
// Market sentiment composite
// ---------------------------------------------------------------------- //

/* The composite itself is the server's (`GET /api/news/composite`, spec
 * C10). It used to be derived here from fixture scores; it is not derived
 * on the client at all now, because one server function feeds both News
 * and Research's Pulse, and a second derivation is how they would come to
 * disagree. What stays here is wording: a served integer mapped to a band,
 * and a served row or verdict put into a sentence. Nothing below does
 * arithmetic on a served figure. */

/** What a component row prints in place of its bar when it is not in the
 * average, or `null` when it is.
 *
 * Short, because it sits on the row: the server's full sentence
 * (`excludedDetail`, which names the window and the load) is in the row's
 * *Sources* expansion. Forming carries its count (parent decision 5:
 * *"forming, 23 of 60 sessions"*), and a stale row says how old its value
 * is — the reader's next question in both cases. */
export function componentExclusion(component: CompositeComponent): string | null {
  switch (component.excludedReason) {
    case null:
      return null
    case 'forming':
      return `forming, ${component.observations} of ${component.formingNeeds} sessions`
    case 'stale':
      return component.valueDate === null
        ? 'stale'
        : component.lagSessions === null
          ? `stale: last value ${formatSessionDay(component.valueDate)}`
          : `stale: last value ${formatSessionDay(component.valueDate)}, ${component.lagSessions} sessions behind`
    case 'no_variance':
      return 'no variance in the window'
    case 'no_value':
      return 'no value stored yet'
  }
}

/** C14's sentence: the newest composite is older than the newest close that
 * should have one. `null` when it is current, or when there is no composite
 * to be stale (that is a different state, with its own wording). */
export function compositeStaleNote(
  composite: Pick<Composite, 'stale' | 'asOf' | 'expectedAsOf'>,
): string | null {
  if (!composite.stale || composite.asOf === null) return null
  return `Stale: as of the ${formatSessionDay(composite.asOf)} close; ${formatSessionDay(
    composite.expectedAsOf,
  )}’s close is not computed yet.`
}

/** C9's change line, as something to render. The server decides which
 * applies; this only picks the words.
 *
 * - `points`: both days average the same components, so the move is a move.
 * - `no-previous`: the session before had no composite to compare with.
 *   Checked before the note: the server sends "component set changed" in
 *   this case too (no composite averages no set), and "nothing to compare
 *   with" is the truer sentence.
 * - `set-changed`: they do not, and the server says so instead of a number
 *   (a 6-of-7 against a 7-of-7 is a different claim, not a move).
 *
 * `null` when there is no composite today, or no previous session at all:
 * a change line under a dash would be a claim about nothing. */
export type CompositeChange =
  | { kind: 'points'; change: number; since: string }
  | { kind: 'set-changed'; note: string; since: string; previousAveraged: number }
  | { kind: 'no-previous'; since: string }

export function compositeChange(
  composite: Pick<Composite, 'composite' | 'previous' | 'change' | 'changeNote'>,
): CompositeChange | null {
  const previous = composite.previous
  if (composite.composite === null || previous === null) return null
  if (composite.change !== null) {
    return { kind: 'points', change: composite.change, since: previous.asOf }
  }
  if (previous.composite === null) return { kind: 'no-previous', since: previous.asOf }
  if (composite.changeNote !== null) {
    return {
      kind: 'set-changed',
      note: composite.changeNote,
      since: previous.asOf,
      previousAveraged: previous.componentsAveraged,
    }
  }
  return { kind: 'no-previous', since: previous.asOf }
}

/** CNN's five published bands, which the composite mirrors.
 *
 * Kept as bands rather than a raw number because 58 does not mean anything
 * on its own — the whole point of the index is the word it maps to. */
export type SentimentBand = 'extreme-fear' | 'fear' | 'neutral' | 'greed' | 'extreme-greed'

export const SENTIMENT_BAND_LABEL: Record<SentimentBand, string> = {
  'extreme-fear': 'Extreme fear',
  fear: 'Fear',
  neutral: 'Neutral',
  greed: 'Greed',
  'extreme-greed': 'Extreme greed',
}

export function sentimentBand(score: number): SentimentBand {
  if (score < 25) return 'extreme-fear'
  if (score < 45) return 'fear'
  if (score <= 55) return 'neutral'
  if (score <= 75) return 'greed'
  return 'extreme-greed'
}

/** Which semantic family a band renders in.
 *
 * `bullish`/`bearish`, and this is the one place on this page that is
 * *correct* rather than a slip: the composite is a directional read on the
 * tape, so 20 genuinely means the market is fearful and 80 genuinely means
 * it is greedy. That is a different question from confidence, which
 * CLAUDE.md correctly forbids from using these tokens — a high-confidence
 * bearish trade is ordinary, but there is no such thing as a fearful
 * reading that is secretly bullish.
 *
 * Never `error`. Extreme fear is a market condition, not a system failure,
 * and the split between `bearish` and `error` holds here exactly as it does
 * on a losing position. */
export type SentimentTone = 'bullish' | 'bearish' | 'neutral'

export const SENTIMENT_BAND_TONE: Record<SentimentBand, SentimentTone> = {
  'extreme-fear': 'bearish',
  fear: 'bearish',
  neutral: 'neutral',
  greed: 'bullish',
  'extreme-greed': 'bullish',
}

export function sentimentTone(score: number): SentimentTone {
  return SENTIMENT_BAND_TONE[sentimentBand(score)]
}

// ---------------------------------------------------------------------- //
// The live feed
// ---------------------------------------------------------------------- //

/** How far back the feed reaches. `all` is the whole corpus, which is the
 * "historical lookback" PRD.md §8.3 asks for — the other steps are the
 * common questions ("what happened today", "what happened this week") that
 * would otherwise mean paging through a fortnight. */
export type Lookback = 'today' | '3d' | '1w' | '2w' | 'all'

export const LOOKBACKS: Lookback[] = ['today', '3d', '1w', '2w', 'all']

export const LOOKBACK_LABEL: Record<Lookback, string> = {
  today: 'Today',
  '3d': 'Last 3 days',
  '1w': 'Last week',
  '2w': 'Last 2 weeks',
  all: 'All time',
}

/** Calendar days, not sessions. A reader asking for "the last 3 days" on a
 * Monday means the weekend is included and empty, not that they want the
 * previous Wednesday. `null` is no bound at all. */
const LOOKBACK_DAYS: Record<Lookback, number | null> = {
  today: 1,
  '3d': 3,
  '1w': 7,
  '2w': 14,
  all: null,
}

export interface NewsFilter {
  /** A sector, or `null` for every sector. */
  sector: string | null
  publisher: string | null
  /** A sentiment label, or `null` for every label. Includes
   * `unclassified`, which is a real answer to "show me what the LLM would
   * not commit to" and not an absence to be filtered away silently. */
  sentiment: NewsItem['sentiment'] | null
  lookback: Lookback
}

export const DEFAULT_NEWS_FILTER: NewsFilter = {
  sector: null,
  publisher: null,
  sentiment: null,
  lookback: 'all',
}

/** The distinct sectors present in the feed, macro last.
 *
 * Derived from the corpus rather than listed, so the dropdown can never
 * offer a sector that returns nothing. Macro sorts to the end because it is
 * not a GICS sector — it is the bucket for stories about no single name,
 * and alphabetising it between Health Care and Technology implies a
 * peerage it does not have. */
export function newsSectors(items: NewsItem[]): string[] {
  return orderSectors(items.map((i) => i.sector))
}

/** Sector names for a dropdown: distinct, alphabetical, Macro last — the
 * ordering `newsSectors` documents, over bare names. The live feed needs it
 * over names it has *seen* across pages, because `GET /api/news` serves a
 * page, not the list of sectors a filter could take. */
export function orderSectors(names: Iterable<string>): string[] {
  const seen = [...new Set(names)]
  const sectors = seen.filter((s) => s !== MACRO_SECTOR).sort((a, b) => a.localeCompare(b))
  return seen.includes(MACRO_SECTOR) ? [...sectors, MACRO_SECTOR] : sectors
}

/** The lookback as it reads inside a sentence — "No headlines on your watch
 * list {phrase}". `all` reads "yet": with no bound, empty means nothing has
 * been ingested, not that the window was quiet. */
export const LOOKBACK_PHRASE: Record<Lookback, string> = {
  today: 'today',
  '3d': 'in the last 3 days',
  '1w': 'in the last week',
  '2w': 'in the last 2 weeks',
  all: 'yet',
}

export function newsPublishers(items: NewsItem[]): string[] {
  // A null publisher is "the vendor named none" — not a publisher, so not an
  // option to filter by.
  const named = items.map((i) => i.publisher).filter((p): p is string => p !== null)
  return [...new Set(named)].sort((a, b) => a.localeCompare(b))
}

/** Every filter narrows the same set — they **combine** rather than
 * replacing each other, the same rule Activity's search and status filter
 * follow. "Bearish Technology headlines from Reuters this week" is the
 * question a hundred-row feed raises, and any one of these alone cannot
 * answer it.
 *
 * `now` is passed in rather than read from the clock so the lookback is
 * testable and so the caller decides which clock applies — the feed runs on
 * the fixture's, not the wall's. */
export function filterNews(items: NewsItem[], filter: NewsFilter, now: string): NewsItem[] {
  const days = LOOKBACK_DAYS[filter.lookback]
  // The earliest ET session still in the window, compared as a date string.
  //
  // Deliberately not an epoch cutoff computed from a fixed `-04:00`: that
  // offset is EDT, and every headline from November to March would land an
  // hour out of place. Comparing `YYYY-MM-DD` sidesteps the offset
  // entirely, and it is the comparison the reader is making anyway —
  // "today" means today's session, not the trailing 24 hours, which at
  // 9:05am would quietly include most of yesterday.
  const cutoff = days === null ? null : shiftDate(etDate(now), -(days - 1))

  return items.filter((i) => {
    if (filter.sector !== null && i.sector !== filter.sector) return false
    if (filter.publisher !== null && i.publisher !== filter.publisher) return false
    if (filter.sentiment !== null && i.sentiment !== filter.sentiment) return false
    if (cutoff !== null && etDate(i.time) < cutoff) return false
    return true
  })
}

/** Adds days to a `YYYY-MM-DD`, staying a date throughout.
 *
 * Parsed as UTC midnight and formatted back from UTC, so this is pure
 * calendar arithmetic with no timezone in it — the trap `formatExpiry`
 * documents, avoided by never letting the value become a local instant. */
function shiftDate(date: string, days: number): string {
  const d = new Date(`${date}T00:00:00Z`)
  d.setUTCDate(d.getUTCDate() + days)
  return d.toISOString().slice(0, 10)
}

/** The Eastern calendar date an instant falls in, as `YYYY-MM-DD`.
 *
 * Market data is Eastern and the feed's sessions are Eastern, so bucketing
 * on the UTC date puts every headline after 8pm ET on the following day.
 * `en-CA` is used purely because it formats as ISO. */
const ET_ISO_DATE = new Intl.DateTimeFormat('en-CA', {
  timeZone: 'America/New_York',
  year: 'numeric',
  month: '2-digit',
  day: '2-digit',
})

export function etDate(iso: string): string {
  return ET_ISO_DATE.format(new Date(iso))
}

export type NewsSort = 'newest' | 'oldest'

export const NEWS_SORT_LABEL: Record<NewsSort, string> = {
  newest: 'Newest first',
  oldest: 'Oldest first',
}

export function sortNews(items: NewsItem[], sort: NewsSort): NewsItem[] {
  return [...items].sort((a, b) =>
    sort === 'newest' ? b.time.localeCompare(a.time) : a.time.localeCompare(b.time),
  )
}

// ---------------------------------------------------------------------- //
// Social attention (step 9, U6)
// ---------------------------------------------------------------------- //

/* Wording only (S14). `GET /api/news/social` serves both velocities, the
 * baseline states, the bull shares, each window's status and the row order;
 * nothing here computes any of them. What stays is putting a served field
 * into the panel's words. The old `attentionVelocity`, `labeledShare` and
 * `sortAttention` derived all three on the client and are gone. */

/** The overnight's label — *"since Fri close, 65.5 h"* (S7).
 *
 * The weekday is the ET weekday of the window's served `start`, the close
 * that opened it, so a Friday close is named Friday whatever the reader's
 * zone. Every row's O/N figure describes this one window (rows are pinned
 * to it), which is why it is printed once, on the meta line. */
export function overnightLabel(overnight: SocialOvernight): string {
  const day = ET_WEEKDAY_SHORT.format(new Date(overnight.start))
  return `since ${day} close, ${formatWindowLength(overnight.hours)}`
}

const ET_WEEKDAY_SHORT = new Intl.DateTimeFormat('en-US', {
  timeZone: 'America/New_York',
  weekday: 'short',
})

const UTC_DAY_MS = 86_400_000

/** The quiet-hours caveat, exactly when the overnight spans a non-session
 * day, else `null` (S7).
 *
 * An overnight runs from one session's close to the next session's open,
 * so every calendar day strictly between `afterSessionDate` and the ET date
 * of `end` is a day with no session. None between: a weeknight, no note.
 * Which kind of day is read from the date alone (in UTC, since these are
 * dates, not instants): Saturday and Sunday are weekend, any other day with
 * no session is a holiday. */
export function quietHoursNote(overnight: SocialOvernight): string | null {
  const from = Date.parse(`${overnight.afterSessionDate}T00:00:00Z`)
  const to = Date.parse(`${etDate(overnight.end)}T00:00:00Z`)
  let weekend = false
  let holiday = false
  for (let t = from + UTC_DAY_MS; t < to; t += UTC_DAY_MS) {
    const weekday = new Date(t).getUTCDay()
    if (weekday === 0 || weekday === 6) weekend = true
    else holiday = true
  }
  if (!weekend && !holiday) return null
  const kind = weekend && holiday ? 'weekend and holiday' : weekend ? 'weekend' : 'holiday'
  return `This overnight includes quiet ${kind} hours, so its rate reads low.`
}

/** A forming baseline in full — *"baseline forming — 12 of 30"*, adding
 * *"(3 incomplete)"* when any of its windows were lost (S7). */
export function baselineNote(baseline: SocialBaseline, needs: number): string {
  const lost = baseline.incomplete > 0 ? ` (${baseline.incomplete} incomplete)` : ''
  return `baseline forming — ${baseline.complete} of ${needs}${lost}`
}

/** The same, short enough for a velocity cell — *"forming 12/30"*. */
export function formingShort(baseline: SocialBaseline, needs: number): string {
  return `forming ${baseline.complete}/${needs}`
}

/** The stale sentence, or `null` while current (S13).
 *
 * The server's own sentence when it sent one — it names the sessions, and
 * a client rewording is a second voice saying the same thing differently.
 * The fallback only covers a `stale: true` that arrived without one. */
export function socialStaleNote(social: SocialAttention): string | null {
  if (!social.stale) return null
  return (
    social.staleNote ??
    `Social counts are behind: the ${formatSessionDay(social.expectedAsOf)} session is not complete for any symbol.`
  )
}

/** S5's refusal sentence, or `null` when nothing is refused.
 *
 * The route serves when counts resume (`refusedUntil`) and not when the
 * refusal began, so the sentence says only what is served. */
export function socialRefusedNote(social: SocialAttention, now: Date): string | null {
  if (social.refusedUntil === null) return null
  return `StockTwits refused requests; counts resume by ${formatClockET(social.refusedUntil, now)} ET.`
}

/** The draining sentence — *"catching up on messages since Fri 18:05 ·
 * counted through 07:12"* (*Frontend*).
 *
 * `through` is the furthest-behind front still counting, so the time read
 * is the panel's real lag. `since`, the instant the backlog began, is not
 * served by the route; without it the sentence drops that clause rather
 * than guessing one. */
export function drainNote(through: string, now: Date, since: string | null = null): string {
  const from = since === null ? '' : ` since ${formatClockET(since, now)}`
  return `catching up on messages${from} · counted through ${formatClockET(through, now)}`
}

/** A row's cell while its walk has not reached the window — *"counting ·
 * through Sat 09:58"*, never a number (S7). */
export function countingNote(countedThrough: string | null, now: Date): string {
  if (countedThrough === null) return 'counting · nothing yet'
  return `counting · through ${formatClockET(countedThrough, now)}`
}

/** A stalled walk (S5), worded as **where** it stopped — *"Stalled at Sat
 * 09:58: StockTwits returned nothing usable five times running."* — the way
 * S5 and the server's Settings detail word it.
 *
 * A position, never a duration ("since 09:58"). The row's front is the
 * newest message counted, not the time StockTwits last answered: while a
 * walk drains, AAPL's front is Sat 09:58 though StockTwits answered fine
 * until 07:20 Monday, so "since Sat 09:58" would blame it for two days it
 * did not fail. The API carries no stall time. A vendor failure, printed in
 * `error`, never `bearish`. */
export function stalledNote(countedThrough: string | null, now: Date): string {
  const where =
    countedThrough === null ? 'Stalled before counting anything' : `Stalled at ${formatClockET(countedThrough, now)}`
  return `${where}: StockTwits returned nothing usable five times running.`
}

/** An `incomplete` window that is not a stall: no number, just why (S6). */
export const SOCIAL_INCOMPLETE_LABEL: Record<Exclude<SocialIncompleteReason, 'stalled'>, string> = {
  started_late: 'started late',
  gap: 'gap in counts',
}

/** The bull-share cell's words when the share is withheld, else `null` —
 * *"too few labels (11)"* below S8's 20 labelled messages. */
export function bullShareNote(window: SocialWindow): string | null {
  return window.bullShare === null ? `too few labels (${window.labeled})` : null
}

/** What the panel says before any session is complete, or `null` once one
 * is, or when there are no symbols to count (*Frontend*, "nothing counted
 * yet").
 *
 * The route serves the walk's front but not when counting began, so this
 * names how far counting has got. Which close completes the first session
 * is read from the served `today.status`: today's close only while some
 * row's today window is `counting` — on a first start mid-session every
 * row's today is `incomplete` (`started_late`) and today's close completes
 * nothing, so the next session's close is named. An empty set made no
 * request, so it is the panel's own sentence, not this one. */
export function nothingCompleteNote(social: SocialAttention, now: Date): string | null {
  if (social.asOf !== null || social.rows.length === 0) return null
  const fronts = social.rows
    .map((r) => r.countedThrough)
    .filter((t): t is string => t !== null)
    .sort()
  const todayCompletes =
    social.inSession !== null && social.rows.some((r) => r.today?.status === 'counting')
  const close = todayCompletes ? "today's close" : "the next session's close"
  if (fronts.length === 0) {
    return `Nothing counted yet: StockTwits has not answered a request. The first session completes at ${close}.`
  }
  return `No session is complete yet; counted through ${formatClockET(fronts[0], now)} ET. The first session completes at ${close}.`
}

/** True when a window is still being counted toward and has no figure:
 * `counting`, and not the provisional overnight (which prints its rate so
 * far). A served status, read; nothing computed. */
export function isCountingToward(window: SocialWindow | null): boolean {
  return window !== null && window.status === 'counting' && !window.provisional
}

/** The furthest-behind front among rows still counting toward either
 * panel window, or `null` when nothing is draining. A `min` over served
 * instants to pick which one to *word* — not a derived figure. */
export function drainFront(rows: SocialRow[]): string | null {
  const fronts = rows
    .filter((r) => isCountingToward(r.session) || isCountingToward(r.overnight))
    .map((r) => r.countedThrough)
    .filter((t): t is string => t !== null)
    .sort()
  return fronts[0] ?? null
}

// ---------------------------------------------------------------------- //
// Sector consensus
// ---------------------------------------------------------------------- //

/** In place of `CONSENSUS_NOT_FETCHED_REASON` (`types.ts`): when the first fetch
 * runs. The start-up catch-up normally fetches first (S9); 08:45 ET on a
 * trading day is the scheduled slot for an app already running. */
export const CONSENSUS_FIRST_FETCH_NOTE =
  "First fetch at the app's next start, or 08:45 ET on a trading day if it is already running."

/** With no SPDR seed there are no leaders to rate (`seed === null`). */
export const CONSENSUS_NO_SEED_NOTE = 'Sector leaders appear once the SPDR seed is built.'

/** S11's sentence for a sector with no leader in its bar. */
export const CONSENSUS_NO_COVERAGE = 'no analyst coverage among its leaders'

const CONSENSUS_EXCLUSION: Record<ConsensusExcludedReason, string> = {
  // Finnhub's newest answer for the leader was empty (S10; owner,
  // 2026-12-21): dropped from the bar, re-asked on the next ET day.
  no_coverage: 'no analyst coverage',
  // Nothing on record yet: never asked, so nothing is claimed about it.
  not_fetched: 'not fetched yet',
  // A stored month whose five counts are all zero (S11 step 1 has no total
  // to divide by).
  zero_analysts: 'no analysts in its latest month',
}

/** Why a leader is out of its sector's bar, in words (S10, S11). */
export function consensusExclusionReason(reason: ConsensusExcludedReason): string {
  return CONSENSUS_EXCLUSION[reason]
}

/** What a sector row says in place of its bar, or `null` when it has one.
 *
 * Keyed on the served `net`: `null` exactly when no leader is in the bar,
 * and the bar is then never drawn — a 0/0/0 bar would state a rating nobody
 * gave (S11). S11's sentence claims the leaders were asked and none is
 * covered, which is false of a leader never fetched, so a sector whose
 * leaders are all unfetched says so instead, and one only partly fetched
 * limits the claim to the leaders that were. Wording over served reasons
 * only; nothing here is counted into a figure. */
export function consensusCoverageNote(sector: ConsensusSector): string | null {
  if (sector.net !== null) return null
  const unfetched = sector.leaders.filter((l) => l.excludedReason === 'not_fetched').length
  if (sector.leaders.length > 0 && unfetched === sector.leaders.length) {
    return 'leaders not fetched yet'
  }
  if (unfetched > 0) return 'no analyst coverage among the leaders fetched so far'
  return CONSENSUS_NO_COVERAGE
}

// ---------------------------------------------------------------------- //
// Market calendar
// ---------------------------------------------------------------------- //

export interface CalendarDay {
  /** `YYYY-MM-DD`, Eastern. */
  date: string
  events: CalendarEvent[]
}

/** Forward-looking only, grouped by session.
 *
 * PRD.md §8.3 says forward-looking, and this enforces it against the clock
 * rather than trusting the fixture to stay ahead of one — a hardcoded list
 * silently becomes a list of things that already happened, and a calendar
 * of the past is worse than no calendar because it still looks like a
 * warning.
 *
 * An all-day event (`at === null`) counts as upcoming for the whole of its
 * date: an ex-dividend date does not stop mattering at 9am. A timed event
 * drops off once its instant has passed.
 *
 * Within a day, timed events sort by time and all-day events lead — they
 * apply to the session as a whole, so filing them at midnight would both
 * imply a time they do not have and, in ET, put them on the wrong day. */
export function upcomingEvents(events: CalendarEvent[], now: string): CalendarDay[] {
  const today = etDate(now)
  const nowMs = Date.parse(now)

  const upcoming = events.filter((e) => (e.at === null ? e.date >= today : Date.parse(e.at) >= nowMs))

  const byDate = new Map<string, CalendarEvent[]>()
  for (const e of upcoming) {
    const day = byDate.get(e.date)
    if (day) day.push(e)
    else byDate.set(e.date, [e])
  }

  return [...byDate.entries()]
    .sort((a, b) => a[0].localeCompare(b[0]))
    .map(([date, day]) => ({
      date,
      events: [...day].sort((a, b) => {
        if (a.at === null && b.at === null) return a.title.localeCompare(b.title)
        if (a.at === null) return -1
        if (b.at === null) return 1
        return a.at.localeCompare(b.at)
      }),
    }))
}

// ---------------------------------------------------------------------- //
// Label provenance and discovery (Phase 3 step 5)
// ---------------------------------------------------------------------- //

/** A labelling source, named. The tier (`SENTIMENT_TIER_LABEL`) says what
 * *kind* of source; this says which one. */
export const NEWS_SOURCE_LABEL: Record<NewsLabelSource, string> = {
  rules: 'Corollary rules',
  massive: 'Massive',
}

/** The rules tier's pattern families (`corollary/data/news/rules.py`'s
 * `RuleFamily`), in words. */
export const RULE_FAMILY_LABEL: Record<string, string> = {
  earnings: 'Earnings',
  guidance: 'Guidance',
  analyst_rating: 'Analyst rating',
  mna: 'M&A',
  secondary_offering: 'Secondary offering',
  buyback: 'Buyback',
  executive_departure: 'Executive departure',
  fda: 'FDA',
}

/** What flagged a mover, in words: the rule family for a rules reason, the
 * vendor for a Massive one. An unknown family — one the engine added after
 * this map — is spelled from its id rather than dropped, because a reason
 * with no name is a row nobody can evaluate. */
export function moverReasonName(reason: NewsMoverReason): string {
  if (reason.source === 'massive' || reason.family === null) {
    return NEWS_SOURCE_LABEL[reason.source]
  }
  const known = RULE_FAMILY_LABEL[reason.family]
  if (known !== undefined) return known
  const spelled = reason.family.replace(/_/g, ' ')
  return spelled.charAt(0).toUpperCase() + spelled.slice(1)
}

/** Which of the two empty states applies, or `null` when there are rows.
 *
 * A stale feed outranks an empty filter: with a firehose down, "nothing
 * passed" is not a finding — the names that would have passed may simply
 * not have arrived. */
export function moversEmptyState(movers: NewsMovers): 'stale' | 'none-passed' | null {
  if (movers.items.length > 0) return null
  return movers.feedsStale ? 'stale' : 'none-passed'
}

/** What a source's audit status says, as a sentence (Q22).
 *
 * **Keyed by every status, with `active` spelled out**, rather than an
 * if/else whose last branch is "passed". That fall-through used to tell the
 * reader any value it did not recognise — a status the engine added later, a
 * malformed payload — was an audit pass. */
export const SOURCE_STATUS_SENTENCE: Record<NewsSourceStatus, string> = {
  unaudited: 'No accuracy audit has run on this source yet.',
  active: 'This source passed its accuracy audit.',
  demoted: 'This source is demoted: its labels are shown for display only.',
}

/** The status sentence, or `null` for a null or unrecognised status — say
 * nothing rather than guess. A `Record` lookup alone is not enough: a value
 * outside the union arrives at runtime whatever the type says. */
export function sourceStatusSentence(status: string | null): string | null {
  if (status === null || !Object.prototype.hasOwnProperty.call(SOURCE_STATUS_SENTENCE, status)) {
    return null
  }
  return SOURCE_STATUS_SENTENCE[status as NewsSourceStatus]
}

/** The sources the served items report as `unaudited` — the displayed label
 * and the non-displayed one both — in `NEWS_SOURCE_LABEL`'s order.
 *
 * Read from what the server sent, never assumed: once step 6 audits a
 * source it drops out of this list, and the page's "unaudited" caption with
 * it. An item with no label reports nothing. */
export function unauditedSources(items: NewsItem[]): NewsLabelSource[] {
  const found = new Set<NewsLabelSource>()
  for (const item of items) {
    if (item.source !== null && item.sourceStatus === 'unaudited') found.add(item.source)
    const other = item.otherLabel
    if (other !== null && other.sourceStatus === 'unaudited') found.add(other.source)
  }
  return inSourceOrder(found)
}

/** The sources the Movers panel's **own** reasons report as `unaudited`, in
 * `NEWS_SOURCE_LABEL`'s order.
 *
 * Read from `/movers`, never borrowed from the feed. The feed's page is a
 * different set of articles: under the Unclassified filter, on a quiet watch
 * list, or after a feed error it carries no label at all, and the caption
 * would vanish over rows that all rest on unaudited labels; carrying only
 * rules labels beside a Massive-only mover, it would name rules alone and
 * imply Massive had passed an audit (Q22). */
export function unauditedMoverSources(movers: NewsMover[]): NewsLabelSource[] {
  const found = new Set<NewsLabelSource>()
  for (const mover of movers) {
    for (const reason of mover.reasons) {
      if (reason.sourceStatus === 'unaudited') found.add(reason.source)
    }
  }
  return inSourceOrder(found)
}

function inSourceOrder(found: Set<NewsLabelSource>): NewsLabelSource[] {
  return (Object.keys(NEWS_SOURCE_LABEL) as NewsLabelSource[]).filter((s) => found.has(s))
}

/** The visible "unaudited" caption, or `null` when no served label is
 * unaudited. Names the source when only one of them is, so a source a later
 * audit passed is never swept into the claim. */
export function unauditedCaption(sources: NewsLabelSource[]): string | null {
  if (sources.length === 0) return null
  if (sources.length === Object.keys(NEWS_SOURCE_LABEL).length) {
    return 'Labels are unaudited: no accuracy audit has run yet.'
  }
  return `${sources.map((s) => NEWS_SOURCE_LABEL[s]).join(' and ')} labels are unaudited: no accuracy audit has run on ${
    sources.length === 1 ? 'that source' : 'those sources'
  } yet.`
}

/** The three discovery firehoses, named. */
export const DISCOVERY_FEED_LABEL: Record<DiscoveryFeedName, string> = {
  alpaca_news: 'Alpaca news',
  finnhub_market: 'Finnhub market news',
  massive_news: 'Massive news',
}

/** "since Sep 25, 12:00 AM ET", or the stored history for `all`. */
export function sincePhrase(since: string | null): string {
  return since === null ? 'in the stored history' : `since ${formatDateTimeET(since)} ET`
}

/** The feeds-stale line. A stale feed that never delivered has no instant
 * to quote, so it is named instead of dated. */
export function staleLine(movers: NewsMovers): string {
  if (movers.staleSince !== null) {
    return `Discovery feeds stale since ${formatDateTimeET(movers.staleSince)} ET`
  }
  const never = movers.feeds.filter((f) => f.stale).map((f) => DISCOVERY_FEED_LABEL[f.feed])
  return `Discovery feeds stale — ${never.join(', ') || 'a feed'} has not delivered yet`
}

/** A mover's article time. Under `today` the clock alone is unambiguous;
 * under any longer lookback it is not — an article from nine days ago would
 * read "9:42 AM" — so the date rides with it, as `sincePhrase` does. Under
 * `all` the year rides too: labelled articles are retained indefinitely, so
 * "Sep 16" could be any September. The bounded lookbacks reach two weeks at
 * most, where the month and day cannot be ambiguous. */
export function moverArticleTime(time: string, lookback: NewsLookback): string {
  if (lookback === 'today') return formatTimeET(time)
  if (lookback === 'all') return formatSessionDateTimeET(time)
  return formatDateTimeET(time)
}

/** Why the tradeability check is not advancing, or `null` while it is.
 *
 * Said because the none-passed state otherwise implies the signalled names
 * are merely waiting their turn: with the job failing or never scheduled,
 * "awaiting a first check" waits forever. */
export function evaluationStuckLine(evaluation: DiscoveryEvaluation): string | null {
  if (!evaluation.scheduled) {
    return `The tradeability check (${evaluation.job}) is not scheduled, so signalled names are not being checked.`
  }
  if (evaluation.failing) {
    const last =
      evaluation.lastSuccess === null
        ? 'it has never succeeded'
        : `it last succeeded ${formatDateTimeET(evaluation.lastSuccess)} ET`
    return `The tradeability check (${evaluation.job}) is failing — ${last} — so signalled names are not being checked.`
  }
  return null
}
