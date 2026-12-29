// Adapted from olume-meet@b53e100 client/src/pages/RealtimePage.tsx.
// Reuse the recording buffer so a delayed handshake cannot drop the WebM header.
export function createLiveAudioSession(ws: WebSocket, chunks: Blob[], meetingId: string, cloudFormat?: string) {
  let started = false
  let sent = 0

  function flush() {
    if (ws.readyState !== ws.OPEN) return
    if (!started) {
      ws.send(JSON.stringify({ type: 'start', meetingId, format: cloudFormat }))
      started = true
    }
    // Sending Blobs directly preserves wire order, including the last dataavailable before stop.
    while (sent < chunks.length) {
      ws.send(chunks[sent])
      sent++
    }
  }

  function finish() {
    if (ws.readyState > ws.OPEN) return Promise.resolve()
    if (!cloudFormat) {
      if (ws.readyState === ws.OPEN) {
        try {
          flush()
          ws.send(JSON.stringify({ type: 'end' }))
        } catch { /* local audio is still uploaded */ }
      }
      return Promise.resolve()
    }

    // The cloud gateway persists its final transcript before session_closed. If capture
    // stopped while still connecting, include that handshake in the same 12 s deadline.
    return new Promise<void>(resolve => {
      const done = () => {
        clearTimeout(timeout)
        ws.removeEventListener('open', sendEnd)
        ws.removeEventListener('close', done)
        ws.removeEventListener('error', done)
        ws.removeEventListener('message', onMessage)
        resolve()
      }
      const sendEnd = () => {
        try {
          flush()
          ws.send(JSON.stringify({ type: 'end' }))
        } catch { done() }
      }
      const onMessage = (event: MessageEvent) => {
        if (typeof event.data !== 'string') return
        try {
          const { type } = JSON.parse(event.data)
          if (type === 'session_closed' || type === 'error') done()
        } catch { /* Ignore malformed events while waiting for the acknowledgment. */ }
      }
      const timeout = setTimeout(done, 12000)
      ws.addEventListener('close', done)
      ws.addEventListener('error', done)
      ws.addEventListener('message', onMessage)
      if (ws.readyState === ws.OPEN) sendEnd()
      else ws.addEventListener('open', sendEnd)
    })
  }

  return { ws, flush, finish }
}
