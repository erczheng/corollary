/**
 * Test builders for `GET /api/news/consensus` (Phase 3 step 9, U10).
 * Test-only: the app reads the route and keeps no consensus fixture of its
 * own, because a client-side share, `net` or sector order is the derivation
 * S14 removed.
 *
 * The shapes are `corollary/api/schemas.py`'s, camelCased as served, and
 * every figure is one the server would send:
 * - **Shares are exact.** Every covered leader in a sector carries counts in
 *   the same proportions (20 analysts, or the same counts doubled to 40), so
 *   S11's weight-renormalised mean is that proportion whatever the weights,
 *   and the integer shares sum to 100 with no remainder to place. Dropping a
 *   leader from the bar therefore leaves the sector's shares unchanged, which
 *   keeps the partial builders honest without re-deriving anything here.
 * - **`net` is buy − sell**, and the sectors are in the server's order: `net`
 *   descending, uncovered sectors last, ties by sector name (S14). Consumer
 *   Staples and Energy tie at 35, so Consumer Staples comes first.
 * - **Periods are `YYYY-MM-01`.** Two leaders sit in November, so the
 *   populated range reads *"Nov–Dec 2026"*; a sector's range spans only its
 *   leaders in the bar (owner, 2026-12-21).
 * - **Weights are percent of fund**, the seed's `pctVal`, as JSON numbers.
 * - **Unavailable reasons are the server's constants**
 *   (`corollary/api/consensus.py`).
 */
import {
  CONSENSUS_NOT_FETCHED_REASON,
  type ConsensusLeader,
  type ConsensusSector,
  type SectorConsensus,
} from '../lib/types'

/** `corollary/api/consensus.py`'s `NO_SEED_REASON`. */
export const NO_SEED_REASON = 'no SPDR seed yet'
/** `NO_KEY_REASON`. */
export const NO_KEY_REASON = 'FINNHUB_API_KEY not set; Finnhub analyst consensus is unavailable.'
/** `refused_reason(403)`. */
export const REFUSED_REASON = 'Finnhub refused /stock/recommendation (403)'

/** The seed's report date and the newest served fetch, as the meta line's
 * two dates: Jun 30 (UTC, date-only) and Dec 21 (an instant, ET). */
export const SEED_AS_OF = '2026-06-30'
export const FETCHED_AT = '2026-12-21T13:45:12Z'

type Counts = readonly [strongBuy: number, buy: number, hold: number, sell: number, strongSell: number]

interface SectorSpec {
  sector: string
  etf: string
  /** Each covered leader's counts at 20 analysts; every second one doubles. */
  counts: Counts
  shares: readonly [buy: number, hold: number, sell: number]
  leaders: readonly (readonly [symbol: string, weight: number])[]
  /** Symbols whose newest period is November rather than December. */
  november?: readonly string[]
}

/** The populated panel, already in the server's order. */
const SPECS: readonly SectorSpec[] = [
  {
    sector: 'Communication Services',
    etf: 'XLC',
    counts: [9, 6, 4, 1, 0],
    shares: [75, 20, 5],
    leaders: [['META', 18.42], ['GOOGL', 11.07], ['GOOG', 9.01], ['NFLX', 5.36], ['TMUS', 4.4]],
  },
  {
    sector: 'Technology',
    etf: 'XLK',
    counts: [8, 6, 5, 1, 0],
    shares: [70, 25, 5],
    leaders: [['NVDA', 14.83], ['AAPL', 13.2], ['MSFT', 12.14], ['AVGO', 5.31], ['ORCL', 3.12]],
    november: ['ORCL'],
  },
  {
    sector: 'Consumer Discretionary',
    etf: 'XLY',
    counts: [7, 6, 6, 1, 0],
    shares: [65, 30, 5],
    leaders: [['AMZN', 22.1], ['TSLA', 15.04], ['HD', 6.62], ['MCD', 4.18], ['BKNG', 3.97]],
  },
  {
    sector: 'Health Care',
    etf: 'XLV',
    counts: [6, 6, 7, 1, 0],
    shares: [60, 35, 5],
    leaders: [['LLY', 12.55], ['JNJ', 7.71], ['ABBV', 6.93], ['UNH', 5.48], ['MRK', 4.06]],
  },
  {
    sector: 'Industrials',
    etf: 'XLI',
    counts: [6, 6, 6, 1, 1],
    shares: [60, 30, 10],
    leaders: [['GE', 5.82], ['CAT', 4.91], ['RTX', 4.37], ['UBER', 3.95], ['HON', 3.2]],
  },
  {
    sector: 'Financials',
    etf: 'XLF',
    counts: [5, 6, 7, 2, 0],
    shares: [55, 35, 10],
    leaders: [['BRK.B', 12.38], ['JPM', 10.94], ['V', 7.66], ['MA', 6.1], ['BAC', 4.45]],
  },
  {
    sector: 'Utilities',
    etf: 'XLU',
    counts: [4, 6, 8, 1, 1],
    shares: [50, 40, 10],
    leaders: [['NEE', 11.6], ['SO', 7.84], ['CEG', 7.12], ['DUK', 7.03], ['VST', 5.25]],
  },
  {
    sector: 'Consumer Staples',
    etf: 'XLP',
    counts: [4, 5, 9, 2, 0],
    shares: [45, 45, 10],
    leaders: [['WMT', 10.92], ['COST', 9.77], ['PG', 8.9], ['KO', 6.03], ['PM', 5.71]],
  },
  {
    sector: 'Energy',
    etf: 'XLE',
    counts: [4, 6, 7, 2, 1],
    shares: [50, 35, 15],
    leaders: [['XOM', 23.04], ['CVX', 16.5], ['COP', 6.81], ['WMB', 4.66], ['EOG', 4.29]],
    november: ['EOG'],
  },
  {
    sector: 'Materials',
    etf: 'XLB',
    counts: [3, 5, 10, 1, 1],
    shares: [40, 50, 10],
    leaders: [['LIN', 16.3], ['SHW', 6.44], ['NEM', 6.02], ['ECL', 5.15], ['APD', 4.92]],
  },
  {
    sector: 'Real Estate',
    etf: 'XLRE',
    counts: [2, 4, 10, 3, 1],
    shares: [30, 50, 20],
    leaders: [['WELL', 10.21], ['PLD', 9.43], ['AMT', 8.75], ['EQIX', 7.38], ['SPG', 5.06]],
  },
]

