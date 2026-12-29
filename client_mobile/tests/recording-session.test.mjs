import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import test from 'node:test'
import vm from 'node:vm'

import * as protocol from '../src/utils/folioProtocol.js'
import {
  canRetryFromFile, canSelectCloud, cloudConsentText, cloudRealtimeConsentText, isCloudLiveMeeting,
  recognitionDefaults, recognitionPayload, recognitionReady, recordsWithoutStreaming,
  selectRecognitionEngine, setRealtimeTranscription,
} from '../src/utils/recognition.js'
import { buildMeetingTarget, mapMeetingCard, meetingMatchesTab } from '../src/utils/meeting.js'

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

const recoverySource = (await readFile(new URL('../src/utils/recordingRecovery.js', import.meta.url), 'utf8'))
  .replace(/^import .*$/gm, '')
  .replace(/^export /gm, '')

function harness(detail = { realtimeTranscription: false }) {
  const events = []
  const storage = new Map()
  const timers = new Map()
  const socket = { sent: [] }
  const deadlines = new Map()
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
    recordsWithoutStreaming, isCloudLiveMeeting,
    console: { info() {} },
    Date: class extends Date { static now() { return now } },
    setInterval(fn, ms) { timers.set(ms, fn); return ms },
    clearInterval(id) { timers.delete(id) },
    setTimeout(fn, ms) {
      if (ms === 240) fn()
      else deadlines.set(fn, ms)
      return fn
    },
    clearTimeout(id) { deadlines.delete(id) },
    wx: { env: { USER_DATA_PATH: 'wxfile://usr' }, getFileSystemManager: () => fs },
    uni: {
      getStorageSync: (key) => storage.get(key),
      setStorageSync: (key, value) => storage.set(key, value),
      removeStorageSync: (key) => storage.delete(key),
      redirectTo: () => events.push('detail'),
      connectSocket() {
        events.push('ws')
        return {
          onOpen(fn) { socket.open = fn }, onClose(fn) { socket.close = fn },
          onMessage(fn) { socket.message = fn }, onError(fn) { socket.error = fn },
          close() { events.push('close') },
          send({ data, fail }) {
            events.push('send')
            socket.sent.push(typeof data === 'string' ? JSON.parse(data).type : new Uint8Array(data)[0])
            if (socket.fail) fail()
          },
        }
      },
    },
    getMeetingDetail: async () => detail,
    mapMeetingCard,
    getStoredUser: () => ({ id: 'user' }),
    getBaseUrl: () => 'box',
    isAuthenticated: () => true,
    startRecording: async () => events.push('register'),
    recordingHeartbeat: async () => events.push('renew'),
    uploadRealtimeAudio: async () => events.push('upload'),
    endMeeting: async () => events.push('end'),
    ensureRealtime: async () => events.push('prewarm'),
    getFocusSegments: async () => [], getTranscripts: async () => [], getKeywords: async () => [],
    buildRealtimeWsUrl: () => 'no-network',
    stripBufferOverlappingCommitted: (value) => value,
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
  vm.runInNewContext(recoverySource, ctx)
  const page = vm.runInNewContext(pageSource + '\npage', ctx)
  function instance() {
    const app = Object.assign(page.data(), page.methods, { meetingId: 'm_1' })
    for (const [key, getter] of Object.entries(page.computed)) {
      Object.defineProperty(app, key, { get: getter.bind(app) })
    }
    app.$nextTick = (fn) => fn()
    return app
  }
  return { instance, ctx, events, storage, timers, deadlines, socket, fs, tick(ms) { now += ms } }
}

