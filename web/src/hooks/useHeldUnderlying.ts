import { quoteSeries, windowForRange, type SeriesPoint } from '../lib/api'
import { useUnderlyings } from '../lib/queries'
import { changeOf, changePctOf } from '../lib/quotes'
import type { Position } from '../lib/types'

/** A quarter: this sits under a position with weeks left on it. The Markets
 * page is where a longer window is offered. */
const WINDOW = windowForRange('3M')

/** The stock behind a position: its price, its day and its recent closes, read
 * for an expanded position only.
 *
 * The price and the previous close come from one quote. Positions are read at
 * other times, and a price from one evening against a close from the next
 * morning is a day that never happened. Without a current quote the price is
 * `position.underlying`, and `previousClose` and the move are null: never a
 * zero, and never a fixture. */
export function useHeldUnderlying(position: Position) {
  const query = useUnderlyings([position.symbol], WINDOW)
  const quote = query.data?.find((q) => q.symbol === position.symbol) ?? null
  // `failureReason` covers the retry, `isError` the wait for the read after it.
  const outOfDate = query.isError || query.failureReason !== null
  const day =
    quote && !outOfDate
      ? { price: quote.price, previousClose: quote.previousClose }
      : { price: position.underlying, previousClose: null }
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
