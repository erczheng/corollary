import { describe, it, expect } from 'vitest'
import { ACCOUNT_SNAPSHOTS, MARKET_TODAY, UNDERLYINGS } from './mockData'
import { type Position } from './types'
import { changeOf } from './quotes'
import {
  MULTI_LEG_NOTE,
  availableOrderTypes,
  breakevens,
  crossingPrice,
  daysToExpiry,
  estimate,
  exitTrigger,
  expiryUrgency,
  expiryWarningDte,
  orderWouldFill,
  DEFAULT_EXPIRY_WARNING_DTE,
  isMultiLeg,
  midPrice,
  openUnitValue,
  orderQuote,
  payoffAt,
  expiresTogether,
  payoffBounds,
  payoffCurve,
  resolvedSide,
  structureValue,
  validateExit,
  validateOrder,
  addedRisk,
  estimateOpen,
  occSymbol,
  openCrossingPrice,
  openRisk,
  validateOpenOrder,
} from './orders'

const PAPER = ACCOUNT_SNAPSHOTS.paper.positions
const CASH = ACCOUNT_SNAPSHOTS.cash.positions

const longCall = PAPER.find((p) => p.id === 'pos-1')!
const longPut = PAPER.find((p) => p.id === 'pos-2')!
const shortSpread = PAPER.find((p) => p.id === 'pos-3')!
const cashShortSpread = CASH.find((p) => p.id === 'cash-pos-2')!

/** Two shorts in the shape `GET /api/positions` really serves them, which is
 * signed: a short is a liability, so its basis, mark, bid and ask are all
 * negative (`corollary/api/schemas.py`, `Position.cost_basis`). The expected
 * figures below are worked out from the strikes and the credit by hand, never
 * from this module. */
const liveSpread: Position = {
  ...shortSpread,
  id: '6dd8ab48-a705-464d-a92c-2543caa63989',
  symbol: 'AMD',
  contract: '$470/$460 Put Credit Spread Jan 15',
  last: -4.16,
  underlying: 516.115,
  costBasis: -340,
  value: -416,
  quantity: 1,
  pnl: -76,
  pnlPct: -22.35,
  bid: -5.12,
  ask: -3.2,
  legs: [
    { symbol: 'AMD270115P00470000', strike: 470, right: 'put', side: 'short', ratio: 1 },
    { symbol: 'AMD270115P00460000', strike: 460, right: 'put', side: 'long', ratio: 1 },
  ],
}
const liveShortPut: Position = {
  ...liveSpread,
  id: 'NVDA261218P00230000',
  symbol: 'NVDA',
  contract: '$230 Put Dec 18',
  underlying: 217.82,
  costBasis: -1155,
  legs: [{ symbol: 'NVDA261218P00230000', strike: 230, right: 'put', side: 'short', ratio: 1 }],
}
const liveShortCall: Position = {
  ...liveShortPut,
  legs: [{ symbol: 'NVDA261218C00230000', strike: 230, right: 'call', side: 'short', ratio: 1 }],
}

const draft = (over: Partial<Parameters<typeof estimate>[1]> = {}) => ({
  mode: 'close' as const,
  quantity: 1,
  orderType: 'market' as const,
  limitPrice: null,
  stopPrice: null,
  timeInForce: 'day' as const,
  ...over,
})

describe('order types available', () => {
  it('offers all four on a single-leg position', () => {
    expect(isMultiLeg(longCall)).toBe(false)
    expect(availableOrderTypes(longCall)).toEqual(['market', 'limit', 'stop', 'stop_limit'])
  })

  it('offers limit alone on a multi-leg position', () => {
    expect(isMultiLeg(shortSpread)).toBe(true)
    expect(availableOrderTypes(shortSpread)).toEqual(['limit'])
  })

  it('rejects an order that asks for a type the position cannot take', () => {
    const errors = validateOrder(shortSpread, draft({ orderType: 'market' }))
    expect(errors).toContain(MULTI_LEG_NOTE)
  })
})

/** Adding to a short is a sell. A button reading "Buy" on the SPY credit
 * spread would name the opposite of the order it places. */
