import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, screen, within, fireEvent, act, waitFor } from '@testing-library/react'
import { QueryClientProvider } from '@tanstack/react-query'
import App from '../App'
import { SentimentGauge } from '../components/SentimentGauge'
import { queryClient } from '../lib/queryClient'
import { queryKeys } from '../lib/queries'
import { useUIStore } from '../lib/store'
import type { Composite, EngineStateResponse, MarketPulse } from '../lib/types'
import {
  CHAT_FALLBACK,
  LLM_ORIGINATION,
  RECOMMENDATIONS,
  recommendationTitle,
} from '../lib/mockData'
import { GATE_THRESHOLDS } from '../lib/research'
import { formatComposite, formatStrategyName } from '../lib/format'
import { composite, formingComposite, pulse, summaryOf } from '../test/compositeFixtures'

const initialState = useUIStore.getState()

const RUNNING: EngineStateResponse = {
  halted: false,
  haltedReason: null,
  haltedAt: null,
  t0: '2026-09-12T19:14:37.242679Z',
}
const HALTED: EngineStateResponse = {
  ...RUNNING,
  halted: true,
  haltedReason: 'Halted by hand from the command palette',
  haltedAt: '2026-11-17T14:00:00Z',
}

function jsonResponse(status: number, body: unknown): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: () => Promise.resolve(body),
  } as unknown as Response
}

/** How `GET /api/engine/state` answers: a state, a failure, or never.
 *
 * Execute reads the engine's halt (spec decision C12), so every test that
 * clicks it needs the engine to have said "running". Market Pulse reads
 * `/api/markets/pulse` and `/api/news/composite` (step 8, U9), answered from
 * `pulseAnswer` and `compositeAnswer`. Everything else on this page is still
 * a fixture, so every other read is refused, which keeps an assertion here
 * from depending on another page's data. */
type EngineAnswer = EngineStateResponse | 'fail' | 'never'

type Answer<T> = T | 'fail' | 'never'
let pulseAnswer: Answer<MarketPulse>
let compositeAnswer: Answer<Composite>

function answerWith<T>(answer: Answer<T>): Promise<Response> {
  if (answer === 'never') return new Promise<Response>(() => {})
  if (answer === 'fail') {
    return Promise.resolve(
      jsonResponse(500, { error: { code: 'internal', message: 'Market Pulse could not be read.' } }),
    )
  }
  return Promise.resolve(jsonResponse(200, answer))
}

