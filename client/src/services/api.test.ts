import { afterEach, expect, it, vi } from 'vitest'
import api, { buildRealtimeWsUrl, meetingApi } from './api'

afterEach(() => vi.unstubAllGlobals())

async function rejectExpiredRequest(pathname: string, nextToken = 'expired') {
  let token = 'expired'
  const removeItem = vi.fn()
  const location = { pathname, href: pathname }
  vi.stubGlobal('window', { location })
  vi.stubGlobal('localStorage', { getItem: () => token, removeItem })
  await expect(api.get('/meetings/m_1/detail', {
    adapter: async config => {
      token = nextToken
      throw { config, response: { status: 401 } }
    },
  })).rejects.toMatchObject({ response: { status: 401 } })
  return { removeItem, location }
}

it.each(['/transcript', '/transcript/', '/Transcript'])('keeps a recording open on 401 at %s', async path => {
  const { removeItem, location } = await rejectExpiredRequest(path)
  expect(removeItem).toHaveBeenCalledWith('token')
  expect(location.href).toBe(path)
})

it('redirects other pages on token expiry', async () => {
  const { location } = await rejectExpiredRequest('/meetings')
  expect(location.href).toBe('/login')
})

it('does not clear a newer login when a stale request returns 401', async () => {
  const { removeItem, location } = await rejectExpiredRequest('/meetings', 'new-login')
  expect(removeItem).not.toHaveBeenCalled()
  expect(location.href).toBe('/meetings')
})

it.each(['uuid', undefined])('binds capture requests to recording %s and supports legacy meetings', async recordingId => {
  vi.stubGlobal('window', { location: { protocol: 'https:', host: 'example.test' } })
  vi.stubGlobal('localStorage', { getItem: () => 'token' })
  const url = new URL(buildRealtimeWsUrl('m_1', 'token', recordingId))
  expect(url.searchParams.get('token')).toBe('token')
  expect(url.searchParams.get('recordingId')).toBe(recordingId || null)
  const adapter = api.defaults.adapter
  const payloads: unknown[] = []
  api.defaults.adapter = async config => {
    payloads.push(JSON.parse(config.data))
    return { data: {}, status: 200, statusText: 'OK', headers: {}, config }
  }
  try {
    await meetingApi.startRecording('m_1', recordingId)
    await meetingApi.recordingHeartbeat('m_1', recordingId)
    await meetingApi.end('m_1', recordingId)
    expect(payloads).toEqual(Array(3).fill(recordingId ? { recordingId } : {}))
  } finally {
    api.defaults.adapter = adapter
  }
})
