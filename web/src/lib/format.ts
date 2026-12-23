/** Formatting helpers shared by every page. P&L always carries an explicit
 * sign — color alone fails for colorblind users, screenshots, and
 * grayscale (DESIGN.md, "Color is never the only signal"). */

import type { CompositeSummary } from './types'

export function formatUsd(value: number, opts: { signed?: boolean } = {}): string {
  const sign = opts.signed ? (value > 0 ? '+' : value < 0 ? '−' : '') : ''
  const abs = Math.abs(value)
  return `${sign}$${abs.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
}

/** A dollar amount the server sent as a **decimal string** (`"41.200"`),
 * laid out the way `formatUsd` lays out a number — thousands grouped, at
 * least two decimals — by **string operations only**. It is displayed, never
 * computed with, and parsing it to a float to print it is the one step that
 * could change a digit. So `"1234.5"` reads `$1,234.50`, and a value with
 * more than two decimals keeps every one of them (`"41.200"` stays
 * `$41.200`, `"0.125"` is never rounded to `$0.13`). A leading `-` becomes
 * the typographic minus, ahead of the dollar sign, as `formatUsd` prints it.
 *
 * Anything that is not a plain decimal renders `—`, never a `$`: a `$` in a
 * mono price cell claims the text is a price, and `$4.12E+1` reads as $4.12
 * when the close is $41.20. The caller keeps the raw string reachable (a
 * `title`) so the odd value is still auditable. */
export function formatUsdDecimalString(value: string): string {
  const negative = value.startsWith('-')
  const body = negative ? value.slice(1) : value
  const sign = negative ? '−' : ''
  const match = /^(\d+)(?:\.(\d*))?$/.exec(body)
  if (match === null) return '—'
  const whole = match[1].replace(/\B(?=(\d{3})+(?!\d))/g, ',')
  const fraction = (match[2] ?? '').padEnd(2, '0')
  return `${sign}$${whole}.${fraction}`
}

export function formatPct(value: number, opts: { signed?: boolean } = {}): string {
  const sign = opts.signed ? (value > 0 ? '+' : value < 0 ? '−' : '') : ''
  const abs = Math.abs(value)
  return `${sign}${abs.toFixed(2)}%`
}

/** A percentage held as an **integer count of tenths** — `519` is "51.9%".
 *
 * For a figure whose rounding direction matters: the sentiment audit's
 * accuracy is truncated to tenths by `accuracyTenths` (in integers, so no
 * float moves it), and this only places the decimal point. `formatPct` would
 * round, and rounding 51.96% up to "52.0%" prints a passing figure beside a
 * source the engine just demoted for being below 52. Unsigned: an accuracy
 * has no direction. */
export function formatTenthsPct(tenths: number): string {
  const whole = Math.trunc(tenths / 10)
  const tenth = Math.abs(tenths % 10)
  return `${whole}.${tenth}%`
}

/** A signed plain number — no currency, no percent.
 *
 * For quantities measured in their own units, where a `$` would be wrong and
 * a `%` would be a different number: the VIX moves in points. Uses the same
 * U+2212 minus as the money and percent formatters, so a column of signed
 * values lines up whatever produced it. */
export function formatSignedNumber(value: number, fractionDigits = 2): string {
  const sign = value > 0 ? '+' : value < 0 ? '−' : ''
  return `${sign}${Math.abs(value).toFixed(fractionDigits)}`
}

export function formatCompactNumber(value: number): string {
  return new Intl.NumberFormat('en-US', { notation: 'compact', maximumFractionDigits: 1 }).format(value)
}

/** "spx_mean_reversion" -> "Spx Mean Reversion" — reads as a name rather
 * than a snake_case identifier. Doesn't drop any part of the name; a
 * shorter display would risk misrepresenting which strategy it is. */
export function formatStrategyName(name: string): string {
  return name
    .split('_')
    .map((w) => w.charAt(0).toUpperCase() + w.slice(1))
    .join(' ')
}

/** Text color for a signed value — bullish/bearish per DESIGN.md, never
 * error (a loss is not a system failure). */
export function signClass(value: number): string {
  if (value > 0) return 'text-bullish'
  if (value < 0) return 'text-bearish'
  return 'text-on-surface-variant'
}

export type ConfidenceTier = 'high' | 'medium' | 'low'

/** Confidence is the backtested hit rate for the setup class (PRD.md §6.3),
 * so these cuts reuse numbers this project already treats as meaningful
 * rather than inventing new ones: 65% is the win rate the promotion gate
 * requires for auto-approval (§5.3), and 50% is a coin flip. */
export function confidenceTier(confidence: number): ConfidenceTier {
  if (confidence >= 65) return 'high'
  if (confidence >= 50) return 'medium'
  return 'low'
}

/** Deliberately NOT bullish/bearish. A high-confidence *bearish* trade is
 * an ordinary thing here, and a green "71%" next to a put debit spread
 * would read as direction rather than conviction — the same category of
 * error as collapsing `bearish` into `error`. DESIGN.md already assigns
 * `primary` to "high-confidence indicators" and `caution` to "medium
 * confidence"; teal / terracotta / grey carry no directional meaning.
 *
 * These are container pairs, not bare tokens, because bare `neutral`
 * (#717879) is only 4.27:1 on `surface` — the muted-grey trap DESIGN.md
 * calls out under Accessibility. Every pair below clears 4.5:1 in both
 * themes (lowest is 4.55:1). */
export const CONFIDENCE_TIER_CLASS: Record<ConfidenceTier, string> = {
  high: 'bg-primary-container text-on-primary-container',
  medium: 'bg-caution-container text-on-caution-container',
  low: 'bg-neutral-container text-on-neutral-container',
}

const ET_TIME = new Intl.DateTimeFormat('en-US', {
  timeZone: 'America/New_York',
  hour: 'numeric',
  minute: '2-digit',
})

const ET_DATE_TIME = new Intl.DateTimeFormat('en-US', {
  timeZone: 'America/New_York',
  month: 'short',
  day: 'numeric',
  hour: 'numeric',
  minute: '2-digit',
})

const ET_DATE = new Intl.DateTimeFormat('en-US', {
  timeZone: 'America/New_York',
  month: 'short',
  day: 'numeric',
  year: 'numeric',
})

const ET_SESSION_DATE_TIME = new Intl.DateTimeFormat('en-US', {
  timeZone: 'America/New_York',
  weekday: 'short',
  month: 'short',
  day: 'numeric',
  year: 'numeric',
  hour: 'numeric',
  minute: '2-digit',
})

/** All timestamps are stored UTC, displayed in America/New_York — market
 * data is Eastern, never local. See CLAUDE.md conventions. */
export function formatTimeET(iso: string): string {
  return ET_TIME.format(new Date(iso))
}

export function formatDateTimeET(iso: string): string {
  return ET_DATE_TIME.format(new Date(iso))
}

export function formatDateET(iso: string): string {
  return ET_DATE.format(new Date(iso))
}

/** An instant with its weekday, its date, its year *and* its clock time —
 * "Fri, Sep 11, 2026, 3:55 PM".
 *
 * The long form exists for a chart whose x-axis no longer encodes elapsed
 * time. An intraday range spanning several sessions is drawn on an **ordinal**
 * axis so Friday 16:00 butts against Monday 09:30 with no overnight dead
 * space, and once the axis is a position rather than a clock the crosshair is
 * the only thing left that can answer "when was that spike". `formatTimeET`
 * cannot ("3:55 PM" on which of five days) and `formatDateTimeET` is short a
 * weekday, which is the part that makes a concatenated week readable.
 *
 * An **instant**, in ET like every other timestamp here — not a date-only
 * value. `IntradayPoint.at` is UTC, stamped at the interval's open, and
 * carries its own offset, so it goes straight to `new Date`. Compare
 * `formatSessionDay`, which takes a bare `YYYY-MM-DD` and must format in UTC
 * for the opposite reason. */
export function formatSessionDateTimeET(iso: string): string {
  return ET_SESSION_DATE_TIME.format(new Date(iso))
}

const EXPIRY = new Intl.DateTimeFormat('en-US', {
  timeZone: 'UTC',
  month: 'short',
  day: 'numeric',
})

/** A contract expiry is a calendar date, not an instant, so it is the one
 * thing here that is NOT rendered in America/New_York. A bare
 * 'YYYY-MM-DD' parses as UTC midnight, and ET is behind UTC, so
 * formatting it in ET renders the *previous day* — a Nov 21 expiry
 * displays as Nov 20. Verified; format date-only values in UTC.
 *
 * The year is omitted deliberately: a recommended contract is always
 * forward-dated, so "Jan 16" seen in August can only mean next January. */
export function formatExpiry(isoDate: string): string {
  return EXPIRY.format(new Date(`${isoDate}T00:00:00Z`))
}

const DATE_ONLY = new Intl.DateTimeFormat('en-US', {
  timeZone: 'UTC',
  month: 'short',
  day: 'numeric',
  year: 'numeric',
})

/** A calendar date with its year — chart axis dates, a series start date.
 * Same rule as formatExpiry and for the same reason: a bare 'YYYY-MM-DD'
 * parses as UTC midnight, so rendering it in ET shows the previous day.
 * Use this for any date-only value, not formatDateET, which is for
 * instants. */
export function formatDateOnly(isoDate: string): string {
  return DATE_ONLY.format(new Date(`${isoDate}T00:00:00Z`))
}

const SESSION_DAY = new Intl.DateTimeFormat('en-US', {
  timeZone: 'UTC',
  weekday: 'short',
  month: 'short',
  day: 'numeric',
})

/** A trading session's day, named — "Fri, Sep 11".
 *
 * Same UTC rule as formatDateOnly and formatExpiry, and for the same
 * reason: the argument is a bare 'YYYY-MM-DD', which is UTC midnight, so
 * rendering it in ET would name the *previous* day and label a Friday
 * session Thursday. An **instant** must be resolved to its market date
 * first (api.ts#latestSession) rather than handed straight to this.
 *
 * The weekday is the point of the format. "Which day was the last market
 * day" is a question about the weekend or the holiday sitting between then
 * and now, and "Fri" answers it without arithmetic. The year is omitted for
 * the same reason formatExpiry omits it — the newest point of a live chart
 * is always recent. */
export function formatSessionDay(isoDate: string): string {
  return SESSION_DAY.format(new Date(`${isoDate}T00:00:00Z`))
}

/** Today's calendar date in market time, as 'YYYY-MM-DD'.
 *
 * `en-CA` because it is the locale whose short date *is* ISO order; the
 * time zone is the point of the function. Every date-only comparison in the
 * app parses as UTC midnight, and this returns a string of exactly that
 * shape so it can be one side of that comparison.
 *
 * **Why not `new Date().toISOString().slice(0, 10)`** — that is today in
 * UTC, which after 20:00 ET is tomorrow. A DTE computed against it reads
 * one day short every evening, and "1 DTE" on a contract expiring tomorrow
 * is the kind of wrong that gets acted on.
 *
 * Fixtures use `MARKET_TODAY` instead, which is a fixed date so they do not
 * rot. Live positions use this: a real expiry is measured against the real
 * day, and `MARKET_TODAY` drifts a day further from it every morning. */
const MARKET_DAY = new Intl.DateTimeFormat('en-CA', {
  timeZone: 'America/New_York',
  year: 'numeric',
  month: '2-digit',
  day: '2-digit',
})

export function marketToday(now: Date = new Date()): string {
  return MARKET_DAY.format(now)
}

/** Grouped integer — share counts, contract volume, open interest. Not
 * compact: a chain is scanned for exact size, and "37.5K" loses the digit
 * that distinguishes a busy strike from a very busy one. */
export function formatInteger(value: number): string {
  return value.toLocaleString('en-US')
}

/** Market capitalisation, carried in billions.
 *
 * `null` is an ETF, which has no market capitalisation at all — it renders
 * an em dash rather than $0.00B, which would read as a fund worth nothing
 * and would sort below every real company. The unit is part of the value
 * here, so it is not left to the column header. */
export function formatMarketCap(dollars: number | null): string {
  // Dollars, as the wire carries them: the server scales Finnhub's millions
  // with an exact Decimal. This took billions while the column was a fixture,
  // and read a live $5.43T as "$5434790884.05T".
  if (dollars === null) return '—'
  if (dollars >= 1e12) return `$${(dollars / 1e12).toFixed(2)}T`
  if (dollars >= 1e9) return `$${(dollars / 1e9).toFixed(2)}B`
  if (dollars >= 1e6) return `$${(dollars / 1e6).toFixed(2)}M`
  return `$${dollars.toLocaleString('en-US')}`
}

/** The Markets table's market-cap cell: the figure, "ETF" for a fund, or
 * `null` for a company whose figure is unavailable (the cell renders that as
 * an unlabelled dash). `isFund` comes from the server's curated universe and
 * is never inferred from the null, which also means a vendor outage. */
export function formatMarketCapCell(dollars: number | null, isFund: boolean): string | null {
  if (dollars !== null) return formatMarketCap(dollars)
  return isFund ? 'ETF' : null
}

/** Implied volatility, stored as a decimal and read as a percentage. One
 * decimal place: the chain's smirk moves in tenths, and rounding to whole
 * points flattens adjacent strikes into a tie. */
export function formatIv(iv: number): string {
  return `${(iv * 100).toFixed(1)}%`
}

/** A reported figure the API serves as a **decimal string** — a calendar
 * estimate, prior or actual — with its unit.
 *
 * **Verbatim, never parsed.** The digits are the fact: `Number('1.2350')`
 * prints `1.235` and loses the precision the source reported, and a CPI
 * print of `3.10` is not the same statement as `3.1`. `%` attaches to the
 * number; any other unit follows it after a space ("227 K", "1.2 USD"). */
export function formatDecimalFigure(value: string, unit: string | null = null): string {
  if (unit === null || unit === '') return value
  if (unit === '%') return `${value}%`
  return `${value} ${unit}`
}

/** An IPO's offer range from two decimal strings, verbatim: "$14.00–$16.00",
 * one figure when the two match or only one is known, null when neither is. */
export function formatPriceRange(low: string | null, high: string | null): string | null {
  if (low !== null && high !== null) return low === high ? `$${low}` : `$${low}–$${high}`
  if (low !== null) return `from $${low}`
  if (high !== null) return `up to $${high}`
  return null
}

/** A server sentence, verbatim, ending in exactly one terminal mark: a full
 * stop is appended only when `text` does not already end a sentence.
 *
 * For text the page quotes and closes with a period of its own — an audit's
 * reason, a void reason. An engine reason that already ends in "." would
 * otherwise render "..". A terminal mark inside a closing bracket or quote
 * ("(see Q23a.)") counts as ending the sentence. Nothing else is touched:
 * not abbreviated, not trimmed, not re-cased. */
export function asSentence(text: string): string {
  return /[.!?…]["'”’)\]]*\s*$/.test(text) ? text : `${text}.`
}

/** The sentiment composite's head as printed — the one formatter News and
 * Research's Market Pulse both call (spec C10, U8 and U9).
 *
 * The number is the server's: one server function builds it for both
 * routes, and this only turns it into text, so "Pulse agrees with News to
 * the digit" holds as long as both pages go through here. No rounding and
 * no arithmetic — the composite is already an integer, and a second
 * derivation on the client is the disagreement C10 exists to prevent.
 *
 * `value` is an em dash when there is no composite: a blank or a 0 would
 * read as a figure. `count` is *"6 of 7 components"* whenever fewer than
 * all of them are averaged (parent decision 5: never renormalise silently),
 * and `null` when every component is in. */
export function formatComposite(summary: CompositeSummary): {
  value: string
  count: string | null
} {
  return {
    value: summary.composite === null ? '—' : String(summary.composite),
    count:
      summary.componentsAveraged < summary.componentsTotal
        ? `${summary.componentsAveraged} of ${summary.componentsTotal} components`
        : null,
  }
}

/** A social velocity as served — `2.41×` (step 9, S7).
 *
 * The server quantizes velocity to 0.01 in `Decimal` and serves it as a JSON
 * number; this only places it. Two places always, so a column of multiples
 * lines up and `2.40×` is not printed `2.4×` beside `2.41×`. Never derived
 * here: the client computes no velocity (S14). */
export function formatVelocity(velocity: number): string {
  return `${velocity.toFixed(2)}×`
}

const WINDOW_HOURS = new Intl.NumberFormat('en-US', {
  minimumFractionDigits: 0,
  maximumFractionDigits: 1,
})

/** An overnight window's length — `65.5 h`, `17.5 h`, `20.5 h` (S7).
 *
 * Every overnight is labelled with its length because a per-hour rate over
 * a 65.5-hour weekend and one over a 17.5-hour weeknight are different
 * claims. Windows run close to open on 30-minute bucket edges, so one
 * decimal is exact; a whole number drops the `.0`. */
export function formatWindowLength(hours: number): string {
  return `${WINDOW_HOURS.format(hours)} h`
}

const ET_CLOCK_24 = new Intl.DateTimeFormat('en-GB', {
  timeZone: 'America/New_York',
  hour: '2-digit',
  minute: '2-digit',
  hourCycle: 'h23',
})

const ET_WEEKDAY = new Intl.DateTimeFormat('en-US', {
  timeZone: 'America/New_York',
  weekday: 'short',
})

/** An instant as a 24-hour ET clock, named by weekday when it is not today
 * in ET: `09:12` this morning, `Sat 09:58` over the weekend.
 *
 * The social panel's fronts (*"counted through 07:12"*, *"through Sat
 * 09:58"*) and the server's Settings detail use this one shape, so the two
 * pages word the same walk the same way. Both sides of the "today" test are
 * ET calendar dates — `marketToday` — never local or UTC ones, which differ
 * from ET every evening. */
export function formatClockET(iso: string, now: Date = new Date()): string {
  const instant = new Date(iso)
  const clock = ET_CLOCK_24.format(instant)
  if (marketToday(instant) === marketToday(now)) return clock
  return `${ET_WEEKDAY.format(instant)} ${clock}`
}

/** A served whole-number percentage — `71%`. For figures the server already
 * rounded to an integer (the social bull share, S8), where `formatPct`'s two
 * places would print precision nobody computed. */
export function formatWholePct(value: number): string {
  return `${value}%`
}

const BASELINE_RATE = new Intl.NumberFormat('en-US', {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
})

/** A social baseline's mean per window (`baseline.perWindow`), at the 0.01
 * the server serves it to — `0.40`, `187.50`.
 *
 * Never rounded to an integer: a quiet name's 0.40 printed as "0" sits
 * beside a 5.00× velocity and the two read as a contradiction. Display
 * only — the velocity is the server's, not this divided into anything. */
export function formatBaselineRate(perWindow: number): string {
  return BASELINE_RATE.format(perWindow)
}

const PERIOD_MONTH = new Intl.DateTimeFormat('en-US', {
  timeZone: 'UTC',
  month: 'short',
  year: 'numeric',
})

const PERIOD_MONTH_ONLY = new Intl.DateTimeFormat('en-US', {
  timeZone: 'UTC',
  month: 'short',
})

function periodInstant(period: string): Date {
  return new Date(`${period}T00:00:00Z`)
}

/** An analyst-consensus period (`YYYY-MM-01`) as its month — `Dec 2026`.
 *
 * **In UTC**, for formatDateOnly's reason with a sharper edge: the period is
 * the first of the month, so the day ET rendering slips back to is the last
 * day of the *previous month*, and `2026-12-01` would print as Nov 2026 —
 * a whole month wrong (step 9 S12). */
export function formatPeriodMonth(period: string): string {
  return PERIOD_MONTH.format(periodInstant(period))
}

/** The served period range as words — `Dec 2026` when both ends are one
 * month, `Nov–Dec 2026` within a year, `Dec 2025–Jan 2026` across one.
 *
 * Both ends are the server's (`periodFrom`/`periodTo`, which already span
 * only the leaders in the bar); this only words them and computes no range
 * of its own (S14). UTC throughout, for formatPeriodMonth's reason. */
export function formatPeriodRange(from: string, to: string): string {
  if (from === to) return formatPeriodMonth(from)
  const start = periodInstant(from)
  const end = periodInstant(to)
  if (start.getUTCFullYear() === end.getUTCFullYear()) {
    return `${PERIOD_MONTH_ONLY.format(start)}–${formatPeriodMonth(to)}`
  }
  return `${formatPeriodMonth(from)}–${formatPeriodMonth(to)}`
}