function stubEngine(answer: EngineAnswer = RUNNING) {
  const fetchMock = vi.fn((input: unknown) => {
    const url = String(input)
    if (url.includes('/markets/pulse')) return answerWith(pulseAnswer)
    if (url.includes('/news/composite')) return answerWith(compositeAnswer)
    if (url.includes('/engine/state')) {
      if (answer === 'never') return new Promise<Response>(() => {})
      if (answer === 'fail') {
        return Promise.resolve(
          jsonResponse(503, {
            error: { code: 'engine_unavailable', message: 'The engine is not reachable.' },
          }),
        )
      }
      return Promise.resolve(jsonResponse(200, answer))
    }
    return Promise.resolve(
      jsonResponse(503, {
        error: { code: 'not_stubbed', message: 'Not stubbed: this file tests Research.' },
      }),
    )
  })
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

beforeEach(() => {
  window.history.pushState({}, '', '/research')
  useUIStore.setState({ ...initialState }, true)
  queryClient.clear()
  pulseAnswer = pulse()
  compositeAnswer = composite()
  stubEngine()
})

afterEach(() => {
  vi.unstubAllGlobals()
  queryClient.clear()
})

/** Render, and wait until the engine has said it is running, so Execute is
 * live. */
async function renderRunning(): Promise<void> {
  render(<App />)
  await waitFor(() =>
    expect(screen.queryByText(/^Reading engine state/)).not.toBeInTheDocument(),
  )
}

function section(name: string): HTMLElement {
  return screen.getByRole('region', { name })
}

/** The strategy rows are collapsed by default. */
function expandStrategy(name: string): void {
  fireEvent.click(within(section('Strategies')).getByRole('button', { name: new RegExp(name) }))
}

/** One strategy's row. Needed because "Backtest" is both a *status* chip on one
 * strategy and a *stat heading* on another, so a section-wide text query for it
 * matches two different meanings. */
function strategyRow(name: string): HTMLElement {
  return within(section('Strategies'))
    .getByRole('button', { name: new RegExp(name) })
    .closest('li')!
}

/** Transcript messages only — counted by their `You ·` / `Corollary ·` footer
 * rather than by list items, because a proposal renders its rules as a nested
 * list and those are list items too. */
function messageCount(): number {
  return within(section('Chat')).queryAllByText(/^(You|Corollary) ·/).length
}

/** Phase 3 step 8, U9: three cards from `GET /api/markets/pulse`, each
 * available on its own, and nothing computed on the client. */
describe('Market Pulse', () => {
  function card(name: string): HTMLElement {
    return screen.getByRole('group', { name })
  }

  /** Wait on the page, not on a card: the loading cards and the loaded
   * ones are different elements, so a card found before the answer lands
   * is not the one that shows it. */
  async function loaded(): Promise<void> {
    render(<App />)
    await waitFor(() => expect(within(card('Sentiment composite')).queryByText(/^Loading/)).toBeNull())
  }

  it('shows a skeleton on each card while Pulse is read', () => {
    pulseAnswer = 'never'
    render(<App />)
    for (const name of ['VIX', 'Sentiment composite', 'Top sector']) {
      expect(within(card(name)).getByText(`Loading ${name}`)).toBeInTheDocument()
    }
  })

  it('says the request failed, and puts no figure on any card', async () => {
    pulseAnswer = 'fail'
    render(<App />)
    // A 5xx is retried once (`shouldRetry`), so the message lands after it.
    expect(
      await screen.findByText('Market Pulse could not be read.', {}, { timeout: 4000 }),
    ).toBeInTheDocument()
    for (const name of ['VIX', 'Sentiment composite', 'Top sector']) {
      expect(within(card(name)).getByText('—')).toBeInTheDocument()
    }
  })

  /** C11: FRED's last close, with its date, and the change the server
   * derived — in points, to the hundredth the close is printed at. */
  it('shows VIX’s last close, its date and source, and the served change in points', async () => {
    await loaded()
    const vix = within(card('VIX'))

    expect(vix.getByText('−0.45 pts')).toBeInTheDocument()
    expect(vix.getByText('vs prior close')).toBeInTheDocument()
    expect(vix.getByText('Fri, Dec 11 · last close, FRED (CBOE)')).toBeInTheDocument()
  })

  /** A rising VIX is not a gain. Colouring it `bullish` would report
   * risk-off as good news — the same class of error as colouring a losing
   * position `error`. */
  it('does not colour the VIX move bullish or bearish', async () => {
    await loaded()
    expect(card('VIX').querySelector('.text-bullish')).toBeNull()
    expect(card('VIX').querySelector('.text-bearish')).toBeNull()
  })

  it('says when there is no prior VIX close to compare with', async () => {
    pulseAnswer = pulse({
      vix: { close: 16.8, previousClose: null, change: null, date: '2026-12-11', intraday: false, source: 'last close, FRED (CBOE)' },
    })
    await loaded()
    expect(within(card('VIX')).getByText('No prior close to compare with')).toBeInTheDocument()
  })

  it('shows the top sector with its fund, change, session and answered count', async () => {
    await loaded()
    const top = within(card('Top sector'))

    expect(top.getByText('Technology')).toBeInTheDocument()
    expect(top.getByText('XLK')).toBeInTheDocument()
    expect(top.getByText('+1.24%')).toBeInTheDocument()
    expect(top.getByText('Fri, Dec 11 session · 10 of 11 answered · iex')).toBeInTheDocument()
  })

  /** Each card is independently available: a reason on one costs only that
   * card, in the server's words. */
  it('prints an unavailable card’s reason verbatim and leaves the others alone', async () => {
    const reason = 'The market-data provider needs ALPACA_PAPER_API_KEY and ALPACA_PAPER_SECRET_KEY.'
    pulseAnswer = pulse({ topSector: { unavailableReason: reason } })
    await loaded()

    expect(within(card('Top sector')).getByText(reason)).toBeInTheDocument()
    expect(within(card('Top sector')).getByText('—')).toBeInTheDocument()
    expect(within(card('Sentiment composite')).getByText('58')).toBeInTheDocument()

    pulseAnswer = pulse({ vix: { unavailableReason: 'No VIXCLS observation is stored yet.' } })
    await act(() => queryClient.refetchQueries({ queryKey: queryKeys.marketPulse() }))
    await waitFor(() =>
      expect(
        within(card('VIX')).getByText('No VIXCLS observation is stored yet.'),
      ).toBeInTheDocument(),
    )
    expect(within(card('Top sector')).getByText('Technology')).toBeInTheDocument()
  })

  it('says how many components the composite averages when fewer than all', async () => {
    const forming = formingComposite()
    pulseAnswer = pulse({}, forming)
    compositeAnswer = forming
    await loaded()
    expect(within(card('Sentiment composite')).getByText('6 of 7 components')).toBeInTheDocument()
  })

  it('says when there is no composite yet, with a dash rather than a number', async () => {
    pulseAnswer = pulse({
      composite: { asOf: null, composite: null, componentsAveraged: 0, componentsTotal: 7 },
    })
    await loaded()
    const c = within(card('Sentiment composite'))
    expect(c.getByText('—')).toBeInTheDocument()
    expect(c.getByText('Not computed yet — see News')).toBeInTheDocument()
  })

  /** C8 (Q28): the same provisional note as News. Pulse's summary carries
   * no verdicts, so the card reads News's — only for the same session. */
  it('carries the same provisional note as News, for the same session', async () => {
    const note = 'Provisional: as of the 2026-12-11 close, put_call uses the 2026-12-10 close'
    compositeAnswer = composite({ provisional: true, provisionalNote: note })
    await loaded()
    expect(await within(card('Sentiment composite')).findByText(note)).toBeInTheDocument()
  })

  it('does not put one session’s provisional note under another session’s number', async () => {
    const note = 'Provisional: as of the 2026-12-10 close, put_call uses the 2026-12-09 close'
    compositeAnswer = composite({ asOf: '2026-12-10', provisional: true, provisionalNote: note })
    await loaded()
    await waitFor(() =>
      expect(queryClient.getQueryData(queryKeys.composite())).toBeDefined(),
    )
    expect(within(card('Sentiment composite')).queryByText(note)).not.toBeInTheDocument()
    expect(within(card('Sentiment composite')).getByText('As of the Fri, Dec 11 close')).toBeInTheDocument()
    // …and says the verdict for the number on screen is unknown, rather
    // than letting it read as final.
    expect(
      within(card('Sentiment composite')).getByText(/could not be read — see News/),
    ).toBeInTheDocument()
  })

  /** C8 requires "provisional" in words. With the composite query failed,
   * silence would print a provisional composite as final. */
  it('says the verdict could not be read when the composite query fails', async () => {
    compositeAnswer = 'fail'
    await loaded()
    await waitFor(
      () =>
        expect(
          within(card('Sentiment composite')).getByText(
            'Whether this is provisional or stale could not be read — see News.',
          ),
        ).toBeInTheDocument(),
      { timeout: 4000 },
    )
    expect(within(card('Sentiment composite')).getByText('58')).toBeInTheDocument()
  })

  it('stays quiet about the verdict while it is still being read', async () => {
    compositeAnswer = 'never'
    await loaded()
    expect(within(card('Sentiment composite')).queryByText(/could not be read/)).not.toBeInTheDocument()
  })

  /** The server serves an `asOf` with no usable component, so "not
   * computed yet" would contradict the date under it. */
  it('says no component is usable when there is a session but no composite', async () => {
    pulseAnswer = pulse({
      composite: { asOf: '2026-12-11', composite: null, componentsAveraged: 0, componentsTotal: 7 },
    })
    await loaded()
    expect(within(card('Sentiment composite')).getByText('No usable component — see News')).toBeInTheDocument()
  })

  /** Zero is flat: no arrow, no sign. It used to print "↑ +0.00 pts". */
  it('prints an unchanged VIX as flat', async () => {
    pulseAnswer = pulse({
      vix: { close: 16.8, previousClose: 16.8, change: 0, date: '2026-12-11', intraday: false, source: 'last close, FRED (CBOE)' },
    })
    await loaded()
    const vix = card('VIX')
    expect(within(vix).getByText('0.00 pts')).toBeInTheDocument()
    expect(within(vix).queryByText(/\+0\.00/)).not.toBeInTheDocument()
    expect(vix.querySelectorAll('svg')).toHaveLength(1) // the card's icon only
  })

  /** Spec C10 and U9's Done-when: Pulse agrees with News to the digit on
   * the same load. The server builds both from one function (the stubs
   * here are one object, as `summaryOf` makes them); the client prints both
   * through `formatComposite`, so this holds for every state, not one. */
  it('agrees with the News gauge to the digit, through one helper', async () => {
    for (const served of [composite(), formingComposite(), composite({ composite: 100 })]) {
      queryClient.clear()
      pulseAnswer = pulse({}, served)
      compositeAnswer = served
      const { unmount } = render(
        <>
          <App />
          <QueryClientProvider client={queryClient}>
            <SentimentGauge />
          </QueryClientProvider>
        </>,
      )
      const expected = formatComposite(summaryOf(served))
      const gauge = within(screen.getByRole('region', { name: 'Market Sentiment' }))

      await waitFor(() =>
        expect(within(card('Sentiment composite')).getByText(expected.value)).toBeInTheDocument(),
      )
      expect(await gauge.findByText(expected.value)).toBeInTheDocument()
      if (expected.count !== null) {
        expect(within(card('Sentiment composite')).getByText(expected.count)).toBeInTheDocument()
        expect(gauge.getByText(expected.count)).toBeInTheDocument()
      }
      unmount()
    }
  })
})

describe('the chat shell', () => {
  /** The one place in the app that could actually mislead: a fluent reply reads
   * as a considered answer even when it came from a lookup table. */
  it('says on screen that it is scripted', () => {
    render(<App />)
    expect(within(section('Chat')).getByText(/Scripted — Phase 1/)).toBeInTheDocument()
  })

  it('opens empty with suggested prompts', () => {
    render(<App />)
    const chat = section('Chat')

    expect(within(chat).queryByRole('listitem')).not.toBeInTheDocument()
    expect(within(chat).getByRole('button', { name: /Propose a strategy/ })).toBeInTheDocument()
  })

  it('appends the question and its reply', () => {
    render(<App />)
    const chat = section('Chat')

    fireEvent.change(within(chat).getByLabelText('Message'), {
      target: { value: 'how is my risk configured?' },
    })
    fireEvent.click(within(chat).getByRole('button', { name: 'Send' }))

    const messages = within(section('Chat')).getAllByRole('listitem')
    expect(messages).toHaveLength(2)
    expect(messages[0].textContent).toContain('how is my risk configured?')
    expect(messages[1].textContent).toMatch(/7% of equity/)
  })

  it('sends a suggested prompt on click', () => {
    render(<App />)
    fireEvent.click(within(section('Chat')).getByRole('button', { name: /Propose a strategy/ }))

    expect(messageCount()).toBe(2)
  })

  it('will not send an empty message', () => {
    render(<App />)
    expect(within(section('Chat')).getByRole('button', { name: 'Send' })).toBeDisabled()
  })

  /** Improvising past the end of the script is the failure mode that would make
   * this panel actively dishonest. */
  it('admits when it has no scripted answer', () => {
    render(<App />)
    const chat = section('Chat')

    fireEvent.change(within(chat).getByLabelText('Message'), {
      target: { value: 'what is the capital of France?' },
    })
    fireEvent.click(within(chat).getByRole('button', { name: 'Send' }))

    expect(within(section('Chat')).getByText(CHAT_FALLBACK)).toBeInTheDocument()
  })
})

describe('a proposed strategy', () => {
  function proposeStrategy(): void {
    render(<App />)
    fireEvent.click(within(section('Chat')).getByRole('button', { name: /Propose a strategy/ }))
  }

  it('offers the proposal with its rules', () => {
    proposeStrategy()
    const chat = section('Chat')

    expect(within(chat).getByText('index_mean_reversion_v2')).toBeInTheDocument()
    expect(within(chat).getByText(/RSI\(14\) < 30/)).toBeInTheDocument()
    expect(within(chat).getByRole('button', { name: 'Add as draft' })).toBeInTheDocument()
  })

  it('says the rules are intent, not a validated document', () => {
    proposeStrategy()
    expect(within(section('Chat')).getByText(/whitelist validation land with/)).toBeInTheDocument()
  })

  /** §5.3's gate is the only way past draft, and the LLM proposing something
   * buys no exemption — origin never buys one anywhere else either (§6.2). */
  it('lands as a draft in the strategy list, never further along', () => {
    proposeStrategy()
    fireEvent.click(within(section('Chat')).getByRole('button', { name: 'Add as draft' }))

    const created = useUIStore.getState().strategies.find((s) => s.name === 'index_mean_reversion_v2')!
    expect(created.status).toBe('draft')
    expect(created.live).toBeNull()

    expect(
      within(section('Strategies')).getByRole('button', { name: /Index Mean Reversion V2/ }),
    ).toBeInTheDocument()
  })

  it('stops offering to add it once it has been added', () => {
    proposeStrategy()
    fireEvent.click(within(section('Chat')).getByRole('button', { name: 'Add as draft' }))

    expect(within(section('Chat')).queryByRole('button', { name: 'Add as draft' })).not.toBeInTheDocument()
    expect(within(section('Chat')).getByText(/Added as a draft/)).toBeInTheDocument()
  })
})

describe('LLM origination', () => {
  it('reports the bucket’s own numbers', () => {
    render(<App />)
    const panel = section('LLM origination')

    expect(within(panel).getByText(String(LLM_ORIGINATION.count))).toBeInTheDocument()
    expect(within(panel).getByText(`${LLM_ORIGINATION.winRate}%`)).toBeInTheDocument()
    expect(within(panel).getByText(String(LLM_ORIGINATION.profitFactor))).toBeInTheDocument()
  })

  it('shows the validated/unvalidated split and what it means', () => {
    render(<App />)
    const panel = section('LLM origination')

    expect(
      within(panel).getByText(`${LLM_ORIGINATION.validated} / ${LLM_ORIGINATION.unvalidated}`),
    ).toBeInTheDocument()
    expect(within(panel).getByText(/third of normal size/)).toBeInTheDocument()
  })

  /** §8.5 keeps this off the Dashboard on purpose, so the headline win rate
   * stays a statement about the strategies. */
  it('says why it is not on the Dashboard', () => {
    render(<App />)
    expect(within(section('LLM origination')).getByText(/kept off the Dashboard/)).toBeInTheDocument()
  })
})

describe('the strategy list', () => {
  it('badges the running strategy as active', () => {
    render(<App />)
    expect(within(section('Strategies')).getByText('Active')).toBeInTheDocument()
  })

  /** A 68% backtest and a 71% live record are different claims about different
   * evidence. A blended figure would be the most misleading number here. */
  it('labels backtest and live separately when expanded', () => {
    render(<App />)
    expandStrategy('Spx Mean Reversion')

    const row = strategyRow('Spx Mean Reversion')
    expect(within(row).getByText('Backtest')).toBeInTheDocument()
    expect(within(row).getByText('Live')).toBeInTheDocument()
    expect(within(row).getByText(/Spread modelled, not measured/)).toBeInTheDocument()
    expect(within(row).getByText(/Actual fills from this account/)).toBeInTheDocument()
  })

  it('says a never-traded strategy has no live record rather than showing its backtest there', () => {
    render(<App />)
    expandStrategy('Sector Momentum')

    expect(within(section('Strategies')).getByText(/Never traded live/)).toBeInTheDocument()
  })

  it('reports a passing promotion gate', () => {
    render(<App />)
    expandStrategy('Spx Mean Reversion')

    expect(within(section('Strategies')).getByText(/Clears every auto-approval threshold/)).toBeInTheDocument()
  })

  /** §5.3 reports rather than blocks — anything missing the gate can still be
   * promoted manually, so the failures have to be named. */
  it('names each threshold a strategy misses, and still allows promotion', () => {
    render(<App />)
    expandStrategy('Earnings Iv Crush')

    const strategies = section('Strategies')
    expect(within(strategies).getByText(new RegExp(`needs ${GATE_THRESHOLDS.winRate}%`))).toBeInTheDocument()
    expect(within(strategies).getByText(/it does not make\s+the decision/)).toBeInTheDocument()
    expect(within(strategies).getByRole('button', { name: 'Promote to Active' })).toBeEnabled()
  })

  it('offers only the next stage, never a skip', () => {
    render(<App />)
    expandStrategy('Vix Spike Fade') // draft

    const strategies = section('Strategies')
    expect(within(strategies).getByRole('button', { name: 'Promote to Backtest' })).toBeInTheDocument()
    expect(within(strategies).queryByRole('button', { name: 'Promote to Active' })).not.toBeInTheDocument()
    // A draft has nothing to retire from.
    expect(within(strategies).queryByRole('button', { name: 'Retire' })).not.toBeInTheDocument()
  })

  /** §5.2 permits exactly one active strategy. */
  it('demotes the incumbent to paper when another is promoted', () => {
    render(<App />)
    expandStrategy('Earnings Iv Crush')
    fireEvent.click(within(section('Strategies')).getByRole('button', { name: 'Promote to Active' }))

    const strategies = useUIStore.getState().strategies
    expect(strategies.find((s) => s.id === 'strat-2')!.status).toBe('active')
    expect(strategies.find((s) => s.id === 'strat-1')!.status).toBe('paper')
    expect(strategies.filter((s) => s.status === 'active')).toHaveLength(1)
  })

  it('renames a strategy, and the rename reaches the Dashboard dropdown', () => {
    render(<App />)
    expandStrategy('Vix Spike Fade')

    const strategies = section('Strategies')
    fireEvent.change(within(strategies).getByLabelText('Name'), { target: { value: 'renamed_fade' } })
    fireEvent.click(within(strategies).getByRole('button', { name: 'Rename' }))

    expect(useUIStore.getState().strategies.find((s) => s.id === 'strat-4')!.name).toBe('renamed_fade')

    fireEvent.click(screen.getByRole('link', { name: 'Dashboard' }))
    // The dropdown prefixes each option with "Strategy: ".
    expect(
      screen.getByRole('option', { name: `Strategy: ${formatStrategyName('renamed_fade')}` }),
    ).toBeInTheDocument()
  })

  it('deletes a strategy behind a confirm that states what goes', () => {
    render(<App />)
    expandStrategy('Vix Spike Fade')
    fireEvent.click(within(section('Strategies')).getByRole('button', { name: 'Delete' }))

    const dialog = screen.getByRole('alertdialog')
    expect(dialog.textContent).toMatch(/cannot be undone/)
    expect(useUIStore.getState().strategies).toHaveLength(initialState.strategies.length)

    fireEvent.click(within(dialog).getByRole('button', { name: 'Delete strategy' }))
    expect(useUIStore.getState().strategies).toHaveLength(initialState.strategies.length - 1)
  })

  /** Deleting the running strategy would leave the positions it opened with
   * nothing managing them. */
  it('refuses to delete the active strategy', () => {
    render(<App />)
    expandStrategy('Spx Mean Reversion')

    expect(within(section('Strategies')).getByRole('button', { name: 'Delete' })).toBeDisabled()
  })
})

describe('Recommended Trades (full)', () => {
  function table(): HTMLElement {
    return within(section('Recommended Trades')).getByRole('table')
  }

  it('shows every candidate with its setup, reason and origin', () => {
    render(<App />)

    expect(within(table()).getAllByRole('row')).toHaveLength(RECOMMENDATIONS.length + 1)
    // Two candidates share this setup class, which is the point of a setup
    // class — it is not a per-row identifier.
    expect(within(table()).getAllByText('mean_reversion').length).toBeGreaterThan(1)
    expect(within(table()).getByText('RSI 28, below 20d SMA')).toBeInTheDocument()
    expect(within(table()).getByText('LLM')).toBeInTheDocument()
  })

  it('executes behind a confirm naming the risk manager', async () => {
    await renderRunning()
    const target = RECOMMENDATIONS[0]

    const row = within(table())
      .getAllByRole('row')
      .find((r) => r.textContent?.includes(recommendationTitle(target)))!
    fireEvent.click(within(row).getByRole('button', { name: 'Execute' }))

    const dialog = screen.getByRole('alertdialog')
    expect(dialog.textContent).toMatch(/risk manager/)
    expect(useUIStore.getState().dispositions[target.id]).toBeUndefined()

    fireEvent.click(within(dialog).getByRole('button', { name: 'Submit to risk manager' }))
    expect(useUIStore.getState().dispositions[target.id]).toBe('executed')
    expect(within(table()).getAllByText('Executed').length).toBeGreaterThan(0)
  })

  it('warns in the confirm when the candidate is an unvalidated origination', async () => {
    await renderRunning()
    const llm = RECOMMENDATIONS.find((r) => r.unvalidated)!

    const row = within(table())
      .getAllByRole('row')
      .find((r) => r.textContent?.includes(recommendationTitle(llm)))!
    fireEvent.click(within(row).getByRole('button', { name: 'Execute' }))

    expect(screen.getByRole('alertdialog').textContent).toMatch(/third of normal size/)
  })

  /** Two actions, not three: Queue was removed, so there is no state in
   * which a candidate has been accepted but nothing sent. */
  it('offers only Execute and Dismiss', () => {
    render(<App />)
    const target = RECOMMENDATIONS[0]

    const row = within(table())
      .getAllByRole('row')
      .find((r) => r.textContent?.includes(recommendationTitle(target)))!

    expect(within(row).getByRole('button', { name: 'Execute' })).toBeInTheDocument()
    expect(within(row).getByRole('button', { name: /^Dismiss/ })).toBeInTheDocument()
    expect(within(row).queryByRole('button', { name: 'Queue' })).not.toBeInTheDocument()
  })

  it('stops offering Execute once a row has been acted on', async () => {
    await renderRunning()
    const target = RECOMMENDATIONS[0]
    act(() => useUIStore.getState().executeRecommendation(target.id))

    const row = within(table())
      .getAllByRole('row')
      .find((r) => r.textContent?.includes(recommendationTitle(target)))!
    const execute = within(row).getByRole('button', { name: 'Execute' })
    expect(execute).toBeDisabled()
    // Disabled because it was acted on, not because the engine is unread.
    expect(execute).toHaveAttribute('title', 'Already acted on')
    expect(within(table()).getByText('Executed')).toBeInTheDocument()
  })

  it('removes a dismissed row and restores it on refresh', () => {
    render(<App />)
    const target = RECOMMENDATIONS[0]

    const row = within(table())
      .getAllByRole('row')
      .find((r) => r.textContent?.includes(recommendationTitle(target)))!
    fireEvent.click(within(row).getByRole('button', { name: new RegExp(`Dismiss ${target.symbol}`) }))

    expect(within(table()).queryByText(recommendationTitle(target))).not.toBeInTheDocument()

    fireEvent.click(within(section('Recommended Trades')).getByRole('button', { name: /Refresh/ }))
    expect(within(table()).getByText(recommendationTitle(target))).toBeInTheDocument()
  })

  /** A refresh restores dismissals but must not discard what you decided. */
  it('leaves executed rows alone on refresh', () => {
    render(<App />)
    const target = RECOMMENDATIONS[0]
    act(() => useUIStore.getState().executeRecommendation(target.id))

    fireEvent.click(within(section('Recommended Trades')).getByRole('button', { name: /Refresh/ }))
    expect(useUIStore.getState().dispositions[target.id]).toBe('executed')
  })

  /** Spec decision C12. Execute reads the **engine's** halt, in Manual as in
   * Auto, and stays off while that is unknown. It used to read the fixture
   * store's flag, which nothing in production sets, and only in Auto, so a
   * halted engine never disabled it. Dismiss is never gated: waving off a
   * candidate opens nothing. */
  describe('the engine halt', () => {
    function firstRow(): HTMLElement {
      return within(table()).getAllByRole('row')[1]
    }

    it.each(['manual', 'auto'] as const)(
      'disables Execute while the engine is halted, in %s mode, but not Dismiss',
      async (mode) => {
        stubEngine(HALTED)
        act(() => useUIStore.getState().setExecutionMode(mode))
        render(<App />)

        const panel = section('Recommended Trades')
        expect(await within(panel).findByText(/^Trading is halted/)).toBeInTheDocument()
        const execute = within(firstRow()).getByRole('button', { name: 'Execute' })
        expect(execute).toBeDisabled()
        expect(execute.getAttribute('title')).toMatch(/^Trading is halted/)
        expect(within(firstRow()).getByRole('button', { name: /^Dismiss/ })).toBeEnabled()
      },
    )

    it('reads the engine, not the fixture store', async () => {
      // The store says halted. The engine says running. The engine wins.
      act(() => {
        useUIStore.getState().setExecutionMode('auto')
        useUIStore.getState().halt()
      })
      await renderRunning()

      expect(within(firstRow()).getByRole('button', { name: 'Execute' })).toBeEnabled()
    })

    it('keeps Execute off, and says so, while the engine state is being read', () => {
      stubEngine('never')
      render(<App />)

      expect(
        within(section('Recommended Trades')).getByText(/^Reading engine state/),
      ).toBeInTheDocument()
      expect(within(firstRow()).getByRole('button', { name: 'Execute' })).toBeDisabled()
      expect(within(firstRow()).getByRole('button', { name: /^Dismiss/ })).toBeEnabled()
    })

    it('keeps Execute off, and says why, when the engine state cannot be read', async () => {
      stubEngine('fail')
      render(<App />)

      expect(
        await within(section('Recommended Trades')).findByText(
          /^Engine state unavailable: The engine is not reachable\./,
          {},
          // One retry of a 5xx, a second apart, before the read gives up.
          { timeout: 4000 },
        ),
      ).toBeInTheDocument()
      expect(within(firstRow()).getByRole('button', { name: 'Execute' })).toBeDisabled()
    })

    /** The halt can arrive while the confirm is open: the dead-man's switch
     * fires on its own (rule 9). The confirm is the last step before
     * submitting, so it honours the halt too. */
    it('refuses the confirm if the engine halts while it is open', async () => {
      await renderRunning()
      const target = RECOMMENDATIONS[0]
      const row = within(table())
        .getAllByRole('row')
        .find((r) => r.textContent?.includes(recommendationTitle(target)))!
      fireEvent.click(within(row).getByRole('button', { name: 'Execute' }))

      // TanStack delivers a cache write on its next tick, not inside `act`.
      act(() => queryClient.setQueryData(queryKeys.engineState(), HALTED))

      const dialog = screen.getByRole('alertdialog')
      const submit = within(dialog).getByRole('button', { name: 'Submit to risk manager' })
      await waitFor(() => expect(submit).toBeDisabled())
      expect(dialog.textContent).toMatch(/Trading is halted/)
      fireEvent.click(submit)
      expect(useUIStore.getState().dispositions[target.id]).toBeUndefined()
    })
  })

  it('explains an emptied list rather than showing a bare table', () => {
    render(<App />)
    act(() => {
      for (const r of RECOMMENDATIONS) useUIStore.getState().dismissRecommendation(r.id)
    })

    const panel = section('Recommended Trades')
    expect(within(panel).queryByRole('table')).not.toBeInTheDocument()
    expect(within(panel).getByText(/does not remember what you waved off/)).toBeInTheDocument()
  })
})

/** The reason dismissal moved into the store. Two pages act on one candidate
 * set, and each holding its own copy would have them disagree. */
describe('recommendation state is shared with the Dashboard', () => {
  it('carries a dismissal from Research to the Dashboard panel', () => {
    render(<App />)
    const target = RECOMMENDATIONS[0]
    act(() => useUIStore.getState().dismissRecommendation(target.id))

    fireEvent.click(screen.getByRole('link', { name: 'Dashboard' }))
    const panel = screen.getByRole('heading', { name: 'Recommended Trades' }).closest('section')!

    expect(within(panel).queryByText(recommendationTitle(target))).not.toBeInTheDocument()
  })

  it('carries a Dashboard execution back to Research', () => {
    render(<App />)
    const target = RECOMMENDATIONS[0]
    act(() => useUIStore.getState().executeRecommendation(target.id))

    expect(
      within(within(section('Recommended Trades')).getByRole('table')).getAllByText('Executed').length,
    ).toBeGreaterThan(0)
  })
})

/** Phase 2 decision 8. The chat has said it is scripted since Phase 1; the
 * rest of the page had been relying on §8.5's argument that invented
 * numbers read as invented, which is much weaker now that the pages next
 * door are the broker's own records. */
describe('the fixture marker', () => {
  /** Pulse is the engine's since step 8 (U9), so the marker names what is
   * still sample data instead of claiming the whole page. */
  it('names what is still sample data, and not Market Pulse', () => {
    render(<App />)
    const title = screen.getByText('Sample data — Phase 1').getAttribute('title') ?? ''

    expect(title).toMatch(/^Recommendations, strategies, origination stats and the chat are sample data/)
    expect(title).not.toMatch(/pulse/i)
  })

  it('marks the page as sample data, in the same words as the scripted chat', () => {
    render(<App />)
    const marker = screen.getByText('Sample data — Phase 1')

    expect(marker).toBeInTheDocument()
    expect(marker.getAttribute('title')).toMatch(/sample data/i)
  })

  it('sits at the page title rather than on one panel, since every panel is mock', () => {
    render(<App />)

    expect(screen.getAllByText('Sample data — Phase 1')).toHaveLength(1)
    for (const name of ['Recommended Trades', 'Strategies', 'Chat']) {
      expect(within(section(name)).queryByText('Sample data — Phase 1')).not.toBeInTheDocument()
    }
  })

  /** The two markers are different claims and both stay: the page one says
   * the numbers are invented, the chat one says the sentences are. A fluent
   * reply is the one thing here that could mislead on its own wording. */
  it('does not displace the chat marker, which is the narrower claim', () => {
    render(<App />)
    expect(within(section('Chat')).getByText(/Scripted — Phase 1/)).toBeInTheDocument()
  })

  it('is a status label, not a control', () => {
    render(<App />)
    expect(screen.getByText('Sample data — Phase 1').closest('button')).toBeNull()
  })

  /** The label says *whether*; the detail says *what* and *when*. The chip is
   * a non-focusable span, so its tooltip is mouse-only, and nothing on this
   * page restates the claim in visible prose — so without the screen-reader
   * copy, a keyboard-only reader is never told that no model produced the
   * recommendations. */
  it('puts the detail in reach without a pointer, in the tooltip’s own words', () => {
    render(<App />)
    const detail = screen.getByText(/no model produced anything here/)

    expect(detail).toHaveClass('sr-only')
    expect(detail.textContent).toBe(
      screen.getByText('Sample data — Phase 1').getAttribute('title'),
    )
  })
})
