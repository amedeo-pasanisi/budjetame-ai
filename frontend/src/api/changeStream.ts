/** The live signal (issue #159, ADR-0040): one stream per open app that
 * says "something changed" when another Account made or cut a Contact link
 * with this one, or touched one of its Drafts. The event carries nothing: it bumps the
 * same cache clock a local write bumps (ADR-0022), and every mounted tab
 * re-fetches its own data as usual. It is not a notification — nothing is
 * shown, and a closed app learns nothing until it is opened.
 *
 * The one sanctioned exception to "nothing but `request()` touches
 * `fetch`": the stream is Server-Sent Events, but the browser's
 * `EventSource` cannot send the bearer header every request authenticates
 * with, and `request()` would bump the clock and expects a body that ends.
 * So the stream is read here with `fetch` and a reader.
 *
 * A dropped stream reconnects on its own, backing off, and bumps the clock
 * once when it is back: whatever happened meanwhile was missed, so one
 * re-read covers it. The first connection does not bump — the app has
 * only just loaded.
 */

import { bumpDataVersion } from './dataVersion'

const CHANGES_URL = '/api/changes'

export type ChangeStreamOptions = {
  /** The wait before the first reconnection attempt; it doubles on each
   * failed attempt, up to `maxRetryDelayMs`. */
  retryDelayMs?: number
  maxRetryDelayMs?: number
}

/** Open the stream for the signed-in Account and keep it open. Returns the
 * function that closes it for good (sign out). */
export function openChangeStream(token: string, options: ChangeStreamOptions = {}): () => void {
  const firstDelay = options.retryDelayMs ?? 1000
  const maxDelay = options.maxRetryDelayMs ?? 30000
  const abort = new AbortController()
  let closed = false
  let wake: (() => void) | null = null

  const pause = (ms: number) =>
    new Promise<void>((resolve) => {
      const timer = setTimeout(resolve, ms)
      wake = () => {
        clearTimeout(timer)
        resolve()
      }
    })

  const run = async () => {
    let dropped = false
    let delay = firstDelay
    while (!closed) {
      try {
        const response = await fetch(CHANGES_URL, {
          headers: { Authorization: `Bearer ${token}`, Accept: 'text/event-stream' },
          signal: abort.signal,
        })
        // A refused token will not get better by asking again: the next
        // ordinary request signs the app out.
        if (response.status === 401 || response.status === 403) return
        if (response.ok && response.body !== null) {
          if (dropped && !closed) bumpDataVersion()
          dropped = false
          delay = firstDelay
          await readEvents(response.body, () => {
            if (!closed) bumpDataVersion()
          })
        }
      } catch {
        // Offline, a proxy timeout, a restart: all the same — try again.
      }
      if (closed) return
      dropped = true
      await pause(delay)
      delay = Math.min(delay * 2, maxDelay)
    }
  }
  void run()

  return () => {
    closed = true
    abort.abort()
    wake?.()
  }
}

/** Read a Server-Sent Events body to its end, calling `onChanged` for each
 * `changed` event. Comment lines (the keep-alives) and anything else are
 * ignored; an event counts once its blank line has arrived. */
async function readEvents(
  body: ReadableStream<Uint8Array>,
  onChanged: () => void,
): Promise<void> {
  const reader = body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  for (;;) {
    const { done, value } = await reader.read()
    if (done) return
    buffer = (buffer + decoder.decode(value, { stream: true })).replace(/\r\n/g, '\n')
    let end = buffer.indexOf('\n\n')
    while (end !== -1) {
      const block = buffer.slice(0, end)
      buffer = buffer.slice(end + 2)
      if (block.split('\n').some((line) => /^event:\s*changed\s*$/.test(line))) onChanged()
      end = buffer.indexOf('\n\n')
    }
  }
}
