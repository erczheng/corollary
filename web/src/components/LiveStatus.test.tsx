import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import { LiveStatus } from './LiveStatus'
import { NEWS_POLL_MS } from '../lib/queries'

function pill(props: Parameters<typeof LiveStatus>[0]): HTMLElement {
  render(<LiveStatus {...props} />)
  return screen.getByRole('status')
}

const ago = (ms: number) => new Date(Date.now() - ms).toISOString()

describe('the news feed pill', () => {
  it.each([
    ['before the first read', null],
    ['while live', ago(0)],
    ['once stale', ago(10 * NEWS_POLL_MS)],
  ])('speaks of the news feed, never of prices, %s', (_, at) => {
    const status = pill({ kind: 'news', at })

    for (const text of [status.title, status.getAttribute('aria-label')]) {
      expect(text).toMatch(/news feed/i)
      expect(text).not.toMatch(/price|chain|quote|snapshot/i)
    }
  })

  it('stays live while the next read is still in flight', () => {
    expect(pill({ kind: 'news', at: ago(NEWS_POLL_MS + 3_000) })).toHaveTextContent(/^Live/)
  })

  it('goes stale once a read has been missed', () => {
    expect(pill({ kind: 'news', at: ago(2 * NEWS_POLL_MS + 1_000) })).toHaveTextContent(/^Stale/)
  })
})

/** The stream tooltip describes a different mechanism and carries no cap
 * claim — it should not acquire one. */
describe('the stream tooltip', () => {
  it('describes the position stream without quoting a budget', () => {
    expect(pill({ kind: 'stream', at: ago(0) }).title).toBe(
      'Streaming prices for the open positions in this account.',
    )
  })

  it('reports the absence of a price rather than a limit, when stale', () => {
    const { title } = pill({ kind: 'stream', at: ago(60_000) })

    expect(title).toMatch(/not current/)
    expect(title).not.toMatch(/200|30/)
  })
})
