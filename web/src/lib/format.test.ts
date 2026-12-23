import { afterEach, beforeEach, describe, it, expect, vi } from 'vitest'
import {
  formatComposite,
  formatClockET,
  formatVelocity,
  formatWindowLength,
  formatWholePct,
  formatBaselineRate,
  asSentence,
  formatDateET,
  formatTenthsPct,
  formatDateOnly,
  formatExpiry,
  formatMarketCap,
  formatMarketCapCell,
  formatPeriodMonth,
  formatPeriodRange,
  formatSessionDateTimeET,
  formatSessionDay,
  formatSignedNumber,
  formatUsd,
  formatUsdDecimalString,
} from './format'

/** The server's decimal string, verbatim — a float round-trip would print
 * '41.200' as 41.2. */
describe('formatUsdDecimalString', () => {
  it('keeps every digit the server sent, trailing zeros included', () => {
    expect(formatUsdDecimalString('41.200')).toBe('$41.200')
    expect(formatUsdDecimalString('9.70')).toBe('$9.70')
  })

  it('puts a typographic minus ahead of the dollar sign', () => {
    expect(formatUsdDecimalString('-3.50')).toBe('−$3.50')
    expect(formatUsdDecimalString('-1234.5')).toBe('−$1,234.50')
  })

  /** Laid out as `formatUsd` lays out a number, without ever becoming one. */
  it('groups thousands and pads to two decimals, as formatUsd does', () => {
    expect(formatUsdDecimalString('1234.5')).toBe('$1,234.50')
    expect(formatUsdDecimalString('1234.5')).toBe(formatUsd(1234.5))
    expect(formatUsdDecimalString('1234567')).toBe('$1,234,567.00')
    expect(formatUsdDecimalString('999.9')).toBe('$999.90')
    expect(formatUsdDecimalString('0.5')).toBe('$0.50')
    expect(formatUsdDecimalString('12.')).toBe('$12.00')
  })

  /** More than two decimals is the server's precision, not noise: no rounding. */
  it('keeps digits past the second decimal rather than rounding them', () => {
    expect(formatUsdDecimalString('0.125')).toBe('$0.125')
    expect(formatUsdDecimalString('1234.5678')).toBe('$1,234.5678')
    // Past a float's precision: Number() would print 9007199254740993 as …992.
    expect(formatUsdDecimalString('9007199254740993.1')).toBe('$9,007,199,254,740,993.10')
  })

  it('renders an em dash, never a dollar sign, for anything not a plain decimal', () => {
    for (const odd of ['1e3', '4.12E+1', '', 'NaN', '--5', '-']) {
      expect(formatUsdDecimalString(odd)).toBe('—')
    }
  })
})

/** A bare 'YYYY-MM-DD' is a calendar date, not an instant. It parses as UTC
 * midnight, and ET is behind UTC, so rendering one in ET shows the previous
 * day. The chart's "Since ..." caption did exactly that: the series starts
 * 2025-08-08 and the caption read Aug 7, 2025. */
describe('formatDateOnly', () => {
  it('renders the calendar date it was given, not the day before', () => {
    expect(formatDateOnly('2025-08-08')).toBe('Aug 8, 2025')
  })

  it('is the fix for a real off-by-one — formatDateET on the same input is a day early', () => {
    expect(formatDateET('2025-08-08T00:00:00Z')).toBe('Aug 7, 2025')
    expect(formatDateOnly('2025-08-08')).toBe('Aug 8, 2025')
  })

  it('holds either side of a DST boundary', () => {
    // ET is UTC-5 in January and UTC-4 in July; both are behind UTC, so
    // both would slip a day under ET rendering.
    expect(formatDateOnly('2026-01-01')).toBe('Jan 1, 2026')
    expect(formatDateOnly('2026-07-01')).toBe('Jul 1, 2026')
  })

  it('holds across a year boundary, where the slip would change the year', () => {
    expect(formatDateOnly('2026-01-01')).toBe('Jan 1, 2026')
    expect(formatDateET('2026-01-01T00:00:00Z')).toBe('Dec 31, 2025')
  })

  it('agrees with formatExpiry, which drops only the year', () => {
    expect(formatDateOnly('2026-11-21')).toBe('Nov 21, 2026')
    expect(formatExpiry('2026-11-21')).toBe('Nov 21')
  })
})


