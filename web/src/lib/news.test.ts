import { describe, it, expect } from 'vitest'
import {
  DEFAULT_NEWS_FILTER,
  LOOKBACKS,
  SENTIMENT_BAND_TONE,
  compositeChange,
  compositeStaleNote,
  componentExclusion,
  CONSENSUS_NO_COVERAGE,
  consensusCoverageNote,
  consensusExclusionReason,
  etDate,
  filterNews,
  newsPublishers,
  newsSectors,
  sentimentBand,
  sentimentTone,
  sortNews,
  orderSectors,
  evaluationStuckLine,
  moverArticleTime,
  moverReasonName,
  moversEmptyState,
  sourceStatusSentence,
  staleLine,
  unauditedCaption,
  unauditedMoverSources,
  unauditedSources,
  baselineNote,
  bullShareNote,
  countingNote,
  drainFront,
  drainNote,
  formingShort,
  nothingCompleteNote,
  overnightLabel,
  quietHoursNote,
  socialRefusedNote,
  socialStaleNote,
  stalledNote,
} from './news'
import {
  FORMING,
  MONDAY_0810,
  WEEKEND,
  WEEKNIGHT,
  WEDNESDAY_1100,
  drainingPanel,
  emptyPanel,
  mondayMixed,
  nothingCompletePanel,
  refusedPanel,
  sessionFigures,
  social,
  stalePanel,
} from '../test/socialFixtures'
import {
  PARTIAL_TECH,
  POPULATED_SECTORS,
  UNCOVERED_REAL_ESTATE,
} from '../test/consensusFixtures'
import {
  NEWS_INCOMING,
  NEWS_ITEMS,
} from './mockData'
import {
  MACRO_SECTOR,
  type DiscoveryEvaluation,
  type NewsItem,
  type NewsMover,
  type NewsMoverReason,
  type NewsMovers,
} from './types'
import {
  PUT_CALL_FORMING,
  composite,
  compositeRow,
  noRowsComposite,
} from '../test/compositeFixtures'

/** The feed's own clock. Every lookback and the calendar are measured
 * against this, never the wall clock — see the note in `News.tsx`. */
const NOW = NEWS_ITEMS[0].time

/* The composite itself is the server's (spec C10): nothing here derives
 * it. These are the wordings the gauge puts on what was served. */

describe('componentExclusion', () => {
  it('is null for an averaged row, so the row draws its bar', () => {
    expect(componentExclusion(compositeRow('momentum'))).toBeNull()
  })

  /** Parent decision 5: a forming component shows its count. */
  it('says a forming row is forming, with its count', () => {
    expect(componentExclusion(PUT_CALL_FORMING)).toBe('forming, 23 of 60 sessions')
  })

  it('says how old a stale row’s value is', () => {
    const stale = compositeRow('junk_bond', {
      valueDate: '2026-12-08',
      lagSessions: 3,
      score: null,
      z: null,
      excludedReason: 'stale',
    })
    expect(componentExclusion(stale)).toBe('stale: last value Tue, Dec 8, 3 sessions behind')
  })

  it('words no variance and no value', () => {
    expect(
      componentExclusion(compositeRow('breadth', { score: null, excludedReason: 'no_variance' })),
    ).toBe('no variance in the window')
    expect(
      componentExclusion(compositeRow('breadth', { score: null, excludedReason: 'no_value' })),
    ).toBe('no value stored yet')
  })
})

describe('compositeStaleNote', () => {
  /** C14: the newest composite is older than the newest close that should
   * have one, and the sentence names both. */
  it('names the as-of close and the close not yet computed', () => {
    expect(
      compositeStaleNote({ stale: true, asOf: '2026-11-13', expectedAsOf: '2026-11-16' }),
    ).toBe('Stale: as of the Fri, Nov 13 close; Mon, Nov 16’s close is not computed yet.')
  })

  it('is null when current, and when there is no composite to be stale', () => {
    expect(
      compositeStaleNote({ stale: false, asOf: '2026-12-11', expectedAsOf: '2026-12-11' }),
    ).toBeNull()
    expect(compositeStaleNote({ stale: true, asOf: null, expectedAsOf: '2026-12-11' })).toBeNull()
  })
})

