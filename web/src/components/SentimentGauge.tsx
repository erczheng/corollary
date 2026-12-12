import { useId, useState } from 'react'
import {
  SENTIMENT_BAND_LABEL,
  compositeChange,
  compositeStaleNote,
  componentExclusion,
  sentimentBand,
  sentimentTone,
  type SentimentTone,
} from '../lib/news'
import {
  formatComposite,
  formatDateTimeET,
  formatSessionDay,
  formatSignedNumber,
  formatTimeET,
} from '../lib/format'
import { useComposite } from '../lib/queries'
import type { Composite, CompositeComponent } from '../lib/types'
import { RequestFailed } from './RequestFailed'

/** Text colour per tone.
 *
 * `bullish`/`bearish` are correct here and this is the one place on the
 * News page where they are — the composite is a directional read on the
 * tape, so greed really is the bullish end. Never `error`: extreme fear is
 * a market condition, not a system failure. */
const TONE_TEXT: Record<SentimentTone, string> = {
  bullish: 'text-bullish',
  bearish: 'text-bearish',
  neutral: 'text-on-surface-variant',
}

const TONE_FILL: Record<SentimentTone, string> = {
  bullish: 'bg-bullish',
  bearish: 'bg-bearish',
  neutral: 'bg-neutral',
}

/** A component's served score as a labelled hairline bar, or, when it is
 * not in the average, the reason in words where the bar would be.
 *
 * One line per component. Each scored row carries its own tone rather than
 * the composite's, because that is the whole reason to show the breakdown:
 * a 58 built from four greedy readings and three fearful ones is a
 * different market from a 58 built from seven readings at 58.
 *
 * With *Sources* open the row grows a second block saying what the
 * component measures, what that stands in for, where the value came from,
 * and its date — the spec's "every proxy is stated visibly": a proxy that
 * lived only in a tooltip would not exist on a screenshot or to a
 * keyboard. The row's `title` keeps the one-line description. */
function ComponentRow({
  component,
  showSources,
}: {
  component: CompositeComponent
  showSources: boolean
}) {
  const { name, description, score } = component
  const exclusion = componentExclusion(component)
  const lagged = exclusion === null && (component.lagSessions ?? 0) > 0

  return (
    <li title={`${name} — ${description}`} className="py-1">
      <div className="flex items-center gap-2">
        {/* w-32: "Safe-haven demand" is the longest label, and it truncated
            at w-28 — the one name a reader cannot reconstruct. */}
        <span className="w-32 shrink-0 truncate text-caption text-on-surface">{name}</span>
        {score !== null && exclusion === null ? (
          <>
            <span
              className="h-1 flex-1 overflow-hidden rounded-full bg-surface-container-high"
              role="img"
              aria-label={`${name}: ${score} out of 100, ${SENTIMENT_BAND_LABEL[
                sentimentBand(score)
              ].toLowerCase()}`}
            >
              <span
                className={`block h-full rounded-full ${TONE_FILL[sentimentTone(score)]}`}
                style={{ width: `${score}%` }}
              />
            </span>
            {/* w-8 leaves room for a three-digit 100. */}
            <span
              className={`w-8 shrink-0 text-right text-data-md ${TONE_TEXT[sentimentTone(score)]}`}
            >
              {score}
            </span>
          </>
        ) : (
          <>
            <span className="flex-1 text-caption text-on-surface-variant">{exclusion}</span>
            {/* A dash, not a 0 or a blank: this row is not in the average,
                and a number here would read as one that is. */}
            <span className="w-8 shrink-0 text-right text-data-md text-on-surface-variant">
              —
            </span>
          </>
        )}
      </div>
      {showSources ? <ComponentSources component={component} lagged={lagged} /> : null}
    </li>
  )
}

/** The *Sources* block under one row: proxy, source, value date, raw
 * value, and — when the row is not averaged — the server's own sentence
 * for why. Every string here is served; nothing is recomputed. */