describe('formatSignedNumber', () => {
  it('signs a rise and a fall, with no currency or percent', () => {
    expect(formatSignedNumber(0.45)).toBe('+0.45')
    expect(formatSignedNumber(-0.45)).toBe('−0.45')
  })

  /** The same U+2212 the money and percent formatters use, not a hyphen —
   * otherwise a column of signed values built from two helpers would not
   * line up. */
  it('uses the same minus sign as the other formatters', () => {
    expect(formatSignedNumber(-1).startsWith('−')).toBe(true)
    expect(formatSignedNumber(-1).startsWith('-')).toBe(false)
  })

  it('leaves zero unsigned', () => {
    expect(formatSignedNumber(0)).toBe('0.00')
  })

  it('takes a digit count', () => {
    expect(formatSignedNumber(-2.605, 1)).toBe('−2.6')
    expect(formatSignedNumber(3, 0)).toBe('+3')
  })
})

/** Names the session a chart is actually showing. Same UTC rule as
 * formatDateOnly — it takes a calendar date, and an instant has to be
 * resolved to its market day (api.ts#latestSession) before it gets here. */
describe('formatSessionDay', () => {
  it('names the weekday, which is the whole reason the label helps', () => {
    // "Fri" is what says the two days since were a weekend.
    expect(formatSessionDay('2026-09-11')).toBe('Fri, Sep 11')
  })

  it('does not slip to the previous day the way an ET render would', () => {
    // ET is behind UTC, so 2026-09-11 through an ET formatter is Sep 10 —
    // a Friday session labelled Thursday.
    expect(formatSessionDay('2026-09-11')).not.toContain('Thu')
    expect(formatSessionDay('2026-09-11')).not.toContain('Sep 10')
  })

  it('omits the year, which the newest point on a live chart never needs', () => {
    expect(formatSessionDay('2026-01-02')).toBe('Fri, Jan 2')
  })
})

/** The crosshair label for an intraday chart, which is drawn on an ordinal
 * axis: the sessions are concatenated, so x is a position and no longer
 * says when a point was. This is the only surface that can, so it carries
 * the weekday, the date, the year *and* the time.
 *
 * The opposite timestamp rule from `formatSessionDay` above, because the
 * input is the opposite kind of value: `IntradayPoint.at` is a UTC
 * **instant**, not a calendar date, and every instant in this terminal is
 * shown in America/New_York. */
describe('formatSessionDateTimeET', () => {
  it('carries the date and the time, not one or the other', () => {
    // 19:55Z is 3:55 PM ET on Friday the 11th — the last five-minute bar
    // of a regular session.
    const label = formatSessionDateTimeET('2026-09-11T19:55:00Z')
    expect(label).toContain('Fri, Sep 11, 2026')
    expect(label).toContain('3:55 PM')
  })

  it('renders in market time, so a late bar keeps its own day', () => {
    // 20:00Z is 4:00 PM ET on the 11th. The UTC day is already the 11th
    // here, but an evening instant is where the two part company: a bare
    // ET-less render of the next case would name the 12th.
    expect(formatSessionDateTimeET('2026-09-12T00:30:00Z')).toContain('Fri, Sep 11, 2026')
    expect(formatSessionDateTimeET('2026-09-12T00:30:00Z')).toContain('8:30 PM')
  })

  it('names the weekday, which is what makes a concatenated week readable', () => {
    // Monday 09:30 ET, the point that sits immediately right of Friday's
    // close on the ordinal axis. Without the weekday the two are
    // indistinguishable.
    expect(formatSessionDateTimeET('2026-09-14T13:30:00Z')).toContain('Mon, Sep 14, 2026')
    expect(formatSessionDateTimeET('2026-09-14T13:30:00Z')).toContain('9:30 AM')
  })
})

/** The wire carries market cap in **dollars** -- the server scales Finnhub's
 * millions with an exact Decimal. Read as billions, NVDA's $5.43T printed as
 * "$5434790884.05T". These are the live values that exposed it. */