describe('resolved side', () => {
  it('closes a long by selling and a short by buying back', () => {
    expect(resolvedSide(longCall, 'close')).toBe('STC')
    expect(resolvedSide(shortSpread, 'close')).toBe('BTC')
  })

  it('adds to a long by buying to open and to a short by selling to open', () => {
    expect(resolvedSide(longCall, 'add')).toBe('BTO')
    expect(resolvedSide(shortSpread, 'add')).toBe('STO')
  })
})

describe('crossing the spread', () => {
  it('sells at the bid and buys at the ask', () => {
    expect(crossingPrice(longCall, 'close')).toBe(longCall.bid)
    expect(crossingPrice(longCall, 'add')).toBe(longCall.ask)
    // The SPY spread is quoted 0.55 / 0.60 as an order, which the position
    // carries as -0.60 / -0.55.
    expect(crossingPrice(shortSpread, 'close')).toBe(0.6)
    expect(crossingPrice(shortSpread, 'add')).toBe(0.55)
  })

  it('buys a live short back at the dearer side, not the cheaper one', () => {
    // Closing pays the short leg's ask: $5.12, not the $3.20 it could be
    // sold for.
    expect(orderQuote(liveSpread)).toEqual({ bid: 3.2, ask: 5.12, last: 4.16 })
    expect(crossingPrice(liveSpread, 'close')).toBe(5.12)
    expect(crossingPrice(liveSpread, 'add')).toBe(3.2)
  })

  it('leaves a long as the server quotes it', () => {
    expect(orderQuote(longCall)).toEqual({ bid: longCall.bid, ask: longCall.ask, last: longCall.last })
  })

  it('puts mid between the two', () => {
    expect(midPrice(longCall)).toBe(2.06)
  })
})

describe('estimate', () => {
  it('reports proceeds on a close of a long, priced at the bid', () => {
    const e = estimate(longCall, draft({ quantity: 2 }))
    expect(e.kind).toBe('proceeds')
    expect(e.pricePerContract).toBe(longCall.bid)
    expect(e.amount).toBe(longCall.bid * 2 * 100)
  })

  it('reports a cost on a close of a short, priced at the ask', () => {
    const e = estimate(shortSpread, draft({ quantity: 3, orderType: 'limit', limitPrice: null }))
    // A debit rendered under the word "proceeds" reads as money coming in.
    expect(e.kind).toBe('cost')
    expect(e.pricePerContract).toBe(0.6)
    expect(e.amount).toBe(180)
  })

  it('states what buying a live short back costs', () => {
    const e = estimate(liveSpread, draft({ orderType: 'limit' }))
    expect(e).toMatchObject({ kind: 'cost', pricePerContract: 5.12, amount: 512 })
  })

  it('calls it a cost when selling a spread would pay money out', () => {
    // Nearly worthless: the short leg is bid 0.02 and the long leg is offered
    // at 0.07, so adding pays 0.05 rather than taking it in.
    const spent = { ...liveSpread, last: -0.01, bid: -0.06, ask: 0.05 }
    const e = estimate(spent, draft({ mode: 'add', orderType: 'limit' }))
    expect(e).toMatchObject({ side: 'STO', kind: 'cost', pricePerContract: 0.05, amount: 5 })
  })

  it('uses the limit price where one applies, not the crossing price', () => {
    const e = estimate(longCall, draft({ quantity: 1, orderType: 'limit', limitPrice: 2.5 }))
    expect(e.pricePerContract).toBe(2.5)
    expect(e.amount).toBe(250)
  })

  it('falls back to the crossing price for a market or stop order', () => {
    const stop = estimate(longCall, draft({ orderType: 'stop', stopPrice: 1.5, limitPrice: 9.99 }))
    // A stop becomes a market order when it triggers; the limit field is
    // not in play, so an estimate built from it would be fiction.
    expect(stop.pricePerContract).toBe(longCall.bid)
  })
})