test('record-only uses only BLE and HTTP, renews every 45s, freezes the clock across a disconnect', async () => {
  const { instance, events, timers, tick } = harness({ recognitionEngine: 'volcengine', realtimeTranscription: false })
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
  ctx.getBaseUrl = () => 'other'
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

const liveOptions = {
  realtimeAllowed: true,
  realtimeDefault: false,
  volcengineRealtimeAvailable: true,
  volcengineAvailable: false,
}
const liveMeeting = {
  sourceType: 'REALTIME',
  recognitionEngine: 'volcengine',
  realtimeTranscription: true,
  cloudRealtimeConsent: true,
  cloudFileFallback: false,
}

test('cloud realtime requires both capabilities and consent to the selected mode', () => {
  for (const volcengineAvailable of [false, true]) {
    const local = recognitionDefaults({ ...liveOptions, volcengineAvailable })
    const cloud = selectRecognitionEngine({ ...local, cloudConsent: true }, 'volcengine', true)
    assert.equal(cloud.cloudConsent, false)
    const live = setRealtimeTranscription({ ...cloud, cloudConsent: true }, true)
    assert.equal(live.cloudConsent, false)
    assert.equal(recognitionReady(live, true), false)
    const agreed = { ...live, cloudConsent: true }
    assert.deepEqual(recognitionPayload(agreed, true), {
      recognitionEngine: 'volcengine', realtimeTranscription: true,
      cloudConsent: true, cloudRealtimeConsent: true, cloudFileFallback: volcengineAvailable,
    })
    const off = setRealtimeTranscription(agreed, false)
    assert.equal(off.cloudConsent, false)
    assert.equal(off.recognitionEngine, volcengineAvailable ? 'volcengine' : 'local')
    assert.equal(off.realtimeTranscription, false)
    assert.throws(() => recognitionPayload({ ...agreed, realtimeAllowed: false }, true))
    assert.throws(() => recognitionPayload({ ...agreed, volcengineRealtimeAvailable: undefined }, true))
    const back = selectRecognitionEngine(agreed, 'local', true)
    assert.equal(back.cloudConsent, false)
    assert.equal(recognitionPayload(back, true).cloudConsent, false)
  }
  assert.match(cloudRealtimeConsentText(true), /会后经临时中转发送完整录音补转/)
  assert.match(cloudRealtimeConsentText(true), /自动标注.*已授权的云端声纹/)
  assert.match(cloudRealtimeConsentText(false), /自动标注.*已授权的云端声纹/)
  assert.match(cloudRealtimeConsentText(false), /不再补转/)
  assert.match(cloudRealtimeConsentText(false), /会中将音频发送至火山引擎/)
})

test('stream-only access never grants file import, Folio offline sync or after-meeting retry', () => {
  const options = { ...liveOptions, defaultEngine: 'volcengine' }
  const live = recognitionDefaults(options, true)
  assert.equal(live.realtimeTranscription, true)
  assert.equal(live.recognitionEngine, 'volcengine')
  assert.equal(canSelectCloud(live, false), false)
  assert.equal(recognitionDefaults(options, false).recognitionEngine, 'local')
  assert.throws(() => recognitionPayload({ ...live, cloudConsent: true }, false))
  assert.equal(canRetryFromFile(liveMeeting), false)
  assert.equal(canRetryFromFile({ ...liveMeeting, realtimeTranscription: false }), false)
  assert.equal(canRetryFromFile({ ...liveMeeting, cloudFileFallback: true }), true)
  assert.equal(canRetryFromFile({ ...liveMeeting, errorCode: 'CLOUD_LIVE_INCOMPLETE' }), false)
  assert.equal(recordsWithoutStreaming({ recognitionEngine: 'volcengine' }), true)
  assert.equal(recordsWithoutStreaming(liveMeeting), false)
  assert.equal(recordsWithoutStreaming({ ...liveMeeting, status: 'RECORDING' }), true)
  assert.equal(recordsWithoutStreaming({ ...liveMeeting, realtimeTranscription: false }), true)
})

const nextTurn = () => new Promise((resolve) => setImmediate(resolve))
const packet = (value) => new Uint8Array([value, 0, 0, 0]).buffer
const message = (socket, type, data) => socket.message({ data: JSON.stringify({ type, data }) })

test('cloud buffers BLE before device acknowledgement, drains tail then waits for session_closed before upload', async () => {
  const { instance, events, socket, ctx, fs, deadlines } = harness(liveMeeting)
  const app = instance()
  await app.initSession()
  assert.deepEqual(events, [])
  ctx.folioBleManager.startRealtimeRecording = async () => app.handleFolioAudioChunk(packet(1))
  ctx.folioBleManager.stopRealtimeRecording = async () => app.handleFolioAudioChunk(packet(3))
  await app.handleStartRecording()
  assert.equal(app.isRecording, true)
  assert.deepEqual(events, ['ws'])
  socket.open()
  app.handleFolioAudioChunk(packet(2))
  assert.deepEqual(socket.sent, ['start'])
  message(socket, 'ready')
  assert.deepEqual(socket.sent, ['start', 'audio_config', 1, 2])
  const ending = app.finalizeMeetingAndLeave()
  await nextTurn()
  assert.equal(fs.size, 44 + 3 * 4)
  assert.deepEqual(socket.sent, ['start', 'audio_config', 1, 2, 3, 'end'])
  assert.equal(events.includes('upload'), false)
  const lastLine = { id: 'last', content: '最后一句' }
  message(socket, 'final_transcript', lastLine)
  message(socket, 'final_transcript', lastLine)
  assert.equal(app.transcripts.length, 1)
  message(socket, 'session_closed')
  socket.close()
  await ending
  assert.equal(app.cloudStreamFinished, true)
  assert.equal(app.downgraded, false)
  assert.equal(events.filter((event) => event === 'upload').length, 1)
  assert.ok(events.indexOf('close') < events.indexOf('upload'))
  assert.equal(events.includes('prewarm'), false)
  assert.equal(deadlinesForStream(deadlines).length, 0)
})

function deadlinesForStream(deadlines) {
  return [...deadlines.entries()].filter(([, delay]) => delay === 12000)
}

test('a short recording can finish before the cloud is ready without losing the only packet', async () => {
  const { instance, socket, events } = harness(liveMeeting)
  const app = instance()
  await app.initSession()
  await app.handleStartRecording()
  app.handleFolioAudioChunk(packet(9))
  const ending = app.finalizeMeetingAndLeave()
  await nextTurn()
  assert.equal(events.includes('upload'), false)
  socket.open()
  message(socket, 'ready')
  assert.deepEqual(socket.sent, ['start', 'audio_config', 9, 'end'])
  message(socket, 'session_closed')
  await ending
  assert.equal(app.meetingEnded, true)
})

test('end timeout, provider error and socket close still save once without requiring a registration retry', async () => {
  for (const mode of ['timeout', 'error', 'close']) {
    const { instance, socket, events, deadlines } = harness(liveMeeting)
    const app = instance()
    await app.initSession()
    await app.handleStartRecording()
    socket.open()
    message(socket, 'ready')
    app.handleFolioAudioChunk(packet(8))
    const ending = app.finalizeMeetingAndLeave()
    await nextTurn()
    assert.deepEqual(socket.sent, ['start', 'audio_config', 8, 'end'])
    const waiters = deadlinesForStream(deadlines)
    assert.equal(waiters.length, 1)
    if (mode === 'timeout') waiters[0][0]()
    if (mode === 'error') message(socket, 'error')
    if (mode === 'close') socket.close()
    await ending
    assert.equal(app.downgraded, true)
    assert.equal(app.meetingEnded, true)
    assert.equal(events.includes('register'), false)
    assert.equal(events.filter((event) => event === 'upload').length, 1)
    assert.equal(deadlinesForStream(deadlines).length, 0)
  }
})

test('cloud connection failure at startup or while sending never stops BLE or reconnects to a local model', async () => {
  for (const mode of ['startup', 'send']) {
    const { instance, socket, events, deadlines } = harness(liveMeeting)
    const app = instance()
    await app.initSession()
    await app.handleStartRecording()
    if (mode === 'startup') {
      app.handleFolioAudioChunk(packet(1))
      deadlinesForStream(deadlines)[0][0]()
    } else {
      socket.open()
      message(socket, 'ready')
      socket.fail = true
      app.handleFolioAudioChunk(packet(1))
    }
    assert.equal(app.recordOnly, true)
    assert.equal(app.cloudFrames.length, 0)
    assert.equal(app.isRecording, true)
    app.handleFolioAudioChunk(packet(2))
    await app.flushAudioWrites()
    assert.equal(app.audioPayloadBytes, 8)
    assert.equal(socket.sent.includes(2), false)
    app.resyncConnectionsOnShow()
    await app.finalizeMeetingAndLeave()
    assert.equal(events.includes('prewarm'), false)
    assert.equal(events.filter((event) => event === 'ws').length, 1)
    assert.equal(events.filter((event) => event === 'upload').length, 1)
  }
})

test('a confirmed stream is not reopened after a lost upload response', async () => {
  const { instance, socket, ctx, events } = harness(liveMeeting)
  const app = instance()
  await app.initSession()
  await app.handleStartRecording()
  socket.open()
  message(socket, 'ready')
  app.handleFolioAudioChunk(packet(1))
  const upload = ctx.uploadRealtimeAudio
  ctx.uploadRealtimeAudio = async () => { throw new Error('offline') }
  const ending = app.finalizeMeetingAndLeave()
  await nextTurn()
  message(socket, 'session_closed')
  await ending
  assert.equal(app.savePending, true)
  const restored = instance()
  ctx.uploadRealtimeAudio = upload
  await restored.initSession()
  await restored.retrySave()
  assert.equal(restored.meetingEnded, true)
  assert.equal(events.filter((event) => event === 'ws').length, 1)
  assert.equal(socket.sent.filter((event) => event === 'end').length, 1)
})

test('local realtime still uploads before sending end and uses its original warm-up', async () => {
  const { instance, events, socket } = harness({ realtimeTranscription: true })
  const app = instance()
  await app.initSession()
  socket.open()
  await app.handleStartRecording()
  app.handleFolioAudioChunk(packet(12))
  await app.finalizeMeetingAndLeave()
  assert.deepEqual(socket.sent, ['start', 'audio_config', 12, 'end'])
  assert.ok(events.indexOf('upload') < events.lastIndexOf('send'))
  assert.equal(events.filter((event) => event === 'prewarm').length, 1)
})

test('denied BLE capture does not consume the only cloud websocket session', async () => {
  const { instance, events, ctx } = harness(liveMeeting)
  ctx.folioBleManager.startRealtimeRecording = async () => { throw new Error('device busy') }
  const app = instance()
  await app.initSession()
  await app.handleStartRecording()
  assert.equal(app.isRecording, false)
  assert.deepEqual(events, [])
})

test('an incomplete stream without file authorization keeps the draft and refreshes playback without retranscribing', async () => {
  const source = (await readFile(new URL('../src/pages/meeting/detail.vue', import.meta.url), 'utf8'))
    .split('<script>')[1].split('</script>')[0]
    .replace(/^import [\s\S]*? from '[^']+'\n/gm, '')
    .replace('export default {', 'const page = {')
  const events = []
  const ctx = {
    canRetryFromFile, formatOffsetMmSs: String, resolveApiUrl: String,
    getMeetingDetail: async () => ({
      ...liveMeeting, status: 'FAILED', errorCode: 'CLOUD_LIVE_INCOMPLETE',
      audioUrl: 'original.ogg', transcripts: [{ content: '已记录的内容' }],
    }),
    getMeeting: async () => ({ audioUrl: 'converted.mp3' }),
    startProcessing: async () => events.push('restart'),
    uni: {
      createInnerAudioContext() {
        return {
          onTimeUpdate() {}, onCanplay() {}, onEnded() {}, onError(fn) { this.fail = fn },
          play() { events.push(this.src) }, destroy() {},
        }
      },
    },
  }
  const page = vm.runInNewContext(source + '\npage', ctx)
  const app = Object.assign(page.data(), page.methods, { meetingId: 'm_1' })
  for (const [key, getter] of Object.entries(page.computed)) Object.defineProperty(app, key, { get: getter.bind(app) })
  await app.loadDetail()
  assert.equal(app.activeTab, 'transcript')
  assert.equal(app.transcriptList[0].content, '已记录的内容')
  assert.equal(app.canRetryProcessing, false)
  assert.match(app.errorMsg, /回听/)
  await app.retryProcessing()
  app.innerAudioContext.fail()
  assert.equal(app.audioLoadFailed, true)
  await app.refreshAudio()
  app.togglePlay()
  assert.deepEqual(events, ['converted.mp3'])
})

test('pending files follow the recording UUID, never a reused numeric meeting id', async () => {
  const row = { id: 'm_1', sourceType: 'REALTIME', status: 'CREATED', realtimeTranscription: false }
  const { ctx, instance, storage } = harness({ ...row, recordingId: 'new' })
  const pending = { filePath: 'wxfile://usr/folio_m_1_1.wav', uploaded: true }
  storage.set('folio-recording:box:user:m_1', pending)
  storage.set(ctx.recordingKey('m_1', 'old'), pending)
  assert.equal(ctx.mapRecordingCard(row).hasPendingRecording, true)
  assert.equal(ctx.mapRecordingCard({ ...row, recordingId: 'old' }).hasPendingRecording, true)
  assert.ok(!ctx.mapRecordingCard({ ...row, recordingId: 'new' }).hasPendingRecording)
  assert.ok(!ctx.mapRecordingCard({ ...row, isOwner: false }).hasPendingRecording)
  const app = instance()
  await app.initSession()
  assert.equal(app.savePending, false)
  await app.handleStartRecording()
  app.handleFolioAudioChunk(packet(7))
  await app.flushAudioWrites()
  const restored = instance()
  await restored.initSession()
  assert.equal(restored.savePending, true)
  let sentId
  ctx.uploadRealtimeAudio = async (...args) => { sentId = args[4] }
  await restored.retrySave()
  assert.equal(sentId, 'new')
  assert.equal(storage.size, 2)
})

test('shared meetings and finalized streams without a matching file never prepare Folio or a websocket', async () => {
  for (const patch of [{ isOwner: false }, { cloudStreamFinalized: true }]) {
    const row = { ...liveMeeting, id: 'm_1', status: 'TRANSCRIBING', sourceType: 'REALTIME', ...patch }
    assert.match(buildMeetingTarget(row), /detail/)
    const { events, instance } = harness(row)
    const app = instance()
    await app.initSession()
    await app.handleStartRecording()
    assert.equal(app.folioBound, false)
    assert.deepEqual(events, ['detail'])
  }
})

test('switching accounts while loading meeting details cannot attach the other account’s capture', async () => {
  const { ctx, events, instance } = harness({ ...liveMeeting, recordingId: 'abc' })
  const app = instance()
  const loading = app.initSession()
  ctx.getStoredUser = () => ({ id: 'second' })
  await loading
  await app.handleStartRecording()
  assert.equal(app.sessionReady, false)
  assert.deepEqual(events, [])
})

test('manual Folio reconnection reuses an active websocket without calling resume', async () => {
  const { ctx, instance, events, socket } = harness(liveMeeting)
  const app = instance()
  ctx.resumeMeeting = async () => { events.push('resume'); throw new Error('CAPTURE_ACTIVE') }
  await app.initSession()
  await app.handleStartRecording()
  socket.open()
  message(socket, 'ready')
  app.bleState.connected = false
  await app.pauseCaptureForInterrupt()
  app.bleState.connected = true
  await app.resumeAfterInterrupt()
  assert.equal(app.isRecording, true)
  assert.deepEqual(events, ['capture', 'ws', 'send', 'capture'])
})

test('an active remote websocket prevents this page from claiming the microphone or downgrading the session', async () => {
  const { ctx, events, instance } = harness({ ...liveMeeting, recordingId: 'abc', status: 'TRANSCRIBING' })
  ctx.resumeMeeting = async (id, recordingId) => {
    events.push(['resume', id, recordingId])
    throw new Error('原录音连接仍在使用')
  }
  const app = instance()
  await app.initSession()
  await app.handleStartRecording()
  assert.match(app.errorMsg, /原录音连接/)
  assert.equal(app.folioBound, false)
  assert.deepEqual(events, [['resume', 'm_1', 'abc']])
})

test('a late device start acknowledgement cannot restart capture after disconnect or unload', async () => {
  for (const unload of [false, true]) {
    const { ctx, instance, events } = harness(liveMeeting)
    const app = instance()
    await app.initSession()
    let ack
    ctx.folioBleManager.startRealtimeRecording = () => new Promise(resolve => { ack = resolve })
    const pending = app.handleStartRecording()
    if (unload) app.cleanup()
    else app.folioHandlers.stateChange({ connected: false })
    ack()
    await pending
    assert.equal(app.isRecording, false)
    assert.equal(app.sessionClockStarted, false)
    assert.equal(events.includes('ws'), false)
  }
})

test('a failed local checkpoint read must not allow new audio to overwrite pending audio', async () => {
  const { ctx, instance, events } = harness()
  ctx.uni.getStorageSync = () => { throw new Error('storage unavailable') }
  const app = instance()
  await app.initSession()
  await app.handleStartRecording()
  assert.match(app.errorMsg, /读取本机录音/)
  assert.equal(app.folioBound, false)
  assert.deepEqual(events, [])
})

test('interrupted meetings use the mode returned by resume, even if cloud live was previously allowed', async () => {
  const detail = { ...liveMeeting, status: 'INTERRUPTED', recordingId: 'r1' }
  const { instance, events, ctx } = harness(detail)
  ctx.resumeMeeting = async (...args) => {
    events.push(args)
    return { meeting: { ...detail, status: 'RECORDING', realtimeTranscription: false } }
  }
  const app = instance()
  await app.initSession()
  await app.handleStartRecording()
  assert.equal(app.recordOnly, true)
  assert.deepEqual(events, [['m_1', 'r1', 0], 'register', 'capture'])
})

test('account changes during BLE initialization prevent opening a websocket for the new user', async () => {
  const { ctx, instance, events } = harness({ realtimeTranscription: true })
  ctx.folioBleManager.ensureReady = async () => { ctx.getStoredUser = () => ({ id: 'new' }) }
  const app = instance()
  await app.initSession()
  assert.equal(app.sessionReady, false)
  assert.deepEqual(events, [])
})

test('conflict on initial websocket admission does not end the other client’s live session via start-recording', async () => {
  const { socket, instance, events } = harness({ realtimeTranscription: true })
  const app = instance()
  await app.initSession()
  socket.open()
  socket.message({ data: JSON.stringify({ type: 'error', code: 'MEETING_IN_PROGRESS', message: '已有会议进行中' }) })
  socket.close()
  await app.handleStartRecording()
  assert.equal(app.isRecording, false)
  assert.equal(events.includes('register'), false)
  assert.match(app.errorMsg, /已有会议进行中/)
})

test('late admission conflict keeps Folio audio local until the active session is released', async () => {
  const { ctx, socket, instance, events, storage, timers } = harness({ ...liveMeeting, recordingId: 'r1' })
  const app = instance()
  await app.initSession()
  await app.handleStartRecording()
  socket.open()
  app.handleFolioAudioChunk(new ArrayBuffer(48000))
  socket.message({ data: JSON.stringify({ type: 'error', code: 'MEETING_IN_PROGRESS', message: '已有会议进行中' }) })
  assert.equal(timers.has(45000), false)
  assert.equal(app.isRecording, true)
  ctx.resumeMeeting = async () => { throw new Error('原录音连接仍在使用') }
  await app.finalizeMeetingAndLeave()
  assert.equal(events.includes('register'), false)
  assert.equal(events.includes('upload'), false)
  assert.equal(storage.size, 1)
  const restored = instance()
  await restored.initSession()
  await restored.retrySave()
  assert.equal(events.includes('upload'), false)
  ctx.resumeMeeting = async (...args) => { events.push(args) }
  await restored.retrySave()
  assert.deepEqual(events.slice(-5), [['m_1', 'r1', 1500], 'upload', 'end', 'unlink', 'detail'])
  assert.equal(storage.size, 0)
})

test('a fresh page with no local samples honors a recording lease conflict and can retry after release', async () => {
  const detail = { recordingId: 'r1', status: 'RECORDING', realtimeTranscription: false }
  const { ctx, events, instance } = harness(detail)
  ctx.resumeMeeting = async (...args) => {
    events.push(args)
    throw Object.assign(new Error('原录音仍在进行'), { statusCode: 409 })
  }
  const app = instance()
  await app.initSession()
  await app.handleStartRecording()
  assert.deepEqual(events, [['m_1', 'r1', 0]])
  assert.equal(app.folioBound, false)
  assert.match(app.errorMsg, /原录音仍在进行/)
  ctx.resumeMeeting = async () => ({ meeting: detail })
  await app.initSession()
  assert.equal(app.sessionReady, true)
  assert.equal(app.isRecording, false)
})

test('a delayed close from a denied socket cannot downgrade the successful retry', async () => {
  const { instance, socket, events } = harness({ status: 'CREATED', realtimeTranscription: true })
  const app = instance()
  await app.initSession()
  const stale = { ...socket }
  stale.message({ data: JSON.stringify({ type: 'error', code: 'MEETING_IN_PROGRESS' }) })
  await app.initSession()
  socket.open()
  stale.open()
  stale.close()
  await app.handleStartRecording()
  assert.equal(app.recordOnly, false)
  assert.equal(app.isRecording, true)
  assert.deepEqual(socket.sent, ['start'])
  assert.equal(events.includes('register'), false)
})
