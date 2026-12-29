import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import test from 'node:test'
import vm from 'node:vm'

import * as protocol from '../src/utils/folioProtocol.js'
import { cloudConsentText, recognitionDefaults, recognitionPayload, recordsWithoutStreaming } from '../src/utils/recognition.js'
import { buildMeetingTarget, meetingMatchesTab } from '../src/utils/meeting.js'

test('local streaming honors both the box policy and the per-meeting switch', () => {
  const choice = recognitionDefaults({ realtimeAllowed: true, realtimeDefault: true })
  assert.deepEqual(recognitionPayload(choice, true), {
    recognitionEngine: 'local', realtimeTranscription: true, cloudConsent: false,
  })
  assert.equal(recognitionPayload(choice).realtimeTranscription, false)
  assert.equal(recognitionPayload({ ...choice, realtimeAllowed: false }, true).realtimeTranscription, false)
  assert.equal(recognitionPayload({ ...choice, realtimeTranscription: false }, true).realtimeTranscription, false)
  assert.equal(recognitionPayload(recognitionDefaults(), true).realtimeTranscription, false)
})

test('selecting the cloud default never implies consent or enables streaming', () => {
  const choice = recognitionDefaults({
    defaultEngine: 'volcengine', volcengineAvailable: true, realtimeAllowed: true, realtimeDefault: true,
  })
  assert.throws(() => recognitionPayload(choice), /同意/)
  choice.cloudConsent = true
  assert.deepEqual(recognitionPayload(choice, true), {
    recognitionEngine: 'volcengine', realtimeTranscription: false, cloudConsent: true,
  })
  assert.throws(() => recognitionPayload({ ...choice, volcengineAvailable: false }), /同意/)
  assert.equal(recognitionPayload({ ...choice, recognitionEngine: 'local' }).cloudConsent, false)
})

test('saved meetings being transcribed open the detail page unless a local save is pending', () => {
  const row = { id: 'm_1', sourceType: 'REALTIME', status: 'RECORDING' }
  assert.ok(meetingMatchesTab(row, 'progress'))
  assert.match(buildMeetingTarget(row), /recording/)
  assert.match(buildMeetingTarget({ ...row, status: 'TRANSCRIBING', endedAt: '2026-01-01' }), /detail/)
  assert.match(buildMeetingTarget({ ...row, status: 'FAILED', hasPendingRecording: true }), /recording/)
})

// Run the real page methods without loading Vue, opening a socket or starting a device.
const pageSource = (await readFile(new URL('../src/pages/meeting/recording.vue', import.meta.url), 'utf8'))
  .split('<script>')[1].split('</script>')[0]
  .replace(/^import [\s\S]*? from '[^']+'\n/gm, '')
  .replace('export default {', 'const page = {')

function harness(detail = { realtimeTranscription: false }) {
  const events = []
  const storage = new Map()
  const timers = new Map()
  const socket = {}
  const fs = {
    open: ({ success }) => success({ fd: '1' }),
    close: ({ success }) => success({}),
    write: ({ position, length, success }) => {
      fs.size = Math.max(fs.size || 0, position + length)
      success({ bytesWritten: length })
    },
    stat: ({ success }) => success({ stats: { size: fs.size } }),
    unlink: ({ success }) => { events.push('unlink'); success({}) },
  }
  let now = 100000
  const ctx = {
    ...protocol,
    recordsWithoutStreaming,
    console: { info() {} },
    Date: class extends Date { static now() { return now } },
    setInterval(fn, ms) { timers.set(ms, fn); return ms },
    clearInterval(id) { timers.delete(id) },
    setTimeout(fn, ms) { if (ms === 240) fn(); return ms },
    clearTimeout() {},
    wx: { env: { USER_DATA_PATH: 'wxfile://usr' }, getFileSystemManager: () => fs },
    uni: {
      setStorageSync: (key, value) => storage.set(key, value),
      removeStorageSync: (key) => storage.delete(key),
      redirectTo: () => events.push('detail'),
      connectSocket() {
        events.push('ws')
        return {
          onOpen(fn) { socket.open = fn }, onClose(fn) { socket.close = fn },
          onMessage(fn) { socket.message = fn }, onError(fn) { socket.error = fn },
          close() { events.push('close') }, send() { events.push('send') },
        }
      },
    },
    getMeetingDetail: async () => detail,
    recordingKey: () => 'box:user:m_1',
    readRecording: (key) => storage.get(key),
    startRecording: async () => events.push('register'),
    recordingHeartbeat: async () => events.push('renew'),
    uploadRealtimeAudio: async () => events.push('upload'),
    endMeeting: async () => events.push('end'),
    ensureRealtime: async () => events.push('prewarm'),
    getFocusSegments: async () => [], getTranscripts: async () => [], getKeywords: async () => [],
    buildRealtimeWsUrl: () => 'no-network',
    LIVE_DRAFT_TRIM_INTERVAL_MS: 2000,
    backgroundKeepAlive: { start() {}, stop() {} },
    folioBleManager: {
      getState: () => ({ connected: true }),
      ensureReady: async () => {}, ensureIdleRecordingState: async () => {},
      startRealtimeRecording: async () => { events.push('capture') },
      stopRealtimeRecording: async () => events.push('stop'),
      disconnect: async () => events.push('disconnect'),
      on() {}, off() {},
    },
  }
  const page = vm.runInNewContext(pageSource + '\npage', ctx)
  function instance() {
    const app = Object.assign(page.data(), page.methods, { meetingId: 'm_1' })
    for (const [key, getter] of Object.entries(page.computed)) {
      Object.defineProperty(app, key, { get: getter.bind(app) })
    }
    return app
  }
  return { instance, ctx, events, storage, timers, socket, fs, tick(ms) { now += ms } }
}