describe('order validation', () => {
  it('will not close more contracts than are held', () => {
    expect(validateOrder(longCall, draft({ quantity: 3 }))).toContainEqual(
      expect.stringContaining('cannot close more'),
    )
    expect(validateOrder(longCall, draft({ quantity: 2 }))).toEqual([])
  })

  it('allows adding beyond the held quantity, which is the point of adding', () => {
    expect(validateOrder(longCall, draft({ mode: 'add', quantity: 10 }))).toEqual([])
  })

  it('requires the prices the chosen type actually uses', () => {
    expect(validateOrder(longCall, draft({ orderType: 'limit' }))).toContainEqual(
      expect.stringContaining('Limit price is required'),
    )
    expect(validateOrder(longCall, draft({ orderType: 'stop' }))).toContainEqual(
      expect.stringContaining('Stop price is required'),
    )
    expect(
      validateOrder(longCall, draft({ orderType: 'stop_limit', limitPrice: 2, stopPrice: 2.1 })),
    ).toEqual([])
  })

  it('rejects a fractional or zero quantity', () => {
    expect(validateOrder(longCall, draft({ quantity: 0 })).length).toBeGreaterThan(0)
    expect(validateOrder(longCall, draft({ quantity: 1.5 })).length).toBeGreaterThan(0)
  })
})

/** Alpaca rejects an OCO whose stop is not a cent clear of its base price,
 * and the direction of "clear" inverts with the side of the exit. */
describe('exit validation', () => {
  it('accepts a sell-side exit with the stop a cent below both bases', () => {
    // longCall marks at 2.06.
    expect(
      validateExit(longCall, { takeProfit: 3.0, stopPrice: 1.5, stopLimitPrice: null, timeInForce: 'gtc' }),
    ).toEqual([])
  })

  it('rejects a sell-side stop that is not below the take-profit', () => {
    expect(
      validateExit(longCall, { takeProfit: 3.0, stopPrice: 3.0, stopLimitPrice: null, timeInForce: 'gtc' }),
    ).toContainEqual(expect.stringContaining('below the take-profit'))
  })

  it('rejects a sell-side stop at or above the current mark', () => {
    expect(
      validateExit(longCall, { takeProfit: 5.0, stopPrice: 2.06, stopLimitPrice: null, timeInForce: 'gtc' }),
    ).toContainEqual(expect.stringContaining('below the current mark'))
  })

  it('inverts the whole rule for a short, which exits by buying back', () => {
    // cashShortSpread marks at 0.49. Take profit is buying back cheaper;
    // the stop is buying back dearer, so it sits above.
    expect(
      validateExit(cashShortSpread, {
        takeProfit: 0.2,
        stopPrice: 1.1,
        stopLimitPrice: null,
        timeInForce: 'day',
      }),
    ).toEqual([])

    // The arrangement that is valid for a long is invalid here.
    expect(
      validateExit(cashShortSpread, {
        takeProfit: 1.1,
        stopPrice: 0.2,
        stopLimitPrice: null,
        timeInForce: 'day',
      }).length,
    ).toBeGreaterThan(0)
  })

  it('measures a live short against what it costs to buy back', () => {
    // The mark is 4.16 as an order. A stop at 1.00 would trigger at once.
    const exit = { takeProfit: 0.5, stopLimitPrice: null, timeInForce: 'gtc' as const }
    expect(validateExit(liveSpread, { ...exit, stopPrice: 1 })).toContainEqual(
      expect.stringContaining('above the current mark'),
    )
    expect(validateExit(liveSpread, { ...exit, stopPrice: 4.17 })).toEqual([])
  })

  it('keeps a stop-limit on the fillable side of its stop', () => {
    expect(
      validateExit(longCall, { takeProfit: 3.0, stopPrice: 1.5, stopLimitPrice: 1.9, timeInForce: 'gtc' }),
    ).toContainEqual(expect.stringContaining('at or below the stop price'))
    expect(
      validateExit(longCall, { takeProfit: 3.0, stopPrice: 1.5, stopLimitPrice: 1.4, timeInForce: 'gtc' }),
    ).toEqual([])
  })

  it('requires both prices', () => {
    const errors = validateExit(longCall, {
      takeProfit: null,
      stopPrice: null,
      stopLimitPrice: null,
      timeInForce: 'day',
    })
    expect(errors).toHaveLength(2)
  })
})

