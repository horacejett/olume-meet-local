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
