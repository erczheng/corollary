import { useEffect } from 'react'
import { startLiveSocket } from '../lib/liveSocket'

/** Mount the app's one connection to `/api/ws`.
 *
 * ## Mounted once, at the shell
 *
 * `AppShell` in `App.tsx`, beside `useMarketPoll` — the established shape
 * here for a side effect whose lifetime is the app's. **Never per page.**
 * The socket is a module singleton for the same reason `useMarketPoll`'s
 * interval is: one connection per browser is an app-wide invariant that no
 * component can hold. A second mount would be a second connection and two
 * viewport hints taking turns overwriting each other, and the server drops
 * a hint with the connection that sent it.
 *
 * ## No cleanup, deliberately
 *
 * The effect returns nothing, and that is a decision rather than an
 * omission.
 *
 * Ask what unmounting `AppShell` *means*. In the terminal it means the
 * React root is being torn down, which happens on page unload and nowhere
 * else — and the browser closes the socket itself there. The only time the
 * cleanup would actually run against a live app is React's StrictMode
 * double-invoke in development: effect, cleanup, effect. With no cleanup
 * that sequence is start → nothing → start, and the second `start()` is a
 * no-op (`if (!this.stopped) return`) against the same instance, so
 * development gets exactly one connection.
 *
 * `return stopLiveSocket` was the other defensible answer and is rejected
 * for what StrictMode does to it. `stopLiveSocket()` closes the socket
 * **and nulls the singleton**, so the second effect builds a *fresh*
 * `LiveSocket`: development opens, closes and reopens on every startup,
 * against a server that has to process the close and the new upgrade in
 * whatever order they arrive, and the new instance has forgotten the last
 * viewport hint — the one piece of state the reconnect path exists to
 * replay. A connection cycled once per boot is also exactly the kind of
 * noise that makes a reconnect log unreadable on the morning it matters.
 *
 * Engine state and notifications stay on their poll — a socket open must
 * never invalidate them, because a refetch triggered by a reconnect is a
 * reconnect reading as a resume. A halt does not stop the socket, because
 * it prices what is held (rule 7). For rule 9 and for what is not on this
 * socket, see `liveSocket.ts`. */
export function useLiveSocket(): void {
  useEffect(() => {
    startLiveSocket()
  }, [])
}
