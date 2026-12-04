import { afterEach, describe, expect, it, vi } from 'vitest'

import { openChangeStream } from './changeStream'
import { getDataVersion } from './dataVersion'

/** A fake `/changes` response whose body the test writes to and ends. */
function fakeStream() {
  let controller!: ReadableStreamDefaultController<Uint8Array>
  const body = new ReadableStream<Uint8Array>({
    start(c) {
      controller = c
    },
  })
  const encoder = new TextEncoder()
  return {
    response: new Response(body, {
      status: 200,
      headers: { 'Content-Type': 'text/event-stream' },
    }),
    send: (text: string) => controller.enqueue(encoder.encode(text)),
    drop: () => controller.close(),
  }
}

/** Stub the global fetch with one answer per connection attempt. */
function stubFetch(...answers: Array<Response | Error>) {
  const fetchMock = vi.fn(async (_url: string, _init?: RequestInit) => {
    const answer = answers.shift()
    // Past the scripted answers: a connection that stays pending.
    if (answer === undefined) return new Promise<Response>(() => {})
    if (answer instanceof Error) throw answer
    return answer
  })
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

const RETRY = { retryDelayMs: 1, maxRetryDelayMs: 1 }

let close: (() => void) | null = null

afterEach(() => {
  close?.()
  close = null
  vi.unstubAllGlobals()
})

describe('the change stream (issue #159)', () => {
  it('reads /changes with the bearer token', async () => {
    const fetchMock = stubFetch(fakeStream().response)

    close = openChangeStream('tok', RETRY)

    await vi.waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1))
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('/api/changes')
    const headers = (init ?? {}).headers as Record<string, string>
    expect(headers.Authorization).toBe('Bearer tok')
  })

  it('bumps the cache clock once per changed event, and not when it connects', async () => {
    const stream = fakeStream()
    stubFetch(stream.response)
    const before = getDataVersion()

    close = openChangeStream('tok', RETRY)
    stream.send(': connected\n\n')
    await new Promise((resolve) => setTimeout(resolve, 10))
    expect(getDataVersion()).toBe(before)

    stream.send('event: changed\ndata:\n\n')
    await vi.waitFor(() => expect(getDataVersion()).toBe(before + 1))

    stream.send('event: changed\ndata:\n\nevent: changed\ndata:\n\n')
    await vi.waitFor(() => expect(getDataVersion()).toBe(before + 3))
  })

  it('ignores keep-alive comments and reads an event split across chunks', async () => {
    const stream = fakeStream()
    stubFetch(stream.response)
    const before = getDataVersion()

    close = openChangeStream('tok', RETRY)
    stream.send(': keep-alive\n\n')
    stream.send('event: cha')
    stream.send('nged\r\ndata:\r\n')
    await new Promise((resolve) => setTimeout(resolve, 10))
    expect(getDataVersion()).toBe(before)

    stream.send('\r\n')
    await vi.waitFor(() => expect(getDataVersion()).toBe(before + 1))
  })

  it('reconnects after a drop and bumps once on reconnect', async () => {
    const first = fakeStream()
    const second = fakeStream()
    const fetchMock = stubFetch(first.response, second.response)
    const before = getDataVersion()

    close = openChangeStream('tok', RETRY)
    await vi.waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1))
    first.drop()

    // Whatever happened while the stream was down was missed: one re-read.
    await vi.waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2))
    await vi.waitFor(() => expect(getDataVersion()).toBe(before + 1))

    second.send('event: changed\ndata:\n\n')
    await vi.waitFor(() => expect(getDataVersion()).toBe(before + 2))
  })

  it('keeps trying while the server is unreachable and bumps once when it is back', async () => {
    const back = fakeStream()
    const fetchMock = stubFetch(
      new TypeError('Failed to fetch'),
      new Response(null, { status: 502 }),
      back.response,
    )
    const before = getDataVersion()

    close = openChangeStream('tok', RETRY)

    await vi.waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(3))
    await vi.waitFor(() => expect(getDataVersion()).toBe(before + 1))
  })

  it('gives up when the token is refused', async () => {
    const fetchMock = stubFetch(new Response(null, { status: 401 }), fakeStream().response)
    const before = getDataVersion()

    close = openChangeStream('tok', RETRY)

    await new Promise((resolve) => setTimeout(resolve, 30))
    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect(getDataVersion()).toBe(before)
  })

  it('closing aborts the request and stops reconnecting and bumping', async () => {
    const stream = fakeStream()
    const fetchMock = stubFetch(stream.response, fakeStream().response)
    const before = getDataVersion()

    close = openChangeStream('tok', RETRY)
    await vi.waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1))
    const signal = fetchMock.mock.calls[0][1]?.signal as AbortSignal
    close()

    expect(signal.aborted).toBe(true)
    stream.send('event: changed\ndata:\n\n')
    stream.drop()
    await new Promise((resolve) => setTimeout(resolve, 30))
    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect(getDataVersion()).toBe(before)
  })
})
