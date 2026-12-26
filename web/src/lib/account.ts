import { isOrderAction } from './mockData'
import { type ActivityItem, type Position } from './types'

/** The Account page's arithmetic, as pure functions with no React in them —
 * the arrangement `orders.ts` and `markets.ts` already use.
 *
 * PRD.md §8.6 is emphatic that **Alpaca is the source of truth and Corollary
 * keeps no ledger**, and nothing here contradicts that: these functions
 * derive figures from what the broker reported, they do not maintain a
 * parallel book. `totalEquity` is a sum of two numbers Alpaca gave us, not a
 * running balance Corollary updates.
 */

/** Cash movements only — deposits and withdrawals, never orders.
 *
 * Filters through `isOrderAction` rather than testing the action strings
 * here, so there is one place that knows a deposit is not a trade. The
 * Dashboard's executions feed makes the same distinction from the other
 * side.
 *
 * Takes the activity of **one** account. There is no merged-book version on
 * purpose: a transfer belongs to the account it landed in, and listing
 * paper's alongside cash's would misstate where real money went. */
export function cashTransfers(activity: ActivityItem[]): ActivityItem[] {
  return activity.filter((item) => !isOrderAction(item.action))
}

/** Deposits net of withdrawals, counting only the ones that completed: a
 * canceled or pending transfer keeps its amount and has moved nothing.
 *
 * `amount` is already signed — positive in, negative out — so this is a plain
 * sum. Re-deriving the sign from the action would be a second source of
 * truth about which way the money went. */
export function netTransfers(transfers: ActivityItem[]): number {
  return transfers
    .filter((t) => t.status === 'filled')
    .reduce((sum, t) => sum + (t.amount ?? 0), 0)
}

/** Market value of everything held.
 *
 * **Phase 2 note.** The Account page no longer calls this: `GET /api/account`
 * publishes `netPositionValue` (long + short) and the broker's own `equity`,
 * and where the server has a figure the page reads it rather than deriving a
 * second one — two derivations that disagreed would have no way to say which
 * is right. This and `totalEquity` stay for `Settings.tsx`, which still sizes
 * risk ceilings against fixture equity and is a later step's migration. Any
 * new caller wanting *the* equity figure wants `useAccount()`.
 *
 * Sums `Position.value`, which is the **contract's** price × quantity × 100 —
 * not the underlying's. The two live in different fields for exactly this
 * reason, and summing `underlying` here would quote a number roughly fifty
 * times too large with no obvious sign that anything was wrong. */
export function positionsValue(positions: Position[]): number {
  return positions.reduce((sum, p) => sum + p.value, 0)
}

/** Cash plus the market value of open positions.
 *
 * `cash` is the account's **total** cash whatever its settlement state, so
 * this figure can include money that is not yet spendable. That is the right
 * choice for an equity number — the proceeds are yours either way — and the
 * page points at buying power for what can actually be deployed, since
 * Alpaca reports that figure but never its composition.
 *
 * Ticks with the position stream, since `Position.value` is re-marked on
 * every tick. That is why the page skeletons this line until the first price
 * arrives instead of briefly showing cost basis as though it were equity. */
export function totalEquity(cash: number, positions: Position[]): number {
  return cash + positionsValue(positions)
}

/** Cash the broker does not count in buying power: `cash − buyingPower`,
 * floored at zero.
 *
 * **States the gap, never a reason.** Alpaca reports buying power without
 * reporting what it holds back — unsettled proceeds, open-order holds, or
 * something else — so the Cash confirm says how much and stops there. A
 * negative difference (buying power above cash, as on a margin account) is
 * not a gap in the cash and reports as zero, which the caller reads as
 * "nothing to state". */
export function cashOutsideBuyingPower(cash: number, buyingPower: number): number {
  return Math.max(0, cash - buyingPower)
}
