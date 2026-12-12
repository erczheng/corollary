import { describe, it, expect, beforeEach, vi } from 'vitest'
import { render, screen, within, fireEvent, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { SentimentGauge } from './SentimentGauge'
import { formatComposite } from '../lib/format'
import type { Composite } from '../lib/types'
import {
  PUT_CALL_FORMING,
  composite,
  compositeRow,
  formingComposite,
  noRowsComposite,
} from '../test/compositeFixtures'

/** The gauge reads `GET /api/news/composite` (Phase 3 step 8, U8). Every
 * designed state renders from a stubbed response; the client derives
 * nothing, so each assertion is about how a served figure is worded. */

function jsonResponse(status: number, body: unknown): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: () => Promise.resolve(body),
  } as unknown as Response
}

let answer: () => Promise<Response>
let client: QueryClient

function serve(body: Composite) {
  answer = () => Promise.resolve(jsonResponse(200, body))
}

beforeEach(() => {
  serve(composite())
  vi.stubGlobal(
    'fetch',
    vi.fn((input: unknown) => {
      if (String(input).includes('/news/composite')) return answer()
      return Promise.resolve(
        jsonResponse(503, { error: { code: 'not_stubbed', message: 'Not stubbed.' } }),
      )
    }),
  )
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
})

function renderGauge() {
  return render(
    <QueryClientProvider client={client}>
      <SentimentGauge />
    </QueryClientProvider>,
  )
}

function panel(): HTMLElement {
  return screen.getByRole('region', { name: 'Market Sentiment' })
}

/** Wait for the served composite: the footer appears only with data. */
async function loaded(): Promise<HTMLElement> {
  await within(panel()).findByText(/^Seven components, equally weighted/)
  return panel()
}

function rows(): HTMLElement[] {
  return within(panel()).getAllByRole('listitem')
}

describe('the gauge’s designed states', () => {
  it('shows a skeleton while the composite is read', () => {
    answer = () => new Promise<Response>(() => {})
    renderGauge()
    expect(within(panel()).getByText('Loading the market sentiment composite')).toBeInTheDocument()
  })

  it('renders the served composite, its band and its move', async () => {
    renderGauge()
    const p = await loaded()

    expect(within(p).getByText('58')).toBeInTheDocument()
    expect(within(p).getByText('Greed')).toBeInTheDocument()
    // C9, in points, from the served change — 58 and 55 are not subtracted.
    expect(within(p).getByText('+3 pts')).toBeInTheDocument()
    expect(within(p).getByText(/since Thu, Dec 10/)).toBeInTheDocument()
    // All seven averaged: no "N of 7".
    expect(within(p).queryByText(/of 7 components/)).not.toBeInTheDocument()
  })

  /** Rule 8 and parent decision 5: no component disappears, and a forming
   * one says so with its count in place of a bar. */
  it('shows seven rows always, and put/call forming with its count', async () => {
    serve(formingComposite())
    renderGauge()
    await loaded()

    expect(rows()).toHaveLength(7)
    const putCall = rows().find((r) => within(r).queryByText('Put/call ratio'))!
    expect(within(putCall).getByText('forming, 23 of 60 sessions')).toBeInTheDocument()
    expect(within(putCall).queryByRole('img')).not.toBeInTheDocument()
    expect(within(panel()).getByText('6 of 7 components')).toBeInTheDocument()
  })

  it('says when nothing has been computed yet, and when it will be', async () => {
    serve(noRowsComposite())
    renderGauge()
    await loaded()

    expect(within(panel()).getByText(/first composite is computed after a session’s close, at 17:00 ET/)).toBeInTheDocument()
    // The server's reason, verbatim.
    expect(
      within(panel()).getByText(noRowsComposite().unavailableReason!),
    ).toBeInTheDocument()
    expect(rows()).toHaveLength(7)
    for (const r of rows()) expect(within(r).getByText('no value stored yet')).toBeInTheDocument()
    // No scale and no change line under a dash.
    expect(within(panel()).queryByText('Extreme greed')).not.toBeInTheDocument()
    expect(within(panel()).queryByText(/pts/)).not.toBeInTheDocument()
  })

  it('says when no component is usable, in the server’s words', async () => {
    const reason =
      'no usable component as of 2026-12-11: momentum forming, 23 of 60; strength forming, 23 of 60'
    serve(
      composite({
        composite: null,
        componentsAveraged: 0,
        change: null,
        unavailableCode: 'no_usable_components',
        unavailableReason: reason,
      }),
    )
    renderGauge()
    await loaded()

    expect(within(panel()).getByText('No composite: no component is usable yet.')).toBeInTheDocument()
    expect(within(panel()).getByText(reason)).toBeInTheDocument()
  })

  /** C14. */
  it('says when the composite is stale, naming both closes', async () => {
    serve(composite({ asOf: '2026-11-13', expectedAsOf: '2026-11-16', stale: true }))
    renderGauge()
    await loaded()

    expect(
      within(panel()).getByText(
        'Stale: as of the Fri, Nov 13 close; Mon, Nov 16’s close is not computed yet.',
      ),
    ).toBeInTheDocument()
  })

  /** C8 (Q28 b): the server's note names each lagged component and its
   * date, and the gauge prints it as served. */
  it('says when it is provisional, naming each lagged component and its date', async () => {
    const note = 'Provisional: as of the 2026-12-11 close, put_call uses the 2026-12-10 close'
    serve(
      composite({
        provisional: true,
        provisionalNote: note,
        components: composite().components.map((c) =>
          c.key === 'put_call' ? { ...c, valueDate: '2026-12-10', lagSessions: 1 } : c,
        ),
      }),
    )
    renderGauge()
    await loaded()

    expect(within(panel()).getByText(note)).toBeInTheDocument()
  })

  it('says the request failed when it did', async () => {
    answer = () =>
      Promise.resolve(
        jsonResponse(500, { error: { code: 'internal', message: 'The composite could not be read.' } }),
      )
    renderGauge()

    expect(await within(panel()).findByRole('alert')).toHaveTextContent(
      'The composite could not be read.',
    )
  })

  /** C9: a 6-of-7 against a 7-of-7 is a different claim, not a move. */
  it('prints the server’s note in place of a move when the component set changed', async () => {
    serve(
      composite({
        change: null,
        changeNote: 'component set changed',
        previous: { asOf: '2026-12-10', composite: 61, componentsAveraged: 6 },
      }),
    )
    renderGauge()
    await loaded()

    expect(
      within(panel()).getByText('No change shown: component set changed (Thu, Dec 10 averaged 6)'),
    ).toBeInTheDocument()
    expect(within(panel()).queryByText(/pts/)).not.toBeInTheDocument()
  })

  it('reads its footer from the served dates, not a fixture timestamp', async () => {
    renderGauge()
    const p = await loaded()

    expect(
      within(p).getByText(
        'Seven components, equally weighted · as of the Fri, Dec 11 close · computed Dec 11, 5:02 PM ET',
      ),
    ).toBeInTheDocument()
  })

  /** The composite is the engine's now; the Phase 1 marker would label it
   * invented. */
  it('carries no fixture marker', async () => {
    renderGauge()
    await loaded()
    expect(within(panel()).queryByText(/Sample data/)).not.toBeInTheDocument()
  })

  it('formats the headline through the helper Pulse uses', async () => {
    serve(formingComposite())
    renderGauge()
    await loaded()
    const { value, count } = formatComposite(formingComposite())
    expect(within(panel()).getByText(value)).toBeInTheDocument()
    expect(within(panel()).getByText(count!)).toBeInTheDocument()
  })
})

