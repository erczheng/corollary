import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { act, render, screen, within, fireEvent, waitFor } from '@testing-library/react'
import App from '../App'
import { queryClient } from '../lib/queryClient'
import { useUIStore } from '../lib/store'
import { CONSENSUS_POLL_MS, queryKeys } from '../lib/queries'
import { composite } from '../test/compositeFixtures'
import {
  MONDAY_0810,
  WEDNESDAY_1100,
  WEEKDAY_ROWS,
  drainingPanel,
  emptyPanel,
  formingPanel,
  mondayMixed,
  nothingCompletePanel,
  refusedPanel,
  social,
  stalePanel,
  stalledPanel,
} from '../test/socialFixtures'
import {
  NO_KEY_REASON,
  POPULATED_ORDER,
  POPULATED_SECTORS,
  REFUSED_REASON,
  SEED_STALE_SENTENCE,
  STALE_NOTE,
  consensus,
  noKeyConsensus,
  noSeedConsensus,
  notFetchedConsensus,
  partialConsensus,
  refusedConsensus,
  staleConsensus,
  staleSeedConsensus,
} from '../test/consensusFixtures'
import type {
  CalendarRange,
  NewsFeed,
  NewsItem,
  NewsMover,
  NewsMovers,
  SectorConsensus,
  SocialAttention,
  WatchList,
} from '../lib/types'

/** The feed and the watch list are the engine's since Phase 3 step 4, so
 * every test here answers `GET /api/news` and `/api/news/watch` from a
 * stub. The shapes are `corollary/api/schemas.py`'s `NewsFeed` and
 * `WatchList`, camelCased as the API serves them. */

function jsonResponse(status: number, body: unknown): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: () => Promise.resolve(body),
  } as unknown as Response
}

function refusal(status: number, code: string, message: string): Response {
  return jsonResponse(status, { error: { code, message } })
}

function item(overrides: Partial<NewsItem> = {}): NewsItem {
  return {
    id: '101:AAPL',
    time: '2026-09-25T14:32:00Z',
    ticker: 'AAPL',
    headline: 'Apple widens its buyback by $20B',
    sentiment: 'unclassified',
    publisher: 'Reuters',
    sector: 'Other',
    tier: null,
    url: 'https://www.reuters.com/apple-buyback',
    source: null,
    sourceStatus: null,
    otherLabel: null,
    attributedBy: 'tag',
    ...overrides,
  }
}

const ITEMS: NewsItem[] = [
  item(),
  item({
    id: '102:MARKET',
    time: '2026-09-25T13:05:00Z',
    ticker: 'MARKET',
    headline: 'Treasury yields climb ahead of the payrolls print',
    publisher: null,
    sector: 'Macro',
    url: 'https://example.com/yields',
  }),
]

function feed(overrides: Partial<NewsFeed> = {}): NewsFeed {
  const items = overrides.items ?? ITEMS
  return {
    items,
    total: items.length,
    limit: 25,
    offset: 0,
    hasMore: false,
    lookback: 'all',
    scope: 'watch',
    sort: 'newest',
    since: null,
    sectorsAvailable: true,
    seedAsOf: '2026-09-01',
    ...overrides,
  }
}

/** `GET /api/calendar`, one manual row. The panel's own states are tested
 * in `components/MarketCalendar.test.tsx`; this only proves the page
 * composes the real panel. */
const CALENDAR: CalendarRange = {
  start: '2026-10-12',
  end: '2026-11-08',
  maxSpanDays: 92,
  days: [
    {
      date: '2026-10-16',
      events: [
        {
          id: '9',
          date: '2026-10-16',
          at: null,
          type: 'geopolitical',
          title: 'G20 summit',
          ticker: null,
          source: 'manual',
          editable: true,
          session: null,
          estimate: null,
          prior: null,
          actual: null,
          valueState: null,
          valueNote: null,
          consensus: null,
          unit: null,
          exchange: null,
          shares: null,
          priceLow: null,
          priceHigh: null,
          ipoStatus: null,
        },
      ],
    },
  ],
  total: 1,
  notices: {
    seedGaps: [],
    jobs: [],
  },
}

function watchList(overrides: Partial<WatchList> = {}): WatchList {
  return {
    manual: [
      { ticker: 'PLTR', addedAt: '2026-09-24T15:00:00Z' },
      { ticker: 'SOFI', addedAt: '2026-09-25T13:10:00Z' },
    ],
    symbols: 61,
    manualCount: 2,
    cap: 34,
    remaining: 32,
    positionUnderlyings: 3,
    positionsAsOf: '2026-09-25T14:00:00Z',
    seedMissing: false,
    assetListAvailable: true,
    assetListFetchedAt: '2026-09-25T12:00:00Z',
    ...overrides,
  }
}

/** `corollary/api/schemas.py`'s `NewsMover`, camelCased. Two rows by
 * default, deliberately **not** in alphabetical or recency order — a rules
 * row (HOOD) ahead of a newer Massive-only one (ACME) — so a client that
 * re-sorted would visibly reorder them. */
function mover(overrides: Partial<NewsMover> = {}): NewsMover {
  return {
    ticker: 'HOOD',
    sector: 'Other',
    rankGroup: 'rules',
    reasons: [
      {
        source: 'rules',
        sourceStatus: 'unaudited',
        tier: 'rules',
        ruleId: 'earnings_beat',
        family: 'earnings',
        direction: 'bullish',
        articleIds: [501],
        evidence: [{ articleId: 501, time: '2026-09-25T13:40:00Z', reasoning: 'beats estimates' }],
        latestAt: '2026-09-25T13:40:00Z',
      },
    ],
    directions: ['bullish'],
    articles: [
      {
        id: 501,
        time: '2026-09-25T13:40:00Z',
        headline: 'Robinhood beats estimates on deposit growth',
        url: 'https://example.com/hood-beat',
        publisher: 'Benzinga',
      },
    ],
    articleCount: 1,
    latestAt: '2026-09-25T13:40:00Z',
    avgVolume: 48_200_000,
    advSessions: 20,
    lastClose: '9.70',
    tradeabilitySessionDate: '2026-09-24',
    tradeabilityCheckedAt: '2026-09-25T12:30:00Z',
    ...overrides,
  }
}

const ACME = mover({
  ticker: 'ACME',
  rankGroup: 'massive_only',
  reasons: [
    {
      source: 'massive',
      sourceStatus: 'unaudited',
      tier: 'vendor',
      ruleId: null,
      family: null,
      direction: 'bearish',
      articleIds: [612],
      evidence: [
        { articleId: 612, time: '2026-09-25T14:10:00Z', reasoning: 'Guidance cut on weak demand.' },
      ],
      latestAt: '2026-09-25T14:10:00Z',
    },
  ],
  directions: ['bearish'],
  articles: [
    {
      id: 612,
      time: '2026-09-25T14:10:00Z',
      headline: 'Acme trims its outlook',
      url: 'https://example.com/acme-outlook',
      publisher: null,
    },
  ],
  latestAt: '2026-09-25T14:10:00Z',
  avgVolume: 812_000,
  advSessions: 7,
  // Trailing zeros a float round-trip would drop.
  lastClose: '41.200',
})

function movers(overrides: Partial<NewsMovers> = {}): NewsMovers {
  return {
    items: [mover(), ACME],
    lookback: 'all',
    since: null,
    evaluatedAt: '2026-09-25T14:30:00Z',
    signalled: 3,
    watchedExcluded: 1,
    failedTradeability: 1,
    awaitingCheck: 0,
    feeds: [
      {
        feed: 'alpaca_news',
        job: 'alpaca_news_poll',
        scheduled: true,
        lastSuccess: '2026-09-25T14:29:00Z',
        lastFailure: null,
        failing: false,
        lastIngestedAt: '2026-09-25T14:29:00Z',
        stale: false,
        staleSince: null,
      },
    ],
    feedsStale: false,
    staleSince: null,
    evaluation: {
      job: 'tradeability_refresh',
      scheduled: true,
      lastSuccess: '2026-09-25T12:30:00Z',
      lastFailure: null,
      failing: false,
      lastCheckedAt: '2026-09-25T12:30:00Z',
    },
    sectorsAvailable: true,
    ...overrides,
  }
}

interface Stub {
  /** Answers `GET /api/news`, given the request's query. */
  news?: (params: URLSearchParams) => Response | Promise<Response>
  post?: Response | ((ticker: string) => Promise<Response>)
  /** Answers `GET /api/news/watch`. Defaults to the served list. */
  watch?: () => Response
  /** Answers `GET /api/news/movers`. Defaults to `movers()` less any
   * ticker now on the manual watch list, the way the server excludes it. */
  movers?: (params: URLSearchParams) => Response | Promise<Response>
  /** Answers `GET /api/news/social`. Defaults to the populated weekday panel. */
  social?: () => Response | Promise<Response>
  /** Answers `GET /api/news/consensus`. Defaults to the populated panel. */
  consensus?: () => Response | Promise<Response>
}

let served: WatchList
let calls: { method: string; path: string; params: URLSearchParams }[]

