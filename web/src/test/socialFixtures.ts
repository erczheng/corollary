/**
 * Test builders for `GET /api/news/social` (Phase 3 step 9, U6). Test-only:
 * the app reads the route and keeps no social fixture of its own, because a
 * client-side velocity, share or ordering is the derivation S14 removed.
 *
 * The shapes are `corollary/api/schemas.py`'s, camelCased as served, and
 * every figure is one the server would send — velocities quantized to 0.01,
 * shares integers, `null` below 20 labelled — so a test that asserts a cell
 * asserts what the engine would put there.
 *
 * Two clocks, both real calendar weeks:
 * - **the weekday**: `asOf` Tue 2026-12-08, the overnight Tue 16:00 → Wed
 *   09:30 ET (17.5 h), read at Wed 11:00 ET while Wednesday's session is
 *   open (`WEDNESDAY_1100`);
 * - **the Monday**: `asOf` Fri 2026-12-11, the overnight Fri 16:00 → Mon
 *   09:30 ET (65.5 h) and in progress, read at Mon 08:10 ET
 *   (`MONDAY_0810`) — U5's mixed case.
 */
import type {
  SocialAttention,
  SocialBaseline,
  SocialOvernight,
  SocialRow,
  SocialToday,
  SocialWindow,
} from '../lib/types'

/** Wed 2026-12-09 11:00 ET. */
export const WEDNESDAY_1100 = new Date('2026-12-09T16:00:00Z')
/** Mon 2026-12-14 08:10 ET. */
export const MONDAY_0810 = new Date('2026-12-14T13:10:00Z')

const TUE_SESSION = { start: '2026-12-08T14:30:00Z', end: '2026-12-08T21:00:00Z' }
const FRI_SESSION = { start: '2026-12-11T14:30:00Z', end: '2026-12-11T21:00:00Z' }

/** Tue close → Wed open, ended: a weeknight. */
export const WEEKNIGHT: SocialOvernight = {
  start: '2026-12-08T21:00:00Z',
  end: '2026-12-09T14:30:00Z',
  hours: 17.5,
  afterSessionDate: '2026-12-08',
  inProgress: false,
}

/** Fri close → Mon open, in progress at 08:10: the weekend. */
export const WEEKEND: SocialOvernight = {
  start: '2026-12-11T21:00:00Z',
  end: '2026-12-14T14:30:00Z',
  hours: 65.5,
  afterSessionDate: '2026-12-11',
  inProgress: true,
}

/** A formed baseline: 30 complete, none lost. */
export function formed(perWindow: number): SocialBaseline {
  return { complete: 30, incomplete: 0, forming: false, perWindow }
}

/** A forming baseline: 12 of 30, 3 lost — *"baseline forming — 12 of 30 (3 incomplete)"*. */
export const FORMING: SocialBaseline = { complete: 12, incomplete: 3, forming: true, perWindow: null }

/** One row's session figures, complete with a velocity by default. */
export function sessionFigures(overrides: Partial<SocialWindow> = {}): SocialWindow {
  return {
    ...TUE_SESSION,
    unit: 'minute',
    length: 390,
    mentions: 780,
    bullish: 170,
    bearish: 70,
    labeled: 240,
    bullShare: 71,
    status: 'complete',
    incompleteReason: null,
    baseline: formed(323.65),
    velocity: 2.41,
    provisional: false,
    ...overrides,
  }
}

/** One row's overnight figures, complete with a velocity by default. */
export function overnightFigures(overrides: Partial<SocialWindow> = {}): SocialWindow {
  return {
    start: WEEKNIGHT.start,
    end: WEEKNIGHT.end,
    unit: 'hour',
    length: 17.5,
    mentions: 210,
    bullish: 60,
    bearish: 30,
    labeled: 90,
    bullShare: 67,
    status: 'complete',
    incompleteReason: null,
    baseline: formed(187.5),
    velocity: 1.12,
    provisional: false,
    ...overrides,
  }
}

export function todayFigures(overrides: Partial<SocialToday> = {}): SocialToday {
  return {
    date: '2026-12-09',
    mentions: 412,
    bullish: 90,
    bearish: 40,
    labeled: 130,
    countedThrough: '2026-12-09T15:58:00Z',
    status: 'counting',
    ...overrides,
  }
}

export function socialRow(ticker: string, overrides: Partial<SocialRow> = {}): SocialRow {
  return {
    ticker,
    reasons: ['markets'],
    unknownSymbol: false,
    session: sessionFigures(),
    overnight: overnightFigures(),
    today: todayFigures(),
    countedThrough: '2026-12-09T15:58:00Z',
    ...overrides,
  }
}

/** The weekday's rows, in the server's order: session velocity descending,
 * then forming, then none. Deliberately **not** alphabetical and not by
 * mentions — SPY has the most messages and sits below NVDA and ALAB — so a
 * client that re-sorted would visibly reorder them. */
export const WEEKDAY_ROWS: SocialRow[] = [
  socialRow('NVDA', { reasons: ['markets', 'position'] }),
  // Thin labels: 11 of 300, so the share is withheld (S8).
  socialRow('ALAB', {
    session: sessionFigures({
      mentions: 300,
      bullish: 8,
      bearish: 3,
      labeled: 11,
      bullShare: null,
      velocity: 1.84,
      baseline: formed(163.04),
    }),
    overnight: overnightFigures({ mentions: 40, labeled: 6, bullish: 4, bearish: 2, bullShare: null, velocity: 2.05 }),
  }),
  socialRow('SPY', {
    session: sessionFigures({
      mentions: 1650,
      bullish: 300,
      bearish: 240,
      labeled: 540,
      bullShare: 56,
      velocity: 0.97,
      baseline: formed(1701.03),
    }),
    overnight: overnightFigures({ mentions: 520, velocity: 0.88 }),
  }),
  socialRow('CRWV', {
    session: sessionFigures({ baseline: FORMING, velocity: null }),
    overnight: overnightFigures({ baseline: FORMING, velocity: null }),
  }),
]

