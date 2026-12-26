import { describe, it, expect } from 'vitest'
import { ACCOUNT_SNAPSHOTS, isOrderAction } from './mockData'
import { type AccountMode, type ActivityItem } from './types'
import { cashOutsideBuyingPower, cashTransfers, netTransfers } from './account'

const MODES: AccountMode[] = ['paper', 'cash']

describe('cashTransfers', () => {
  it.each(MODES)('keeps cash movements and drops orders (%s)', (mode) => {
    const transfers = cashTransfers(ACCOUNT_SNAPSHOTS[mode].activity)

    expect(transfers.length).toBeGreaterThan(0)
    for (const t of transfers) {
      expect(isOrderAction(t.action)).toBe(false)
      expect(t.amount).not.toBeNull()
    }
  })

  it('finds both a deposit and a withdrawal in the paper book', () => {
    const actions = cashTransfers(ACCOUNT_SNAPSHOTS.paper.activity).map((t) => t.action)
    expect(actions).toContain('DEPOSIT')
    expect(actions).toContain('WITHDRAWAL')
  })

  it('returns an empty array rather than throwing on an empty ledger', () => {
    expect(cashTransfers([])).toEqual([])
  })

  it('leaves the array it was given untouched', () => {
    const original = [...ACCOUNT_SNAPSHOTS.paper.activity]
    cashTransfers(ACCOUNT_SNAPSHOTS.paper.activity)
    expect(ACCOUNT_SNAPSHOTS.paper.activity).toEqual(original)
  })
})

describe('netTransfers', () => {
  it('nets withdrawals against deposits by sign', () => {
    const [deposit] = cashTransfers(ACCOUNT_SNAPSHOTS.paper.activity)

    expect(netTransfers([{ ...deposit, amount: 500 }, { ...deposit, amount: -200 }])).toBe(300)
  })

  it('nets to less than the deposits alone, since the paper book has a withdrawal', () => {
    const transfers = cashTransfers(ACCOUNT_SNAPSHOTS.paper.activity)
    const deposits = transfers
      .filter((t) => t.action === 'DEPOSIT')
      .reduce((sum, t) => sum + (t.amount ?? 0), 0)

    expect(netTransfers(transfers)).toBeLessThan(deposits)
  })

  it('counts only transfers that completed', () => {
    const [deposit] = cashTransfers(ACCOUNT_SNAPSHOTS.paper.activity)
    const of = (status: ActivityItem['status'], amount: number): ActivityItem => ({
      ...deposit,
      status,
      amount,
    })
    expect(
      netTransfers([of('filled', 100_000), of('canceled', 5_000), of('pending', 700), of('rejected', 30)]),
    ).toBe(100_000)
  })

  it('is zero for no transfers', () => {
    expect(netTransfers([])).toBe(0)
  })
})

describe('cashOutsideBuyingPower', () => {
  it('is cash minus buying power when cash exceeds it', () => {
    expect(cashOutsideBuyingPower(21_337.12, 18_100.55)).toBeCloseTo(3_236.57, 2)
  })

  it('is zero when buying power covers all the cash', () => {
    expect(cashOutsideBuyingPower(10_000, 10_000)).toBe(0)
  })

  it('is zero, not negative, when buying power exceeds cash (margin)', () => {
    expect(cashOutsideBuyingPower(10_000, 40_000)).toBe(0)
  })
})
