import { isOrderAction } from './mockData'
import { type ActivityItem } from './types'

/** The Account page's arithmetic, as pure functions with no React in them —
 * the arrangement `orders.ts` and `markets.ts` already use.
 *
 * PRD.md §8.6 is emphatic that **Alpaca is the source of truth and Corollary
 * keeps no ledger**, and nothing here contradicts that: these functions
 * derive figures from what the broker reported, they do not maintain a
 * parallel book.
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