describe('compositeChange', () => {
  it('passes the served move through, with the session it is measured from', () => {
    expect(compositeChange(composite())).toEqual({
      kind: 'points',
      change: 3,
      since: '2026-12-10',
    })
  })

  /** C9: a different component set is a different claim, not a move. */
  it('carries the server’s note when the component set changed', () => {
    expect(
      compositeChange(
        composite({
          change: null,
          changeNote: 'component set changed',
          previous: { asOf: '2026-12-10', composite: 61, componentsAveraged: 6 },
        }),
      ),
    ).toEqual({
      kind: 'set-changed',
      note: 'component set changed',
      since: '2026-12-10',
      previousAveraged: 6,
    })
  })

  /** The server's shape for this day: no change, and "component set
   * changed" (yesterday averaged no set). Nothing to compare with is the
   * truer sentence, so it wins over the note. */
  it('says there was nothing to compare with when the session before had no composite', () => {
    expect(
      compositeChange(
        composite({
          change: null,
          changeNote: 'component set changed',
          previous: { asOf: '2026-12-10', composite: null, componentsAveraged: 0 },
        }),
      ),
    ).toEqual({ kind: 'no-previous', since: '2026-12-10' })
  })

  it('is null with no composite today, or no previous session', () => {
    expect(compositeChange(noRowsComposite())).toBeNull()
    expect(compositeChange(composite({ previous: null, change: null }))).toBeNull()
  })

  /** The client never subtracts: a served change of 3 over a previous of 50
   * and a composite of 58 prints 3, because the server's is the number. */
  it('never recomputes the change from the two composites', () => {
    const change = compositeChange(
      composite({ previous: { asOf: '2026-12-10', composite: 50, componentsAveraged: 7 } }),
    )
    expect(change).toEqual({ kind: 'points', change: 3, since: '2026-12-10' })
  })
})

describe('sentimentBand', () => {
  it('maps CNN’s five bands, boundaries included', () => {
    expect(sentimentBand(0)).toBe('extreme-fear')
    expect(sentimentBand(24)).toBe('extreme-fear')
    expect(sentimentBand(25)).toBe('fear')
    expect(sentimentBand(44)).toBe('fear')
    expect(sentimentBand(45)).toBe('neutral')
    expect(sentimentBand(55)).toBe('neutral')
    expect(sentimentBand(56)).toBe('greed')
    expect(sentimentBand(75)).toBe('greed')
    expect(sentimentBand(76)).toBe('extreme-greed')
    expect(sentimentBand(100)).toBe('extreme-greed')
  })

  /** Fear is the bearish end and greed the bullish one. Inverted, the gauge
   * would render a panicking market green. */
  it('runs fear bearish and greed bullish, never error', () => {
    expect(sentimentTone(10)).toBe('bearish')
    expect(sentimentTone(50)).toBe('neutral')
    expect(sentimentTone(90)).toBe('bullish')
    expect(Object.values(SENTIMENT_BAND_TONE)).not.toContain('error')
  })
})

