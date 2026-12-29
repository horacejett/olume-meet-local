import { afterEach, describe, expect, it, vi } from 'vitest'
import { createLiveAudioSession } from './liveAudioSession'

class TestSocket extends EventTarget {
  readonly OPEN = 1
  readyState = 0
  sent: (string | Blob)[] = []
  send = (value: string | Blob) => { this.sent.push(value) }

  open() {
    this.readyState = this.OPEN
    this.dispatchEvent(new Event('open'))
  }

  message(type: string) {
    this.dispatchEvent(new MessageEvent('message', { data: JSON.stringify({ type }) }))
  }
}

function setup(cloud = true) {
  const ws = new TestSocket()
  const chunks: Blob[] = []
  const session = createLiveAudioSession(ws as unknown as WebSocket, chunks, 'm_1', cloud ? 'webm' : undefined)
  return { ws, chunks, session }
}

const start = JSON.stringify({ type: 'start', meetingId: 'm_1', format: 'webm' })
const end = JSON.stringify({ type: 'end' })

afterEach(() => vi.useRealTimers())

describe('live audio transport', () => {
  it('sends the cached header once, in order with the final dataavailable, then waits for acknowledgment', async () => {
    const { ws, chunks, session } = setup()
    chunks.push(new Blob(['header']))
    session.flush()
    expect(ws.sent).toHaveLength(0)
    ws.open()
    session.flush()
    chunks.push(new Blob(['middle']))
    session.flush()
    chunks.push(new Blob(['tail']))
    const saved = vi.fn()
    const finished = session.finish().then(saved)
    expect(ws.sent).toEqual([start, ...chunks, end])
    ws.message('final_transcript')
    await Promise.resolve()
    expect(saved).not.toHaveBeenCalled()
    ws.message('session_closed')
    await finished
    expect(saved).toHaveBeenCalledOnce()
  })

  it('keeps the initial chunk when stopping before connection', async () => {
    const { ws, chunks, session } = setup()
    chunks.push(new Blob(['short meeting']))
    const finished = session.finish()
    expect(ws.sent).toHaveLength(0)
    ws.open()
    expect(ws.sent).toEqual([start, ...chunks, end])
    ws.message('session_closed')
    await finished
  })

  it.each(['error', 'close', 'server error'])('does not stall on %s', async event => {
    const { ws, session } = setup()
    ws.open()
    const finished = session.finish()
    if (event === 'server error') ws.message('error')
    else ws.dispatchEvent(new Event(event))
    await finished
  })

  it('caps the cloud shutdown delay and removes pending callbacks', async () => {
    vi.useFakeTimers()
    const { ws, session } = setup()
    const saved = vi.fn()
    const finished = session.finish().then(saved)
    await vi.advanceTimersByTimeAsync(11999)
    expect(saved).not.toHaveBeenCalled()
    await vi.advanceTimersByTimeAsync(1)
    await finished
    ws.open()
    expect(ws.sent).toHaveLength(0)
    expect(saved).toHaveBeenCalledOnce()
  })

  it('does not wait for a cloud acknowledgment in local mode', async () => {
    const { ws, session, chunks } = setup(false)
    ws.open()
    chunks.push(new Blob(['local']))
    await session.finish()
    expect(ws.sent).toEqual([JSON.stringify({ type: 'start', meetingId: 'm_1' }), ...chunks, end])
  })
})
