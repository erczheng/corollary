import { useState } from 'react'
import { ConfirmDialog } from '../components/ConfirmDialog'
import { FixtureMarker } from '../components/FixtureMarker'
import { RefreshButton } from '../components/RefreshButton'
import { ResearchChat } from '../components/ResearchChat'
import { StatCard } from '../components/StatCard'
import { StrategyList } from '../components/StrategyList'
import {
  ConfidenceBadge,
  DispositionBadge,
  RecommendationActions,
} from '../components/RecommendationBits'
import { Chip } from '../components/Chip'
import { TargetIcon, TrendingUpIcon } from '../components/icons'
import { useUIStore } from '../lib/store'
import { useComposite, useEntryGate, useMarketPulse } from '../lib/queries'
import { ENTRY_BLOCK_CLASS } from '../lib/entryGate'
import { LLM_ORIGINATION, RECOMMENDATIONS, recommendationTitle } from '../lib/mockData'
import { isPulseUnavailable, type Recommendation } from '../lib/types'
import { dispositionOf, recommendationCsvRows, visibleRecommendations } from '../lib/research'
import { downloadCsv } from '../lib/csv'
import {
  formatComposite,
  formatExpiry,
  formatSessionDay,
  formatUsd,
  signClass,
} from '../lib/format'
import { ValueSkeleton } from '../components/Skeleton'
import { RequestFailed } from '../components/RequestFailed'

const TH = 'whitespace-nowrap px-3 py-1 text-label-sm uppercase text-on-surface-variant'
const TD = 'px-3 py-1 align-middle'

/** PRD.md §8.5. The page for deciding what to trade and which strategy should
 * be running, as opposed to the Dashboard's "what is my state right now".
 *
 * The LLM origination panel sits with the strategy list, as §8.5 asks, and is
 * deliberately **absent from the Dashboard** — keeping it here is what stops
 * the headline win rate being quietly diluted by a separate bucket of trades
 * with a different risk profile.
 */