describe('filterNews', () => {
  it('returns everything under the default filter', () => {
    expect(filterNews(NEWS_ITEMS, DEFAULT_NEWS_FILTER, NOW)).toHaveLength(NEWS_ITEMS.length)
  })

  it('narrows by sector, publisher and sentiment independently', () => {
    const sector = NEWS_ITEMS[0].sector
    expect(
      filterNews(NEWS_ITEMS, { ...DEFAULT_NEWS_FILTER, sector }, NOW).every(
        (i) => i.sector === sector,
      ),
    ).toBe(true)

    const publisher = NEWS_ITEMS[0].publisher
    expect(
      filterNews(NEWS_ITEMS, { ...DEFAULT_NEWS_FILTER, publisher }, NOW).every(
        (i) => i.publisher === publisher,
      ),
    ).toBe(true)

    expect(
      filterNews(NEWS_ITEMS, { ...DEFAULT_NEWS_FILTER, sentiment: 'unclassified' }, NOW).every(
        (i) => i.sentiment === 'unclassified',
      ),
    ).toBe(true)
  })

  /** The filters combine rather than replacing each other — "bearish
   * Technology headlines from Reuters" is the question a hundred-row feed
   * raises, and any one control alone cannot answer it. */
  it('combines filters rather than replacing them', () => {
    const both = filterNews(
      NEWS_ITEMS,
      { ...DEFAULT_NEWS_FILTER, sector: 'Technology', sentiment: 'bearish' },
      NOW,
    )
    expect(both.length).toBeGreaterThan(0)
    expect(both.every((i) => i.sector === 'Technology' && i.sentiment === 'bearish')).toBe(true)

    const sectorOnly = filterNews(NEWS_ITEMS, { ...DEFAULT_NEWS_FILTER, sector: 'Technology' }, NOW)
    expect(both.length).toBeLessThan(sectorOnly.length)
  })

  it('narrows monotonically as the lookback shortens', () => {
    const counts = LOOKBACKS.map(
      (lookback) => filterNews(NEWS_ITEMS, { ...DEFAULT_NEWS_FILTER, lookback }, NOW).length,
    )
    // today <= 3d <= 1w <= 2w <= all, and the ends are genuinely different
    // — a lookback control where every step returns the same rows is not a
    // control.
    for (let i = 1; i < counts.length; i += 1) {
      expect(counts[i]).toBeGreaterThanOrEqual(counts[i - 1])
    }
    expect(counts[0]).toBeGreaterThan(0)
    expect(counts[0]).toBeLessThan(counts[counts.length - 1])
  })

  /** "Today" is today's *session*, not the trailing 24 hours. Measured as a
   * rolling window, a headline at 9:05am would drag in most of yesterday. */
  it('scopes "today" to the session rather than the last 24 hours', () => {
    const today = etDate(NOW)
    const rows = filterNews(NEWS_ITEMS, { ...DEFAULT_NEWS_FILTER, lookback: 'today' }, NOW)
    expect(rows.length).toBeGreaterThan(0)
    expect(rows.every((i) => etDate(i.time) === today)).toBe(true)
  })

  it('does not mutate the feed it filters', () => {
    const before = [...NEWS_ITEMS]
    filterNews(NEWS_ITEMS, { ...DEFAULT_NEWS_FILTER, sector: 'Technology' }, NOW)
    expect(NEWS_ITEMS).toEqual(before)
  })
})

describe('sortNews', () => {
  it('sorts both directions without mutating', () => {
    const before = [...NEWS_ITEMS]
    const newest = sortNews(NEWS_ITEMS, 'newest')
    const oldest = sortNews(NEWS_ITEMS, 'oldest')

    expect(newest[0].time >= newest[newest.length - 1].time).toBe(true)
    expect(oldest[0].time <= oldest[oldest.length - 1].time).toBe(true)
    expect(oldest[0]).toEqual(newest[newest.length - 1])
    expect(NEWS_ITEMS).toEqual(before)
  })
})

describe('newsSectors', () => {
  it('offers only sectors the feed actually contains', () => {
    const sectors = newsSectors(NEWS_ITEMS)
    const present = new Set(NEWS_ITEMS.map((i) => i.sector))
    expect(sectors.every((s) => present.has(s))).toBe(true)
    expect(sectors).toHaveLength(present.size)
  })

  /** Macro is not a GICS sector — it is the bucket for stories about no
   * single name, and alphabetising it between Health Care and Technology
   * implies a peerage it does not have. */
  it('sorts macro last and the rest alphabetically', () => {
    const sectors = newsSectors(NEWS_ITEMS)
    expect(sectors[sectors.length - 1]).toBe(MACRO_SECTOR)

    const gics = sectors.slice(0, -1)
    expect(gics).toEqual([...gics].sort((a, b) => a.localeCompare(b)))
  })

  it('omits macro entirely when no macro story is present', () => {
    const companyOnly = NEWS_ITEMS.filter((i) => i.sector !== MACRO_SECTOR)
    expect(newsSectors(companyOnly)).not.toContain(MACRO_SECTOR)
  })
})

describe('newsPublishers', () => {
  it('lists each publisher once, sorted', () => {
    const publishers = newsPublishers(NEWS_ITEMS)
    expect(publishers).toEqual([...new Set(publishers)])
    expect(publishers).toEqual([...publishers].sort((a, b) => a.localeCompare(b)))
    expect(publishers.length).toBeGreaterThan(1)
  })
})