function ComponentSources({
  component,
  lagged,
}: {
  component: CompositeComponent
  lagged: boolean
}) {
  const c = component
  return (
    <dl className="mt-1 ml-2 grid grid-cols-[auto_1fr] gap-x-2 border-l border-outline-variant pl-2 text-caption text-on-surface-variant">
      <dt>Measures</dt>
      <dd className="text-on-surface">{c.proxy}</dd>
      <dt>Proxy of</dt>
      <dd className="text-on-surface">{c.proxyOf}</dd>
      <dt>Source</dt>
      <dd className="text-on-surface">{c.source ?? 'none stored'}</dd>
      <dt>Value date</dt>
      <dd className="text-on-surface">
        {c.valueDate === null ? 'none' : formatSessionDay(c.valueDate)}
        {lagged ? (
          <span className="text-caution">
            {' '}
            · {c.lagSessions} session behind the composite
          </span>
        ) : null}
      </dd>
      <dt>Latest</dt>
      <dd className="text-on-surface">
        {c.rawLabel ?? 'no value'}
        {c.z !== null ? (
          <span className="text-on-surface-variant">
            {' '}
            · z <span className="text-data-sm">{formatSignedNumber(c.z, 2)}</span>
          </span>
        ) : null}
      </dd>
      {c.members !== null ? (
        <>
          <dt>Universe</dt>
          <dd className="text-on-surface">
            {c.members} names
            {c.universeAsOf !== null ? `, as of ${formatSessionDay(c.universeAsOf)}` : ''}
          </dd>
        </>
      ) : null}
      <dt>Window</dt>
      <dd className="text-on-surface">
        <span className="text-data-sm">{c.observations}</span> sessions (needs{' '}
        <span className="text-data-sm">{c.formingNeeds}</span>)
      </dd>
      {c.excludedDetail !== null ? (
        <>
          <dt>Excluded</dt>
          <dd className="text-on-surface">{c.excludedDetail}</dd>
        </>
      ) : null}
    </dl>
  )
}

/** The head: the number, its band, how many components it averages, and
 * C9's change line — or, with no composite, the reason in the server's
 * words. */
function CompositeHead({ data }: { data: Composite }) {
  const { value, count } = formatComposite(data)

  if (data.composite === null) {
    return (
      <div className="mt-2">
        <p aria-hidden="true" className="text-data-xl text-on-surface-variant">
          {value}
        </p>
        {data.unavailableCode === 'no_rows' ? (
          // Nothing stored at all. The prices job runs at 17:00 ET after
          // each session (U5), so that is when the first one appears.
          <p className="text-body-md text-on-surface">
            Not computed yet — the first composite is computed after a session’s close, at 17:00
            ET.
          </p>
        ) : (
          <p className="text-body-md text-on-surface">
            No composite: no component is usable yet.
          </p>
        )}
        {data.unavailableReason !== null ? (
          <p className="mt-1 text-caption text-on-surface-variant">{data.unavailableReason}</p>
        ) : null}
      </div>
    )
  }

  const band = sentimentBand(data.composite)
  const tone = sentimentTone(data.composite)
  const change = compositeChange(data)

  return (
    <div className="mt-2 flex items-baseline justify-between gap-2">
      <div>
        <p className={`text-data-xl ${TONE_TEXT[tone]}`}>{value}</p>
        {/* Parent decision 5: never renormalise silently. */}
        {count !== null ? <p className="text-caption text-on-surface-variant">{count}</p> : null}
      </div>
      <div className="text-right">
        <p className={`text-label-md ${TONE_TEXT[tone]}`}>{SENTIMENT_BAND_LABEL[band]}</p>
        {change === null ? null : change.kind === 'points' ? (
          // Points, not percent: a 0-100 index has no units to be a
          // percentage of.
          <p className="text-caption text-on-surface-variant">
            <span
              className={
                change.change === 0 ? '' : change.change > 0 ? 'text-bullish' : 'text-bearish'
              }
            >
              {change.change > 0 ? '+' : change.change < 0 ? '−' : ''}
              {Math.abs(change.change)} pts
            </span>{' '}
            since {formatSessionDay(change.since)}
          </p>
        ) : change.kind === 'set-changed' ? (
          // C9: a 6-of-7 against a 7-of-7 is a different claim, not a move.
          <p className="text-caption text-on-surface-variant">
            No change shown: {change.note} ({formatSessionDay(change.since)} averaged{' '}
            {change.previousAveraged})
          </p>
        ) : (
          <p className="text-caption text-on-surface-variant">
            No composite for {formatSessionDay(change.since)} to compare with
          </p>
        )}
      </div>
    </div>
  )
}

/** Fear left, greed right, on the same 0-100 axis every row's bar uses. */
function Scale({ score }: { score: number }) {
  return (
    <div className="mt-3">
      <div
        // `bg-linear-to-r`, not the v3 alias `bg-gradient-to-r`.
        className="relative h-1.5 rounded-full bg-linear-to-r from-bearish-container via-neutral-container to-bullish-container"
        role="img"
        aria-label={`Composite ${score} out of 100 — ${SENTIMENT_BAND_LABEL[
          sentimentBand(score)
        ].toLowerCase()}`}
      >
        <span
          className="absolute top-1/2 h-3 w-1 -translate-x-1/2 -translate-y-1/2 rounded-full bg-on-surface"
          style={{ left: `${score}%` }}
        />
      </div>
      <div className="mt-1 flex justify-between text-caption text-on-surface-variant">
        <span>Extreme fear</span>
        <span>Extreme greed</span>
      </div>
    </div>
  )
}