describe('formatMarketCap', () => {
  it('formats a dollar figure in trillions', () => {
    expect(formatMarketCap(5_434_790_884_052)).toBe('$5.43T')
    expect(formatMarketCap(4_918_530_438_281)).toBe('$4.92T')
  })

  it('formats billions and millions', () => {
    expect(formatMarketCap(23_285_494_048)).toBe('$23.29B')
    expect(formatMarketCap(850_000_000)).toBe('$850.00M')
  })

  it('renders a fund as an em dash, never $0', () => {
    expect(formatMarketCap(null)).toBe('—')
  })
})

/** The Markets cell. "ETF" only where the server says the symbol is a fund:
 * a company's null is a vendor outage or a symbol not fetched yet, and
 * labelling it "ETF" would pass NVDA off as a fund. */
describe('formatMarketCapCell', () => {
  it('labels a fund with no market cap "ETF"', () => {
    expect(formatMarketCapCell(null, true)).toBe('ETF')
  })

  it('leaves a company with no market cap unlabelled (null)', () => {
    expect(formatMarketCapCell(null, false)).toBeNull()
  })

  it('prints a figure whenever there is one', () => {
    expect(formatMarketCapCell(5_434_790_884_052, false)).toBe('$5.43T')
    expect(formatMarketCapCell(5_434_790_884_052, true)).toBe('$5.43T')
  })
})

describe('formatTenthsPct', () => {
  /** Only places the decimal point: the truncation happened upstream, in
   * integers, so nothing here can round 51.96% up to a passing 52.0%. */
  it('places the decimal point of an integer count of tenths', () => {
    expect(formatTenthsPct(519)).toBe('51.9%')
    expect(formatTenthsPct(660)).toBe('66.0%')
    expect(formatTenthsPct(1000)).toBe('100.0%')
    expect(formatTenthsPct(0)).toBe('0.0%')
    expect(formatTenthsPct(7)).toBe('0.7%')
  })
})

/** A quoted server sentence ends in exactly one terminal mark. */
describe('asSentence', () => {
  it('appends a full stop to a reason that has none', () => {
    expect(
      asSentence(
        'graded under the reference rule the owner replaced on 2026-10-22, before that change merged (Q23a, 2026-11-09)',
      ),
    ).toBe(
      'graded under the reference rule the owner replaced on 2026-10-22, before that change merged (Q23a, 2026-11-09).',
    )
    expect(asSentence('below 52% in 1h')).toBe('below 52% in 1h.')
  })

  it('never doubles a terminal mark the server already wrote', () => {
    expect(asSentence('graded a partial week.')).toBe('graded a partial week.')
    expect(asSentence('was this right?')).toBe('was this right?')
    expect(asSentence('see the note (Q23a.)')).toBe('see the note (Q23a.)')
    expect(asSentence('cut short…')).toBe('cut short…')
  })

  it('leaves the text itself verbatim', () => {
    expect(asSentence('Mixed Case, kept (Q6)')).toBe('Mixed Case, kept (Q6).')
  })
})

/** Spec C10: the one formatter News and Pulse print the composite through,
 * so the two agree to the digit. It formats; it never computes. */
describe('formatComposite', () => {
  it('prints the served integer as it is, with no count when all seven are in', () => {
    expect(
      formatComposite({ asOf: '2026-12-11', composite: 58, componentsAveraged: 7, componentsTotal: 7 }),
    ).toEqual({ value: '58', count: null })
  })

  /** Parent decision 5: "N of 7" whenever fewer than all are averaged. */
  it('says how many components it averages when that is fewer than all', () => {
    expect(
      formatComposite({ asOf: '2026-12-11', composite: 61, componentsAveraged: 6, componentsTotal: 7 }),
    ).toEqual({ value: '61', count: '6 of 7 components' })
  })

  /** A blank or a 0 would read as a figure. */
  it('prints a dash, never a 0, when there is no composite', () => {
    expect(
      formatComposite({ asOf: null, composite: null, componentsAveraged: 0, componentsTotal: 7 }),
    ).toEqual({ value: '—', count: '0 of 7 components' })
  })

  it('prints the extremes of the scale', () => {
    const at = (composite: number) =>
      formatComposite({ asOf: '2026-12-11', composite, componentsAveraged: 7, componentsTotal: 7 })
        .value
    expect(at(0)).toBe('0')
    expect(at(100)).toBe('100')
  })
})