describe('the news corpus', () => {
  it('covers every sentiment, including the ugly one', () => {
    const seen = new Set(NEWS_ITEMS.map((i) => i.sentiment))
    expect(seen).toEqual(new Set(['bullish', 'bearish', 'neutral', 'unclassified']))
  })

  /** Decision 17: two tiers, plus the null of an item nothing labelled. An
   * `llm` or `provider` here is a fixture claiming a producer Phase 3 does
   * not have. */
  it('covers both classification tiers and the untiered case', () => {
    const seen = new Set(NEWS_ITEMS.map((i) => i.tier))
    expect(seen).toEqual(new Set(['rules', 'vendor', null]))
  })

  /** Decision 4: `unclassified` means no source labelled the item for that
   * ticker, so there is no tier to name — and a labelled item always names
   * the source that labelled it. Both directions, because a tierless
   * `Neutral` is as wrong as a tiered `Unclassified`: a Massive `neutral`
   * is a label. */
  it('makes an item unclassified if and only if its tier is null', () => {
    const wrong = [...NEWS_ITEMS, ...NEWS_INCOMING].filter(
      (i) => (i.sentiment === 'unclassified') !== (i.tier === null),
    )
    expect(wrong).toEqual([])
  })

  it('files every MARKET story under the macro sector, and nothing else', () => {
    for (const item of NEWS_ITEMS) {
      expect(item.ticker === 'MARKET').toBe(item.sector === MACRO_SECTOR)
    }
  })

  it('has no weekend headlines', () => {
    for (const item of NEWS_ITEMS) {
      const day = new Date(item.time).getUTCDay()
      expect(day).not.toBe(0)
      expect(day).not.toBe(6)
    }
  })

  it('is deep enough to page and unique by id', () => {
    expect(NEWS_ITEMS.length).toBeGreaterThan(45)
    expect(new Set(NEWS_ITEMS.map((i) => i.id)).size).toBe(NEWS_ITEMS.length)
  })

  it('is newest first as published', () => {
    for (let i = 1; i < NEWS_ITEMS.length; i += 1) {
      expect(NEWS_ITEMS[i - 1].time >= NEWS_ITEMS[i].time).toBe(true)
    }
  })
})

describe('sector consensus wording', () => {
  it('words each exclusion reason, short and true to S10/S11', () => {
    expect(consensusExclusionReason('no_coverage')).toBe('no analyst coverage')
    expect(consensusExclusionReason('not_fetched')).toBe('not fetched yet')
    expect(consensusExclusionReason('zero_analysts')).toBe('no analysts in its latest month')
  })

  it('says nothing in place of a bar the sector has', () => {
    expect(consensusCoverageNote(POPULATED_SECTORS[0])).toBeNull()
    expect(consensusCoverageNote(PARTIAL_TECH)).toBeNull()
  })

  /** S11: never a 0/0/0 bar. */
  it('gives S11’s sentence when every leader was asked and none is covered', () => {
    expect(consensusCoverageNote(UNCOVERED_REAL_ESTATE)).toBe(CONSENSUS_NO_COVERAGE)
    expect(CONSENSUS_NO_COVERAGE).toBe('no analyst coverage among its leaders')
  })

  /** S11's sentence claims the leaders were asked: false of one never fetched. */
  it('does not claim no coverage for leaders never fetched', () => {
    const unfetched = {
      ...UNCOVERED_REAL_ESTATE,
      leaders: UNCOVERED_REAL_ESTATE.leaders.map((l) => ({ ...l, excludedReason: 'not_fetched' as const })),
    }
    expect(consensusCoverageNote(unfetched)).toBe('leaders not fetched yet')

    const mixed = {
      ...UNCOVERED_REAL_ESTATE,
      leaders: UNCOVERED_REAL_ESTATE.leaders.map((l, i) =>
        i === 0 ? { ...l, excludedReason: 'not_fetched' as const } : l,
      ),
    }
    expect(consensusCoverageNote(mixed)).toBe('no analyst coverage among the leaders fetched so far')
  })
})

describe('etDate', () => {
  /** The whole reason the calendar stores its own date: midnight UTC is the
   * previous evening in New York. */
  it('reports the Eastern date, not the UTC one', () => {
    expect(etDate('2026-08-12T00:00:00Z')).toBe('2026-08-11')
    expect(etDate('2026-08-12T13:00:00Z')).toBe('2026-08-12')
  })
})

