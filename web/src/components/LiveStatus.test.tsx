import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import { LiveStatus } from './LiveStatus'

function titleFor(props: Parameters<typeof LiveStatus>[0]): string {
  render(<LiveStatus {...props} />)
  return screen.getByRole('status').getAttribute('title') ?? ''
}

const NOW = () => new Date().toISOString()

/** Alpaca meters 200 option quotes and 30 equity symbols separately. */
describe('the poll tooltip', () => {
  it('blames the option quote budget, not a 30-symbol websocket', () => {
    const title = titleFor({ kind: 'poll', at: NOW() })

    expect(title).toMatch(/200/)
    expect(title).toMatch(/option stream/)
    // The correction itself. Either spelling of the old claim is a
    // regression, and both are one careless edit away.
    expect(title).not.toMatch(/30/)
    expect(title).not.toMatch(/capped at/)
  })

  it('still says what the poll covers and that chains are excluded', () => {
    const title = titleFor({ kind: 'poll', at: NOW() })

    expect(title).toMatch(/Polled snapshots across every quoted symbol/)
    expect(title).toMatch(/Chains are not streamed/)
  })

  /** A `title` attribute that runs long stops being read, which is how a
   * tooltip ends up carrying a false claim nobody notices. The budget is a
   * design guard, not a fact about Alpaca. */
  it('stays short enough to be read', () => {
    expect(titleFor({ kind: 'poll', at: NOW() }).length).toBeLessThanOrEqual(200)
  })
})

/** The stream tooltip describes a different mechanism and carries no cap
 * claim — it should not acquire one. */
describe('the stream tooltip', () => {
  it('describes the position stream without quoting a budget', () => {
    const title = titleFor({ kind: 'stream', at: NOW() })

    expect(title).toBe('Streaming prices for the open positions in this account.')
  })

  it('reports the absence of a price rather than a limit, when stale', () => {
    const title = titleFor({ kind: 'poll', at: new Date(Date.now() - 60_000).toISOString() })

    expect(title).toMatch(/not current/)
    expect(title).not.toMatch(/200|30/)
  })
})
