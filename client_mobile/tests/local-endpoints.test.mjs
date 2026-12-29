import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import test from 'node:test'
import vm from 'node:vm'

const requestSource = (await readFile(new URL('../src/utils/request.js', import.meta.url), 'utf8'))
  .replace(/^import .*$/m, '')
  .replace(/^export /gm, '')

function endpoints(api = '', ws = '') {
  const storage = new Map()
  const context = {
    __APP_API_BASE__: api,
    __APP_WS_BASE__: ws,
    uni: {
      getStorageSync: (key) => storage.get(key),
      setStorageSync: (key, value) => storage.set(key, value),
      removeStorageSync: (key) => storage.delete(key),
    },
  }
  vm.runInNewContext(requestSource, context)
  return context
}

test('default HTTP and websocket endpoints use the local server from .env.example', async () => {
  const example = await readFile(new URL('../.env.example', import.meta.url), 'utf8')
  const local = endpoints()
  assert.equal(local.getBaseUrl(), 'http://127.0.0.1:9527')
  assert.ok(example.includes('VITE_API_BASE=' + local.getBaseUrl()))
  assert.equal(local.getWsBaseUrl(), 'ws://127.0.0.1:9527')
  assert.equal(local.buildRealtimeWsUrl('m_1'), 'ws://127.0.0.1:9527/ws/meetings/m_1/realtime?token=')
  assert.equal(endpoints(' ', ' ').getWsBaseUrl(), local.getWsBaseUrl())
})

test('explicit API and websocket overrides remain usable, bound box takes priority', () => {
  const custom = endpoints('https://api.example.test/', 'wss://stream.example.test/')
  assert.equal(custom.getBaseUrl(), 'https://api.example.test')
  assert.equal(custom.getWsBaseUrl(), 'wss://stream.example.test')
  custom.setRuntimeBaseUrl('https://box.example.test/')
  assert.equal(custom.getBaseUrl(), 'https://box.example.test')
  assert.equal(custom.getWsBaseUrl(), 'wss://box.example.test')
  custom.clearRuntimeBaseUrl()
  assert.equal(custom.getWsBaseUrl(), 'wss://stream.example.test')
  assert.equal(endpoints('https://api.example.test/').getWsBaseUrl(), 'wss://api.example.test')
})

test('recording UUID accompanies the socket, leases, resume, multipart file and end request', async () => {
  const local = endpoints()
  assert.equal(local.buildRealtimeWsUrl('m_1', 'session/1'), 'ws://127.0.0.1:9527/ws/meetings/m_1/realtime?token=&recordingId=session%2F1')
  const source = (await readFile(new URL('../src/api/meeting.js', import.meta.url), 'utf8'))
    .replace(/^import [\s\S]*? from '[^']+'\n/gm, '')
    .replace(/^export /gm, '')
  const requests = []
  const ctx = {
    isAuthenticated: () => true,
    post: (url, body) => requests.push([url, { ...body }]),
    uploadFile: (url, path, field, body) => requests.push([url, { ...body }, field, path]),
  }
  vm.runInNewContext(source, ctx)
  await ctx.startRecording('m_1', 'r1')
  await ctx.recordingHeartbeat('m_1', 'r1')
  await ctx.resumeMeeting('m_1', 'r1', 1234)
  await ctx.uploadRealtimeAudio('m_1', 'local', 2, 'a.ogg', 'r1')
  await ctx.endMeeting('m_1', 'r1')
  await ctx.endMeeting('m_1')
  assert.deepEqual(requests, [
    ['/api/meetings/m_1/start-recording', { recordingId: 'r1' }],
    ['/api/meetings/m_1/recording-heartbeat', { recordingId: 'r1' }],
    ['/api/meetings/m_1/resume', { recordingId: 'r1', elapsedMs: 1234 }],
    ['/api/meetings/m_1/upload-realtime-audio', { recordingId: 'r1', durationSec: '2', fileName: 'a.ogg' }, 'file', 'local'],
    ['/api/meetings/m_1/end', { recordingId: 'r1' }],
    ['/api/meetings/m_1/end', {}],
  ])
})

test('an expired request or upload only clears credentials for its own box and session', async () => {
  for (const upload of [false, true]) {
    const local = endpoints('https://base.test')
    let cleared = 0
    let reply
    local.clearStoredUser = () => { cleared++ }
    local.clearVerifiedMeetings = () => {}
    local.uni.request = local.uni.uploadFile = ({ success }) => { reply = success }
    const issue = () => upload ? local.uploadFile('/upload', 'local') : local.get('/detail')
    local.setRuntimeBaseUrl('https://a.test')
    local.setToken('old')
    const stale = issue()
    local.setRuntimeBaseUrl('https://b.test')
    local.setToken('new')
    reply({ statusCode: 401, data: '{"error":"expired"}' })
    await assert.rejects(stale, { statusCode: 401 })
    assert.equal(cleared, 0)
    assert.equal(local.getToken(), 'new')
    assert.equal(local.getBaseUrl(), 'https://b.test')
    const current = issue()
    reply({ statusCode: 401, data: '{"error":"expired"}' })
    await assert.rejects(current, { statusCode: 401, message: '登录状态已失效，请重新授权' })
    assert.equal(cleared, 1)
    assert.equal(local.getToken(), '')
    assert.equal(local.getBaseUrl(), 'https://base.test')
  }
})