describe('expiresTogether', () => {
  const leg = (symbol: string): Position['legs'][number] => ({
    symbol, strike: 470, right: 'call', side: 'long', ratio: 1,
  })

  it('reads each leg’s own date, whatever its root', () => {
    expect(expiresTogether({ ...shortSpread, legs: [leg('AMD270115C00470000')] })).toBe(true)
    expect(
      expiresTogether({ ...shortSpread, legs: [leg('AMD270115C00470000'), leg('AMD1270115P00460000')] }),
    ).toBe(true)
    expect(
      expiresTogether({ ...shortSpread, legs: [leg('AMD270115C00470000'), leg('AMD270219C00470000')] }),
    ).toBe(false)
  })
})

describe('payoff at expiry', () => {
  it('caps a long call loss at the premium paid', () => {
    // 350 paid over 2 contracts. Far below the strike, the call expires
    // worthless and the loss is exactly what it cost.
    expect(payoffAt(longCall, 200)).toBe(-350)
  })

  it('runs a long call profit linearly above the strike', () => {
    // openUnitValue is 1.75; at 240 the call is worth 10.
    expect(openUnitValue(longCall)).toBe(1.75)
    expect(payoffAt(longCall, 240)).toBe((10 - 1.75) * 2 * 100)
  })

  it('caps a credit spread at the credit received and the width less credit', () => {
    // 0.70 credit on a $5-wide spread, 3 contracts.
    expect(openUnitValue(shortSpread)).toBe(-0.7)
    expect(payoffBounds(shortSpread)).toEqual({ maxProfit: 210, maxLoss: -1290 })
  })

  it('keeps the credit on a live spread as profit, not as a loss', () => {
    // 3.40 credit on a $10-wide spread: keep $340, risk $660, even at $466.60.
    expect(payoffAt(liveSpread, 500)).toBe(340)
    expect(payoffAt(liveSpread, 400)).toBe(-660)
    expect(payoffBounds(liveSpread)).toEqual({ maxProfit: 340, maxLoss: -660 })
    expect(breakevens(liveSpread)).toEqual([466.6])
  })

  it('takes a short put’s loss all the way to a worthless stock', () => {
    // (230 − 11.55) × 100, which is far outside the plotted window.
    expect(payoffBounds(liveShortPut)).toEqual({ maxProfit: 1155, maxLoss: -21845 })
  })

  it('states no limit where there is none', () => {
    // A short call loses without end, and a long one gains without end.
    expect(payoffBounds(liveShortCall)).toEqual({ maxProfit: 1155, maxLoss: null })
    expect(payoffBounds(longCall)).toEqual({ maxProfit: null, maxLoss: -350 })
  })

  it('counts the ratio when deciding whether the calls cover each other', () => {
    const [long] = longCall.legs
    const spread = (ratio: number): Position => ({
      ...longCall,
      legs: [long, { ...long, symbol: 'AAPL261017C00240000', strike: 240, side: 'short', ratio }],
    })
    // One for one is covered: 10 wide less 1.75, times 2 contracts.
    expect(payoffBounds(spread(1))).toEqual({ maxProfit: 1650, maxLoss: -350 })
    // One against two leaves a naked call above 240.
    expect(payoffBounds(spread(2))).toEqual({ maxProfit: 1650, maxLoss: null })
  })

  it('bounds a long put at the strike less the premium, with the stock at zero', () => {
    // 400 paid on one $240 put.
    expect(payoffBounds(longPut)).toEqual({ maxProfit: 23600, maxLoss: -400 })
  })

  it('subtracts a short leg rather than adding it', () => {
    // Both legs in the money: short 430 put owes 10, long 425 put is worth 5.
    expect(structureValue(shortSpread, 420)).toBe(-5)
    // Both worthless above the strikes.
    expect(structureValue(shortSpread, 440)).toBe(0)
  })

  it('finds the breakeven where the curve crosses zero', () => {
    // A credit spread breaks even at the short strike less the credit.
    const [be] = breakevens(shortSpread)
    expect(be).toBeGreaterThan(429)
    expect(be).toBeLessThan(429.5)
  })

  it('states each breakeven once, wherever it falls', () => {
    const call = (costBasis: number): Position => ({
      ...longCall,
      underlying: 47,
      quantity: 1,
      costBasis,
      legs: [{ ...longCall.legs[0], strike: 50 }],
    })
    expect(breakevens(call(380))).toEqual([53.8])
    // Past the right-hand edge of the plotted curve.
    expect(breakevens(call(605))).toEqual([56.05])
  })

  it('finds both breakevens of a straddle, and one that sits on a strike', () => {
    const [leg] = longCall.legs
    const straddle: Position = {
      ...longCall,
      quantity: 1,
      costBasis: 1000,
      legs: [
        { ...leg, strike: 100 },
        { ...leg, strike: 100, right: 'put' },
      ],
    }
    expect(breakevens(straddle)).toEqual([90, 110])
    // A $10-wide call spread sold for the full width breaks even at the long
    // strike and stays at zero above it.
    const fullWidth: Position = {
      ...longCall,
      direction: 'short',
      quantity: 1,
      costBasis: -1000,
      legs: [
        { ...leg, strike: 100, side: 'short' },
        { ...leg, strike: 110 },
      ],
    }
    expect(breakevens(fullWidth)).toEqual([110])
  })

  it('spans every strike and the current underlying', () => {
    const curve = payoffCurve(shortSpread)
    const lows = curve[0].underlying
    const highs = curve[curve.length - 1].underlying
    for (const leg of shortSpread.legs) {
      expect(leg.strike).toBeGreaterThan(lows)
      expect(leg.strike).toBeLessThan(highs)
    }
    expect(shortSpread.underlying).toBeGreaterThan(lows)
    expect(shortSpread.underlying).toBeLessThan(highs)
  })

  it('is direction-aware — a long put profits as the underlying falls', () => {
    expect(payoffAt(longPut, 200)).toBeGreaterThan(0)
    expect(payoffAt(longPut, 280)).toBeLessThan(0)
  })
})

