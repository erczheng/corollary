import { afterEach } from 'vitest'
import { cleanup } from '@testing-library/react'
import '@testing-library/jest-dom/vitest'
import { stopLiveSocket } from '../lib/liveSocket'
import { RecordingWebSocket, resetRecordedSockets } from './recordingWebSocket'

/** jsdom implements no layout, so it ships no `scrollIntoView` at all — the
 * property is simply absent and calling it throws.
 *
 * Stubbed here rather than guarded at the call site: the Research chat scrolling
 * its transcript into view is correct behaviour, and adding `?.()` in the
 * component would be shaping production code around a gap in the test
 * environment. Anything that genuinely depends on scroll position has to be
 * checked in a real browser regardless. */
Element.prototype.scrollIntoView = () => {}

/** jsdom ships no `IntersectionObserver` for the same reason, and Markets
 * constructs one on mount. This one never reports a row, because there is no
 * layout to report on; `Markets.test.tsx` installs a driveable one for the
 * tests that are about the viewport. */
globalThis.IntersectionObserver = class implements IntersectionObserver {
  readonly root = null
  readonly rootMargin = '0px'
  readonly scrollMargin = '0px'
  readonly thresholds = [0]
  observe() {}
  unobserve() {}
  disconnect() {}
  takeRecords() {
    return []
  }
}

/** The live socket, replaced for the run — a suppression, not a gap.
 * jsdom implements `WebSocket` for real, so this suppresses a real connection
 * to `ws://localhost/api/ws`; see `RecordingWebSocket`. */
globalThis.WebSocket = RecordingWebSocket as unknown as typeof WebSocket

afterEach(cleanup)

/** Throw the app's socket away between tests.
 * `useLiveSocket` registers no effect cleanup, so the module singleton and any
 * armed reconnect timer must be stopped here; see `useLiveSocket`. */
afterEach(() => {
  stopLiveSocket()
  resetRecordedSockets()
})
