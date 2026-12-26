import { useEffect, useState } from 'react'
import { useUIStore } from '../lib/store'
import { formatTimeET } from '../lib/format'
import { NEWS_POLL_MS } from '../lib/queries'

/** How long without a price before the pill stops claiming to be live.
 *
 * The same number as `MAX_HELD_AGE_MS` in `lib/quotes.ts`, pinned by
 * `quotes.test.ts`: move them together. */
export const STALE_AFTER_MS = 15_000

/** The same for the news feed: one missed read. Its answers arrive a poll
 * interval plus the request time apart, so one interval is not late. */
const NEWS_STALE_AFTER_MS = 2 * NEWS_POLL_MS

type StreamState = 'connecting' | 'live' | 'stale'

export function streamState(
  lastTickAt: string | null,
  now: number,
  staleAfterMs: number = STALE_AFTER_MS,
): StreamState {
  if (lastTickAt === null) return 'connecting'
  return now - Date.parse(lastTickAt) > staleAfterMs ? 'stale' : 'live'
}

/** Says whether the page's feed is actually arriving.
 *
 * The `stale` state exists because the alternative is worse than no pill
 * at all: a badge reading "Live" beside a timestamp that stopped moving
 * is a status indicator actively lying about the one thing it is for.
 *
 * A pill, not a control: it reports and does nothing, the same reason the
 * account badge in the header is a pill. */
/** Which feed the pill is reporting on: the price stream of the open
 * positions, or the News page's feed. */
export type FeedKind = 'stream' | 'news'

/** The spoken label and the tooltip, per feed and state. */
function wording(kind: FeedKind, state: StreamState, at: string | null): [string, string] {
  if (kind === 'news') {
    if (state === 'connecting') return ['Loading the news feed', 'Waiting for the first read of the news feed.']
    return state === 'stale'
      ? [
          `Stale — news feed last read ${at}`,
          'The news feed has not been read recently. Newer headlines may be missing.',
        ]
      : [`Live — news feed read ${at}`, `The news feed, read every ${NEWS_POLL_MS / 1000} seconds.`]
  }
  if (state === 'connecting') return ['Connecting to price stream', 'Waiting for the first price.']
  return state === 'stale'
    ? [
        `Stale — no price since ${at}`,
        'No price has arrived recently. The numbers on this page are not current.',
      ]
    : [`Live — last price ${at}`, 'Streaming prices for the open positions in this account.']
}

export function LiveStatus({ at: feedAt, kind = 'stream' }: { at?: string | null; kind?: FeedKind } = {}) {
  const streamedAt = useUIStore((s) => s.lastTickAt)
  // The prop wins when given. Undefined means "the position stream".
  const lastTickAt = feedAt === undefined ? streamedAt : feedAt
  const [now, setNow] = useState(() => Date.now())

  // Staleness is a function of elapsed time, so it needs its own clock —
  // without this the pill only re-evaluates when a price arrives, which is
  // exactly what has stopped happening.
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 1_000)
    return () => clearInterval(id)
  }, [])

  const state = streamState(
    lastTickAt,
    now,
    kind === 'news' ? NEWS_STALE_AFTER_MS : STALE_AFTER_MS,
  )
  const at = lastTickAt ? formatTimeET(lastTickAt) : null

  const [label, title] = wording(kind, state, at)

  return (
    <span
      // `status`, not `alert`: prices arriving is ordinary, and an
      // assertive live region would interrupt a screen reader every tick.
      role="status"
      aria-label={label}
      title={title}
      className={`flex items-center gap-2 whitespace-nowrap rounded-full border px-3 py-1 text-label-md ${
        state === 'stale'
          ? 'border-caution bg-caution-container text-on-caution-container'
          : 'border-outline-warm text-on-surface-variant'
      }`}
    >
      <span
        className={`h-2 w-2 shrink-0 rounded-full ${
          state === 'live' ? 'animate-pulse bg-bullish' : state === 'stale' ? 'bg-caution' : 'bg-neutral'
        }`}
        aria-hidden="true"
      />
      {state === 'connecting' ? (
        'Connecting…'
      ) : (
        <>
          {state === 'stale' ? 'Stale' : 'Live'} <span className="text-data-md">{at}</span>
        </>
      )}
    </span>
  )
}