describe('expiry', () => {
  it('counts calendar days in UTC on both sides', () => {
    expect(daysToExpiry('2026-08-14', '2026-08-07')).toBe(7)
    expect(daysToExpiry('2026-08-07', '2026-08-07')).toBe(0)
    // Past expiries go negative rather than clamping — an expired position
    // is a different state from one expiring today.
    expect(daysToExpiry('2026-08-01', '2026-08-07')).toBe(-6)
  })

  it('crosses a month boundary without drifting', () => {
    expect(daysToExpiry('2026-09-01', '2026-08-31')).toBe(1)
    expect(daysToExpiry('2026-10-17', '2026-08-07')).toBe(71)
  })

  it('uses the strategy’s own time stop as the warning threshold', () => {
    const managed = PAPER.find((p) => p.managedExit !== null)!
    // The point at which the engine would close it anyway is the number
    // that matters for that position.
    expect(expiryWarningDte(managed)).toBe(managed.managedExit!.timeStopDte)

    const detached = PAPER.find((p) => p.managedExit === null)!
    expect(expiryWarningDte(detached)).toBe(DEFAULT_EXPIRY_WARNING_DTE)
  })

  it('separates expired, expiring today, near and normal', () => {
    const p = PAPER[0]
    expect(expiryUrgency({ ...p, expiry: '2026-08-01' }, '2026-08-07')).toBe('expired')
    expect(expiryUrgency({ ...p, expiry: '2026-08-07' }, '2026-08-07')).toBe('today')
    expect(expiryUrgency({ ...p, expiry: '2026-08-08', managedExit: null }, '2026-08-07')).toBe('near')
    expect(expiryUrgency({ ...p, expiry: '2026-12-01', managedExit: null }, '2026-08-07')).toBe('normal')
  })

  it('agrees with the OCC symbol on every leg', () => {
    // OCC format: underlying + YYMMDD + C/P + strike. The expiry field and
    // the symbols have to say the same thing, or the countdown is
    // counting down to a different contract than the one being held.
    for (const p of [...PAPER, ...CASH]) {
      const yymmdd = p.expiry.slice(2).replace(/-/g, '')
      for (const leg of p.legs) {
        expect(leg.symbol).toContain(yymmdd)
        expect(leg.symbol.startsWith(p.symbol)).toBe(true)
      }
    }
  })

  it('keeps at least one position near expiry, so the state is reachable', () => {
    expect([...PAPER, ...CASH].some((p) => expiryUrgency(p, MARKET_TODAY) !== 'normal')).toBe(true)
  })
})