describe('the incoming reserve', () => {
  it('is a distinct set of items from the published corpus', () => {
    const published = new Set(NEWS_ITEMS.map((i: NewsItem) => i.id))
    expect(NEWS_INCOMING.every((i) => !published.has(i.id))).toBe(true)
    expect(NEWS_INCOMING.length).toBeGreaterThan(0)
  })
})

describe('the live feed helpers (Phase 3 step 4)', () => {
  /** A null publisher is "the vendor named none" — not a value to filter on,
   * and never the string "null" in a dropdown. */
  it('leaves a missing publisher out of the publisher options', () => {
    const base = NEWS_ITEMS[0]
    const items: NewsItem[] = [
      { ...base, id: 'a', publisher: 'Reuters' },
      { ...base, id: 'b', publisher: null },
      { ...base, id: 'c', publisher: 'Benzinga' },
    ]
    expect(newsPublishers(items)).toEqual(['Benzinga', 'Reuters'])
  })

  it('orders seen sectors alphabetically with Macro last, once each', () => {
    expect(orderSectors(['Other', MACRO_SECTOR, 'Energy', 'Other'])).toEqual([
      'Energy',
      'Other',
      MACRO_SECTOR,
    ])
  })
})

describe('label provenance and discovery (Phase 3 step 5)', () => {
  const RULES_REASON: NewsMoverReason = {
    source: 'rules',
    sourceStatus: 'unaudited',
    tier: 'rules',
    ruleId: 'earnings_beat',
    family: 'earnings',
    direction: 'bullish',
    articleIds: [501],
    evidence: [{ articleId: 501, time: '2026-09-25T13:40:00Z', reasoning: 'beats estimates' }],
    latestAt: '2026-09-25T13:40:00Z',
  }

  const EVALUATION: DiscoveryEvaluation = {
    job: 'tradeability_refresh',
    scheduled: true,
    lastSuccess: '2026-09-25T12:30:00Z',
    lastFailure: null,
    failing: false,
    lastCheckedAt: '2026-09-25T12:30:00Z',
  }

  function movers(overrides: Partial<NewsMovers> = {}): NewsMovers {
    return {
      items: [],
      lookback: 'today',
      since: '2026-09-25T04:00:00Z',
      evaluatedAt: '2026-09-25T14:30:00Z',
      signalled: 0,
      watchedExcluded: 0,
      failedTradeability: 0,
      awaitingCheck: 0,
      feeds: [],
      feedsStale: false,
      staleSince: null,
      evaluation: EVALUATION,
      sectorsAvailable: true,
      ...overrides,
    }
  }

  describe('moverReasonName', () => {
    it('names a known rules family in words', () => {
      expect(moverReasonName(RULES_REASON)).toBe('Earnings')
      expect(moverReasonName({ ...RULES_REASON, family: 'mna' })).toBe('M&A')
    })

    /** A family the engine added after the map is spelled, never dropped. */
    it('spells an unknown family from its id', () => {
      expect(moverReasonName({ ...RULES_REASON, family: 'share_split' })).toBe('Share split')
    })

    it('names the vendor for a Massive reason', () => {
      expect(
        moverReasonName({
          ...RULES_REASON,
          source: 'massive',
          tier: 'vendor',
          ruleId: null,
          family: null,
        }),
      ).toBe('Massive')
    })
  })

  describe('moversEmptyState', () => {
    it('is null while there are rows, stale feed or not', () => {
      const rows = movers({ items: [{} as NewsMovers['items'][number]] })
      expect(moversEmptyState(rows)).toBeNull()
      expect(moversEmptyState({ ...rows, feedsStale: true })).toBeNull()
    })

    it('is stale when the list is empty and a feed is down', () => {
      expect(moversEmptyState(movers({ feedsStale: true }))).toBe('stale')
    })

    it('is none-passed when the list is empty and the feeds are fresh', () => {
      expect(moversEmptyState(movers())).toBe('none-passed')
    })
  })

  /** The old fall-through read any unrecognised value as an audit pass. */
  describe('sourceStatusSentence', () => {
    it('spells out every status, active included', () => {
      expect(sourceStatusSentence('unaudited')).toBe('No accuracy audit has run on this source yet.')
      expect(sourceStatusSentence('active')).toBe('This source passed its accuracy audit.')
      expect(sourceStatusSentence('demoted')).toMatch(/demoted/)
    })

    it('says nothing for null or an unknown status, never "passed"', () => {
      expect(sourceStatusSentence(null)).toBeNull()
      expect(sourceStatusSentence('pending_review')).toBeNull()
      // An inherited key is not a status either.
      expect(sourceStatusSentence('toString')).toBeNull()
    })
  })

  describe('unauditedSources and unauditedCaption', () => {
    const base = NEWS_ITEMS[0]
    const rules: NewsItem = {
      ...base,
      id: 'r',
      source: 'rules',
      sourceStatus: 'unaudited',
      otherLabel: null,
    }
    const massive: NewsItem = { ...rules, id: 'm', source: 'massive' }
    const unlabelled: NewsItem = { ...rules, id: 'u', source: null, sourceStatus: null }

    it('reads the served statuses, the non-displayed label included', () => {
      expect(unauditedSources([unlabelled])).toEqual([])
      expect(unauditedSources([massive, rules])).toEqual(['rules', 'massive'])
      expect(
        unauditedSources([
          {
            ...rules,
            otherLabel: {
              sentiment: 'bearish',
              tier: 'vendor',
              source: 'massive',
              sourceStatus: 'unaudited',
              ruleId: null,
              reasoning: null,
            },
          },
        ]),
      ).toEqual(['rules', 'massive'])
    })

    /** It leaves on its own once step 6 audits a source. */
    it('drops a source once it is no longer unaudited', () => {
      expect(unauditedSources([{ ...rules, sourceStatus: 'active' }, massive])).toEqual(['massive'])
      expect(unauditedSources([{ ...rules, sourceStatus: 'active' }])).toEqual([])
    })

    /** The Movers panel reads its own reasons, never the feed's page. */
    describe('unauditedMoverSources', () => {
      const MASSIVE_REASON: NewsMoverReason = {
        ...RULES_REASON,
        source: 'massive',
        tier: 'vendor',
        ruleId: null,
        family: null,
      }
      const row = (reasons: NewsMoverReason[]): NewsMover =>
        ({ ticker: 'X', reasons }) as unknown as NewsMover

      it('reads every reason on every row, in source order', () => {
        expect(unauditedMoverSources([])).toEqual([])
        expect(unauditedMoverSources([row([MASSIVE_REASON])])).toEqual(['massive'])
        expect(unauditedMoverSources([row([MASSIVE_REASON]), row([RULES_REASON])])).toEqual([
          'rules',
          'massive',
        ])
      })

      it('drops a source once its reasons are no longer unaudited', () => {
        expect(
          unauditedMoverSources([
            row([{ ...RULES_REASON, sourceStatus: 'active' }, MASSIVE_REASON]),
          ]),
        ).toEqual(['massive'])
        expect(
          unauditedMoverSources([row([{ ...MASSIVE_REASON, sourceStatus: 'demoted' }])]),
        ).toEqual([])
      })
    })

    it('captions all, some, or none', () => {
      expect(unauditedCaption(['rules', 'massive'])).toBe(
        'Labels are unaudited: no accuracy audit has run yet.',
      )
      expect(unauditedCaption(['massive'])).toBe(
        'Massive labels are unaudited: no accuracy audit has run on that source yet.',
      )
      expect(unauditedCaption([])).toBeNull()
    })
  })

  /** The article line is the only place a mover row says when its news ran. */
  describe('moverArticleTime', () => {
    it('is the clock alone under today, and dated under any longer lookback', () => {
      const nineDaysAgo = '2026-09-16T13:42:00Z'
      expect(moverArticleTime(nineDaysAgo, 'today')).toBe('9:42 AM')
      for (const lookback of ['3d', '1w', '2w'] as const) {
        expect(moverArticleTime(nineDaysAgo, lookback)).toBe('Sep 16, 9:42 AM')
      }
    })

    /** Labelled articles are retained indefinitely, so under `all` a bare
     * month and day could be any year's. */
    it('carries the year under all', () => {
      expect(moverArticleTime('2026-09-16T13:42:00Z', 'all')).toBe('Wed, Sep 16, 2026, 9:42 AM')
      expect(moverArticleTime('2025-09-16T13:42:00Z', 'all')).toBe('Tue, Sep 16, 2025, 9:42 AM')
    })
  })

  describe('staleLine', () => {
    it('dates the line when a feed delivered, and names the feed when none did', () => {
      expect(staleLine(movers({ feedsStale: true, staleSince: '2026-09-25T13:15:00Z' }))).toBe(
        'Discovery feeds stale since Sep 25, 9:15 AM ET',
      )
      expect(
        staleLine(
          movers({
            feedsStale: true,
            feeds: [
              {
                feed: 'massive_news',
                job: 'massive_news_poll',
                scheduled: true,
                lastSuccess: null,
                lastFailure: null,
                failing: false,
                lastIngestedAt: null,
                stale: true,
                staleSince: null,
              },
            ],
          }),
        ),
      ).toBe('Discovery feeds stale — Massive news has not delivered yet')
    })
  })

  describe('evaluationStuckLine', () => {
    it('is null while the tradeability job is scheduled and succeeding', () => {
      expect(evaluationStuckLine(EVALUATION)).toBeNull()
    })

    it('names the job when it is failing, with its last success', () => {
      expect(evaluationStuckLine({ ...EVALUATION, failing: true })).toBe(
        'The tradeability check (tradeability_refresh) is failing — it last succeeded Sep 25, 8:30 AM ET — so signalled names are not being checked.',
      )
      expect(evaluationStuckLine({ ...EVALUATION, failing: true, lastSuccess: null })).toMatch(
        /it has never succeeded/,
      )
    })

    it('names the job when it is not scheduled', () => {
      expect(evaluationStuckLine({ ...EVALUATION, scheduled: false })).toBe(
        'The tradeability check (tradeability_refresh) is not scheduled, so signalled names are not being checked.',
      )
    })
  })
})