test('record-only uses only BLE and HTTP, renews every 45s, freezes the clock across a disconnect', async () => {
  const { instance, events, timers, tick } = harness({ recognitionEngine: 'volcengine', realtimeTranscription: true })
  const app = instance()
  await app.initSession()
  await app.handleStartRecording()
  assert.deepEqual(events, ['register', 'capture'])
  tick(1000)
  await timers.get(45000)()
  app.bleState.connected = false
  await app.pauseCaptureForInterrupt()
  tick(30000)
  assert.equal(app.getMeetingOffsetMs(), 1000)
  app.bleState.connected = true
  await app.resumeFolioRecordingAfterReconnect()
  app.resyncConnectionsOnShow()
  tick(500)
  assert.equal(app.getFocusOffsetMs(), 1500)
  app.handleFolioAudioChunk(new ArrayBuffer(32000))
  await app.flushAudioWrites()
  assert.equal(app.getFocusOffsetMs(), 1000)
  assert.deepEqual(events, ['register', 'capture', 'renew', 'capture'])
  app.cleanup()
  assert.equal(timers.size, 0)
})

test('realtime loss falls back once and never opens another socket or forwards later audio', async () => {
  const { instance, events, socket } = harness({ realtimeTranscription: true })
  const app = instance()
  await app.initSession()
  socket.open()
  await app.handleStartRecording()
  socket.error()
  socket.close()
  app.resyncConnectionsOnShow()
  app.connectWebSocket()
  app.handleFolioAudioChunk(new ArrayBuffer(100))
  await app.flushAudioWrites()
  assert.equal(app.recordOnly, true)
  assert.equal(app.isRecording, true)
  assert.deepEqual(events, ['ws', 'prewarm', 'send', 'capture', 'close', 'register'])
})

test('failed upload keeps local file, re-open skips BLE, failed end retries only end', async () => {
  const { instance, ctx, events, storage, timers } = harness()
  const app = instance()
  await app.initSession()
  await app.handleStartRecording()
  app.handleFolioAudioChunk(new ArrayBuffer(32000))
  const upload = ctx.uploadRealtimeAudio
  ctx.uploadRealtimeAudio = async () => { throw new Error('network') }
  await Promise.all([app.finalizeMeetingAndLeave(), app.finalizeMeetingAndLeave()])
  assert.equal(app.meetingEnded, false)
  assert.equal(app.savePending, true)
  assert.equal(storage.size, 1)
  assert.equal(timers.has(45000), false)
  assert.deepEqual(events, ['register', 'capture', 'stop', 'disconnect'])
  ctx.uploadRealtimeAudio = upload
  const end = ctx.endMeeting
  ctx.endMeeting = async () => { throw new Error('network') }
  const recovered = instance()
  await recovered.initSession()
  assert.equal(recovered.savePending, true)
  assert.equal(recovered.folioBound, false)
  await recovered.retrySave()
  assert.equal(recovered.audioUploaded, true)
  assert.equal(recovered.meetingEnded, false)
  ctx.endMeeting = end
  const reopened = instance()
  await reopened.initSession()
  await reopened.retrySave()
  assert.equal(storage.size, 0)
  assert.equal(reopened.meetingEnded, true)
  assert.deepEqual(events.slice(4), ['upload', 'end', 'unlink', 'detail'])
})

test('empty recordings never call upload/end and allow another capture attempt', async () => {
  const { instance, events } = harness()
  const app = instance()
  await app.initSession()
  await app.handleStartRecording()
  await app.finalizeMeetingAndLeave()
  assert.equal(app.savePending, false)
  assert.equal(app.meetingEnded, false)
  await app.handleStartRecording()
  assert.deepEqual(events, ['register', 'capture', 'stop', 'register', 'capture'])
})

test('access denial prevents starting BLE and meeting lookup failure never starts a socket', async () => {
  const { instance, events, ctx } = harness()
  const app = instance()
  ctx.startRecording = async () => { throw new Error('denied') }
  await app.initSession()
  await app.handleStartRecording()
  assert.equal(app.isRecording, false)
  ctx.getMeetingDetail = async () => { throw new Error('denied') }
  const second = instance()
  await second.initSession()
  await second.handleStartRecording()
  assert.deepEqual(events, [])
})