describe('the Sources toggle', () => {
  /** Every proxy stated visibly, not on hover alone — and reachable by
   * keyboard, which a tooltip is not. jsdom does not synthesise a click
   * from Enter or Space, so this proves the parts that make a browser do
   * it: a native, enabled `<button>` in the tab order that takes focus,
   * and that toggles on activation. */
  it('expands each row to its proxy, source, value date and raw value, by keyboard', async () => {
    serve(formingComposite())
    renderGauge()
    await loaded()

    const toggle = within(panel()).getByRole('button', { name: 'Sources' })
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    expect(within(panel()).queryByText('SPY vs its 125-session MA')).not.toBeInTheDocument()

    expect(toggle.tagName).toBe('BUTTON')
    expect(toggle).toBeEnabled()
    expect(toggle).not.toHaveAttribute('tabindex', '-1')
    toggle.focus()
    expect(toggle).toHaveFocus()
    fireEvent.click(toggle)
    expect(toggle).toHaveAttribute('aria-expanded', 'true')

    const momentum = rows().find((r) => within(r).queryByText('Momentum'))!
    expect(within(momentum).getByText('SPY vs its 125-session MA')).toBeInTheDocument()
    expect(within(momentum).getByText('S&P 500 vs its 125-day MA')).toBeInTheDocument()
    expect(within(momentum).getByText('alpaca_daily:sip')).toBeInTheDocument()
    expect(within(momentum).getByText('Fri, Dec 11')).toBeInTheDocument()
    expect(within(momentum).getByText('SPY 2.1% above its 125-session MA')).toBeInTheDocument()

    // An excluded row carries the server's full sentence for why.
    const putCall = rows().find((r) => within(r).queryByText('Put/call ratio'))!
    expect(within(putCall).getByText(PUT_CALL_FORMING.excludedDetail!)).toBeInTheDocument()

    const hide = within(panel()).getByRole('button', { name: 'Hide sources' })
    fireEvent.click(hide)
    expect(within(panel()).getByRole('button', { name: 'Sources' })).toHaveAttribute(
      'aria-expanded',
      'false',
    )
  })

  it('marks a lagged row as behind the composite', async () => {
    serve(
      composite({
        provisional: true,
        provisionalNote: 'Provisional: as of the 2026-12-11 close, junk_bond uses the 2026-12-10 close',
        components: composite().components.map((c) =>
          c.key === 'junk_bond' ? compositeRow('junk_bond', { valueDate: '2026-12-10', lagSessions: 1 }) : c,
        ),
      }),
    )
    renderGauge()
    await loaded()
    fireEvent.click(within(panel()).getByRole('button', { name: 'Sources' }))

    const junk = rows().find((r) => within(r).queryByText('Junk bond demand'))!
    expect(within(junk).getByText('Thu, Dec 10', { exact: false })).toBeInTheDocument()
    expect(within(junk).getByText(/1 session behind the composite/)).toBeInTheDocument()
  })
})

describe('a failed refresh', () => {
  it('keeps the composite on screen and says the read failed', async () => {
    renderGauge()
    await loaded()

    answer = () =>
      Promise.resolve(
        jsonResponse(503, { error: { code: 'down', message: 'The engine did not answer.' } }),
      )
    await client.refetchQueries({ queryKey: ['composite'] })

    await waitFor(() => expect(within(panel()).getByRole('alert')).toBeInTheDocument())
    expect(within(panel()).getByText('58')).toBeInTheDocument()
    expect(within(panel()).getByText(/Showing the composite as last read at/)).toBeInTheDocument()
  })
})