/** The populated weekday panel. */
export function social(overrides: Partial<SocialAttention> = {}): SocialAttention {
  return {
    asOf: '2026-12-08',
    expectedAsOf: '2026-12-08',
    stale: false,
    staleNote: null,
    overnight: WEEKNIGHT,
    inSession: '2026-12-09',
    refusedUntil: null,
    baselineNeeds: 30,
    baselineWindow: 45,
    rows: WEEKDAY_ROWS,
    ...overrides,
  }
}

/** A first morning: every row forming in both windows. */
export function formingPanel(): SocialAttention {
  return social({
    rows: ['AAPL', 'HD', 'SPY'].map((t) =>
      socialRow(t, {
        session: sessionFigures({ baseline: FORMING, velocity: null }),
        overnight: overnightFigures({ baseline: FORMING, velocity: null }),
      }),
    ),
  })
}

/** U5's Monday mixed case at 08:10: HD caught up and provisional for the
 * 65.5-hour weekend, AAPL still draining with its front at Sat 09:58 ET. */
export function mondayMixed(): SocialAttention {
  const weekend = { start: WEEKEND.start, end: WEEKEND.end, length: 65.5 }
  return social({
    asOf: '2026-12-11',
    expectedAsOf: '2026-12-11',
    overnight: WEEKEND,
    inSession: null,
    rows: [
      socialRow('HD', {
        session: sessionFigures({ ...FRI_SESSION, mentions: 1, labeled: 0, bullish: 0, bearish: 0, bullShare: null, velocity: 1.25, baseline: formed(0.8) }),
        overnight: overnightFigures({
          ...weekend,
          mentions: 128,
          status: 'counting',
          provisional: true,
          velocity: 1.0,
        }),
        today: null,
        countedThrough: '2026-12-14T13:00:00Z',
      }),
      socialRow('AAPL', {
        session: sessionFigures({ ...FRI_SESSION, velocity: 1.05 }),
        overnight: overnightFigures({
          ...weekend,
          mentions: 3100,
          status: 'counting',
          provisional: false,
          velocity: null,
        }),
        today: null,
        countedThrough: '2026-12-12T14:58:00Z',
      }),
    ],
  })
}

/** HD's walk stalled; its front, the last usable answer, at 09:12 ET Wed. */
export function stalledPanel(): SocialAttention {
  const stalled = { status: 'incomplete' as const, incompleteReason: 'stalled' as const, velocity: null }
  return social({
    rows: [
      WEEKDAY_ROWS[0],
      socialRow('HD', {
        session: sessionFigures({ ...stalled, mentions: 0, labeled: 0, bullish: 0, bearish: 0, bullShare: null }),
        overnight: overnightFigures({ ...stalled }),
        countedThrough: '2026-12-09T14:12:00Z',
      }),
    ],
  })
}

/** A weekday morning drain: AAPL counted through 07:12 ET Wed, the
 * overnight ended at the open and AAPL has not reached it. */
export function drainingPanel(): SocialAttention {
  return social({
    rows: [
      WEEKDAY_ROWS[0],
      socialRow('AAPL', {
        overnight: overnightFigures({ status: 'counting', velocity: null }),
        countedThrough: '2026-12-09T12:12:00Z',
      }),
    ],
  })
}

/** S5: three refusals; counts resume by 16:05 ET Wed. */
export function refusedPanel(): SocialAttention {
  return social({ refusedUntil: '2026-12-09T21:05:00Z' })
}

/** S13: Tuesday is the newest complete session, Wednesday's is overdue. */
export function stalePanel(): SocialAttention {
  return social({
    expectedAsOf: '2026-12-09',
    stale: true,
    staleNote:
      "Social counts are complete through the Tue Dec 8 session; Wed Dec 9's closed more than 2 hours ago and is not complete for any symbol.",
  })
}

/** An empty store: every row present, nothing counted (U5's case). */
export function emptyPanel(): SocialAttention {
  const unstarted = overnightFigures({
    mentions: 0,
    bullish: 0,
    bearish: 0,
    labeled: 0,
    bullShare: null,
    status: 'incomplete',
    incompleteReason: 'started_late',
    baseline: { complete: 0, incomplete: 0, forming: true, perWindow: null },
    velocity: null,
  })
  return social({
    asOf: null,
    rows: ['AAPL', 'SPY'].map((t) =>
      socialRow(t, { session: null, overnight: unstarted, today: null, countedThrough: null }),
    ),
  })
}

/** Counting began before today's open: no session complete yet, today's
 * window `counting`, the walks at 10:58 ET. Pass `'incomplete'` for a first
 * start mid-session, when today began before the walk did (`started_late`)
 * and today's close completes nothing. */
export function nothingCompletePanel(
  today: SocialToday['status'] = 'counting',
): SocialAttention {
  const panel = emptyPanel()
  return {
    ...panel,
    rows: panel.rows.map((r) => ({
      ...r,
      today: todayFigures({ status: today }),
      countedThrough: '2026-12-09T15:58:00Z',
    })),
  }
}
