import { afterEach, expect, it, vi } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import RealtimePage from './RealtimePage'
import { recordingKey } from '../utils/recordingBackup'

const params = vi.hoisted(() => new URLSearchParams())
const page = vi.hoisted(() => ({
  effects: [] as (() => (() => void) | void)[],
  files: [] as Blob[],
  shouldBlock: (): boolean => false,
  detail: vi.fn(async () => ({ id: 'm_1', recordingId: 'uuid', sourceType: 'REALTIME', status: 'CREATED', realtimeTranscription: false })),
  recoverRecording: vi.fn(async () => null),
  startRecording: vi.fn(async () => ({})),
}))
vi.mock('react-router-dom', () => ({
  useSearchParams: () => [params],
  useNavigate: () => vi.fn(),
  useBlocker: (guard: () => boolean) => {
    page.shouldBlock = guard
    return { state: 'unblocked' }
  },
}))
// Run the mount effects offline, and observe the audio passed to the save/retry UI.
vi.mock('react', async importOriginal => ({
  ...await importOriginal<typeof import('react')>(),
  useEffect: (effect: () => void) => page.effects.push(effect),
  useState: (initial: unknown) => [initial, (action: unknown) => {
    const next = typeof action === 'function' ? action(initial) : action
    if (Array.isArray(next) && next[0] instanceof Blob) page.files = next
  }],
}))
vi.mock('@headlessui/react', () => ({ Dialog: Object.assign(() => null, { Title: 'h2', Panel: 'div' }) }))
vi.mock('../services/api', () => ({
  meetingApi: {
    detail: page.detail,
    startRecording: page.startRecording,
  },
}))
vi.mock('../utils/recordingBackup', async importOriginal => ({
  ...await importOriginal<typeof import('../utils/recordingBackup')>(),
  recoverRecording: page.recoverRecording,
  savePart: async () => undefined,
}))
afterEach(() => {
  vi.unstubAllGlobals()
  page.effects = []
  page.files = []
  vi.clearAllMocks()
})

const nextTask = () => new Promise(resolve => setTimeout(resolve, 0))
function mountRecording(getUserMedia: () => Promise<unknown>, options: {
  request?: ReturnType<typeof vi.fn>
  strict?: boolean
  user?: () => number
} = {}) {
  params.set('meetingId', 'm_1')
  vi.stubGlobal('navigator', { locks: options.request && { request: options.request }, mediaDevices: { getUserMedia } })
  vi.stubGlobal('localStorage', { getItem: () => JSON.stringify({ id: options.user?.() || 3 }) })
  vi.stubGlobal('window', { setInterval: vi.fn(), clearInterval: vi.fn(), setTimeout })
  renderToStaticMarkup(RealtimePage())
  if (options.strict) page.effects.map(effect => effect()).forEach(cleanup => cleanup?.())
  const cleanups = page.effects.map(effect => effect())
  return () => cleanups.forEach(cleanup => cleanup?.())
}

it.each(['1', 'm_1', 'm_0001', ' 001 '])('shares the microphone lock and backup across aliases: %s', id => {
  vi.stubGlobal('localStorage', { getItem: () => '{"id":3}' })
  params.set('meetingId', id)
  const { meetingId } = RealtimePage().props
  expect(recordingKey(meetingId)).toBe('recording:3:m_1')
  expect(recordingKey(meetingId, 'uuid')).toBe('recording:3:m_1:uuid')
})

it.each(['m_1/detail', 'm_1?recover=1', 'invalid', '1234567890123456789'])('rejects invalid meeting route %s', id => {
  params.set('meetingId', id)
  expect(RealtimePage().props.meetingId).toBe('')
})

it('acquires the tab lock only once during React StrictMode effect replay', async () => {
  let locked = false
  const request = vi.fn((_key, _options, run) => {
    const acquired = !locked
    if (acquired) locked = true
    // Web Locks allocates before dispatching its callback to the document.
    return Promise.resolve().then(() => run(acquired ? {} : null)).finally(() => {
      if (acquired) locked = false
    })
  })
  const getUserMedia = vi.fn().mockRejectedValue(new Error('No device'))
  const unmount = mountRecording(getUserMedia, { request, strict: true })
  try {
    await nextTask()
    expect(request).toHaveBeenCalledOnce()
    expect(getUserMedia).toHaveBeenCalledOnce()
  } finally {
    unmount()
  }
})

it('releases the meeting lock on navigation even when microphone permission is still pending', async () => {
  const released = vi.fn()
  const request = vi.fn((_key, _options, run) => run({}).then(released))
  const track = { stop: vi.fn() }
  let grant!: () => void
  const getUserMedia = vi.fn(() => new Promise(resolve => {
    grant = () => resolve({ getTracks: () => [track] })
  }))
  const unmount = mountRecording(getUserMedia, { request })
  await nextTask()
  unmount()
  await nextTask()
  try {
    expect(released).toHaveBeenCalledOnce()
  } finally {
    grant()
  }
  await nextTask()
  expect(track.stop).toHaveBeenCalledOnce()
  expect(page.startRecording).not.toHaveBeenCalled()
})

it('never opens the next account’s cache or microphone when login changes during detail loading', async () => {
  let user = 3
  const detail = page.detail.getMockImplementation()!
  page.detail.mockImplementationOnce(() => {
    user = 4
    return detail()
  })
  const getUserMedia = vi.fn().mockRejectedValue(new Error('No device'))
  const unmount = mountRecording(getUserMedia, { user: () => user })
  await nextTask()
  unmount()
  expect(page.detail).toHaveBeenCalledOnce()
  expect(page.recoverRecording).not.toHaveBeenCalled()
  expect(getUserMedia).not.toHaveBeenCalled()
})

it.each(['error', 'stop'])('keeps navigation blocked and saves the final packet on recorder %s', async event => {
  const recorders: Recorder[] = []
  class Recorder extends EventTarget {
    static isTypeSupported = () => true
    state = 'recording'
    onerror!: () => void
    ondataavailable!: (event: { data: Blob }) => void
    start() { recorders.push(this) }
  }
  const track = { stop: vi.fn() }
  const getUserMedia = async () => ({ getTracks: () => [track], getAudioTracks: () => [track] })
  vi.stubGlobal('MediaRecorder', Recorder)
  const unmount = mountRecording(getUserMedia)
  try {
    await vi.waitFor(() => expect(recorders).toHaveLength(1))
    expect(page.startRecording).toHaveBeenCalledWith('m_1', 'uuid')
    const recorder = recorders[0]
    recorder.ondataavailable({ data: new Blob(['header']) })
    recorder.state = 'inactive'
    if (event === 'error') recorder.onerror()
    const blocked = page.shouldBlock()
    recorder.ondataavailable({ data: new Blob(['-tail']) })
    recorder.dispatchEvent(new Event('stop'))
    await vi.waitFor(() => expect(page.files).toHaveLength(1))
    expect(await page.files[0].text()).toBe('header-tail')
    expect(blocked).toBe(true)
    expect(track.stop).toHaveBeenCalledOnce()
  } finally {
    unmount()
  }
})