const DECEMBER = '2026-12-01'
const NOVEMBER = '2026-11-01'

/** A covered leader: counts in the sector's proportions. */
export function coveredLeader(
  symbol: string,
  weight: number,
  counts: Counts,
  period: string = DECEMBER,
  scale = 1,
): ConsensusLeader {
  const [strongBuy, buy, hold, sell, strongSell] = counts.map((n) => n * scale)
  return {
    symbol,
    weight,
    period,
    strongBuy,
    buy,
    hold,
    sell,
    strongSell,
    analysts: strongBuy + buy + hold + sell + strongSell,
    excludedReason: null,
  }
}

/** A leader whose newest answer was no coverage: dropped from the bar, and
 * its stored periods withheld, so it has none (owner, 2026-12-21). */
export function noCoverageLeader(symbol: string, weight: number): ConsensusLeader {
  return {
    symbol,
    weight,
    period: null,
    strongBuy: null,
    buy: null,
    hold: null,
    sell: null,
    strongSell: null,
    analysts: null,
    excludedReason: 'no_coverage',
  }
}

/** A leader never fetched. */
export function notFetchedLeader(symbol: string, weight: number): ConsensusLeader {
  return { ...noCoverageLeader(symbol, weight), excludedReason: 'not_fetched' }
}

/** A stored month whose five counts are all zero. */
export function zeroAnalystsLeader(symbol: string, weight: number): ConsensusLeader {
  return {
    symbol,
    weight,
    period: DECEMBER,
    strongBuy: 0,
    buy: 0,
    hold: 0,
    sell: 0,
    strongSell: 0,
    analysts: 0,
    excludedReason: 'zero_analysts',
  }
}

function rangeOf(leaders: ConsensusLeader[]): [string | null, string | null] {
  const periods = leaders
    .filter((l) => l.excludedReason === null && l.period !== null)
    .map((l) => l.period as string)
    .sort()
  return [periods[0] ?? null, periods[periods.length - 1] ?? null]
}

function coveredSector(spec: SectorSpec, leaders: ConsensusLeader[]): ConsensusSector {
  const [buy, hold, sell] = spec.shares
  const [periodFrom, periodTo] = rangeOf(leaders)
  return {
    sector: spec.sector,
    etf: spec.etf,
    buy,
    hold,
    sell,
    net: buy - sell,
    leadersCovered: leaders.filter((l) => l.excludedReason === null).length,
    leadersTotal: leaders.length,
    periodFrom,
    periodTo,
    leaders,
  }
}

function uncoveredSector(spec: SectorSpec, leaders: ConsensusLeader[]): ConsensusSector {
  return {
    sector: spec.sector,
    etf: spec.etf,
    buy: null,
    hold: null,
    sell: null,
    net: null,
    leadersCovered: 0,
    leadersTotal: leaders.length,
    periodFrom: null,
    periodTo: null,
    leaders,
  }
}

function fullLeaders(spec: SectorSpec): ConsensusLeader[] {
  return spec.leaders.map(([symbol, weight], i) =>
    coveredLeader(
      symbol,
      weight,
      spec.counts,
      spec.november?.includes(symbol) ? NOVEMBER : DECEMBER,
      i % 2 === 0 ? 1 : 2,
    ),
  )
}

/** The eleven SPDR sectors, every leader covered, in the server's order. */
export const POPULATED_SECTORS: ConsensusSector[] = SPECS.map((spec) =>
  coveredSector(spec, fullLeaders(spec)),
)