test('an unclean exit can recover the checkpoint and patch the PCM header before upload', async () => {
  const { instance, storage, events, fs } = harness()
  const app = instance()
  await app.initSession()
  await app.handleStartRecording()
  app.handleFolioAudioChunk(new ArrayBuffer(64000))
  await app.flushAudioWrites()
  assert.equal(storage.values().next().value.finalized, false)
  let headerLength = 0
  fs.write = ({ data, success }) => {
    headerLength = new DataView(data).getUint32(40, true)
    success({ bytesWritten: data.byteLength })
  }
  const restored = instance()
  await restored.initSession()
  assert.equal(events.includes('upload'), false)
  await restored.retrySave()
  assert.equal(headerLength, 64000)
  assert.deepEqual(events.slice(-4), ['upload', 'end', 'unlink', 'detail'])
})

test('pending recordings cannot be uploaded to a different account or box', async () => {
  const { instance, events, ctx, storage } = harness()
  const app = instance()
  await app.initSession()
  await app.handleStartRecording()
  app.handleFolioAudioChunk(new ArrayBuffer(800))
  ctx.recordingKey = () => 'other:user:m_1'
  await app.finalizeMeetingAndLeave()
  assert.equal(storage.size, 1)
  assert.equal(app.savePending, true)
  assert.equal(events.includes('upload'), false)
  assert.equal(events.includes('end'), false)
})

test('a partial write does not silently upload a truncated recording', async () => {
  const { instance, events, fs, ctx } = harness()
  const app = instance()
  await app.initSession()
  await app.handleStartRecording()
  app.handleFolioAudioChunk(new ArrayBuffer(800))
  await app.flushAudioWrites()
  const write = fs.write
  fs.write = ({ success }) => success({ bytesWritten: 0 })
  app.handleFolioAudioChunk(new ArrayBuffer(300))
  await assert.rejects(app.flushAudioWrites(), /不完整/)
  fs.write = write
  await app.finalizeMeetingAndLeave()
  assert.equal(app.savePending, true)
  ctx.uni.showModal = ({ success }) => success({ confirm: false })
  await app.retrySave()
  assert.equal(events.includes('upload'), false)
  assert.equal(events.includes('end'), false)
  ctx.uni.showModal = ({ success }) => success({ confirm: true })
  await app.retrySave()
  assert.equal(app.meetingEnded, true)
})

test('record-only focus segments use HTTP and can recover after a failed end marker', async () => {
  const { instance, events, ctx, tick } = harness()
  const app = instance()
  await app.initSession()
  await app.handleStartRecording()
  ctx.createFocusSegment = async (_, body) => ({ segmentId: 's1', ...body })
  tick(300)
  await app.toggleFocus()
  tick(500)
  ctx.endFocusSegment = async () => { throw new Error('offline') }
  await app.toggleFocus()
  assert.equal(app.focusActive, true)
  ctx.endFocusSegment = async (_, segmentId, body) => ({ segmentId, ...body })
  await app.toggleFocus()
  assert.equal(app.focusActive, false)
  assert.equal(app.focusSegments[0].startOffsetMs, 300)
  assert.equal(app.focusSegments[0].endOffsetMs, 800)
  assert.equal(events.includes('send'), false)
})

test('cloud consent discloses temporary relay and optional voice matching for all audio sources', () => {
  for (const description of [cloudConsentText(true), cloudConsentText(), cloudConsentText(false, true)]) {
    assert.match(description, /经临时中转/)
    assert.match(description, /火山引擎转写并区分说话人/)
    assert.match(description, /已授权的云端声纹/)
  }
})

test('cloud upload recovery needs new consent, but retrying only end never resends audio', async () => {
  const { instance, ctx, events } = harness({ recognitionEngine: 'volcengine' })
  const app = instance()
  await app.initSession()
  await app.handleStartRecording()
  app.handleFolioAudioChunk(new ArrayBuffer(800))
  const upload = ctx.uploadRealtimeAudio
  ctx.uploadRealtimeAudio = async () => { throw new Error('offline') }
  await app.finalizeMeetingAndLeave()
  ctx.uploadRealtimeAudio = upload
  const restored = instance()
  await restored.initSession()
  let prompts = 0
  ctx.confirmCloudRecognition = async (retry) => {
    assert.equal(retry, true)
    return ++prompts === 2
  }
  await restored.retrySave()
  assert.equal(events.includes('upload'), false)
  const end = ctx.endMeeting
  ctx.endMeeting = async () => { throw new Error('offline') }
  await restored.retrySave()
  assert.equal(restored.audioUploaded, true)
  ctx.endMeeting = end
  await restored.retrySave()
  assert.equal(prompts, 2)
  assert.deepEqual(events.slice(-4), ['upload', 'end', 'unlink', 'detail'])
})