describe('orderWouldFill', () => {
  const sellLimit = { side: 'STC' as const, orderType: 'limit' as const, limitPrice: 3, stopPrice: null }
  const buyLimit = { side: 'BTC' as const, orderType: 'limit' as const, limitPrice: 3, stopPrice: null }
  const sellStop = { side: 'STC' as const, orderType: 'stop' as const, limitPrice: null, stopPrice: 2 }
  const buyStop = { side: 'BTC' as const, orderType: 'stop' as const, limitPrice: null, stopPrice: 4 }

  it('fills a sell limit at or above its price, never below', () => {
    expect(orderWouldFill(sellLimit, 3.5)).toBe(true)
    expect(orderWouldFill(sellLimit, 3)).toBe(true)
    expect(orderWouldFill(sellLimit, 2.99)).toBe(false)
  })

  it('fills a buy limit at or below its price, never above', () => {
    expect(orderWouldFill(buyLimit, 2.5)).toBe(true)
    expect(orderWouldFill(buyLimit, 3)).toBe(true)
    expect(orderWouldFill(buyLimit, 3.01)).toBe(false)
  })

  it('triggers a sell stop on the way down — it is protective', () => {
    expect(orderWouldFill(sellStop, 1.9)).toBe(true)
    expect(orderWouldFill(sellStop, 2.1)).toBe(false)
  })

  it('triggers a buy stop on the way up', () => {
    expect(orderWouldFill(buyStop, 4.1)).toBe(true)
    expect(orderWouldFill(buyStop, 3.9)).toBe(false)
  })
})

describe('exitTrigger', () => {
  const sellExit = { takeProfit: 3, stopPrice: 1.5, stopLimitPrice: null, timeInForce: 'gtc' as const, heldBy: 'broker' as const }
  const buyExit = { takeProfit: 0.2, stopPrice: 1.1, stopLimitPrice: null, timeInForce: 'day' as const, heldBy: 'broker' as const }

  it('takes profit on a long when the mark rises to it', () => {
    expect(exitTrigger(longCall, sellExit, 3.1)).toBe('take_profit')
    expect(exitTrigger(longCall, sellExit, 2)).toBeNull()
    expect(exitTrigger(longCall, sellExit, 1.4)).toBe('stop')
  })

  it('inverts entirely for a short, which exits by buying back', () => {
    // Cheaper is better when you owe it: take profit *below*, stop above.
    expect(exitTrigger(cashShortSpread, buyExit, 0.15)).toBe('take_profit')
    expect(exitTrigger(cashShortSpread, buyExit, 0.6)).toBeNull()
    expect(exitTrigger(cashShortSpread, buyExit, 1.2)).toBe('stop')
  })
})

describe('added risk is advisory', () => {
  const adding = (quantity: number, over: Parameters<typeof draft>[0] = {}) =>
    draft({ mode: 'add', quantity, ...over })

  it('scales with quantity against equity', () => {
    // 1.75 per unit × 2 contracts × 100 = 350, against 35,000 equity.
    // Bought at 1.00 and now 9.90 / 10.10: what is added costs today's ask.
    const moved = { ...longCall, quantity: 1, costBasis: 100, bid: 9.9, ask: 10.1, last: 10 }
    expect(addedRisk(moved, adding(1), 10_000)).toEqual({ kind: 'defined', pct: 10.1 })
    const limit = adding(2, { orderType: 'limit', limitPrice: 9.5 })
    expect(addedRisk(moved, limit, 10_000)).toEqual({ kind: 'defined', pct: 19 })
  })

  it('sizes a credit spread by its maximum loss, not by the credit', () => {
    // Opened for 3.40, and selling another now takes in 0.40: on a $10-wide
    // spread that leaves 9.60 to lose, $9,600 on ten.
    const decayed = { ...liveSpread, bid: -0.6, ask: -0.4, last: -0.5 }
    expect(addedRisk(decayed, adding(10), 100_000)).toEqual({ kind: 'defined', pct: 9.6 })
  })

  it('states no figure for an uncovered short, put or call', () => {
    expect(addedRisk(liveShortPut, adding(1), 100_000)).toEqual({ kind: 'undefined' })
    expect(addedRisk(liveShortCall, adding(1), 100_000)).toEqual({ kind: 'undefined' })
    const [short, long] = liveSpread.legs
    const twoAgainstOne = { ...liveSpread, legs: [{ ...short, ratio: 2 }, long] }
    expect(addedRisk(twoAgainstOne, adding(1), 100_000)).toEqual({ kind: 'undefined' })
  })

  it('states no figure where the legs expire on different dates', () => {
    const [short, long] = liveSpread.legs
    const diagonal = { ...liveSpread, legs: [short, { ...long, symbol: 'AMD270219P00460000' }] }
    expect(addedRisk(diagonal, adding(1), 100_000)).toEqual({ kind: 'mixed_expiries' })
  })

  it('has no share to state without a positive equity', () => {
    expect(addedRisk(longCall, adding(2), 0)).toEqual({ kind: 'defined', pct: null })
    expect(addedRisk(longCall, adding(2), null)).toEqual({ kind: 'defined', pct: null })
  })
})

