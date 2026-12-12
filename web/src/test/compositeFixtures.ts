/**
 * Test builders for `GET /api/news/composite` and `GET /api/markets/pulse`
 * (Phase 3 step 8, U8 and U9). Test-only: the app reads these routes and has
 * no composite fixture of its own any more, because a stored composite on
 * the client is the second derivation spec C10 removed.
 *
 * The shapes are `corollary/api/schemas.py`'s, camelCased as served, and the
 * words are the server's (`corollary/api/composite.py`'s display table and
 * `raw_label`, `corollary/data/macro/composite.py`'s notes), so a test that
 * asserts a sentence asserts the one the engine would send.
 */
import type {
  Composite,
  CompositeComponent,
  CompositeSummary,
  MarketPulse,
  PulseTopSector,
  PulseVix,
} from '../lib/types'

/** C2's seven rows in the server's order, populated and averaged. */
const ROWS: CompositeComponent[] = [
  row('momentum', 'Momentum', 'SPY vs its 125-session MA', 'S&P 500 vs its 125-day MA', 'alpaca_daily:sip', 2.1, 'SPY 2.1% above its 125-session MA', 64, 'greed_up'),
  row('strength', 'Strength', "52-week highs vs lows across the sector funds' holdings", 'NYSE 52-week highs vs lows', 'alpaca_daily:sip', 3.4, '52-week highs exceed lows by 3.4% of 497 names', 55, 'greed_up', 497),
  row('breadth', 'Breadth', "advancing vs declining volume across the sector funds' holdings", 'advance/decline volume', 'alpaca_daily:sip', 1.2, 'Advancing volume exceeds declining by 1.2% of the total', 51, 'greed_up', 497),
  row('put_call', 'Put/call ratio', 'SPY options put volume vs call volume', 'CBOE put/call ratio', 'alpaca_chain:indicative', 1.18, 'SPY put/call volume ratio 1.18', 60, 'fear_up'),
  row('volatility', 'Volatility', 'VIX close vs its 50-observation mean', 'VIX vs its 50-day MA', 'fred:VIXCLS', -6.5, 'VIX 6.5% below its 50-observation mean', 62, 'fear_up'),
  row('safe_haven', 'Safe-haven demand', 'SPY vs TLT 20-session total return', 'stock vs Treasury returns', 'alpaca_daily:sip', 1.9, "SPY's 20-session return leads TLT's by 1.9 points", 57, 'greed_up'),
  row('junk_bond', 'Junk bond demand', 'ICE BofA US High Yield OAS (FRED BAMLH0A0HYM2)', 'junk vs investment-grade spread', 'fred:BAMLH0A0HYM2', 2.87, 'High-yield OAS 2.87%', 57, 'fear_up'),
]

function row(
  key: string,
  name: string,
  proxy: string,
  proxyOf: string,
  source: string,
  rawValue: number,
  rawLabel: string,
  score: number,
  orientation: CompositeComponent['orientation'],
  members: number | null = null,
): CompositeComponent {
  return {
    key,
    name,
    description: `${proxy}, a proxy of ${proxyOf}.`,
    proxyOf,
    proxy,
    source,
    rawValue,
    rawLabel,
    valueDate: '2026-12-11',
    lagSessions: 0,
    observations: 252,
    formingNeeds: 60,
    forming: false,
    z: 0.4123,
    score,
    orientation,
    excludedReason: null,
    excludedDetail: null,
    members,
    universeAsOf: members === null ? null : '2026-11-30',
  }
}

/** One row by key, with overrides — for a forming, stale or lagged row. */
export function compositeRow(
  key: string,
  overrides: Partial<CompositeComponent> = {},
): CompositeComponent {
  const base = ROWS.find((r) => r.key === key)
  if (!base) throw new Error(`no component ${key}`)
  return { ...base, ...overrides }
}

/** Put/call while it forms: 23 of 60, excluded, so 6 of 7 are averaged. */
export const PUT_CALL_FORMING = compositeRow('put_call', {
  observations: 23,
  forming: true,
  z: null,
  score: null,
  excludedReason: 'forming',
  excludedDetail: 'forming, 23 of 60 sessions in the 252-session window ending 2026-12-11',
})

/** The populated state: all seven averaged, mean of the scores is 58. */
export function composite(overrides: Partial<Composite> = {}): Composite {
  return {
    asOf: '2026-12-11',
    composite: 58,
    componentsAveraged: 7,
    componentsTotal: 7,
    expectedAsOf: '2026-12-11',
    stale: false,
    provisional: false,
    provisionalNote: null,
    unavailableReason: null,
    unavailableCode: null,
    previous: { asOf: '2026-12-10', composite: 55, componentsAveraged: 7 },
    change: 3,
    changeNote: null,
    computedAt: '2026-12-11T22:02:00Z',
    components: ROWS,
    ...overrides,
  }
}

/** Put/call forming, 6 of 7, the day before had 6 too. */
export function formingComposite(): Composite {
  return composite({
    composite: 58,
    componentsAveraged: 6,
    previous: { asOf: '2026-12-10', composite: 56, componentsAveraged: 6 },
    change: 2,
    components: ROWS.map((r) => (r.key === 'put_call' ? PUT_CALL_FORMING : r)),
  })
}

/** Nothing stored yet: seven `no_value` rows, no composite. */
export function noRowsComposite(): Composite {
  return composite({
    asOf: null,
    composite: null,
    componentsAveraged: 0,
    previous: null,
    change: null,
    computedAt: null,
    unavailableCode: 'no_rows',
    unavailableReason:
      'none of the five Alpaca components has a value on or before 2026-12-11 in the rows loaded from 2025-11-20; the composite is first computed after a close',
    components: ROWS.map((r) => ({
      ...r,
      source: null,
      rawValue: null,
      rawLabel: null,
      valueDate: null,
      lagSessions: null,
      observations: 0,
      forming: true,
      z: null,
      score: null,
      excludedReason: 'no_value' as const,
      excludedDetail: `${r.key} has no stored value on or before 2026-12-11 in the rows loaded from 2025-11-20`,
      members: null,
      universeAsOf: null,
    })),
  })
}

/** The head as Pulse embeds it, from the same object — C10's agreement. */
export function summaryOf(c: Composite): CompositeSummary {
  return {
    asOf: c.asOf,
    composite: c.composite,
    componentsAveraged: c.componentsAveraged,
    componentsTotal: c.componentsTotal,
  }
}

export const VIX: PulseVix = {
  close: 16.8,
  previousClose: 17.25,
  change: -0.45,
  date: '2026-12-11',
  intraday: false,
  source: 'last close, FRED (CBOE)',
}

export const TOP_SECTOR: PulseTopSector = {
  etf: 'XLK',
  sector: 'Technology',
  changePct: 1.24,
  sessionDate: '2026-12-11',
  answered: 10,
  of: 11,
  feed: 'iex',
}

export function pulse(overrides: Partial<MarketPulse> = {}, from: Composite = composite()): MarketPulse {
  return {
    vix: VIX,
    composite: summaryOf(from),
    topSector: TOP_SECTOR,
    ...overrides,
  }
}
