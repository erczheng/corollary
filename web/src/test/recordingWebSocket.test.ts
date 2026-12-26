import { describe, it, expect } from 'vitest'
import { RecordingWebSocket, recordedSockets } from './recordingWebSocket'

const URL = 'ws://127.0.0.1:5173/api/ws'
const HINT = '{"type":"markets_visible","symbols":["NVDA"]}'

/** The stub throws rather than absorbing a `send` the app could not have made:
 * `readyState` stays at `CONNECTING` until a test drives it, so "nothing was
 * sent" would otherwise pass without proving anything. */
describe('the recording WebSocket', () => {
  it('is the socket the run sees, and records every construction', () => {
    const socket = new WebSocket(URL)

    // `setup.ts` installs it globally, which is what keeps every suite
    // rendering `<App />` from opening a real connection and arming a
    // reconnect timer inside the run.
    expect(socket).toBeInstanceOf(RecordingWebSocket)
    expect(recordedSockets()).toHaveLength(1)
    expect(recordedSockets()[0].url).toBe(URL)
  })

  it('refuses to report frames on a socket nobody opened', () => {
    const socket = new RecordingWebSocket(URL)

    // The vacuous pass, turned into a failure that names its own cause.
    expect(() => socket.sent).toThrow(/never driven open/)

    socket.driveOpen()
    expect(socket.sent).toEqual([])
  })

  it('records a frame on an open socket, and refuses one the browser would have', () => {
    const socket = new RecordingWebSocket(URL)

    // A real WebSocket throws InvalidStateError from CONNECTING. Recording
    // the frame instead would report a message as sent that the browser
    // would never have put on the wire.
    expect(() => socket.send(HINT)).toThrow(/readyState 0/)

    socket.driveOpen()
    socket.send(HINT)
    expect(socket.sent).toEqual([HINT])

    // A real WebSocket discards silently from CLOSED, which is exactly the
    // mask this file exists to avoid, so it is loud here too — and the
    // frame is still not recorded.
    socket.close()
    expect(() => socket.send(HINT)).toThrow(/readyState 3/)
    expect(socket.sent).toEqual([HINT])
  })
})