describe('fixtures are internally consistent', () => {
  const all: Position[] = [...PAPER, ...CASH]

  it('marks every position inside its own spread', () => {
    // The assertion that would have caught `last` holding the underlying's
    // price while bid/ask held the contract's.
    for (const p of all) {
      expect(p.last).toBeGreaterThanOrEqual(p.bid)
      expect(p.last).toBeLessThanOrEqual(p.ask)
    }
  })

  it('derives value from the mark, quantity and multiplier', () => {
    for (const p of all) {
      expect(p.value).toBeCloseTo(p.last * p.quantity * 100, 2)
    }
  })

  it('derives P&L from value against basis, whichever the direction', () => {
    for (const p of all) {
      expect(p.pnl).toBeCloseTo(p.value - p.costBasis, 2)
    }
  })

  it('signs a short the way the server does', () => {
    // The server states every one of these as negative on a short. A fixture
    // that did not is how the arithmetic above agreed with its own tests and
    // was wrong about every live short.
    const shorts = all.filter((p) => p.direction === 'short')
    expect(shorts.length).toBeGreaterThan(0)
    for (const p of shorts) {
      for (const figure of [p.last, p.bid, p.ask, p.costBasis, p.value]) expect(figure).toBeLessThan(0)
      for (const point of p.valueHistory) expect(point.value).toBeLessThan(0)
    }
  })

  it('starts every value history at cost basis and ends it at current value', () => {
    for (const p of all) {
      expect(p.valueHistory[0].value).toBe(p.costBasis)
      expect(p.valueHistory[p.valueHistory.length - 1].value).toBe(p.value)
    }
  })

  it('agrees with the underlying quote every position names', () => {
    // Two positions can share an underlying — SPY backs a paper spread and
    // a cash put. If the quote lived on the position instead of being
    // keyed by symbol, the same stock could show two prices on one page.
    for (const p of all) {
      expect(UNDERLYINGS[p.symbol]).toBeDefined()
      expect(UNDERLYINGS[p.symbol].price).toBe(p.underlying)
    }
  })

  it('ends every underlying series at its current price', () => {
    for (const u of Object.values(UNDERLYINGS)) {
      expect(u.history[u.history.length - 1].value).toBe(u.price)
      // And measures the day from yesterday's close, not from the left
      // edge of a two-month chart.
      const previousClose = u.previousClose
      expect(previousClose).not.toBeNull()
      expect(previousClose).toBe(u.history[u.history.length - 2].value)
      expect(changeOf(u)).toBeCloseTo(u.price - (previousClose as number), 2)
    }
  })

  it('never puts a weekend on an underlying chart', () => {
    for (const u of Object.values(UNDERLYINGS)) {
      for (const p of u.history) {
        const day = new Date(`${p.date}T00:00:00Z`).getUTCDay()
        expect(day).not.toBe(0)
        expect(day).not.toBe(6)
      }
    }
  })

  it('covers both exit holders and both managed states', () => {
    expect(all.some((p) => p.attachedExit?.heldBy === 'broker')).toBe(true)
    expect(all.some((p) => p.attachedExit?.heldBy === 'corollary')).toBe(true)
    expect(all.some((p) => p.strategyId !== null)).toBe(true)
    expect(all.some((p) => p.strategyId === null)).toBe(true)
  })
})