function stubFetch(stub: Stub = {}) {
  const fetchMock = vi.fn((input: unknown, init?: RequestInit) => {
    const url = new URL(String(input), 'http://127.0.0.1')
    const method = init?.method ?? 'GET'
    const path = url.pathname
    calls.push({ method, path, params: url.searchParams })

    if (path.endsWith('/calendar')) return Promise.resolve(jsonResponse(200, CALENDAR))
    if (path.endsWith('/news/composite')) return Promise.resolve(jsonResponse(200, composite()))
    if (path.endsWith('/news/consensus')) {
      return Promise.resolve(stub.consensus ? stub.consensus() : jsonResponse(200, consensus()))
    }
    if (path.endsWith('/news/social')) {
      return Promise.resolve(stub.social ? stub.social() : jsonResponse(200, social()))
    }
    if (path.endsWith('/news/movers')) {
      if (stub.movers) return Promise.resolve(stub.movers(url.searchParams))
      const watched = new Set(served.manual.map((m) => m.ticker))
      const body = movers()
      return Promise.resolve(
        jsonResponse(200, { ...body, items: body.items.filter((m) => !watched.has(m.ticker)) }),
      )
    }
    if (path.endsWith('/news')) {
      return Promise.resolve(stub.news ? stub.news(url.searchParams) : jsonResponse(200, feed()))
    }
    const watch = path.match(/\/news\/watch(?:\/([^/]+))?$/)
    if (watch) {
      const ticker = watch[1] ? decodeURIComponent(watch[1]) : null
      if (method === 'DELETE' && ticker) {
        served = { ...served, manual: served.manual.filter((m) => m.ticker !== ticker) }
        return Promise.resolve(jsonResponse(200, served))
      }
      if (method === 'POST' && ticker) {
        if (typeof stub.post === 'function') return stub.post(ticker)
        if (stub.post) return Promise.resolve(stub.post)
        served = {
          ...served,
          manual: [...served.manual, { ticker, addedAt: '2026-09-25T15:00:00Z' }],
        }
        return Promise.resolve(jsonResponse(200, served))
      }
      return Promise.resolve(stub.watch ? stub.watch() : jsonResponse(200, served))
    }
    // Nothing else on this page reads the engine. A 200 with an empty body
    // keeps an unexpected call from reading as the failure under test.
    return Promise.resolve(jsonResponse(200, {}))
  })
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

function newsRequests(): URLSearchParams[] {
  return calls.filter((c) => c.method === 'GET' && c.path.endsWith('/news')).map((c) => c.params)
}

const initialState = useUIStore.getState()

beforeEach(() => {
  // BrowserRouter reads window.location. Same guard the other page tests
  // carry: without it a test that runs after a navigation starts on the
  // wrong page.
  window.history.pushState({}, '', '/news')
  useUIStore.setState({ ...initialState }, true)
  queryClient.clear()
  calls = []
  served = watchList()
  stubFetch()
})

function section(name: string): HTMLElement {
  return screen.getByRole('region', { name })
}

function feedSection(): HTMLElement {
  return section('Latest intel')
}

/** The feed's table, once it has rendered — found by its header, because
 * the loading skeleton is a table too. */
async function feedTable(): Promise<HTMLElement> {
  const header = await within(feedSection()).findByRole('columnheader', { name: 'Headline' })
  return header.closest('table')!
}

function bodyRows(table: HTMLElement): HTMLElement[] {
  return within(table).getAllByRole('row').slice(1)
}

function column(table: HTMLElement, index: number): string[] {
  return bodyRows(table).map((r) => within(r).getAllByRole('cell')[index].textContent ?? '')
}

/** A key press as a browser delivers it to the focused element: keydown,
 * keyup, and the activation click a native `<button>` gets — on keydown
 * for Enter, on keyup for Space — unless a handler cancelled the key.
 * jsdom implements no activation behaviour and the project carries no
 * `@testing-library/user-event`, so this models exactly that much, and
 * only for a real button: a clickable `<td>` or `<div>` gets no click
 * from a key, as in a browser, so this fails for one. Shared by the Social
 * Attention and Top rated by sector expansions. */
function pressKey(key: 'Enter' | ' ') {
  const el = document.activeElement as HTMLElement
  const activates = el instanceof HTMLButtonElement && !el.disabled
  const down = fireEvent.keyDown(el, { key })
  if (key === 'Enter' && down && activates) fireEvent.click(el)
  const up = fireEvent.keyUp(el, { key })
  if (key === ' ' && down && up && activates) fireEvent.click(el)
}

describe('the News page', () => {
  it('renders every section, the watch list included', async () => {
    render(<App />)

    for (const name of [
      'Latest intel',
      'Market Sentiment',
      'Watch list',
      'Social Attention',
      'Top rated by sector',
      'Market calendar',
    ]) {
      expect(section(name)).toBeInTheDocument()
    }
    await feedTable()
  })
})

describe('the live feed', () => {
  it('shows a skeleton until the first response lands', () => {
    stubFetch({ news: () => new Promise<Response>(() => {}) })
    render(<App />)

    expect(within(feedSection()).getByText('Loading news feed')).toBeInTheDocument()
    expect(
      within(feedSection()).queryByRole('columnheader', { name: 'Headline' }),
    ).not.toBeInTheDocument()
  })

  it('renders the server’s rows in the server’s order, with ticker, sector and publisher', async () => {
    render(<App />)
    const table = await feedTable()

    expect(bodyRows(table)).toHaveLength(2)
    expect(column(table, 1)).toEqual(['AAPL', 'MARKET'])
    expect(column(table, 2)[0]).toBe('Apple widens its buyback by $20B')
    expect(column(table, 3)).toEqual(['Other', 'Macro'])
    expect(column(table, 5)[0]).toBe('Reuters')
  })

  it('links each headline to its article, in a new tab with no opener', async () => {
    render(<App />)
    await feedTable()
    const link = within(feedSection()).getByRole('link', { name: /Apple widens its buyback/ })

    expect(link).toHaveAttribute('href', 'https://www.reuters.com/apple-buyback')
    expect(link).toHaveAttribute('target', '_blank')
    expect(link).toHaveAttribute('rel', 'noopener noreferrer')
  })

  /** The vendor is provenance, not a publisher, and the server does not
   * substitute it — so neither does the page, and it never prints "null". */
  it('renders a missing publisher as a dash, never "null"', async () => {
    render(<App />)
    const table = await feedTable()
    const cell = within(bodyRows(table)[1]).getAllByRole('cell')[5]

    expect(cell.textContent).toContain('—')
    expect(cell.textContent).not.toMatch(/null/i)
    expect(within(cell).getByText('No publisher named')).toHaveClass('sr-only')
  })

  /** No source labelling a headline is the system working, not failing:
   * caution, never error. And no tier name — no tier produced it, so the
   * tier slot is an em dash (decision 17). */
  it('reads Unclassified in caution with an em dash for its tier', async () => {
    render(<App />)
    const table = await feedTable()
    const row = bodyRows(table)[0]
    const label = within(row).getByText('UNCL')

    expect(label).toHaveAttribute('title', 'Unclassified')
    expect(label).toHaveClass('text-caution')
    expect(label).not.toHaveClass('text-error')
    expect(label.closest('td')?.textContent).toContain('—')
    expect(within(row).getByText('No tier')).toHaveClass('sr-only')
    for (const tier of ['Vendor', 'Rules', 'Provider', 'LLM', 'undefined', 'null']) {
      expect(within(table).queryByText(tier)).not.toBeInTheDocument()
    }
  })

  it('asks for the watch list by default, and everything on toggle', async () => {
    render(<App />)
    await feedTable()
    expect(newsRequests()[0].get('scope')).toBe('watch')
    expect(within(feedSection()).getByRole('button', { name: 'Watch list' })).toHaveAttribute(
      'aria-pressed',
      'true',
    )

    fireEvent.click(within(feedSection()).getByRole('button', { name: 'Everything' }))

    await waitFor(() => expect(newsRequests().at(-1)?.get('scope')).toBe('all'))
  })

  it('passes the lookback, filters and sort to the server rather than filtering locally', async () => {
    render(<App />)
    await feedTable()

    fireEvent.change(screen.getByLabelText('How far back the feed reaches'), {
      target: { value: 'today' },
    })
    await waitFor(() => expect(newsRequests().at(-1)?.get('lookback')).toBe('today'))

    fireEvent.change(screen.getByLabelText('Sort headlines by time'), {
      target: { value: 'oldest' },
    })
    await waitFor(() => expect(newsRequests().at(-1)?.get('sort')).toBe('oldest'))

    fireEvent.change(screen.getByLabelText('Filter headlines by sector'), {
      target: { value: 'Macro' },
    })
    await waitFor(() => expect(newsRequests().at(-1)?.get('sector')).toBe('Macro'))
  })

  it('pages with offset when the server has more', async () => {
    stubFetch({
      news: (params) =>
        jsonResponse(
          200,
          feed({ total: 60, hasMore: true, offset: Number(params.get('offset') ?? 0) }),
        ),
    })
    render(<App />)
    await feedTable()
    expect(newsRequests()[0].get('offset')).toBe('0')
    expect(newsRequests()[0].get('limit')).toBe('25')

    fireEvent.click(within(feedSection()).getByRole('button', { name: /next/i }))

    await waitFor(() => expect(newsRequests().at(-1)?.get('offset')).toBe('25'))
  })

  it('returns to the last page when the total shrinks below the open one', async () => {
    let total = 26
    stubFetch({
      news: (params) => {
        const offset = Number(params.get('offset') ?? 0)
        return jsonResponse(200, feed({ items: offset < total ? ITEMS : [], total, offset }))
      },
    })
    render(<App />)
    await feedTable()
    fireEvent.click(within(feedSection()).getByRole('button', { name: /next/i }))
    await within(feedSection()).findByText('Page 2 of 2')
    await waitFor(() => expect(newsRequests().at(-1)?.get('offset')).toBe('25'))
    await feedTable()

    total = 25
    await act(() => queryClient.refetchQueries({ queryKey: ['news', 'feed'], type: 'active' }))

    expect(bodyRows(await feedTable())).toHaveLength(ITEMS.length)
    expect(within(feedSection()).queryByText(/Page 2/)).not.toBeInTheDocument()
    expect(within(feedSection()).queryByText(/No headlines/)).not.toBeInTheDocument()
  })

  it('blames the filters, not the store, when a narrowed feed is empty', async () => {
    stubFetch({
      news: (params) => jsonResponse(200, feed(params.has('sentiment') ? { items: [] } : {})),
    })
    render(<App />)
    await feedTable()
    const choose = (label: string, value: string) =>
      fireEvent.change(screen.getByLabelText(label), { target: { value } })

    choose('Filter headlines by sentiment', 'unclassified')
    expect(
      await within(feedSection()).findByText(/No headlines match those filters/),
    ).toBeInTheDocument()

    choose('Filter headlines by sentiment', 'bullish')
    expect(
      await within(feedSection()).findByText(/No headlines labelled Bullish/),
    ).toBeInTheDocument()
    choose('Filter headlines by sector', 'Macro')
    expect(
      await within(feedSection()).findByText(/No headlines match those filters/),
    ).toBeInTheDocument()
  })

  it('says the watch list is empty, and offers everything', async () => {
    stubFetch({
      news: (params) =>
        jsonResponse(
          200,
          feed({ items: [], scope: params.get('scope') === 'all' ? 'all' : 'watch' }),
        ),
    })
    render(<App />)

    expect(
      await within(feedSection()).findByText(/No headlines on your watch list yet/),
    ).toBeInTheDocument()

    fireEvent.click(within(feedSection()).getByRole('button', { name: 'Switch to everything' }))

    expect(
      await within(feedSection()).findByText(/No headlines have been stored yet/),
    ).toBeInTheDocument()
    expect(newsRequests().at(-1)?.get('scope')).toBe('all')
  })

  it('words the empty watch list for the lookback', async () => {
    stubFetch({ news: () => jsonResponse(200, feed({ items: [] })) })
    render(<App />)
    await within(feedSection()).findByText(/No headlines on your watch list yet/)

    fireEvent.change(screen.getByLabelText('How far back the feed reaches'), {
      target: { value: 'today' },
    })

    expect(
      await within(feedSection()).findByText(/No headlines on your watch list today/),
    ).toBeInTheDocument()
  })

  it('renders a failed request as an error, in error', async () => {
    stubFetch({
      news: () => refusal(503, 'news_unavailable', 'The news store could not be read.'),
    })
    render(<App />)

    const alert = await within(feedSection()).findByRole('alert', {}, { timeout: 4000 })
    expect(alert).toHaveTextContent('The news store could not be read.')
    expect(alert).toHaveClass('text-error')
  })

  it('captions the Other sector while the SPDR seed is missing', async () => {
    stubFetch({ news: () => jsonResponse(200, feed({ sectorsAvailable: false, seedAsOf: null })) })
    render(<App />)
    await feedTable()

    expect(
      within(feedSection()).getByText(/Sectors appear once the SPDR holdings seed is built/),
    ).toBeInTheDocument()
  })
})

describe('the watch list', () => {
  it('lists the manual watches against the cap', async () => {
    render(<App />)
    const panel = section('Watch list')

    expect(await within(panel).findByText('PLTR')).toBeInTheDocument()
    expect(within(panel).getByText('SOFI')).toBeInTheDocument()
    expect(within(panel).getByText(/2 of 34 manual watches/)).toBeInTheDocument()
    expect(within(panel).queryByText(/of 100/)).not.toBeInTheDocument()
  })

  it('removes a watch with DELETE and drops the row on success, without a confirm', async () => {
    render(<App />)
    const panel = section('Watch list')
    await within(panel).findByText('PLTR')

    fireEvent.click(within(panel).getByRole('button', { name: 'Remove PLTR from the watch list' }))

    await waitFor(() => expect(within(panel).queryByText('PLTR')).not.toBeInTheDocument())
    expect(calls.some((c) => c.method === 'DELETE' && c.path.endsWith('/news/watch/PLTR'))).toBe(
      true,
    )
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(within(panel).getByText('SOFI')).toBeInTheDocument()
  })

  it('adds a watch with POST', async () => {
    render(<App />)
    const panel = section('Watch list')
    await within(panel).findByText('PLTR')

    fireEvent.change(within(panel).getByLabelText('Ticker to watch'), { target: { value: 'hood' } })
    fireEvent.click(within(panel).getByRole('button', { name: 'Watch' }))

    expect(await within(panel).findByText('HOOD')).toBeInTheDocument()
    expect(calls.some((c) => c.method === 'POST' && c.path.endsWith('/news/watch/HOOD'))).toBe(
      true,
    )
  })

  /** The server validates every add (rule 4) and says why it refused. The
   * page renders that sentence rather than a generic failure. */
  it('renders the server’s refusal inline', async () => {
    stubFetch({
      post: refusal(
        422,
        'not_an_active_us_equity',
        'ZZZZ is not an active US equity in the asset list',
      ),
    })
    render(<App />)
    const panel = section('Watch list')
    await within(panel).findByText('PLTR')

    fireEvent.change(within(panel).getByLabelText('Ticker to watch'), { target: { value: 'ZZZZ' } })
    fireEvent.click(within(panel).getByRole('button', { name: 'Watch' }))

    const alert = await within(panel).findByRole('alert')
    expect(alert).toHaveTextContent('ZZZZ is not an active US equity in the asset list')
    expect(alert).toHaveClass('text-error')
  })

  it('keeps the list and the add field when a re-read fails', async () => {
    let failing = false
    stubFetch({
      watch: () =>
        failing
          ? refusal(409, 'watch_unreadable', 'The watch list could not be read.')
          : jsonResponse(200, served),
    })
    render(<App />)
    const card = within(section('Watch list'))
    await card.findByText('PLTR')

    failing = true
    await act(() => queryClient.refetchQueries({ queryKey: queryKeys.watchList() }))

    expect(await card.findByRole('alert')).toHaveTextContent('The watch list could not be read.')
    expect(card.getByText('PLTR')).toBeInTheDocument()
    expect(card.getByLabelText('Ticker to watch')).toBeInTheDocument()
  })

  it('says the count is provisional while the seed is missing', async () => {
    served = watchList({ seedMissing: true })
    render(<App />)

    const note = await within(section('Watch list')).findByText(
      /SPDR holdings seed is not built/,
    )
    expect(note).toBeInTheDocument()
    // Q13: the seed moves the universe, never the manual cap.
    expect(note.textContent).toMatch(/cap is unaffected/)
  })
})

/** Phase 3 step 8, U8: the gauge reads `GET /api/news/composite`. Its
 * states are `SentimentGauge.test.tsx`'s; these check it is wired into the
 * page. */
describe('the market sentiment composite', () => {
  it('renders the served composite, not a client-side derivation', async () => {
    render(<App />)
    const panel = section('Market Sentiment')

    expect(await within(panel).findByText('58')).toBeInTheDocument()
    expect(
      calls.some((c) => c.method === 'GET' && c.path.endsWith('/news/composite')),
    ).toBe(true)
  })
})

/** Step 9, U6: the panel reads `GET /api/news/social`. Every figure, status
 * and the row order is served (S14); these check each designed state words
 * what the server sent, from responses built in `test/socialFixtures.ts`.
 * Only `Date` is faked, so the clock-relative wording ("07:12" today, "Sat
 * 09:58" otherwise) is fixed while React Query's timers stay real. */
describe('social attention', () => {
  function serveSocial(body: SocialAttention | (() => Response | Promise<Response>)) {
    stubFetch({ social: typeof body === 'function' ? body : () => jsonResponse(200, body) })
  }

  function at(now: Date) {
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(now)
  }

  afterEach(() => {
    vi.useRealTimers()
  })

  function panel(): HTMLElement {
    return section('Social Attention')
  }

  async function socialTable(): Promise<HTMLElement> {
    const header = await within(panel()).findByRole('columnheader', { name: 'O/N' })
    return header.closest('table')!
  }

  function cellsOf(table: HTMLElement, ticker: string): HTMLElement[] {
    const row = bodyRows(table).find(
      (r) => within(r).queryByRole('button', { name: ticker }) !== null,
    )!
    return within(row).getAllByRole('cell')
  }

  beforeEach(() => at(WEDNESDAY_1100))

  it('reads the route, polled every minute', async () => {
    render(<App />)
    await socialTable()
    expect(calls.some((c) => c.method === 'GET' && c.path.endsWith('/news/social'))).toBe(true)
    const query = queryClient.getQueryCache().find({ queryKey: queryKeys.social() })!
    expect(query.observers.length).toBeGreaterThan(0)
    for (const observer of query.observers) {
      expect(observer.options.refetchInterval).toBe(60_000)
    }
  })

  it('shows a skeleton while loading', () => {
    serveSocial(() => new Promise<Response>(() => {}))
    render(<App />)
    expect(within(panel()).getByText('Loading social attention')).toBeInTheDocument()
  })

  it('says the request failed when it did', async () => {
    serveSocial(() => refusal(409, 'social_unreadable', 'Social counts could not be read.'))
    render(<App />)
    const alert = await within(panel()).findByRole('alert')
    expect(alert).toHaveTextContent('Social counts could not be read.')
  })

  it('renders the rows in the server’s order, re-sorting nothing', async () => {
    serveSocial(social({ rows: [...WEEKDAY_ROWS].reverse() }))
    render(<App />)
    expect(column(await socialTable(), 0)).toEqual(['CRWV', 'SPY', 'ALAB', 'NVDA'])
  })

  it('has both velocity columns and the session’s counts', async () => {
    render(<App />)
    const table = await socialTable()
    for (const name of ['Ticker', 'Vel.', 'O/N', 'Msgs', 'Lbl.', 'Bull %']) {
      expect(within(table).getByRole('columnheader', { name })).toBeInTheDocument()
    }
    const nvda = cellsOf(table, 'NVDA')
    expect(nvda.map((c) => c.textContent)).toEqual(['NVDA', '2.41×', '1.12×', '780', '240', '71%'])
    // Velocity ≥ 2 keeps `on-accent-container`, in either column.
    expect(nvda[1]).toHaveClass('text-on-accent-container', 'text-data-md')
    expect(cellsOf(table, 'ALAB')[2]).toHaveClass('text-on-accent-container')
    expect(cellsOf(table, 'SPY')[1]).not.toHaveClass('text-on-accent-container')
  })

  /** S8: a measurement, not a direction. */
  it('withholds the bull share under 20 labels, and never colours it', async () => {
    render(<App />)
    const table = await socialTable()
    expect(cellsOf(table, 'ALAB')[5]).toHaveTextContent('too few labels (11)')
    const share = cellsOf(table, 'NVDA')[5]
    expect(share).not.toHaveClass('text-bullish')
    expect(share).not.toHaveClass('text-bearish')
  })

  it('says a baseline is forming in words, never a number', async () => {
    render(<App />)
    const [, vel, night] = cellsOf(await socialTable(), 'CRWV')
    for (const cell of [vel, night]) {
      expect(cell.textContent).not.toMatch(/×/)
      expect(within(cell).getByText('forming 12/30')).toBeInTheDocument()
      expect(within(cell).getByText('baseline forming — 12 of 30 (3 incomplete)')).toBeInTheDocument()
    }
  })

  it('has every row say it while every baseline forms', async () => {
    serveSocial(formingPanel())
    render(<App />)
    const table = await socialTable()
    for (const row of bodyRows(table)) {
      const cells = within(row).getAllByRole('cell')
      expect(within(cells[1]).getByText(/^baseline forming — 12 of 30/)).toBeInTheDocument()
      expect(within(cells[2]).getByText(/^baseline forming — 12 of 30/)).toBeInTheDocument()
    }
  })

  /** U5's mixed case at 08:10 Monday. */
  describe('the Monday mixed case', () => {
    beforeEach(() => {
      at(MONDAY_0810)
      serveSocial(mondayMixed())
    })

    it('names the 65.5-hour window once, on the meta line', async () => {
      render(<App />)
      await socialTable()
      const meta = within(panel()).getByText(/overnight since Fri close, 65\.5 h/)
      expect(meta.tagName).toBe('P')
      expect(within(panel()).getAllByText(/65\.5 h/)).toHaveLength(1)
    })

    it('marks HD’s provisional overnight with a dagger and says until when', async () => {
      render(<App />)
      const night = cellsOf(await socialTable(), 'HD')[2]
      expect(night).toHaveTextContent('1.00×†')
      expect(within(night).getByText('provisional', { exact: false })).toHaveClass('sr-only')
      expect(within(panel()).getByText(/provisional until 09:30/)).toBeInTheDocument()
    })

    it('words AAPL’s overnight as counting, with no figure', async () => {
      render(<App />)
      const night = cellsOf(await socialTable(), 'AAPL')[2]
      expect(night.textContent).toBe('counting · through Sat 09:58')
      expect(within(panel()).getByText('catching up on messages · counted through Sat 09:58')).toBeInTheDocument()
    })

    it('says the weekend’s quiet hours read low', async () => {
      render(<App />)
      await socialTable()
      expect(
        within(panel()).getByText('This overnight includes quiet weekend hours, so its rate reads low.'),
      ).toBeInTheDocument()
    })
  })

  it('carries no quiet-hours note on a weeknight', async () => {
    render(<App />)
    await socialTable()
    expect(within(panel()).queryByText(/quiet .* hours/)).not.toBeInTheDocument()
  })

  it('words a draining row from its front', async () => {
    serveSocial(drainingPanel())
    render(<App />)
    const table = await socialTable()
    expect(cellsOf(table, 'AAPL')[2].textContent).toBe('counting · through 07:12')
    expect(
      within(panel()).getByText('catching up on messages · counted through 07:12'),
    ).toBeInTheDocument()
  })

  /** A vendor failure, not a market move: `error`, for that sentence only. */
  it('words a stalled row in error text, with no number', async () => {
    serveSocial(stalledPanel())
    render(<App />)
    const table = await socialTable()
    const sentence = within(table).getByText(
      'Stalled at 09:12: StockTwits returned nothing usable five times running.',
    )
    expect(sentence).toHaveClass('text-error')
    expect(sentence).not.toHaveClass('text-bearish')
    const cells = cellsOf(table, 'HD')
    expect(cells).toHaveLength(2)
    expect(cells[1].textContent).not.toMatch(/×|%/)
    expect(panel().querySelectorAll('.text-error')).toHaveLength(1)
  })

  it('says when the panel is stale, in the server’s words', async () => {
    serveSocial(stalePanel())
    render(<App />)
    await socialTable()
    const note = within(panel()).getByText(/complete through the Tue Dec 8 session/)
    expect(note).toHaveClass('text-caution')
  })

  it('says when refused counts resume', async () => {
    serveSocial(refusedPanel())
    render(<App />)
    await socialTable()
    expect(
      within(panel()).getByText('StockTwits refused requests; counts resume by 16:05 ET.'),
    ).toHaveClass('text-error')
  })

  it('says nothing is counted yet, rather than a table of blanks', async () => {
    serveSocial(emptyPanel())
    render(<App />)
    expect(
      await within(panel()).findByText(/^Nothing counted yet: StockTwits has not answered a request/),
    ).toBeInTheDocument()
    expect(within(panel()).queryByRole('table')).not.toBeInTheDocument()
    expect(within(panel()).getByText(/No session complete yet/)).toBeInTheDocument()
  })

  it('says how far counting has got before the first session completes', async () => {
    serveSocial(nothingCompletePanel())
    render(<App />)
    expect(
      await within(panel()).findByText(
        "No session is complete yet; counted through 10:58 ET. The first session completes at today's close.",
      ),
    ).toBeInTheDocument()
  })

  it('expands a row by keyboard, Enter and Space, to its overnight and today', async () => {
    render(<App />)
    const table = await socialTable()
    const toggle = within(table).getByRole('button', { name: 'NVDA' })
    toggle.focus()
    expect(toggle).toHaveFocus()
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    // The detail row exists only while open, so it is named only then.
    expect(toggle).not.toHaveAttribute('aria-controls')

    pressKey('Enter')
    expect(toggle).toHaveAttribute('aria-expanded', 'true')
    expect(toggle).toHaveAttribute('aria-controls', 'social-detail-NVDA')
    const detail = document.getElementById(toggle.getAttribute('aria-controls')!)!
    expect(detail).toHaveTextContent('Overnight since Tue close, 17.5 h: 210 messages vs 187.50 usual · 90 labelled · 67% bull')
    expect(detail).toHaveTextContent('today 412 · 130 labelled · through 10:58')

    pressKey(' ')
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    pressKey(' ')
    expect(toggle).toHaveAttribute('aria-expanded', 'true')
    pressKey('Enter')
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
  })

  /** Q32 (a), by served status: a partial count is never shown as the
   * session so far — `WindowCounts`' rule, applied to today too. */
  it('words today by its served status', async () => {
    const [nvda, ...rest] = WEEKDAY_ROWS
    serveSocial(
      social({
        rows: [
          { ...nvda, today: { ...nvda.today!, status: 'incomplete' } },
          { ...rest[0], today: { ...rest[0].today!, status: 'complete' } },
        ],
      }),
    )
    render(<App />)
    const table = await socialTable()
    fireEvent.click(within(table).getByRole('button', { name: 'NVDA' }))
    fireEvent.click(within(table).getByRole('button', { name: 'ALAB' }))

    const incomplete = document.getElementById('social-detail-NVDA')!
    expect(incomplete).toHaveTextContent('today’s counts are incomplete, so none are shown')
    expect(incomplete).not.toHaveTextContent('412')
    const complete = document.getElementById('social-detail-ALAB')!
    expect(complete).toHaveTextContent('today 412 · 130 labelled · complete')
    expect(complete).not.toHaveTextContent('through')
  })

  /** The served 0.01, not a rounded integer: 2 messages against "0 usual"
   * beside a 5.00× velocity reads as a contradiction. */
  it('prints the baseline at the precision it was served', async () => {
    const [nvda] = WEEKDAY_ROWS
    serveSocial(
      social({
        rows: [
          {
            ...nvda,
            overnight: { ...nvda.overnight!, mentions: 2, velocity: 5, baseline: { ...nvda.overnight!.baseline, perWindow: 0.4 } },
          },
        ],
      }),
    )
    render(<App />)
    const table = await socialTable()
    expect(cellsOf(table, 'NVDA')[2]).toHaveAttribute('title', '2 messages against 0.40 usual')
    fireEvent.click(within(table).getByRole('button', { name: 'NVDA' }))
    expect(document.getElementById('social-detail-NVDA')).toHaveTextContent('2 messages vs 0.40 usual')
  })

  it('names no baseline count before the server has served one', () => {
    serveSocial(() => new Promise<Response>(() => {}))
    render(<App />)
    const caption = within(panel()).getByText(/Velocity compares/)
    expect(caption.textContent).not.toMatch(/\d/)
    expect(caption).toHaveTextContent('with each name’s own baseline')
  })

  /** No symbols, no request: nothing to blame StockTwits for. */
  it('says only that there are no symbols when the set is empty', async () => {
    serveSocial(social({ asOf: null, rows: [] }))
    render(<App />)
    expect(await within(panel()).findByText(/^No symbols to count/)).toBeInTheDocument()
    expect(within(panel()).queryByText(/StockTwits has not answered/)).not.toBeInTheDocument()
  })

  it('says it is context and never a trigger, and how velocity compares', async () => {
    render(<App />)
    await socialTable()
    expect(within(panel()).getByText(/Context, never a trade trigger/)).toBeInTheDocument()
    expect(
      within(panel()).getByText(
        /Velocity compares regular-session messages per minute, and overnight messages per hour, with each name’s own last 30/,
      ),
    ).toBeInTheDocument()
  })
})

/** Step 9, U10: the panel reads `GET /api/news/consensus`. Shares, `net`,
 * coverage, exclusion reasons, the period range and the sector order are
 * all served (S14); these check each designed state words what the server
 * sent, from responses built in `test/consensusFixtures.ts`. Run under a New
 * York `TZ`, so a month or date rendered in local time would slip back a
 * month here (S12). */
describe('top rated by sector', () => {
  function serveConsensus(body: SectorConsensus | (() => Response | Promise<Response>)) {
    stubFetch({ consensus: typeof body === 'function' ? body : () => jsonResponse(200, body) })
  }

  beforeEach(() => {
    vi.stubEnv('TZ', 'America/New_York')
  })

  afterEach(() => {
    vi.unstubAllEnvs()
  })

  function panel(): HTMLElement {
    return section('Top rated by sector')
  }

  async function consensusTable(): Promise<HTMLElement> {
    const header = await within(panel()).findByRole('columnheader', { name: 'Leaders' })
    return header.closest('table')!
  }

  function rowOf(table: HTMLElement, sector: string): HTMLElement {
    return bodyRows(table).find((r) => within(r).queryByRole('button', { name: sector }) !== null)!
  }

  /** The interval the panel's query actually runs on, read off its live
   * observer: removing `refetchInterval` from the hook fails this. */
  it('reads the route, polled every 15 minutes', async () => {
    render(<App />)
    await consensusTable()
    expect(calls.some((c) => c.method === 'GET' && c.path.endsWith('/news/consensus'))).toBe(true)
    expect(CONSENSUS_POLL_MS).toBe(15 * 60_000)
    const query = queryClient.getQueryCache().find({ queryKey: queryKeys.consensus() })!
    expect(query.observers.length).toBeGreaterThan(0)
    for (const observer of query.observers) {
      expect(observer.options.refetchInterval).toBe(CONSENSUS_POLL_MS)
    }
  })

  it('keeps the last answer’s rows on screen when a re-read fails, and says so', async () => {
    let fail = false
    serveConsensus(() =>
      fail
        ? refusal(409, 'consensus_unreadable', 'Consensus could not be read.')
        : jsonResponse(200, consensus()),
    )
    render(<App />)
    expect(bodyRows(await consensusTable())).toHaveLength(11)

    fail = true
    await act(() => queryClient.refetchQueries({ queryKey: queryKeys.consensus() }))
    const alert = await within(panel()).findByRole('alert')
    expect(alert).toHaveTextContent('Consensus could not be read.')
    expect(alert).toHaveClass('text-error')
    expect(bodyRows(await consensusTable())).toHaveLength(11)
  })

  it('shows a skeleton while loading', () => {
    serveConsensus(() => new Promise<Response>(() => {}))
    render(<App />)
    expect(within(panel()).getByText('Loading sector consensus')).toBeInTheDocument()
  })

  /** A failed read is a system failure, so `error` text. */
  it('says the request failed when it did, in error text', async () => {
    serveConsensus(() => refusal(409, 'consensus_unreadable', 'Consensus could not be read.'))
    render(<App />)
    const alert = await within(panel()).findByRole('alert')
    expect(alert).toHaveTextContent('Consensus could not be read.')
    expect(alert).toHaveClass('text-error')
    expect(within(panel()).queryByRole('table')).not.toBeInTheDocument()
  })

  it('lists the eleven sectors in the server’s order', async () => {
    render(<App />)
    const table = await consensusTable()
    expect(POPULATED_ORDER).toHaveLength(11)
    expect(column(table, 0)).toEqual(POPULATED_ORDER)
  })

  it('re-sorts nothing: a reversed answer renders reversed', async () => {
    serveConsensus(consensus({ sectors: [...POPULATED_SECTORS].reverse() }))
    render(<App />)
    expect(column(await consensusTable(), 0)).toEqual([...POPULATED_ORDER].reverse())
  })

  it('draws the bar and its figures from the served integers', async () => {
    render(<App />)
    const row = rowOf(await consensusTable(), 'Communication Services')
    expect(within(row).getByRole('img')).toHaveAccessibleName(
      'Communication Services: 75% buy, 20% hold, 5% sell',
    )
    expect(within(row).getAllByRole('cell')[2]).toHaveTextContent('75 / 20 / 5')
  })

  it('states the leaders covered in mono figures, "5 of 5" when all are', async () => {
    render(<App />)
    const cell = within(rowOf(await consensusTable(), 'Technology')).getAllByRole('cell')[1]
    expect(cell).toHaveTextContent('5 of 5')
    expect(cell).toHaveClass('text-data-md')
  })

  describe('partial', () => {
    beforeEach(() => serveConsensus(partialConsensus()))

    it('reads "4 of 5" where a leader is out of the bar, and keeps the bar', async () => {
      render(<App />)
      const table = await consensusTable()
      for (const sector of ['Technology', 'Materials']) {
        const row = rowOf(table, sector)
        expect(within(row).getAllByRole('cell')[1]).toHaveTextContent('4 of 5')
        expect(within(row).getByRole('img')).toBeInTheDocument()
      }
    })

    /** S11: never a 0/0/0 bar. */
    it('says an uncovered sector has no coverage among its leaders, with no bar, last', async () => {
      render(<App />)
      const table = await consensusTable()
      expect(column(table, 0).at(-1)).toBe('Real Estate')
      const row = rowOf(table, 'Real Estate')
      expect(within(row).getAllByRole('cell')[1]).toHaveTextContent('0 of 5')
      expect(row).toHaveTextContent('no analyst coverage among its leaders')
      expect(within(row).queryByRole('img')).not.toBeInTheDocument()
      expect(row).not.toHaveTextContent('0 / 0 / 0')
    })

    it('expands by keyboard to the leaders in served order, with exclusion words', async () => {
      render(<App />)
      const table = await consensusTable()
      const toggle = within(table).getByRole('button', { name: 'Technology' })
      toggle.focus()
      expect(toggle).toHaveFocus()
      expect(toggle).toHaveAttribute('aria-expanded', 'false')
      // Names its detail only while the detail exists.
      expect(toggle).not.toHaveAttribute('aria-controls')

      pressKey('Enter')
      expect(toggle).toHaveAttribute('aria-expanded', 'true')
      expect(toggle).toHaveAttribute('aria-controls', 'consensus-detail-XLK')
      const detail = document.getElementById(toggle.getAttribute('aria-controls')!)!
      const items = within(detail).getAllByRole('listitem')
      expect(items.map((li) => li.textContent?.split(' ')[0])).toEqual([
        'NVDA',
        'AAPL',
        'MSFT',
        'AVGO',
        'ORCL',
      ])
      expect(items[0]).toHaveTextContent(
        'NVDA 14.83% of fund · Dec 2026 20 analysts: 8 strong buy, 6 buy, 5 hold, 1 sell, 0 strong sell',
      )
      expect(items[1]).toHaveTextContent('40 analysts: 16 strong buy, 12 buy, 10 hold, 2 sell, 0 strong sell')
      // The no-coverage leader is out of the bar but still listed, with why.
      expect(items[4]).toHaveTextContent('ORCL 3.12% of fund no analyst coverage')
      expect(items[4]).not.toHaveTextContent('analysts:')

      pressKey(' ')
      expect(toggle).toHaveAttribute('aria-expanded', 'false')
      expect(toggle).not.toHaveAttribute('aria-controls')
      expect(document.getElementById('consensus-detail-XLK')).toBeNull()
      pressKey(' ')
      expect(toggle).toHaveAttribute('aria-expanded', 'true')
      pressKey('Enter')
      expect(toggle).toHaveAttribute('aria-expanded', 'false')
    })

    it('words a leader with no analysts in its latest month', async () => {
      render(<App />)
      const table = await consensusTable()
      fireEvent.click(within(table).getByRole('button', { name: 'Materials' }))
      const detail = document.getElementById('consensus-detail-XLB')!
      expect(within(detail).getAllByRole('listitem').at(-1)).toHaveTextContent(
        'APD 4.92% of fund · Dec 2026 no analysts in its latest month',
      )
    })
  })

  /** S12, in UTC: `2026-12-01` is Dec 2026 under a New York zone. */
  it('prints each leader’s month in UTC', async () => {
    render(<App />)
    const table = await consensusTable()
    fireEvent.click(within(table).getByRole('button', { name: 'Technology' }))
    const items = within(document.getElementById('consensus-detail-XLK')!).getAllByRole('listitem')
    expect(items[0]).toHaveTextContent('· Dec 2026')
    expect(items[4]).toHaveTextContent('· Nov 2026')
    expect(document.getElementById('consensus-detail-XLK')).not.toHaveTextContent('Oct 2026')
  })

  it('names both as-of dates, the period range and the fetch on its meta line', async () => {
    render(<App />)
    await consensusTable()
    expect(
      within(panel()).getByText(
        'Leaders from SPDR holdings as of Jun 30, 2026 · Finnhub, Nov–Dec 2026 · checked Dec 21, 2026',
      ),
    ).toBeInTheDocument()
  })

  it('omits a meta part the server left null rather than inventing it', async () => {
    serveConsensus(notFetchedConsensus())
    render(<App />)
    expect(
      await within(panel()).findByText('Leaders from SPDR holdings as of Jun 30, 2026'),
    ).toBeInTheDocument()
  })

  it('says leaders appear once the SPDR seed is built, with no seed', async () => {
    serveConsensus(noSeedConsensus())
    render(<App />)
    expect(
      await within(panel()).findByText('Sector leaders appear once the SPDR seed is built.'),
    ).toBeInTheDocument()
    expect(within(panel()).queryByRole('table')).not.toBeInTheDocument()
    expect(within(panel()).queryByText(/no SPDR seed yet/)).not.toBeInTheDocument()
  })

  it('says when the first fetch runs, before anything is fetched', async () => {
    serveConsensus(notFetchedConsensus())
    render(<App />)
    expect(
      await within(panel()).findByText(
        "First fetch at the app's next start, or 08:45 ET on a trading day if it is already running.",
      ),
    ).toBeInTheDocument()
    expect(within(panel()).queryByText(/has not been fetched yet/)).not.toBeInTheDocument()
    // Eleven rows of "not fetched yet" would say one thing eleven times.
    expect(within(panel()).queryByRole('table')).not.toBeInTheDocument()
  })

  it('prints a missing key in the server’s words', async () => {
    serveConsensus(noKeyConsensus())
    render(<App />)
    expect(await within(panel()).findByText(NO_KEY_REASON)).toBeInTheDocument()
    expect(within(panel()).queryByText(/First fetch/)).not.toBeInTheDocument()
  })

  /** A refusal is the vendor failing: `error`, as Social Attention's is. A
   * missing key or a fetch not yet run is a notice, never `error`. */
  it('prints a refusal in error text, and the no-key and first-fetch notices not', async () => {
    serveConsensus(refusedConsensus())
    const { unmount } = render(<App />)
    expect(await within(panel()).findByText(`${REFUSED_REASON}.`)).toHaveClass('text-error')
    unmount()

    queryClient.clear()
    serveConsensus(noKeyConsensus())
    const second = render(<App />)
    const noKey = await within(panel()).findByText(NO_KEY_REASON)
    expect(noKey).toHaveClass('text-on-surface-variant')
    expect(noKey).not.toHaveClass('text-error')
    second.unmount()

    queryClient.clear()
    serveConsensus(notFetchedConsensus())
    render(<App />)
    const firstFetch = await within(panel()).findByText(/^First fetch at the app/)
    expect(firstFetch).not.toHaveClass('text-error')
  })

  /** S9: a refusal leaves the rows already stored on screen below it. */
  it('prints a refusal verbatim and keeps the stored rows below it', async () => {
    serveConsensus(refusedConsensus())
    render(<App />)
    const status = await within(panel()).findByText(`${REFUSED_REASON}.`)
    const table = await consensusTable()
    expect(bodyRows(table)).toHaveLength(11)
    expect(status.compareDocumentPosition(table) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  it('shows the server’s stale note as a warning', async () => {
    serveConsensus(staleConsensus())
    render(<App />)
    const note = await within(panel()).findByText(STALE_NOTE)
    expect(note).toHaveClass('text-caution')
    expect(bodyRows(await consensusTable())).toHaveLength(11)
  })

  it('shows the seed’s staleness sentences as warnings', async () => {
    serveConsensus(staleSeedConsensus())
    render(<App />)
    const note = await within(panel()).findByText(
      `Sector leaders may be out of date: ${SEED_STALE_SENTENCE}.`,
    )
    expect(note).toHaveClass('text-caution')
  })

  it('shows no warning on a fresh, populated answer', async () => {
    render(<App />)
    await consensusTable()
    expect(within(panel()).queryByRole('status')).not.toBeInTheDocument()
  })

  /** Confidence is not direction, and neither is coverage: only the bar and
   * its figures carry the bar's colours. */
  it('colours no consensus text outside the bar’s figures', async () => {
    serveConsensus(partialConsensus())
    render(<App />)
    const table = await consensusTable()
    fireEvent.click(within(table).getByRole('button', { name: 'Technology' }))
    const detail = document.getElementById('consensus-detail-XLK')!
    expect(detail.querySelector('.text-bullish, .text-bearish')).toBeNull()
    const uncovered = rowOf(table, 'Real Estate')
    expect(uncovered.querySelector('.text-bullish, .text-bearish')).toBeNull()
  })
})

describe('the market calendar', () => {
  it('renders the engine’s rows', async () => {
    render(<App />)
    const panel = section('Market calendar')
    expect(await within(panel).findByText('G20 summit')).toBeInTheDocument()
    expect(calls.some((c) => c.method === 'GET' && c.path.endsWith('/calendar'))).toBe(true)
  })
})

/** Phase 2 decision 8: a marker labels sample data, and News has none since
 * step 9 (U10). A stray marker would label the engine's data invented, which
 * is worse than none — so no panel, and not the title, carries one, and no
 * sr-only detail rides along either. */
describe('the fixture markers', () => {
  it('no News panel carries a marker', async () => {
    render(<App />)
    await feedTable()
    await within(section('Market calendar')).findByText('G20 summit')
    await within(section('Market Sentiment')).findByText('58')
    await within(section('Social Attention')).findByRole('columnheader', { name: 'O/N' })
    await within(section('Top rated by sector')).findByRole('columnheader', { name: 'Leaders' })

    expect(screen.queryByText(/Sample data/i)).not.toBeInTheDocument()
    expect(screen.queryByText(/invented/i)).not.toBeInTheDocument()
  })
})

/** Phase 3 step 5: the feed carries real labels. The server's invariants
 * hold in every stub here — tier, source and sourceStatus are null exactly
 * when the item is unclassified, and every source is `unaudited`, as it is
 * until an audit run first moves it. */
describe('the feed’s labels', () => {
  const RULES = item({
    id: '201:NVDA',
    ticker: 'NVDA',
    headline: 'Nvidia beats estimates and raises guidance',
    sentiment: 'bullish',
    tier: 'rules',
    source: 'rules',
    sourceStatus: 'unaudited',
  })
  const VENDOR = item({
    id: '202:TSLA',
    ticker: 'TSLA',
    headline: 'Tesla deliveries slip',
    sentiment: 'bearish',
    tier: 'vendor',
    source: 'massive',
    sourceStatus: 'unaudited',
  })

  function serve(items: NewsItem[]) {
    stubFetch({ news: () => jsonResponse(200, feed({ items })) })
  }

  it('names the tier and the source, the direction in its own colour', async () => {
    serve([RULES, VENDOR])
    render(<App />)
    const [rules, vendor] = bodyRows(await feedTable())

    expect(within(rules).getByText('BULL')).toHaveClass('text-bullish')
    expect(within(rules).getByText(/^Rules/)).toBeInTheDocument()
    expect(within(rules).getByText(/Corollary rules/)).toHaveClass('sr-only')
    expect(within(vendor).getByText('BEAR')).toHaveClass('text-bearish')
    expect(within(vendor).getByText('Vendor · Massive')).toBeInTheDocument()
  })

  it('says when the ticker came from the headline rather than a tag', async () => {
    serve([{ ...RULES, attributedBy: 'headline' }, VENDOR])
    render(<App />)
    const [named, tagged] = bodyRows(await feedTable())

    expect(within(named).getByText('named in headline')).toBeInTheDocument()
    expect(within(tagged).queryByText('named in headline')).not.toBeInTheDocument()
  })

  /** Q22: the suffix keys on `demoted` alone; `unaudited` is not a demotion. */
  it('shows no demoted suffix while the source is unaudited, and shows it once demoted', async () => {
    serve([RULES, { ...VENDOR, sourceStatus: 'demoted' }])
    render(<App />)
    const [unaudited, demoted] = bodyRows(await feedTable())

    expect(within(unaudited).queryByText(/demoted/)).not.toBeInTheDocument()
    expect(within(unaudited).queryByText(/display only/)).not.toBeInTheDocument()
    expect(within(demoted).getByText(/\(demoted · display only\)/)).toBeInTheDocument()
  })

  it('puts the non-displayed label on hover and on expand, without replacing the shown one', async () => {
    serve([
      {
        ...RULES,
        otherLabel: {
          sentiment: 'bearish',
          tier: 'vendor',
          source: 'massive',
          sourceStatus: 'unaudited',
          ruleId: null,
          reasoning: 'Margins compress on mix.',
        },
      },
    ])
    render(<App />)
    const table = await feedTable()
    const [row] = bodyRows(table)
    const toggle = within(row).getByRole('button', { name: /Massive’s label, not displayed/ })

    expect(toggle).toHaveAttribute('title', 'Massive labelled this Bearish: Margins compress on mix.')
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    // The detail row exists only while open, so it is named only then.
    expect(toggle).not.toHaveAttribute('aria-controls')
    expect(within(row).getByText('BULL')).toHaveClass('text-bullish')

    fireEvent.click(toggle)
    expect(toggle).toHaveAttribute('aria-expanded', 'true')
    const detail = document.getElementById(toggle.getAttribute('aria-controls')!)!
    expect(detail).toHaveTextContent('Margins compress on mix.')
    expect(within(table).getByText(/“Margins compress on mix\.”/)).toBeInTheDocument()

    fireEvent.click(toggle)
    expect(toggle).not.toHaveAttribute('aria-controls')
    expect(within(table).queryByText(/“Margins compress on mix\.”/)).not.toBeInTheDocument()
  })

  /** A `title` reaches no keyboard, touch or screen-reader user, so the
   * unaudited state is said in a visible line — on the feed and on the
   * movers panel — and only while the served status says so. */
  it('says visibly that the labels are unaudited, on the feed and the movers panel', async () => {
    serve([RULES, VENDOR])
    render(<App />)
    await feedTable()

    const caption = 'Labels are unaudited: no accuracy audit has run yet.'
    expect(within(feedSection()).getByText(caption)).toHaveClass('text-on-surface-variant')
    const movers = section('Movers in the news')
    expect(await within(movers).findByText(caption)).toHaveClass('text-on-surface-variant')
  })

  it('drops the unaudited line once no served label is unaudited', async () => {
    const audited = (m: NewsMover): NewsMover => ({
      ...m,
      reasons: m.reasons.map((r) => ({ ...r, sourceStatus: 'active' as const })),
    })
    stubFetch({
      news: () =>
        jsonResponse(
          200,
          feed({
            items: [
              { ...RULES, sourceStatus: 'active' },
              { ...VENDOR, sourceStatus: 'active' },
            ],
          }),
        ),
      movers: () => jsonResponse(200, movers({ items: [audited(mover()), audited(ACME)] })),
    })
    render(<App />)
    await feedTable()
    await within(section('Movers in the news')).findByRole('list', { name: 'Movers' })

    expect(screen.queryByText(/unaudited/)).not.toBeInTheDocument()
  })

  /** The movers caption is the panel's own: under the Unclassified filter, a
   * quiet watch list or a feed error the feed carries no label at all, and
   * borrowing from it dropped the caption over rows that are all unaudited. */
  it('keeps the movers caption when the feed carries no label', async () => {
    serve([item()])
    render(<App />)
    await feedTable()

    expect(within(feedSection()).queryByText(/unaudited/)).not.toBeInTheDocument()
    const moversPanel = section('Movers in the news')
    expect(
      await within(moversPanel).findByText('Labels are unaudited: no accuracy audit has run yet.'),
    ).toHaveClass('text-on-surface-variant')
  })

  it('keeps the movers caption when the feed request fails', async () => {
    stubFetch({ news: () => refusal(503, 'news_unavailable', 'The news store could not be read.') })
    render(<App />)

    const moversPanel = section('Movers in the news')
    expect(
      await within(moversPanel).findByText('Labels are unaudited: no accuracy audit has run yet.'),
    ).toBeInTheDocument()
  })

  /** Q22: a rules-only feed beside a Massive-only mover. Borrowed from the
   * feed, the panel's caption named rules alone and implied Massive passed. */
  it('names Massive on the movers caption beside a rules-only feed', async () => {
    stubFetch({
      news: () => jsonResponse(200, feed({ items: [RULES] })),
      movers: () => jsonResponse(200, movers({ items: [ACME] })),
    })
    render(<App />)
    await feedTable()

    expect(
      within(feedSection()).getByText(
        'Corollary rules labels are unaudited: no accuracy audit has run on that source yet.',
      ),
    ).toBeInTheDocument()
    const moversPanel = section('Movers in the news')
    expect(
      await within(moversPanel).findByText(
        'Massive labels are unaudited: no accuracy audit has run on that source yet.',
      ),
    ).toBeInTheDocument()
    expect(within(moversPanel).queryByText(/Corollary rules labels/)).not.toBeInTheDocument()
  })

  it('names only the unaudited source when the other has been audited', async () => {
    serve([{ ...RULES, sourceStatus: 'active' }, VENDOR])
    render(<App />)
    await feedTable()

    expect(
      within(feedSection()).getByText(
        'Massive labels are unaudited: no accuracy audit has run on that source yet.',
      ),
    ).toBeInTheDocument()
  })

  it('claims an audit pass only for active, and nothing for an unknown status', async () => {
    serve([
      { ...RULES, sourceStatus: 'active' },
      { ...VENDOR, sourceStatus: 'under_review' as NewsItem['sourceStatus'] },
    ])
    render(<App />)
    const [active, unknown] = bodyRows(await feedTable())

    expect(within(active).getByText(/^Rules/)).toHaveAttribute(
      'title',
      expect.stringContaining('This source passed its accuracy audit.'),
    )
    const tag = within(unknown).getByText('Vendor · Massive')
    expect(tag.getAttribute('title')).toMatch(/Source: Massive\.$/)
    expect(tag.getAttribute('title')).not.toMatch(/passed|audit/)
  })
})

/** Decision 21's discovery panel, from `GET /api/news/movers`. */
describe('movers in the news', () => {
  function panel(): HTMLElement {
    return section('Movers in the news')
  }

  async function moverItems(): Promise<HTMLElement[]> {
    const list = await within(panel()).findByRole('list', { name: 'Movers' })
    return within(list)
      .getAllByRole('listitem')
      .filter((li) => li.parentElement === list)
  }

  function tickers(rows: HTMLElement[]): (string | null | undefined)[] {
    return rows.map((r) => r.querySelector('.text-label-md')?.textContent)
  }

  function moversRequests(): URLSearchParams[] {
    return calls
      .filter((c) => c.method === 'GET' && c.path.endsWith('/news/movers'))
      .map((c) => c.params)
  }

  it('shows a skeleton until the first response lands', () => {
    stubFetch({ movers: () => new Promise<Response>(() => {}) })
    render(<App />)

    expect(within(panel()).getByText('Loading movers in the news')).toBeInTheDocument()
  })

  it('is captioned as flagged by news, not confirmed by price', async () => {
    render(<App />)
    await moverItems()

    expect(within(panel()).getByText(/Flagged by news, not confirmed by price/)).toBeInTheDocument()
  })

  it('keeps the server’s order rather than re-sorting', async () => {
    render(<App />)

    // HOOD first though ACME is newer and sorts first by name: rules rows
    // rank ahead of Massive-only ones, and that ranking is the server's.
    expect(tickers(await moverItems())).toEqual(['HOOD', 'ACME'])
  })

  it('names each reason in words, with its direction', async () => {
    render(<App />)
    const [hood, acme] = await moverItems()

    const hoodReasons = within(hood).getByRole('list', { name: 'Why HOOD was flagged' })
    expect(hoodReasons).toHaveTextContent('Earnings Bullish · 1 article')
    const acmeReasons = within(acme).getByRole('list', { name: 'Why ACME was flagged' })
    expect(acmeReasons).toHaveTextContent(
      'Massive Bearish · 1 article — “Guidance cut on weak demand.”',
    )
    expect(within(acmeReasons).getByText('Bearish')).toHaveClass('text-bearish')
  })

  it('shows conflicting directions side by side, never netted', async () => {
    const split = mover({
      reasons: [mover().reasons[0], { ...ACME.reasons[0], direction: 'bearish' }],
      directions: ['bearish', 'bullish'],
    })
    stubFetch({ movers: () => jsonResponse(200, movers({ items: [split] })) })
    render(<App />)
    const [row] = await moverItems()

    // A group, so the label is announced: `aria-label` on a bare span is not.
    const pills = within(row).getByRole('group', { name: 'Reasons disagree: Bearish and Bullish' })
    expect(within(pills).getByText('Bearish')).toHaveClass('text-on-bearish-container')
    expect(within(pills).getByText('Bullish')).toHaveClass('text-on-bullish-container')
    expect(within(row).queryByText(/mixed/i)).not.toBeInTheDocument()
  })

  it('prints the last close from the server’s decimal string, verbatim and in mono', async () => {
    render(<App />)
    const [hood, acme] = await moverItems()

    // '41.200' through parseFloat would print 41.2.
    const close = within(acme).getByText('$41.200')
    expect(close).toHaveClass('font-mono', 'tabular-nums')
    expect(within(hood).getByText('$9.70')).toBeInTheDocument()
    expect(within(acme).getByText('812K')).toHaveClass('font-mono', 'tabular-nums')
    expect(acme).toHaveTextContent('over 7 sessions')
    // A bare session date, formatted in UTC: the 24th, not the 23rd.
    expect(hood).toHaveTextContent('checked for Thu, Sep 24')
  })

  it('links each article, in a new tab with no opener', async () => {
    render(<App />)
    const [hood] = await moverItems()

    const link = within(hood).getByRole('link', { name: 'Robinhood beats estimates on deposit growth' })
    expect(link).toHaveAttribute('href', 'https://example.com/hood-beat')
    expect(link).toHaveAttribute('target', '_blank')
    expect(link).toHaveAttribute('rel', 'noopener noreferrer')
  })

  it('says no off-watch-list name passed since the lookback began, and why', async () => {
    stubFetch({
      movers: () =>
        jsonResponse(
          200,
          movers({
            items: [],
            lookback: 'today',
            since: '2026-09-25T04:00:00Z',
            signalled: 3,
            failedTradeability: 1,
            awaitingCheck: 2,
          }),
        ),
    })
    render(<App />)

    expect(
      await within(panel()).findByText(
        'No off-watch-list name passed the filter since Sep 25, 12:00 AM ET.',
      ),
    ).toBeInTheDocument()
    expect(
      within(panel()).getByText(
        '3 signalled: 1 failed the tradeability filter, 2 awaiting a first check.',
      ),
    ).toBeInTheDocument()
    expect(within(panel()).queryByText(/stale/)).not.toBeInTheDocument()
  })

  it('says the feeds are stale instead, which is a different finding', async () => {
    stubFetch({
      movers: () =>
        jsonResponse(200, movers({ items: [], feedsStale: true, staleSince: '2026-09-25T13:15:00Z' })),
    })
    render(<App />)

    const line = await within(panel()).findByText('Discovery feeds stale since Sep 25, 9:15 AM ET.')
    expect(line).toHaveClass('text-caution')
    expect(line).not.toHaveClass('text-error')
    expect(within(panel()).queryByText(/passed the filter/)).not.toBeInTheDocument()
  })

  it('keeps the rows under a stale feed and says the list may be missing names', async () => {
    stubFetch({
      movers: () =>
        jsonResponse(200, movers({ feedsStale: true, staleSince: '2026-09-25T13:15:00Z' })),
    })
    render(<App />)

    expect(await moverItems()).toHaveLength(2)
    expect(
      within(panel()).getByText(
        'Discovery feeds stale since Sep 25, 9:15 AM ET — this list may be missing names.',
      ),
    ).toBeInTheDocument()
  })

  it('keeps the rows when a refetch fails, and says they may be stale', async () => {
    let answered = 0
    stubFetch({
      movers: () => {
        answered += 1
        return answered === 1
          ? jsonResponse(200, movers())
          : refusal(503, 'news_unavailable', 'The news store could not be read.')
      },
    })
    render(<App />)
    await moverItems()

    await queryClient.refetchQueries({ queryKey: ['news', 'movers'] })

    expect(await within(panel()).findByText('The news store could not be read.')).toHaveClass(
      'text-error',
    )
    // Dated, not just clocked: a refetch failing for a day would otherwise
    // read as evaluated this morning.
    expect(
      within(panel()).getByText('These rows may be stale — last evaluated Sep 25, 10:30 AM ET.'),
    ).toBeInTheDocument()
    expect(await moverItems()).toHaveLength(2)
  })

  it('follows the page’s lookback', async () => {
    render(<App />)
    await moverItems()
    expect(moversRequests().at(-1)?.get('lookback')).toBe('all')

    fireEvent.change(screen.getByLabelText('How far back the feed reaches'), {
      target: { value: 'today' },
    })

    await waitFor(() => expect(moversRequests().at(-1)?.get('lookback')).toBe('today'))
  })

  it('watches with one POST and no confirm, and the row leaves on success', async () => {
    render(<App />)
    const [hood] = await moverItems()

    fireEvent.click(within(hood).getByRole('button', { name: 'Watch HOOD' }))

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    await waitFor(async () => expect(tickers(await moverItems())).toEqual(['ACME']))
    expect(
      calls.filter((c) => c.method === 'POST' && c.path.endsWith('/news/watch/HOOD')),
    ).toHaveLength(1)
    // The watch list picked it up from the same response.
    const watches = within(section('Watch list')).getByRole('list', { name: 'Manual watches' })
    expect(within(watches).getByText('HOOD')).toBeInTheDocument()
  })

  it('keeps the row and renders the refusal when the watch fails', async () => {
    stubFetch({
      post: refusal(409, 'watch_cap_reached', 'The manual-watch cap of 34 is reached.'),
    })
    render(<App />)
    const [hood] = await moverItems()

    fireEvent.click(within(hood).getByRole('button', { name: 'Watch HOOD' }))

    const refusalText = await within(panel()).findByText('The manual-watch cap of 34 is reached.')
    expect(refusalText).toHaveClass('text-error')
    expect(tickers(await moverItems())).toEqual(['HOOD', 'ACME'])
  })

  it('shows a refusal that arrives after another row was watched', async () => {
    let refuse: (response: Response) => void = () => {}
    stubFetch({
      post: (ticker) =>
        new Promise((resolve) => {
          if (ticker === 'HOOD') refuse = resolve
        }),
    })
    render(<App />)
    const [hood, acme] = await moverItems()
    fireEvent.click(within(hood).getByRole('button', { name: 'Watch HOOD' }))
    fireEvent.click(within(acme).getByRole('button', { name: 'Watch ACME' }))
    await waitFor(() => expect(calls.filter((c) => c.method === 'POST')).toHaveLength(2))

    refuse(refusal(409, 'watch_cap_reached', 'The manual-watch cap of 34 is reached.'))

    expect(
      await within(hood).findByText('The manual-watch cap of 34 is reached.'),
    ).toBeInTheDocument()
  })

  /** The article line is the only place a row says when its news ran: under
   * a multi-day lookback the clock alone dates old news to this morning, and
   * under `all` — labelled articles are kept indefinitely — the year rides
   * too, or "Sep 25" could be any September. */
  it('dates each article with its year under all, its date under a bounded lookback, and the clock alone under today', async () => {
    render(<App />)
    const [hood] = await moverItems()
    expect(within(hood).getByRole('list', { name: 'Articles on HOOD' })).toHaveTextContent(
      'Fri, Sep 25, 2026, 9:40 AM Robinhood beats estimates',
    )

    fireEvent.change(screen.getByLabelText('How far back the feed reaches'), {
      target: { value: '1w' },
    })
    await waitFor(() =>
      expect(within(panel()).getByRole('list', { name: 'Articles on HOOD' })).toHaveTextContent(
        /^Sep 25, 9:40 AM Robinhood beats estimates/,
      ),
    )

    fireEvent.change(screen.getByLabelText('How far back the feed reaches'), {
      target: { value: 'today' },
    })

    await waitFor(() =>
      expect(within(panel()).getByRole('list', { name: 'Articles on HOOD' })).toHaveTextContent(
        /^9:40 AM Robinhood beats estimates/,
      ),
    )
  })

  it('says sectors are pending when the seed is missing, rather than a column of Other', async () => {
    stubFetch({ movers: () => jsonResponse(200, movers({ sectorsAvailable: false })) })
    render(<App />)
    await moverItems()

    expect(within(panel()).getByText(/Sectors appear once the SPDR holdings seed is built/)).toHaveClass(
      'text-on-surface-variant',
    )
  })

  it('says nothing about sectors while the seed is built', async () => {
    render(<App />)
    await moverItems()

    expect(within(panel()).queryByText(/SPDR holdings seed/)).not.toBeInTheDocument()
  })

  it('names a failing tradeability job in the none-passed state, in caution', async () => {
    stubFetch({
      movers: () =>
        jsonResponse(
          200,
          movers({
            items: [],
            signalled: 2,
            failedTradeability: 0,
            awaitingCheck: 2,
            evaluation: {
              job: 'tradeability_refresh',
              scheduled: true,
              lastSuccess: '2026-09-24T12:30:00Z',
              lastFailure: '2026-09-25T12:30:00Z',
              failing: true,
              lastCheckedAt: '2026-09-24T12:30:00Z',
            },
          }),
        ),
    })
    render(<App />)

    const line = await within(panel()).findByText(
      'The tradeability check (tradeability_refresh) is failing — it last succeeded Sep 24, 8:30 AM ET — so signalled names are not being checked.',
    )
    expect(line).toHaveClass('text-caution')
    expect(line).not.toHaveClass('text-error')
  })

  it('names an unscheduled tradeability job in the none-passed state', async () => {
    stubFetch({
      movers: () =>
        jsonResponse(
          200,
          movers({
            items: [],
            awaitingCheck: 2,
            evaluation: { ...movers().evaluation, scheduled: false },
          }),
        ),
    })
    render(<App />)

    expect(
      await within(panel()).findByText(
        'The tradeability check (tradeability_refresh) is not scheduled, so signalled names are not being checked.',
      ),
    ).toHaveClass('text-caution')
  })

  it('adds no job line while the tradeability check is healthy', async () => {
    stubFetch({ movers: () => jsonResponse(200, movers({ items: [] })) })
    render(<App />)
    await within(panel()).findByText(/passed the filter/)

    expect(within(panel()).queryByText(/tradeability check/)).not.toBeInTheDocument()
  })

  /** The optimistic drop moves the counts with the row, so watching the
   * last mover never shows an empty state built from stale counts. */
  it('counts the watched name out of signalled when the last mover is watched', async () => {
    let answered = 0
    stubFetch({
      movers: () => {
        answered += 1
        // The refetch after the watch never answers, so what is on screen is
        // the optimistic update alone.
        return answered === 1
          ? jsonResponse(
              200,
              movers({ items: [mover()], signalled: 2, failedTradeability: 1, watchedExcluded: 0 }),
            )
          : new Promise<Response>(() => {})
      },
    })
    render(<App />)
    const [hood] = await moverItems()

    fireEvent.click(within(hood).getByRole('button', { name: 'Watch HOOD' }))

    expect(
      await within(panel()).findByText('1 signalled: 1 failed the tradeability filter.'),
    ).toBeInTheDocument()
  })
})
