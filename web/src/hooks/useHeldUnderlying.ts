import { quoteSeries, windowForRange, type SeriesPoint } from '../lib/api'
import { useUnderlyings } from '../lib/queries'
import { changeOf, changePctOf } from '../lib/quotes'
import type { Position } from '../lib/types'

/** A quarter: this sits under a position with weeks left on it. The Markets
 * page is where a longer window is offered. */
const WINDOW = windowForRange('3M')

/** The stock behind a position: its price, its day and its recent closes.
 *
 * The price is `position.underlying`, the server's own figure and the one the
 * payoff curve is drawn against, so it needs no second request and stands
 * when the history fails. The previous close and the closes are read here, for
 * an expanded position only. `previousClose` and the move are null while
 * nobody has measured them: never a zero, and never a fixture. They are null
 * after a failed refresh too, because the price beside them may have moved on
 * a session since. */
export function useHeldUnderlying(position: Position) {
  const query = useUnderlyings([position.symbol], WINDOW)
  const quote = query.data?.find((q) => q.symbol === position.symbol) ?? null
  const refreshFailed = query.failureReason !== null
  const day = {
    price: position.underlying,
    previousClose: refreshFailed ? null : (quote?.previousClose ?? null),
  }
  const closes: SeriesPoint[] = quote ? quoteSeries(quote).points : []

  return {
    ...day,
    change: changeOf(day),
    changePct: changePctOf(day),
    closes,
    isPending: query.isPending,
    // A failed refresh keeps the closes it already had.
    error: query.data === undefined ? query.error : null,
  }
}