/** Step 9, U6: wording only. Every figure below is served; these only put
 * one into the panel's words (S14). */
describe('social attention wording', () => {
  it('labels the overnight by its ET close weekday and its length', () => {
    expect(overnightLabel(WEEKEND)).toBe('since Fri close, 65.5 h')
    expect(overnightLabel(WEEKNIGHT)).toBe('since Tue close, 17.5 h')
  })

  /** Fri 16:00 ET is 21:00Z: still Friday in New York whatever the zone. */
  it('takes the weekday in ET, not UTC', () => {
    expect(overnightLabel({ ...WEEKEND, start: '2026-12-12T02:00:00Z' })).toBe(
      'since Fri close, 65.5 h',
    )
  })

  describe('quietHoursNote', () => {
    it('is silent on a weeknight', () => {
      expect(quietHoursNote(WEEKNIGHT)).toBeNull()
    })

    it('says a weekend window reads low', () => {
      expect(quietHoursNote(WEEKEND)).toBe(
        'This overnight includes quiet weekend hours, so its rate reads low.',
      )
    })

    /** Thu Dec 24 (half-day) close to Mon Dec 28 open: Christmas is a
     * weekday with no session, then the weekend. */
    it('names a holiday inside a long weekend', () => {
      expect(
        quietHoursNote({
          start: '2026-12-24T18:00:00Z',
          end: '2026-12-28T14:30:00Z',
          hours: 92.5,
          afterSessionDate: '2026-12-24',
          inProgress: false,
        }),
      ).toBe('This overnight includes quiet weekend and holiday hours, so its rate reads low.')
    })

    /** Wed Nov 25 close to Fri Nov 27 open: Thanksgiving between. */
    it('names a midweek holiday on its own', () => {
      expect(
        quietHoursNote({
          start: '2026-11-25T21:00:00Z',
          end: '2026-11-27T14:30:00Z',
          hours: 41.5,
          afterSessionDate: '2026-11-25',
          inProgress: false,
        }),
      ).toBe('This overnight includes quiet holiday hours, so its rate reads low.')
    })
  })

  it('words a forming baseline in full and short', () => {
    expect(baselineNote(FORMING, 30)).toBe('baseline forming — 12 of 30 (3 incomplete)')
    expect(baselineNote({ ...FORMING, incomplete: 0 }, 30)).toBe('baseline forming — 12 of 30')
    expect(formingShort(FORMING, 30)).toBe('forming 12/30')
  })

  it('withholds the bull share below 20 labels and says how many there were', () => {
    expect(bullShareNote(sessionFigures({ labeled: 11, bullShare: null }))).toBe(
      'too few labels (11)',
    )
    expect(bullShareNote(sessionFigures())).toBeNull()
  })

  it('words a counting cell from the front, with no figure', () => {
    expect(countingNote('2026-12-12T14:58:00Z', MONDAY_0810)).toBe('counting · through Sat 09:58')
  })

  /** A position, not a duration: while a walk drains, its front is the
   * newest message counted (Sat 09:58), not when StockTwits last answered
   * (perhaps 07:20 Monday), so "since Sat 09:58" would blame StockTwits for
   * two days it answered fine. S5's and Settings' wording. */
  it('words a stall as where the walk stopped, never since when', () => {
    expect(stalledNote('2026-12-12T14:58:00Z', MONDAY_0810)).toBe(
      'Stalled at Sat 09:58: StockTwits returned nothing usable five times running.',
    )
    expect(stalledNote(null, MONDAY_0810)).toBe(
      'Stalled before counting anything: StockTwits returned nothing usable five times running.',
    )
    expect(stalledNote('2026-12-12T14:58:00Z', MONDAY_0810)).not.toMatch(/since/)
  })

  it('words a drain from the furthest-behind front still counting', () => {
    const panel = drainingPanel()
    const front = drainFront(panel.rows)
    expect(front).toBe('2026-12-09T12:12:00Z')
    expect(drainNote(front!, WEDNESDAY_1100)).toBe('catching up on messages · counted through 07:12')
    expect(drainNote(front!, WEDNESDAY_1100, '2026-12-05T23:05:00Z')).toBe(
      'catching up on messages since Sat 18:05 · counted through 07:12',
    )
  })

  /** A provisional row prints its rate so far: it is not draining. */
  it('finds AAPL draining and not HD on the Monday', () => {
    expect(drainFront(mondayMixed().rows)).toBe('2026-12-12T14:58:00Z')
    expect(drainFront(social().rows)).toBeNull()
  })

  it('passes the server’s stale sentence through, and says nothing while current', () => {
    expect(socialStaleNote(stalePanel())).toBe(stalePanel().staleNote)
    expect(socialStaleNote(social())).toBeNull()
  })

  it('says when refused counts resume', () => {
    expect(socialRefusedNote(refusedPanel(), WEDNESDAY_1100)).toBe(
      'StockTwits refused requests; counts resume by 16:05 ET.',
    )
    expect(socialRefusedNote(social(), WEDNESDAY_1100)).toBeNull()
  })

  it('says why nothing is complete yet, and is silent once a session is', () => {
    // Nothing served `counting` for today, so today's close completes nothing.
    expect(nothingCompleteNote(emptyPanel(), WEDNESDAY_1100)).toBe(
      "Nothing counted yet: StockTwits has not answered a request. The first session completes at the next session's close.",
    )
    expect(nothingCompleteNote(nothingCompletePanel(), WEDNESDAY_1100)).toBe(
      "No session is complete yet; counted through 10:58 ET. The first session completes at today's close.",
    )
    expect(nothingCompleteNote({ ...emptyPanel(), inSession: null }, WEDNESDAY_1100)).toMatch(
      /at the next session's close\.$/,
    )
    expect(nothingCompleteNote(social(), WEDNESDAY_1100)).toBeNull()
  })

  /** A first start mid-session: today began before the walk, so it is
   * `started_late` for every row and today's close completes nothing. */
  it('names the next close when today’s window is served incomplete', () => {
    expect(nothingCompleteNote(nothingCompletePanel('incomplete'), WEDNESDAY_1100)).toBe(
      "No session is complete yet; counted through 10:58 ET. The first session completes at the next session's close.",
    )
  })

  /** No symbols means no request was ever made: StockTwits is not to blame. */
  it('says nothing about StockTwits when the social set is empty', () => {
    expect(nothingCompleteNote(social({ asOf: null, rows: [] }), WEDNESDAY_1100)).toBeNull()
  })
})
