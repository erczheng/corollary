import { useState } from 'react'
import { ConfirmDialog } from './ConfirmDialog'
import { isRaise, riskDollars, validateRiskLimit } from '../lib/settings'
import { formatUsd } from '../lib/format'
import type { RiskLimit, RiskLimitKey } from '../lib/types'

/** What each percentage limit governs, for the raise confirm. */
const GOVERNS: Partial<Record<RiskLimitKey, string>> = {
  max_risk_per_trade_pct: 'the ceiling on one position',
  max_daily_loss_pct: 'the session loss that halts the engine',
  max_exposure_per_underlying: 'the ceiling on exposure to one underlying',
  max_net_directional_pct: 'the ceiling on net directional exposure',
}

/** One editable risk ceiling.
 *
 * Two decisions worth stating, because each one is about not letting a
 * ceiling move by accident — or move on the strength of a number nobody
 * checked:
 *
 * **Nothing commits on blur.** The value is held locally and a Save button
 * appears only once it differs and validates. Tabbing out of a field is not a
 * decision, and on a control that governs how much money one trade may lose,
 * "I clicked away and it saved" is not an acceptable failure mode.
 *
 * **The confirm quotes dollars, or says why it cannot.** "7% → 10%" is not a
 * consequence anyone can feel. "$6,993 → $9,990 at risk on one position" is.
 * But the dollars are a percentage *of real equity*, so when the balance is
 * unreadable — the account is still loading, or Cash has no credentials — the
 * dialog says so in words. A `$0.00` there would be a fabricated consequence
 * on the one dialog whose entire job is to state a true one.
 */
export function RiskLimitField({
  limit,
  equity,
  equityNote,
  pending = false,
  onCommit,
}: {
  limit: RiskLimit
  /** Account equity, used only to express a percentage ceiling in money.
   * **Null when the balance could not be read** — never a stand-in figure. */
  equity: number | null
  /** Why equity is null, in words, for the confirm. Ignored when equity is
   * known. */
  equityNote?: string
  /** A write is in flight. The button stays visible and goes quiet, so a
   * double-click cannot send the same raise twice. */
  pending?: boolean
  onCommit: (value: number) => void
}) {
  const [raw, setRaw] = useState(limit.value === null ? '' : String(limit.value))
  const [confirming, setConfirming] = useState(false)

  const parsed = raw.trim() === '' ? Number.NaN : Number(raw)
  // An unconfigured limit starts empty, and nobody has entered anything wrong.
  const untouched = limit.value === null && raw.trim() === ''
  const error = untouched ? null : validateRiskLimit(limit, parsed)
  const dirty = raw.trim() !== '' && parsed !== limit.value
  const canSave = dirty && error === null

  const governs = GOVERNS[limit.key] ?? 'this ceiling'

  const fieldId = `risk-${limit.key}`
  const errorId = `${fieldId}-error`
  const helpId = `${fieldId}-help`

  function save() {
    if (!canSave || pending) return
    if (isRaise(limit, parsed)) {
      setConfirming(true)
      return
    }
    onCommit(parsed)
  }

  return (
    <div className="border-b border-outline-variant py-4 last:border-0">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <label htmlFor={fieldId} className="text-body-md text-on-surface">
          {limit.label}
        </label>

        <div className="flex items-center gap-2">
          <div className="flex items-center gap-1">
            <input
              id={fieldId}
              type="number"
              inputMode="decimal"
              value={raw}
              min={limit.min}
              max={limit.max}
              step={limit.unit === 'count' ? 1 : 'any'}
              aria-describedby={error ? errorId : helpId}
              aria-invalid={error !== null}
              onChange={(e) => setRaw(e.target.value)}
              className={`w-24 rounded border bg-surface px-2 py-1 text-right text-data-md text-on-surface focus:border-primary ${
                error ? 'border-error' : 'border-outline'
              }`}
            />
            {limit.unit === '%' ? (
              <span className="text-body-md text-on-surface-variant">%</span>
            ) : null}
          </div>

          {/* Present only when there is something to save, so the row is a
              readout at rest rather than a form permanently asking to be
              submitted. */}
          {canSave ? (
            <button
              type="button"
              onClick={save}
              disabled={pending}
              className="rounded bg-primary px-3 py-1 text-label-md text-on-primary disabled:bg-neutral-container disabled:text-on-neutral-container"
            >
              {pending ? 'Saving…' : 'Save'}
            </button>
          ) : null}
        </div>
      </div>

      <p id={helpId} className="mt-1 max-w-prose text-caption text-on-surface-variant">
        {limit.help} Range {limit.min}–{limit.max}
        {limit.unit === '%' ? '%' : ''}.
        {limit.value === null ? (
          /* Stated, not filled in. An empty box with no sentence beside it
             reads as a value that failed to load. */
          <> No ceiling is currently configured for this limit.</>
        ) : null}
      </p>

      {error ? (
        <p id={errorId} role="alert" className="mt-1 text-caption text-error">
          {error}
        </p>
      ) : null}

      <ConfirmDialog
        open={confirming}
        title={`Raise ${limit.label.toLowerCase()}?`}
        consequence={
          limit.unit === '%' ? (
            <>
              Raising this from {limit.value}% to {parsed}%{' '}
              {equity === null ? (
                <>
                  raises {governs}. The dollar figure cannot be quoted:{' '}
                  {equityNote ?? 'this account’s equity could not be read.'} The percentage is the
                  whole of what is being approved here.
                </>
              ) : (
                <>
                  takes {governs} from{' '}
                  <span className="text-data-md text-on-surface">
                    {formatUsd(riskDollars(equity, limit.value ?? 0))}
                  </span>{' '}
                  to{' '}
                  <span className="text-data-md text-on-surface">
                    {formatUsd(riskDollars(equity, parsed))}
                  </span>{' '}
                  against current equity.
                </>
              )}{' '}
              The engine will permit larger losses from now on.
            </>
          ) : (
            <>
              Raising this from {limit.value} to {parsed} lets the engine hold {parsed} positions at
              once instead of {limit.value}. More positions open means more exposure and less cash
              in reserve.
            </>
          )
        }
        confirmLabel="Raise limit"
        onConfirm={() => {
          onCommit(parsed)
          setConfirming(false)
        }}
        onCancel={() => setConfirming(false)}
      />
    </div>
  )
}