describe('formatVelocity', () => {
  it('prints the served multiple to two places with a times sign', () => {
    expect(formatVelocity(2.41)).toBe('2.41×')
    expect(formatVelocity(2.4)).toBe('2.40×')
    expect(formatVelocity(0.5)).toBe('0.50×')
    expect(formatVelocity(1)).toBe('1.00×')
  })
})

describe('formatWindowLength', () => {
  it('labels an overnight by its hours, one decimal when there is one', () => {
    expect(formatWindowLength(65.5)).toBe('65.5 h')
    expect(formatWindowLength(17.5)).toBe('17.5 h')
    expect(formatWindowLength(66)).toBe('66 h')
  })
})

describe('formatClockET', () => {
  const MONDAY_0810 = new Date('2026-12-14T13:10:00Z')

  it('prints a clock alone when the instant is today in ET', () => {
    expect(formatClockET('2026-12-14T12:12:00Z', MONDAY_0810)).toBe('07:12')
  })

  it('names the weekday for any other ET day', () => {
    expect(formatClockET('2026-12-12T14:58:00Z', MONDAY_0810)).toBe('Sat 09:58')
  })

  /** 01:30Z Tuesday is 20:30 Monday in New York: still today in ET. */
  it('decides "today" in ET, not UTC', () => {
    const mondayEvening = new Date('2026-12-15T02:00:00Z')
    expect(formatClockET('2026-12-15T01:30:00Z', mondayEvening)).toBe('20:30')
    expect(formatClockET('2026-12-14T14:30:00Z', mondayEvening)).toBe('09:30')
  })
})

describe('formatWholePct', () => {
  it('prints a served integer share with no invented decimals', () => {
    expect(formatWholePct(71)).toBe('71%')
    expect(formatWholePct(0)).toBe('0%')
  })
})

/** The baseline's per-window mean, served to 0.01 on purpose: a quiet
 * name's 0.40 rounded to "0" would sit beside a 5.00× velocity. */
describe('formatBaselineRate', () => {
  it('keeps the served hundredths, grouped', () => {
    expect(formatBaselineRate(0.4)).toBe('0.40')
    expect(formatBaselineRate(187.5)).toBe('187.50')
    expect(formatBaselineRate(1701.03)).toBe('1,701.03')
  })
})

/** Step 9 S12: a consensus period is `YYYY-MM-01`, the first of its month,
 * so the ET slip formatDateOnly guards against lands in the *previous month*.
 * Run under a New York process `TZ`, the zone the terminal is used in, so a
 * formatter that fell back to local time would fail here rather than pass
 * on a UTC CI box. */
describe('formatPeriodMonth and formatPeriodRange', () => {
  beforeEach(() => {
    vi.stubEnv('TZ', 'America/New_York')
  })

  afterEach(() => {
    vi.unstubAllEnvs()
  })

  it('prints 2026-12-01 as Dec 2026 under a New York TZ', () => {
    // The zone took: local time has 2026-12-01T00:00Z in November.
    expect(new Date('2026-12-01T00:00:00Z').getMonth()).toBe(10)
    expect(formatPeriodMonth('2026-12-01')).toBe('Dec 2026')
  })

  it('holds across the year boundary, where the slip would change the year', () => {
    expect(formatPeriodMonth('2026-01-01')).toBe('Jan 2026')
  })

  it('is one month when both ends are the same', () => {
    expect(formatPeriodRange('2026-12-01', '2026-12-01')).toBe('Dec 2026')
  })

  it('names the year once within a year', () => {
    expect(formatPeriodRange('2026-11-01', '2026-12-01')).toBe('Nov–Dec 2026')
  })

  it('names both years across one', () => {
    expect(formatPeriodRange('2025-12-01', '2026-01-01')).toBe('Dec 2025–Jan 2026')
  })
})