describe('opening a position from the chain', () => {
  const quote = { bid: 4.9, ask: 5.1 }
  const draft = {
    side: 'BTO' as const,
    quantity: 2,
    orderType: 'market' as const,
    limitPrice: null,
    stopPrice: null,
    timeInForce: 'day' as const,
  }

  it('lifts the ask to buy and hits the bid to sell', () => {
    // The same trap `crossingPrice` documents for closing. Reversed, every
    // buy estimate is understated by the width of the spread.
    expect(openCrossingPrice(quote, 'BTO')).toBe(5.1)
    expect(openCrossingPrice(quote, 'STO')).toBe(4.9)
  })

  it('calls a buy a cost and a sell a credit, never both "proceeds"', () => {
    expect(estimateOpen(quote, draft)).toMatchObject({ kind: 'cost', amount: 1_020 })
    expect(estimateOpen(quote, { ...draft, side: 'STO' })).toMatchObject({
      kind: 'proceeds',
      amount: 980,
    })
  })

  it('fills a limit order at its own price rather than crossing', () => {
    const est = estimateOpen(quote, { ...draft, orderType: 'limit', limitPrice: 4.5 })
    expect(est.pricePerContract).toBe(4.5)
    expect(est.amount).toBe(900)
  })

  it('ignores a blank or zero limit and falls back to the crossing price', () => {
    // A limit of 0 is "not stated yet", not a free order.
    expect(estimateOpen(quote, { ...draft, orderType: 'limit', limitPrice: null }).pricePerContract).toBe(
      5.1,
    )
    expect(estimateOpen(quote, { ...draft, orderType: 'limit', limitPrice: 0 }).pricePerContract).toBe(5.1)
  })

  it('rejects a fractional or missing quantity and a limit order with no limit', () => {
    expect(validateOpenOrder({ ...draft, quantity: 1.5 })).toHaveLength(1)
    expect(validateOpenOrder({ ...draft, quantity: 0 })).toHaveLength(1)
    expect(validateOpenOrder({ ...draft, orderType: 'limit', limitPrice: null })).toHaveLength(1)
    expect(validateOpenOrder(draft)).toEqual([])
  })
})

describe('openRisk', () => {
  const quote = { bid: 4.9, ask: 5.1 }
  const draft = {
    side: 'BTO' as const,
    quantity: 2,
    orderType: 'market' as const,
    limitPrice: null,
    stopPrice: null,
    timeInForce: 'day' as const,
  }

  it('risks the premium paid on a long, and states it as a percent of equity', () => {
    // CLAUDE.md rule 4: for a long option, risk *is* the premium.
    expect(openRisk(quote, draft, 34_000)).toEqual({ kind: 'defined', amount: 1_020, pct: 3 })
  })

  it('refuses to quote a maximum loss on a short', () => {
    // A naked short is undefined risk, sized against a ±2σ stress loss the
    // engine computes. A confident wrong number under the word "risk" is
    // worse than an honest absence.
    expect(openRisk(quote, { ...draft, side: 'STO' }, 34_000)).toEqual({ kind: 'undefined' })
  })

  it('reports zero percent rather than dividing by an empty account', () => {
    expect(openRisk(quote, draft, 0)).toEqual({ kind: 'defined', amount: 1_020, pct: 0 })
  })
})

describe('occSymbol', () => {
  it('builds the OCC format the docs specify', () => {
    // From CLAUDE.md: AAPL241220C00150000 is the AAPL $150 call expiring
    // 20 Dec 2024.
    expect(occSymbol('AAPL', '2024-12-20', 'call', 150)).toBe('AAPL241220C00150000')
  })

  it('multiplies the strike by a thousand and pads to eight digits', () => {
    // The ×1000 and the pad are both load-bearing — $7.50 written as
    // 00000750 is a 75-cent strike.
    expect(occSymbol('SPY', '2026-08-21', 'put', 7.5)).toBe('SPY260821P00007500')
    expect(occSymbol('SPY', '2026-08-21', 'put', 430)).toBe('SPY260821P00430000')
    expect(occSymbol('COST', '2026-10-16', 'call', 884.19)).toBe('COST261016C00884190')
  })
})