function GaugeSkeleton() {
  return (
    <div role="status" aria-live="polite" aria-busy="true" className="mt-3 space-y-2">
      <span className="sr-only">Loading the market sentiment composite</span>
      <span aria-hidden="true" className="block h-8 w-16 animate-pulse rounded bg-surface-container-high" />
      <span aria-hidden="true" className="block h-1.5 w-full animate-pulse rounded bg-surface-container-high" />
      {[0, 1, 2, 3, 4, 5, 6].map((i) => (
        <span
          key={i}
          aria-hidden="true"
          className="block h-3 w-full animate-pulse rounded bg-surface-container-high"
        />
      ))}
    </div>
  )
}

function CompositeBody({ data }: { data: Composite }) {
  const [showSources, setShowSources] = useState(false)
  const listId = useId()
  const stale = compositeStaleNote(data)

  return (
    <>
      <CompositeHead data={data} />

      {/* C14 and C8, in words. Stale is about the job, not the market, so it
          is `caution`; provisional is the server's sentence verbatim. */}
      {stale !== null ? (
        <p role="status" className="mt-2 text-caption text-caution">
          {stale}
        </p>
      ) : null}
      {data.provisional && data.provisionalNote !== null ? (
        <p className="mt-2 text-caption text-on-surface-variant">{data.provisionalNote}</p>
      ) : null}

      {data.composite !== null ? <Scale score={data.composite} /> : null}

      <div className="mt-3 border-t border-outline-warm pt-2">
        <div className="flex items-center justify-between">
          <p className="text-label-sm uppercase text-on-surface-variant">Components</p>
          <button
            type="button"
            aria-expanded={showSources}
            aria-controls={listId}
            onClick={() => setShowSources((v) => !v)}
            className="rounded text-caption text-on-surface-variant underline decoration-dotted underline-offset-2 hover:text-on-surface"
          >
            {showSources ? 'Hide sources' : 'Sources'}
          </button>
        </div>
        {/* Seven rows, always (rule 8): a component that is forming or
            excluded says so where its bar would be, rather than vanishing. */}
        <ul id={listId}>
          {data.components.map((c) => (
            <ComponentRow key={c.key} component={c} showSources={showSources} />
          ))}
        </ul>
      </div>

      {/* Daily, after the close. The live pill on this page covers the feed
          and says nothing about this number, whose inputs are daily series. */}
      <p className="mt-2 border-t border-outline-warm pt-2 text-caption text-on-surface-variant">
        Seven components, equally weighted
        {data.asOf !== null ? ` · as of the ${formatSessionDay(data.asOf)} close` : ''}
        {data.computedAt !== null ? ` · computed ${formatDateTimeET(data.computedAt)} ET` : ''}
      </p>
    </>
  )
}

/** The 0-100 market sentiment composite and its seven components, from
 * `GET /api/news/composite` (Phase 3 step 8, U8).
 *
 * **The client derives nothing.** The headline, every score, the count,
 * the change and every verdict (stale, provisional, excluded) are the
 * server's; one server function feeds this and Research's Pulse, so the two
 * agree to the digit (spec C10). This formats and words what it is given.
 *
 * PRD.md §8.3 asks for the breakdown "on hover". It is rendered inline
 * instead, with the proxies behind a keyboard-reachable *Sources* toggle:
 * a hover-only disclosure does not exist on a screenshot, on a touch
 * device, or to a keyboard. */
export function SentimentGauge() {
  const query = useComposite()
  const { data } = query

  return (
    <section
      aria-labelledby="market-sentiment-heading"
      className="rounded-lg border border-outline-warm bg-surface-container-lowest p-4"
    >
      <h2 id="market-sentiment-heading" className="text-title-lg text-on-surface">
        Market Sentiment
      </h2>

      {query.isError && data ? (
        // A failed refresh over a composite already on screen: keep it, and
        // say how old the read is. Blanking it would read as "no composite".
        <div className="mt-2" role="status">
          <RequestFailed error={query.error} what="the sentiment composite" />
          <p className="mt-1 text-caption text-on-surface-variant">
            Showing the composite as last read at{' '}
            {formatTimeET(new Date(query.dataUpdatedAt).toISOString())} ET.
          </p>
        </div>
      ) : null}

      {query.isPending ? (
        <GaugeSkeleton />
      ) : query.isError && !data ? (
        <div className="mt-3">
          <RequestFailed error={query.error} what="the sentiment composite" />
        </div>
      ) : data ? (
        <CompositeBody data={data} />
      ) : null}
    </section>
  )
}
