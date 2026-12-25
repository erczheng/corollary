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

/** The live socket, replaced for the run — and **this one is a suppression,
 * not a gap.**
 *
 * The two stubs above fill holes jsdom genuinely has. jsdom implements
 * `WebSocket` for real, so leaving it alone would mean every suite that
 * renders `<App />` — twelve of them, now that `useLiveSocket` mounts at the
 * shell — opening `ws://localhost/api/ws` against nothing, failing, and
 * arming a 500ms reconnect inside the run. The alternative the spec already
 * rejected is a `typeof WebSocket === 'undefined'` branch in the hook, which
 * would be production code shaped around the test environment.
 *
 * {@link RecordingWebSocket} records constructions instead of being inert, so
 * a test can assert the mount *happened* rather than passing vacuously on its
 * absence. `liveSocket.test.ts` is untouched by this either way: it drives
 * its own `SocketLike` through the `create` option and never reaches the
 * global. */
globalThis.WebSocket = RecordingWebSocket as unknown as typeof WebSocket

afterEach(cleanup)

/** Throw the app's socket away between tests.
 *
 * `useLiveSocket` deliberately registers **no** effect cleanup — the
 * socket's lifetime is the document's, not a component's, and StrictMode's
 * simulated remount must not churn the connection (the reasoning is written
 * out in the hook). That decision puts this line here rather than there:
 * unmounting in a test *is* throwing the app away, and without an explicit
 * stop the module singleton — and any reconnect timer it has armed — would
 * outlive the test that created it and be found by the next one.
 *
 * Independent of the `cleanup` above in either order: with no cleanup in the
 * hook, unmounting touches the socket not at all. */
afterEach(() => {
  stopLiveSocket()
  resetRecordedSockets()
})