export function Research() {
  const dispositions = useUIStore((s) => s.dispositions)
  const executeRecommendation = useUIStore((s) => s.executeRecommendation)
  const dismissRecommendation = useUIStore((s) => s.dismissRecommendation)
  const refreshRecommendations = useUIStore((s) => s.refreshRecommendations)
  // The engine's halt, not the store's fixture flag, and in Manual as in
  // Auto: halt stops new entries, and a clicked entry is still one (spec
  // decision C12, parent decision 16). Closed while the engine has not
  // answered, so it never reads "not halted" before it knows.
  const gate = useEntryGate()
  const entryBlocked = gate.open ? null : gate.reason

  const [tradeTarget, setTradeTarget] = useState<Recommendation | null>(null)

  const visible = visibleRecommendations(RECOMMENDATIONS, dispositions)

  return (
    <div className="mx-auto max-w-[1425px] px-4 py-12 lg:px-12">
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="text-display-lg text-on-surface">Research</h1>
        {/* On the title: every panel here but Market Pulse is a fixture, not
            just the chat. Pulse is the engine's since step 8 (U9), and the
            marker's words name what is still sample data rather than
            claiming the whole page. The chat keeps its own `caution` chip below — that one is a
            stronger claim about a narrower thing (a fluent sentence reads
            as a considered answer), and it is the one surface in the app
            that could mislead on its own wording. This says the quieter,
            wider thing about the numbers. */}
        <FixtureMarker detail="Recommendations, strategies, origination stats and the chat are sample data. The scanner and the LLM layer arrive in Phase 4 — no model produced anything here." />
      </div>
      <p className="mt-2 max-w-prose text-body-md text-on-surface-variant">
        Today’s full candidate set, the strategies behind it, and how the LLM layer is earning its
        place. The chat is scoped to this account and its data.
      </p>

      <MarketPulse />

      <div className="mt-4 grid gap-4 lg:grid-cols-[1.6fr_1fr]">
        <ResearchChat />

        <div className="flex flex-col gap-4">
          <OriginationPanel />
          <StrategyList />
        </div>
      </div>

      <section
        aria-labelledby="candidates-heading"
        className="mt-4 rounded-lg border border-outline-warm bg-surface-container-lowest"
      >
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-outline-warm px-4 py-3">
          <h2 id="candidates-heading" className="text-title-lg text-on-surface">
            Recommended Trades
          </h2>
          <div className="flex items-center gap-2">
            <RefreshButton onRefresh={refreshRecommendations} />
            {/* Exports the whole candidate set, dismissed rows included — the
                CSV is a record of what the scanner produced this session, not
                a copy of what happens to be on screen. */}
            <button
              type="button"
              onClick={() =>
                downloadCsv('recommendations.csv', recommendationCsvRows(RECOMMENDATIONS, dispositions))
              }
              className="rounded border border-outline px-3 py-2 text-label-md text-on-surface-variant transition-colors duration-base ease-standard hover:bg-surface-container-low"
            >
              Export CSV
            </button>
          </div>
        </div>

        {/* Why Execute is off, on the page and not only in each button's
            title, which does not exist on a screenshot or to a keyboard. */}
        {!gate.open && visible.length > 0 && (
          <p
            role="status"
            className={`border-b border-outline-variant px-4 py-2 text-caption ${ENTRY_BLOCK_CLASS[gate.kind]}`}
          >
            {gate.reason}
          </p>
        )}

        {visible.length === 0 ? (
          <p className="px-4 py-6 text-body-md text-on-surface-variant">
            Every candidate has been dismissed. Refresh to bring them back — the scanner rebuilds its
            set and does not remember what you waved off.
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full border-collapse">
              <caption className="sr-only">Today’s scanner and LLM candidates</caption>
              <thead>
                <tr className="border-b border-outline">
                  <th scope="col" className={`${TH} text-left`}>
                    Contract
                  </th>
                  <th scope="col" className={`${TH} text-left`}>
                    Expiry
                  </th>
                  <th scope="col" className={`${TH} text-left`}>
                    Setup
                  </th>
                  <th scope="col" className={`${TH} text-left`}>
                    Why
                  </th>
                  <th scope="col" className={`${TH} text-left`}>
                    Origin
                  </th>
                  <th scope="col" className={`${TH} text-right`}>
                    Confidence
                  </th>
                  <th scope="col" className={`${TH} text-right`}>
                    Action
                  </th>
                </tr>
              </thead>
              <tbody>
                {visible.map((r) => {
                  const disposition = dispositionOf(r.id, dispositions)
                  return (
                    <tr key={r.id} className="h-8 border-b border-outline-variant last:border-0">
                      <td className={`${TD} text-body-sm text-on-surface`}>
                        {recommendationTitle(r)}
                      </td>
                      {/* Formatted in UTC. A bare YYYY-MM-DD parses as UTC
                          midnight, and rendering it in ET shows the previous
                          day — a Nov 21 expiry displaying as Nov 20. */}
                      <td className={`${TD} whitespace-nowrap text-data-md text-on-surface-variant`}>
                        {formatExpiry(r.expiry)}
                      </td>
                      <td className={`${TD} text-caption text-on-surface-variant`}>{r.setup}</td>
                      <td className={`${TD} text-caption text-on-surface-variant`}>{r.reason}</td>
                      <td className={TD}>
                        <div className="flex items-center">
                          {r.origin === 'llm' ? (
                            <Chip variant="accent" title="Originated by the LLM layer, not the scanner">
                              LLM
                            </Chip>
                          ) : (
                            <span className="text-caption text-on-surface-variant">Scanner</span>
                          )}
                        </div>
                      </td>
                      <td className={`${TD} text-right`}>
                        <div className="flex items-center justify-end">
                          <ConfidenceBadge recommendation={r} />
                        </div>
                      </td>
                      <td className={`${TD} text-right`}>
                        <div className="flex items-center justify-end gap-2">
                          <DispositionBadge disposition={disposition} />
                          <RecommendationActions
                            recommendation={r}
                            disposition={disposition}
                            entryBlocked={entryBlocked}
                            onExecute={() => setTradeTarget(r)}
                            onDismiss={() => dismissRecommendation(r.id)}
                          />
                        </div>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <ConfirmDialog
        open={tradeTarget !== null}
        title="Submit this trade?"
        consequence={
          tradeTarget && (
            <>
              Submits {recommendationTitle(tradeTarget)}, expiring {formatExpiry(tradeTarget.expiry)},
              to the risk manager. It is approved or rejected server-side against every limit —
              nothing here can override one.
              {tradeTarget.unvalidated
                ? ' This is an unvalidated origination: no setup matched, so it is capped at a third of normal size.'
                : ''}
              {/* The halt can land while this is open: the dead-man's
                  switch fires on its own (rule 9). */}
              {!gate.open && (
                <span className={`mt-2 block ${ENTRY_BLOCK_CLASS[gate.kind]}`}>{gate.reason}</span>
              )}
            </>
          )
        }
        confirmLabel="Submit to risk manager"
        confirmDisabled={entryBlocked !== null}
        onConfirm={() => {
          if (tradeTarget && entryBlocked === null) executeRecommendation(tradeTarget.id)
          setTradeTarget(null)
        }}
        onCancel={() => setTradeTarget(null)}
      />
    </div>
  )
}

/** Market Pulse (PRD §8.5), from `GET /api/markets/pulse` (Phase 3 step 8,
 * U9), polled every minute while the page is visible.
 *
 * Three cards, each available on its own: the server answers 200 with a
 * reason for a card it cannot fill, and the card prints that reason rather
 * than a number. **The client computes nothing** — VIX's change, the top
 * sector's percent and the composite are the server's.
 *
 * The composite is `formatComposite` over the route's summary, the same
 * helper and the same server function News uses, so the two agree to the
 * digit (spec C10). Pulse's summary carries no provisional or stale
 * verdict — those are on `/api/news/composite` only — so the card reads
 * them from that query, and only when it answers for the **same** as-of
 * session: across a recompute the two requests can straddle the 17:00 job,
 * and a note about one session under another session's number would be
 * wrong in a way that looks right.
 *
 * **When that verdict cannot be read, the card says so.** C8 requires the
 * provisional state in words; a card that drops the note because the second
 * request failed (or answered for another session) would print a
 * provisional composite as final. Only the first read in flight passes
 * silently, for a moment. */
function MarketPulse() {
  const pulse = useMarketPulse()
  const news = useComposite()
  const data = pulse.data

  if (pulse.isPending) {
    return (
      <div className="mt-8 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {(['VIX', 'Sentiment composite', 'Top sector'] as const).map((label) => (
          <StatCard
            key={label}
            label={label}
            value={<ValueSkeleton label={`Loading ${label}`} />}
            icon={label === 'Sentiment composite' ? <TargetIcon /> : <TrendingUpIcon />}
            note="Reading Market Pulse…"
          />
        ))}
      </div>
    )
  }

  if (!data) {
    return (
      <div className="mt-8">
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {(['VIX', 'Sentiment composite', 'Top sector'] as const).map((label) => (
            <StatCard
              key={label}
              label={label}
              value="—"
              valueClassName="text-on-surface-variant"
              icon={label === 'Sentiment composite' ? <TargetIcon /> : <TrendingUpIcon />}
              note="Not read — see below"
            />
          ))}
        </div>
        <div className="mt-2">
          <RequestFailed error={pulse.error} what="Market Pulse" />
        </div>
      </div>
    )
  }

  const { vix, topSector } = data
  const composite = formatComposite(data.composite)
  const asOf = data.composite.asOf
  const sameSession =
    !news.isError && news.data !== undefined && asOf !== null && news.data.asOf === asOf
  const provisionalNote =
    sameSession && news.data?.provisional ? news.data.provisionalNote : null
  const stale = sameSession && news.data?.stale === true
  // A composite is on the card, and its verdict could not be read for it:
  // the request failed, or it answered for a different session.
  const verdictUnknown =
    data.composite.composite !== null && !sameSession && !news.isPending

  return (
    <div className="mt-8">
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {/* `neutral` tone: a rising VIX is not a gain, and colouring it
            green would report risk-off as good news. The change is in
            points, to the hundredth the close is printed at. */}
        {isPulseUnavailable(vix) ? (
          <StatCard
            label="VIX"
            value="—"
            valueClassName="text-on-surface-variant"
            icon={<TrendingUpIcon />}
            note="Unavailable"
            footnote={vix.unavailableReason}
          />
        ) : (
          <StatCard
            label="VIX"
            value={vix.close.toFixed(2)}
            icon={<TrendingUpIcon />}
            {...(vix.change !== null
              ? {
                  changePct: vix.change,
                  changeUnit: 'pts' as const,
                  changeDigits: 2,
                  trendTone: 'neutral' as const,
                  comparedTo: 'vs prior close',
                }
              : { note: 'No prior close to compare with' })}
            footnote={`${formatSessionDay(vix.date)} · ${vix.source}`}
          />
        )}
        <StatCard
          label="Sentiment composite"
          value={composite.value}
          valueClassName={data.composite.composite === null ? 'text-on-surface-variant' : undefined}
          icon={<TargetIcon />}
          note={
            data.composite.composite !== null
              ? (composite.count ?? '0–100 · all seven components')
              : asOf === null
                ? 'Not computed yet — see News'
                : 'No usable component — see News'
          }
          footnote={
            <>
              {asOf !== null
                ? `As of the ${formatSessionDay(asOf)} close`
                : 'First computed after a session’s close, 17:00 ET'}
              {stale ? <span className="text-caution"> · stale, see News</span> : null}
              {provisionalNote !== null ? (
                <span className="block">{provisionalNote}</span>
              ) : null}
              {verdictUnknown ? (
                <span className="block text-caution">
                  Whether this is provisional or stale could not be read — see News.
                </span>
              ) : null}
            </>
          }
        />
        {isPulseUnavailable(topSector) ? (
          <StatCard
            label="Top sector"
            value="—"
            valueClassName="text-on-surface-variant"
            icon={<TrendingUpIcon />}
            note="Unavailable"
            footnote={topSector.unavailableReason}
          />
        ) : (
          <StatCard
            label="Top sector"
            value={topSector.sector}
            icon={<TrendingUpIcon />}
            changePct={topSector.changePct}
            changeDigits={2}
            comparedTo={topSector.etf}
            footnote={[
              topSector.sessionDate !== null
                ? `${formatSessionDay(topSector.sessionDate)} session`
                : null,
              `${topSector.answered} of ${topSector.of} answered`,
              topSector.feed,
            ]
              .filter((part) => part !== null)
              .join(' · ')}
          />
        )}
      </div>
      {pulse.isError ? (
        // A failed refresh over cards already on screen: keep them, and say
        // so. Blanking them would read as three unavailable figures.
        <div className="mt-2" role="status">
          <RequestFailed error={pulse.error} what="Market Pulse" />
          <p className="mt-1 text-caption text-on-surface-variant">
            Showing Market Pulse as last read; it may be stale.
          </p>
        </div>
      ) : null}
    </div>
  )
}

/** Is the LLM layer earning its place? (PRD.md §8.5, §6.4.)
 *
 * Its own bucket, on its own page. §6.4 says LLM-originated trades are tracked
 * separately, and §8.5 keeps this off the Dashboard on purpose — a headline win
 * rate blended with a bucket of third-size unvalidated trades answers neither
 * question well.
 *
 * The validated/unvalidated split is the number that matters: a bucket that is
 * mostly unvalidated is mostly trades no backtest ever justified. */
function OriginationPanel() {
  const validatedShare = Math.round((LLM_ORIGINATION.validated / LLM_ORIGINATION.count) * 100)

  return (
    <section
      aria-labelledby="origination-heading"
      className="rounded-lg border border-outline-warm bg-surface-container-lowest p-4"
    >
      <h2 id="origination-heading" className="text-title-lg text-on-surface">
        LLM origination
      </h2>
      <p className="mt-1 text-caption text-on-surface-variant">
        Its own P&amp;L bucket, deliberately kept off the Dashboard so the headline win rate stays a
        statement about the strategies.
      </p>

      <dl className="mt-4 grid grid-cols-2 gap-3">
        <Metric label="Originated" value={String(LLM_ORIGINATION.count)} />
        <Metric label="Win rate" value={`${LLM_ORIGINATION.winRate}%`} />
        <Metric label="Profit factor" value={String(LLM_ORIGINATION.profitFactor)} />
        <Metric
          label="Standalone P&L"
          value={formatUsd(LLM_ORIGINATION.standalonePnl, { signed: true })}
          className={signClass(LLM_ORIGINATION.standalonePnl)}
        />
      </dl>

      <div className="mt-4 border-t border-outline-variant pt-3">
        <div className="flex items-baseline justify-between gap-2">
          <span className="text-caption text-on-surface-variant">Validated / unvalidated</span>
          <span className="text-data-md text-on-surface">
            {LLM_ORIGINATION.validated} / {LLM_ORIGINATION.unvalidated}
          </span>
        </div>
        <p className="mt-1 text-caption text-on-surface-variant">
          {validatedShare}% matched a known setup and were sized normally. The rest had no match, so
          each was capped at a third of normal size — and those are the trades the Dashboard’s win
          rate excludes.
        </p>
      </div>
    </section>
  )
}

function Metric({
  label,
  value,
  className,
}: {
  label: string
  value: string
  className?: string
}) {
  return (
    <div>
      <dt className="text-caption uppercase tracking-wide text-on-surface-variant">{label}</dt>
      <dd className={`mt-0.5 text-data-lg ${className ?? 'text-on-surface'}`}>{value}</dd>
    </div>
  )
}