/** The server's sector order, as the table's first column reads it. */
export const POPULATED_ORDER = POPULATED_SECTORS.map((s) => s.sector)

/** The populated response. */
export function consensus(overrides: Partial<SectorConsensus> = {}): SectorConsensus {
  return {
    seed: { asOf: SEED_AS_OF, filedDate: '2026-08-27', stale: [] },
    periodFrom: NOVEMBER,
    periodTo: DECEMBER,
    fetchedAt: FETCHED_AT,
    stale: false,
    staleNote: null,
    unavailableReason: null,
    sectors: POPULATED_SECTORS,
    ...overrides,
  }
}

/** No SPDR seed: nothing to rate, and nothing served but the reason. */
export function noSeedConsensus(): SectorConsensus {
  return {
    seed: null,
    periodFrom: null,
    periodTo: null,
    fetchedAt: null,
    stale: false,
    staleNote: null,
    unavailableReason: NO_SEED_REASON,
    sectors: [],
  }
}

/** Every sector with every leader unfetched — what the route serves before
 * the first fetch, or with no key and nothing stored. All uncovered, so in
 * sector-name order. */
function unfetchedSectors(): ConsensusSector[] {
  return [...SPECS]
    .sort((a, b) => a.sector.localeCompare(b.sector))
    .map((spec) =>
      uncoveredSector(
        spec,
        spec.leaders.map(([symbol, weight]) => notFetchedLeader(symbol, weight)),
      ),
    )
}

/** The seed is built, the key is set, and nothing has been fetched yet. */
export function notFetchedConsensus(): SectorConsensus {
  return consensus({
    periodFrom: null,
    periodTo: null,
    fetchedAt: null,
    unavailableReason: CONSENSUS_NOT_FETCHED_REASON,
    sectors: unfetchedSectors(),
  })
}

/** No `FINNHUB_API_KEY`, and nothing stored from before. */
export function noKeyConsensus(): SectorConsensus {
  return { ...notFetchedConsensus(), unavailableReason: NO_KEY_REASON }
}

/** Finnhub refused: the rows already stored stay served under the reason (S9). */
export function refusedConsensus(): SectorConsensus {
  return consensus({ unavailableReason: REFUSED_REASON })
}

/** The 14-day rule (S13), worded by the server. */
export const STALE_NOTE = 'Oldest successful leader fetch is from 2026-12-02 (more than 14 days old).'

export function staleConsensus(): SectorConsensus {
  return consensus({ stale: true, staleNote: STALE_NOTE })
}

/** The N-PORT rule (S12): `SpdrSeed.staleness()` sentences, verbatim. */
export const SEED_STALE_SENTENCE = 'the holdings are as of 2026-03-31, 265 days old (more than 200)'

export function staleSeedConsensus(): SectorConsensus {
  return consensus({
    seed: { asOf: '2026-03-31', filedDate: '2026-05-28', stale: [SEED_STALE_SENTENCE] },
  })
}

const SPEC = Object.fromEntries(SPECS.map((s) => [s.etf, s])) as Record<string, SectorSpec>

/** Technology at 4 of 5: ORCL's newest answer was no coverage. The other
 * four keep the sector's proportions, so the shares stand; ORCL was the
 * November leader, so the sector's range narrows to December. */
export const PARTIAL_TECH: ConsensusSector = (() => {
  const spec = SPEC.XLK
  const leaders = fullLeaders(spec).map((l) =>
    l.symbol === 'ORCL' ? noCoverageLeader(l.symbol, l.weight) : l,
  )
  return coveredSector(spec, leaders)
})()

/** Materials at 4 of 5: APD's latest month has no analysts. */
export const PARTIAL_MATERIALS: ConsensusSector = (() => {
  const spec = SPEC.XLB
  const leaders = fullLeaders(spec).map((l) =>
    l.symbol === 'APD' ? zeroAnalystsLeader(l.symbol, l.weight) : l,
  )
  return coveredSector(spec, leaders)
})()

/** Real Estate with no leader covered: no bar, S11's sentence, and last. */
export const UNCOVERED_REAL_ESTATE: ConsensusSector = (() => {
  const spec = SPEC.XLRE
  return uncoveredSector(
    spec,
    spec.leaders.map(([symbol, weight]) => noCoverageLeader(symbol, weight)),
  )
})()

/** The partial panel: Technology and Materials at 4 of 5, Real Estate
 * uncovered and moved last. Energy's EOG still holds November in the range. */
export function partialConsensus(): SectorConsensus {
  const sectors = POPULATED_SECTORS.filter((s) => s.etf !== 'XLRE').map((s) =>
    s.etf === 'XLK' ? PARTIAL_TECH : s.etf === 'XLB' ? PARTIAL_MATERIALS : s,
  )
  return consensus({ sectors: [...sectors, UNCOVERED_REAL_ESTATE] })
}
