import { buildHttpsMicUrl, checkMicAvailability, describeMicrophoneError } from '../utils/micAccess'
import { Dialog } from '@headlessui/react'
import { saveAs } from 'file-saver'
import { clearRecording, MAX_RECORDING_BYTES, MAX_RECORDINGS, recordingKey, recoverRecording, savePart } from '../utils/recordingBackup'
import { createLiveAudioSession } from '../utils/liveAudioSession'
import { hasFinishedRecording, isCloudLiveMeeting, needsRecovery, shouldStream } from '../utils/recognition'
import { useEffect, useMemo, useRef, useState } from 'react'
import { useBlocker, useNavigate, useSearchParams } from 'react-router-dom'
import SettingsMenu from '../components/SettingsMenu'
import BrandLogo, { BrandTitle } from '../components/BrandLogo'
import {
  buildRealtimeWsUrl,
  meetingApi,
  modelApi,
  realtimeApi,
  type FocusSegment,
  type Transcript,
} from '../services/api'
import {
  appendPartialDelta,
  displayLiveDraft,
  LIVE_DRAFT_TRIM_INTERVAL_MS,
  stripBufferOverlappingCommitted,
  stripPartialOverlappingCommitted,
  trimChunksFromHead,
  type LiveDraftChunk,
} from '../utils/liveDraftBuffer'

const MEETING_IN_PROGRESS_MESSAGE = '当前已有会议进行中，请等待会议结束'

function formatHhMmSs(ms: number) {
  const sec = Math.max(0, Math.floor(ms / 1000))
  const hh = String(Math.floor(sec / 3600)).padStart(2, '0')
  const mm = String(Math.floor((sec % 3600) / 60)).padStart(2, '0')
  const ss = String(sec % 60).padStart(2, '0')
  return `${hh}:${mm}:${ss}`
}

function formatMmSs(ms: number) {
  const sec = Math.max(0, Math.floor(ms / 1000))
  const mm = String(Math.floor(sec / 60)).padStart(2, '0')
  const ss = String(sec % 60).padStart(2, '0')
  return `${mm}:${ss}`
}

function clockHm() {
  return new Date().toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' })
}

function formatDateTime(value?: string | null) {
  if (!value) return '-'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '-'
  const yyyy = date.getFullYear()
  const mm = String(date.getMonth() + 1).padStart(2, '0')
  const dd = String(date.getDate()).padStart(2, '0')
  const hh = String(date.getHours()).padStart(2, '0')
  const mi = String(date.getMinutes()).padStart(2, '0')
  const ss = String(date.getSeconds()).padStart(2, '0')
  return `${yyyy}-${mm}-${dd} ${hh}:${mi}:${ss}`
}

function focusSegmentStartMs(seg: FocusSegment) {
  return Number(seg.startOffsetMs ?? seg.rawStartOffsetMs ?? 0)
}

function focusSegmentEndMs(seg: FocusSegment) {
  return seg.endOffsetMs ?? seg.rawEndOffsetMs ?? null
}

function transcriptRangeMs(t: Transcript): { start: number; end: number } {
  const start = Number(t.startMs ?? t.offsetMs ?? 0)
  const endRaw = Number(t.endMs ?? start)
  return { start, end: Math.max(start, endRaw) }
}

/** 用每段真实 [startMs, endMs] 与重点区间做区间重叠判断 */
function segmentOverlapsFocusRanges(
  t: Transcript,
  ranges: Array<{ start: number; end: number }>,
): boolean {
  const { start, end } = transcriptRangeMs(t)
  return ranges.some((r) => end > r.start && start < r.end)
}

/** 仅明确为 true 的算重点行，避免 undefined 与 false 被当成同类后与重点合并 */
function transcriptIsHighlight(t: Transcript): boolean {
  return t.isHighlight === true
}

function mergeTranscriptUpdate(current: Transcript, incoming: Transcript, replaceContent: boolean): Transcript {
  if (replaceContent) return incoming
  return {
    ...current,
    ...incoming,
    content: current.content,
  }
}

const speakerPalette = [
  { avatarClass: 'avatar-indigo', textClass: 'text-indigo-500', fallbackName: '张总', fallbackAvatar: '张' },
  { avatarClass: 'avatar-amber', textClass: 'text-amber-600', fallbackName: '李工', fallbackAvatar: '李' },
  { avatarClass: 'avatar-emerald', textClass: 'text-emerald-600', fallbackName: '王经理', fallbackAvatar: '王' },
  { avatarClass: 'avatar-rose', textClass: 'text-rose-500', fallbackName: '赵总', fallbackAvatar: '赵' },
]
const unknownSpeakerNames = '甲乙丙丁戊己庚辛壬癸'.split('')

function speakerSeed(text: string) {
  return Array.from(text || '发言人').reduce((sum, char) => sum + char.charCodeAt(0), 0)
}

function speakerView(name: string | null | undefined, index = 0) {
  const safeIndex = Number.isFinite(index) ? Math.abs(Math.floor(index)) : 0
  const rawName = (name || '').trim()
  const explicitUnknown = rawName.match(/^发言人\s*([甲乙丙丁戊己庚辛壬癸])$/)
  const unknownName = unknownSpeakerNames[safeIndex % unknownSpeakerNames.length]!
  const isUnknownSpeaker = !rawName || /^发言人\s*[A-Za-z甲乙丙丁戊己庚辛壬癸]?$/.test(rawName)
  const displayName = explicitUnknown?.[1] || (isUnknownSpeaker ? unknownName : rawName)
  const palette = speakerPalette[speakerSeed(displayName) % speakerPalette.length]!
  const avatarName = displayName.charAt(0) || palette.fallbackAvatar
  return { displayName, avatarName, avatarClass: palette.avatarClass, textClass: palette.textClass }
}

function transcriptSpeakerIndex(item: Transcript) {
  return speakerSeed(String(item.speakerId || item.id || item.speaker || 'unknown'))
}

function transcriptSpeakerKey(item: Transcript) {
  return String(item.speakerId || item.speaker || item.id || 'unknown')
}

export default function RealtimePage() {
  const [params] = useSearchParams()
  // Match the server's numeric aliases before selecting the tab lock or local backup.
  const pk = /^(?:m_)?(\d{1,18})$/.exec(params.get('meetingId')?.trim() || '')?.[1]
  const meetingId = pk ? 'm_' + pk.replace(/^0+(?=\d)/, '') : ''
  // Router history may change only the query. Never carry a previous meeting's audio into another.
  return <RecordingSession key={params.toString()} meetingId={meetingId} recoveryRequested={params.get('recover') === '1'} />
}

function RecordingSession({ meetingId, recoveryRequested }: { meetingId: string; recoveryRequested: boolean }) {
  const navigate = useNavigate()
  const [meetingClockMs, setMeetingClockMs] = useState(0)
  const [focusDuration, setFocusDuration] = useState('00:00')
  const [transcripts, setTranscripts] = useState<Transcript[]>([])
  const [segments, setSegments] = useState<FocusSegment[]>([])
  const [meetingTitle, setMeetingTitle] = useState('实时会议')
  const [meetingStartedAt, setMeetingStartedAt] = useState<string | null>(null)
  const [mode, setMode] = useState<'starting' | 'live' | 'recording'>('starting')
  const [cloud, setCloud] = useState(false)
  const [cloudLive, setCloudLive] = useState(false)
  const [allowFileFallback, setAllowFileFallback] = useState(false)
  const [recovered, setRecovered] = useState(false)
  const [backupWarning, setBackupWarning] = useState(false)
  const [connectionWarning, setConnectionWarning] = useState('')
  const [recordings, setRecordings] = useState<Blob[]>([])
  const [readOnly, setReadOnly] = useState(false)
  const [streamFinalized, setStreamFinalized] = useState(false)
  const [resuming, setResuming] = useState(false)
  const [incompleteBackup, setIncompleteBackup] = useState(false)
  const lockKey = useMemo(() => recordingKey(meetingId), [meetingId])
  const backupKeyRef = useRef('')
  const recordingIdRef = useRef<string>()
  const nextSegmentRef = useRef(0)
  const activePageRef = useRef(false)
  const resumingRef = useRef(false)
  const bytesRecorded = recordings.reduce((total, blob) => total + blob.size, 0)
  const cannotResume = streamFinalized || recordings.length >= MAX_RECORDINGS || bytesRecorded >= MAX_RECORDING_BYTES
  const savingRef = useRef(false)
  const fallbackRef = useRef<Promise<unknown> | null>(null)
  const elapsedRef = useRef(0)
  const lastWriteRef = useRef<Promise<unknown> | null>(null)
  const savedRef = useRef(false)
  const [isLeaving, setIsLeaving] = useState(false)
  const [error, setError] = useState('')
  const [micHttpsUrl, setMicHttpsUrl] = useState('')
  const [speakerPendingCount, setSpeakerPendingCount] = useState(0)
  /** 底部实时转录滚动缓冲（约 5s 窗口，每 2s 剔除最早 chunk） */
  const [liveDraftChunks, setLiveDraftChunks] = useState<LiveDraftChunk[]>([])
  const liveDraftDisplay = useMemo(() => displayLiveDraft(liveDraftChunks), [liveDraftChunks])
  const prevPartialRef = useRef('')
  const [audioStatus, setAudioStatus] = useState<'idle' | 'connecting' | 'ready' | 'error'>('idle')
  const unsavedAudio = audioStatus !== 'ready' ? recordings[0] : undefined
  const [focusActionPending, setFocusActionPending] = useState<'' | 'start' | 'end'>('')
  const sessionStartRef = useRef(Date.now())
  const sessionBaseOffsetMsRef = useRef(0)
  const meetingElapsedBaseMsRef = useRef(0)
  const meetingReadyWallTimeRef = useRef<number | null>(null)
  const meetingClockMsRef = useRef(0)
  const liveSessionRef = useRef<ReturnType<typeof createLiveAudioSession> | null>(null)
  const mediaStreamRef = useRef<MediaStream | null>(null)
  const recorderRef = useRef<{ recorder: MediaRecorder; stopped: Promise<void> } | null>(null)
  const blocker = useBlocker(() => !savedRef.current &&
    Boolean(recorderRef.current || (unsavedAudio && !recovered) || savingRef.current))
  const closingWsRef = useRef(false)
  const transcriptIdsRef = useRef<Set<string>>(new Set())
  const transcriptsRef = useRef<Transcript[]>([])
  const recordedChunksRef = useRef<Blob[]>([])
  const recordingMimeTypeRef = useRef('audio/webm')
  const audioUploadedRef = useRef(false)
  const stopStreamingPromiseRef = useRef<Promise<Blob | null> | null>(null)
  const audioCtxRef = useRef<AudioContext | null>(null)
  const noiseGateTimerRef = useRef<number | null>(null)
  const focusAckTimerRef = useRef<number | null>(null)
  const streamRef = useRef<HTMLDivElement>(null)

  const activeSegment = useMemo(
    () => segments.find((item) => focusSegmentEndMs(item) == null) || null,
    [segments],
  )

  const speakerViewsByKey = useMemo(() => {
    const map = new Map<string, ReturnType<typeof speakerView>>()
    let unknownIndex = 0
    transcripts.forEach((item) => {
      const key = transcriptSpeakerKey(item)
      if (map.has(key)) return
      const rawName = (item.speaker || '').trim()
      const isUnknownSpeaker = !rawName || /^发言人\s*[A-Za-z甲乙丙丁戊己庚辛壬癸]?$/.test(rawName)
      map.set(key, speakerView(item.speaker, isUnknownSpeaker ? unknownIndex++ : transcriptSpeakerIndex(item)))
    })
    return map
  }, [transcripts])

  const participantSpeakers = useMemo(() => {
    return Array.from(speakerViewsByKey.values())
      .filter((speaker, index, arr) => arr.findIndex((item) => item.displayName === speaker.displayName) === index)
      .slice(0, 4)
  }, [speakerViewsByKey])

  const focusBoundariesFromSegments = useMemo(() => {
    const list: Array<{
      id: string
      type: 'start' | 'end'
      text: string
      time: string
      offsetMs: number
      note?: string
    }> = []
    segments.forEach((seg) => {
      const startMs = focusSegmentStartMs(seg)
      const endMs = focusSegmentEndMs(seg) == null ? null : Number(focusSegmentEndMs(seg))
      const startDurationLabel = formatHhMmSs(startMs)
      list.push({
        id: `start-${seg.segmentId}`,
        type: 'start',
        text: `从 ${startDurationLabel} 开始标记重点`,
        time: startDurationLabel,
        offsetMs: startMs,
        note:
          seg.boundaryStatus === 'processing'
            ? '重点边界正在校准中'
            : seg.boundaryStatus === 'pending_full_audio'
              ? '边界校准将在完整录音上传后完成'
              : seg.boundaryStatus === 'failed'
                ? '边界校准失败，当前先使用原始打点'
                : undefined,
      })
      if (endMs != null) {
        const durationMs = Math.max(0, endMs - startMs)
        const endReason = seg.endReason
        const endDurationLabel = formatHhMmSs(endMs)
        list.push({
          id: `end-${seg.segmentId}`,
          type: 'end',
          text: `重点段结束 · 持续 ${formatMmSs(durationMs)}${endReason === 'meetingEnded' ? '（因会议结束自动收口）' : ''}`,
          time: endDurationLabel,
          offsetMs: endMs,
          note:
            seg.boundaryStatus === 'processing'
              ? '边界校准中'
              : seg.boundaryStatus === 'pending_full_audio'
                ? '边界校准将在完整录音上传后完成'
                : seg.boundaryStatus === 'failed'
                  ? '边界校准失败，当前先使用原始打点'
                  : seg.boundaryStatus === 'resolved'
                    ? `已按${seg.boundarySource === 'uploaded_audio' ? '完整录音' : '实时缓冲'}校准边界`
                    : undefined,
        })
      }
    })
    return list.sort((a, b) => a.offsetMs - b.offsetMs)
  }, [segments])

  function getSessionElapsedMs() {
    return Math.floor(sessionBaseOffsetMsRef.current + Math.max(0, Date.now() - sessionStartRef.current))
  }

  function transcriptTime(item: Transcript) {
    if (item.timestamp) return item.timestamp
    const ms = Number(item.startMs ?? item.offsetMs ?? 0)
    return formatHhMmSs(ms)
  }

  function replaceOrAppendSegment(list: FocusSegment[], next: FocusSegment) {
    const idx = list.findIndex((seg) => seg.segmentId === next.segmentId)
    if (idx === -1) return [...list, next]
    const merged = { ...list[idx], ...next }
    return list.map((seg, currentIdx) => (currentIdx === idx ? merged : seg))
  }

  function getMeetingClockMs() {
    const readyWallTime = meetingReadyWallTimeRef.current
    if (readyWallTime == null) {
      return Math.max(meetingClockMsRef.current, meetingElapsedBaseMsRef.current, sessionBaseOffsetMsRef.current)
    }
    return Math.max(meetingElapsedBaseMsRef.current + (Date.now() - readyWallTime), meetingClockMsRef.current)
  }

  function setMeetingClockBase(offsetMs: number) {
    const next = Math.max(0, Math.floor(offsetMs))
    meetingElapsedBaseMsRef.current = next
    meetingReadyWallTimeRef.current = Date.now()
    meetingClockMsRef.current = next
    setMeetingClockMs(next)
  }

  function bumpMeetingClockFloor(offsetMs: number) {
    const next = Math.max(offsetMs, getMeetingClockMs())
    meetingElapsedBaseMsRef.current = next
    meetingReadyWallTimeRef.current = Date.now()
    meetingClockMsRef.current = next
    setMeetingClockMs(next)
  }

  function clearFocusAckTimeout() {
    if (focusAckTimerRef.current != null) {
      window.clearTimeout(focusAckTimerRef.current)
      focusAckTimerRef.current = null
    }
  }

  function scheduleFocusAckTimeout(expectedAction: 'start' | 'end') {
    clearFocusAckTimeout()
    focusAckTimerRef.current = window.setTimeout(() => {
      setFocusActionPending((current) => (current === expectedAction ? '' : current))
      if (meetingId) {
        void refreshRealtimeData(meetingId)
      }
      setError('重点状态已自动刷新，请重试一次')
    }, 5000)
  }

  function scrollToBottom(smooth?: boolean) {
    const el = streamRef.current
    if (!el) return
    el.scrollTo({ top: el.scrollHeight, behavior: smooth && !window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'smooth' : 'auto' })
  }

  async function refreshRealtimeData(id: string) {
    const [transcriptRows, focusRows] = await Promise.all([
      realtimeApi.listTranscripts(id),
      realtimeApi.listFocusSegments(id),
    ])
    const seen = new Set<string>()
    const deduped = transcriptRows.filter((item) => {
      if (!item.id || seen.has(item.id)) return false
      seen.add(item.id)
      return true
    })
    transcriptIdsRef.current = seen
    setTranscripts(deduped)
    setSegments(focusRows)
  }

  function sendFocusWs(
    type: 'start_focus' | 'end_focus',
    segmentCode?: string,
    extraPayload?: Record<string, string | number | null | undefined>,
  ) {
    const ws = liveSessionRef.current?.ws
    if (ws && ws.readyState === WebSocket.OPEN) {
      const msg: Record<string, string | number | null | undefined> = { type }
      if (segmentCode) msg.segmentCode = segmentCode
      if (extraPayload) {
        Object.assign(msg, extraPayload)
      }
      ws.send(JSON.stringify(msg))
      return true
    }
    return false
  }

  async function saveFocus(request: Promise<FocusSegment>, previous: FocusSegment[]) {
    try {
      const updated = await request
      setSegments(old => replaceOrAppendSegment(old, updated))
    } catch {
      setSegments(previous)
      setError('重点标记未能保存，请检查网络后重试。录音仍在继续。')
      try {
        setSegments(await realtimeApi.listFocusSegments(meetingId))
      } catch { /* Keep the last confirmed state offline. */ }
    } finally {
      setFocusActionPending('')
    }
  }

  async function startFocus() {
    if (!meetingId || activeSegment || focusActionPending) return
    setError('')
    const offsetMs = getMeetingClockMs()
    const segmentId = `seg_${meetingId.replace(/^m_/, '')}_${Date.now()}`
    const optimistic: FocusSegment = {
      segmentId,
      meetingId,
      startOffsetMs: offsetMs,
      endOffsetMs: null,
      rawStartOffsetMs: offsetMs,
      rawEndOffsetMs: null,
      startClockHm: clockHm(),
      boundaryStatus: 'raw',
      boundarySource: null,
    }
    setSegments((old) => replaceOrAppendSegment(old, optimistic))
    setFocusActionPending('start')
    if (mode !== 'live') {
      return saveFocus(realtimeApi.startFocusSegment(meetingId, {
        segmentId, startOffsetMs: offsetMs, startClockHm: optimistic.startClockHm,
      }), segments)
    }
    scheduleFocusAckTimeout('start')
    const sent = sendFocusWs('start_focus', segmentId, {
      clientOffsetMs: offsetMs,
      startClockHm: optimistic.startClockHm,
      createdBy: '管理员',
    })
    if (!sent) {
      clearFocusAckTimeout()
      setFocusActionPending('')
      setSegments((old) => old.filter((item) => item.segmentId !== segmentId))
      setError('实时通道未就绪，暂时无法开始重点')
      return
    }
  }

  async function endFocus(reason: 'manual' | 'meetingEnded') {
    if (!meetingId || !activeSegment || focusActionPending) return
    setError('')
    const endingSegId = activeSegment.segmentId
    const offsetMs = getMeetingClockMs()
    setFocusActionPending('end')
    setSegments((old) =>
      old.map((seg) =>
        seg.segmentId !== endingSegId
          ? seg
          : {
              ...seg,
              rawEndOffsetMs: offsetMs,
              endOffsetMs: offsetMs,
              endReason: reason,
              boundaryStatus: 'processing',
            },
      ),
    )
    if (mode !== 'live') {
      return saveFocus(realtimeApi.endFocusSegment(meetingId, endingSegId, {
        endOffsetMs: offsetMs, endReason: reason,
      }), segments)
    }
    scheduleFocusAckTimeout('end')
    const sent = sendFocusWs('end_focus', endingSegId, {
      clientOffsetMs: offsetMs,
      endReason: reason,
    })
    if (!sent) {
      clearFocusAckTimeout()
      setFocusActionPending('')
      setSegments((old) =>
        old.map((seg) =>
          seg.segmentId !== endingSegId
            ? seg
            : {
                ...seg,
                rawEndOffsetMs: null,
                endOffsetMs: null,
                endReason: undefined,
                boundaryStatus: 'raw',
              },
        ),
      )
      setError('实时通道未就绪，暂时无法结束重点')
      return
    }
  }

  function recordingExtension(mimeType: string) {
    const value = (mimeType || '').toLowerCase()
    if (value.includes('ogg')) return 'ogg'
    if (value.includes('wav')) return 'wav'
    if (value.includes('mp4')) return 'mp4'
    return 'webm'
  }

  function recordingName(blob: Blob, index: number) {
    const ext = recordingExtension(blob.type || recordingMimeTypeRef.current)
    return `realtime-${meetingId}-${String(index + 1).padStart(2, '0')}.${ext}`
  }

  async function uploadRecordedAudio(audio: Blob[]) {
    if (audioUploadedRef.current) return
    const files = audio.map((blob, index) => new File([blob], recordingName(blob, index), {
      type: blob.type || recordingMimeTypeRef.current,
    }))
    await meetingApi.uploadRealtimeAudio(meetingId, files, Math.ceil(elapsedRef.current / 1000), recordingIdRef.current)
    audioUploadedRef.current = true
  }

  async function stopAudioStreaming() {
    if (stopStreamingPromiseRef.current) {
      return stopStreamingPromiseRef.current
    }
    closingWsRef.current = true
    clearFocusAckTimeout()
    setFocusActionPending('')
    const capture = recorderRef.current
    if (capture) {
      elapsedRef.current = getSessionElapsedMs()
      meetingClockMsRef.current = getMeetingClockMs()
      meetingReadyWallTimeRef.current = null
      setAudioStatus('idle')
    }
    const mediaStream = mediaStreamRef.current
    const session = liveSessionRef.current
    recorderRef.current = null
    mediaStreamRef.current = null

    const stopPromise = (async () => {
      if (capture) {
        // On a recorder error, state becomes inactive before the final dataavailable and stop.
        try {
          if (capture.recorder.state !== 'inactive') capture.recorder.stop()
          await capture.stopped
        } catch { /* Save the available chunks if the browser rejects stop(). */ }
      }
      const recordedBlob = capture && recordedChunksRef.current.length
        ? new Blob(recordedChunksRef.current, { type: recordingMimeTypeRef.current })
        : null
      mediaStream?.getTracks().forEach((track) => track.stop())
      if (noiseGateTimerRef.current != null) {
        window.clearInterval(noiseGateTimerRef.current)
        noiseGateTimerRef.current = null
      }
      if (audioCtxRef.current) {
        void audioCtxRef.current.close()
        audioCtxRef.current = null
      }
      await session?.finish()
      session?.ws.close()
      liveSessionRef.current = null
      prevPartialRef.current = ''
      setLiveDraftChunks([])
      await lastWriteRef.current
      return recordedBlob
    })()

    stopStreamingPromiseRef.current = stopPromise
    try {
      return await stopPromise
    } finally {
      stopStreamingPromiseRef.current = null
    }
  }

  async function interruptRecording(reason: string) {
    if (closingWsRef.current) return
    // Keep navigation and saving prior segments blocked while waiting for the final packet and WS.
    savingRef.current = true
    setIsLeaving(true)
    try {
      const blob = await stopAudioStreaming()
      if (blob?.size) setRecordings(previous => [...previous, blob])
    } finally {
      setAudioStatus('error')
      setError(reason)
      setIsLeaving(false)
      savingRef.current = false
    }
  }

  function fallBackToRecording(id: string, ws: WebSocket | null) {
    if (closingWsRef.current || !recorderRef.current || (liveSessionRef.current?.ws ?? null) !== ws || fallbackRef.current) return
    liveSessionRef.current = null
    ws?.close()
    clearFocusAckTimeout()
    setFocusActionPending('')
    setMode('recording')
    setLiveDraftChunks([])
    setError('实时转写已中断，录音仍在继续。')
    fallbackRef.current = meetingApi.startRecording(id, recordingIdRef.current).catch(() => {
      if (!closingWsRef.current) setConnectionWarning('暂时无法同步录音状态，录音仍保留在本机。')
    })
  }

  function openLiveTranscription(id: string, token: string, isCloud: boolean) {
    const wsUrl = buildRealtimeWsUrl(id, token, recordingIdRef.current)
    const ws = new WebSocket(wsUrl)
    const format = isCloud ? recordingExtension(recordingMimeTypeRef.current) : undefined
    const session = createLiveAudioSession(ws, recordedChunksRef.current, id, format)
    liveSessionRef.current = session
    ws.onopen = () => {
      if (liveSessionRef.current !== session || closingWsRef.current) return
      try { session.flush() } catch { fallBackToRecording(id, ws) }
    }
    const readyTimeout = window.setTimeout(() => fallBackToRecording(id, ws), 30000)
    ws.onerror = () => fallBackToRecording(id, ws)
    ws.onclose = () => {
      window.clearTimeout(readyTimeout)
      fallBackToRecording(id, ws)
    }
    ws.onmessage = (event) => {
      if (liveSessionRef.current !== session || closingWsRef.current) return
      if (typeof event.data !== 'string') return
      try {
        const payload = JSON.parse(event.data) as {
          type: string
          text?: string
          data?: Transcript | unknown[]
          status?: string
          code?: string
          message?: string
          meetingElapsedMs?: number
          sessionBaseOffsetMs?: number
          activeFocusSegment?: FocusSegment | null
          segment?: FocusSegment | null
          segmentCode?: string
          segmentId?: number
          action?: 'started' | 'ended'
          offsetMs?: number
          updateSource?: string
          replaceContent?: boolean
          startMs?: number
          endMs?: number
          pendingCount?: number
        }
        if (payload.type === 'speaker_pending') {
          setSpeakerPendingCount(Math.max(0, Number(payload.pendingCount) || 0))
          return
        }
        if (payload.type === 'partial_transcript') {
          const prev = prevPartialRef.current
          const stripped = stripPartialOverlappingCommitted(
            payload.text || '',
            transcriptsRef.current,
          )
          prevPartialRef.current = stripped
          setLiveDraftChunks((chunks) =>
            appendPartialDelta(chunks, prev, stripped, Date.now()),
          )
          return
        }
        if (payload.type === 'transcript_update' && payload.data) {
          const row = payload.data as Transcript
          const replaceContent =
            payload.replaceContent === true ||
            payload.updateSource === 'qwen_final' ||
            payload.updateSource === 'funasr_append' ||
            payload.updateSource === 'funasr_recommit' ||
            payload.updateSource === 'batch_optimize'
          setTranscripts((old) => {
            const next = old.map((item) =>
              item.id === row.id ? mergeTranscriptUpdate(item, row, replaceContent) : item,
            )
            transcriptsRef.current = next
            if (replaceContent) {
              setLiveDraftChunks((chunks) => stripBufferOverlappingCommitted(chunks, next))
              prevPartialRef.current = ''
            }
            return next
          })
          bumpMeetingClockFloor(Number(row.endMs ?? row.startMs ?? row.offsetMs ?? 0))
          return
        }
        if (payload.type === 'transcript_delete' && payload.segmentId) {
          const delId = String(payload.segmentId)
          transcriptIdsRef.current.delete(delId)
          setTranscripts((old) => old.filter((item) => item.id !== delId))
          return
        }
        if (payload.type === 'final_transcript' && payload.data) {
          const row = payload.data as Transcript
          if (!row.id || transcriptIdsRef.current.has(row.id)) {
            return
          }
          transcriptIdsRef.current.add(row.id)
          setTranscripts((old) => {
            const next = [...old, row]
            transcriptsRef.current = next
            setLiveDraftChunks((chunks) => stripBufferOverlappingCommitted(chunks, next))
            prevPartialRef.current = ''
            return next
          })
          bumpMeetingClockFloor(Number(row.endMs ?? row.startMs ?? row.offsetMs ?? 0))
          return
        }
        if (payload.type === 'keyword_update') return
        if (payload.type === 'focus_ack') {
          clearFocusAckTimeout()
          setFocusActionPending('')
          const serverMs = Number(payload.offsetMs ?? 0)
          if (serverMs > 0) {
            bumpMeetingClockFloor(serverMs)
          }
          if (payload.status && payload.status !== 'ok') {
            setError(payload.message || '重点操作未完成，请重试')
          }
          if (payload.segment) {
            setSegments((old) => {
              const filtered =
                payload.action === 'started'
                  ? old.filter((seg) => seg.segmentId === payload.segment!.segmentId || focusSegmentEndMs(seg) != null)
                  : old
              return replaceOrAppendSegment(filtered, payload.segment!)
            })
            return
          }
          const code = payload.segmentCode || ''
          setSegments((old) =>
            old.map((seg) => {
              if (code && seg.segmentId !== code) return seg
              if (!code) {
                const segEnded = focusSegmentEndMs(seg) != null
                if (payload.action === 'started' && segEnded) return seg
                if (payload.action === 'ended' && !segEnded) return seg
              }
              if (payload.action === 'started') {
                return { ...seg, startOffsetMs: serverMs, rawStartOffsetMs: serverMs, boundaryStatus: 'raw' }
              }
              return {
                ...seg,
                endOffsetMs: serverMs,
                rawEndOffsetMs: serverMs,
                boundaryStatus: 'processing',
              }
            }),
          )
          return
        }
        if (payload.type === 'focus_reconciled' && payload.segment) {
          setSegments((old) => replaceOrAppendSegment(old, payload.segment!))
          return
        }
        if (payload.type === 'ready') {
          window.clearTimeout(readyTimeout)
          setMode('live')
          const base = payload.sessionBaseOffsetMs
          if (typeof base === 'number' && Number.isFinite(base)) {
            sessionBaseOffsetMsRef.current = Math.max(sessionBaseOffsetMsRef.current, base)
          }
          const elapsedMs = typeof payload.meetingElapsedMs === 'number' ? payload.meetingElapsedMs : base || 0
          bumpMeetingClockFloor(Math.max(elapsedMs, base || 0))
          if (payload.activeFocusSegment) {
            setSegments((old) => replaceOrAppendSegment(old, payload.activeFocusSegment!))
          }
          return
        }
        if (payload.type === 'error' || payload.type === 'session_closed') {
          if (payload.code === 'MEETING_IN_PROGRESS') {
            void interruptRecording(MEETING_IN_PROGRESS_MESSAGE)
            return
          }
          fallBackToRecording(id, ws)
        }
      } catch {
        // ignore parse error
      }
    }
    return ws
  }

  function createGatedStream(stream: MediaStream) {
    const AudioCtx = typeof window !== 'undefined'
      ? (window.AudioContext || (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext)
      : undefined
    if (!AudioCtx) return stream
    const audioCtx = new AudioCtx()
    audioCtxRef.current = audioCtx
    const source = audioCtx.createMediaStreamSource(stream)
    const analyser = audioCtx.createAnalyser()
    analyser.fftSize = 2048
    const gateNode = audioCtx.createGain()
    const destination = audioCtx.createMediaStreamDestination()
    source.connect(analyser)
    analyser.connect(gateNode)
    gateNode.connect(destination)

    const rmsBuffer = new Float32Array(analyser.fftSize)
    const NOISE_GATE_THRESHOLD = 0.015
    const HOLD_MS = 400
    let gateOpen = false
    let holdUntil = 0
    noiseGateTimerRef.current = window.setInterval(() => {
      analyser.getFloatTimeDomainData(rmsBuffer)
      let sum = 0
      for (let i = 0; i < rmsBuffer.length; i++) sum += rmsBuffer[i] * rmsBuffer[i]
      const rms = Math.sqrt(sum / rmsBuffer.length)
      const now = performance.now()
      if (rms >= NOISE_GATE_THRESHOLD) {
        holdUntil = now + HOLD_MS
        if (!gateOpen) {
          gateNode.gain.linearRampToValueAtTime(1, audioCtx.currentTime + 0.02)
          gateOpen = true
        }
      } else if (now > holdUntil && gateOpen) {
        gateNode.gain.linearRampToValueAtTime(0, audioCtx.currentTime + 0.05)
        gateOpen = false
      }
    }, 30)

    return destination.stream
  }

  function sameRecordingAccount() {
    // localStorage is shared by tabs. A login can change during detail loading,
    // IndexedDB recovery or the microphone permission prompt.
    if (recordingKey(meetingId) === lockKey) return true
    setAudioStatus('error')
    setError('登录账号已切换，请使用原账号重新进入会议。')
    return false
  }

  async function startAudioStreaming(
    id: string, live: boolean, isCloud: boolean, cancelled: () => boolean, resumeOffsetMs?: number,
  ) {
    closingWsRef.current = false
    recordedChunksRef.current = []
    audioUploadedRef.current = false
    fallbackRef.current = null
    const token = localStorage.getItem('token')
    if (!token) {
      setError('登录态已失效，请重新登录')
      return
    }
    setMicHttpsUrl('')
    const hasGum = typeof navigator.mediaDevices?.getUserMedia === 'function'
    const isSecure = typeof window !== 'undefined' ? window.isSecureContext : undefined
    const availability = checkMicAvailability({
      hasGetUserMedia: hasGum,
      isSecureContext: isSecure,
    })
    if (!availability.ok) {
      setError(availability.message)
      if (availability.code === 'insecure_context' && typeof window !== 'undefined' && window.location) {
        setMicHttpsUrl(buildHttpsMicUrl(window.location.hostname, window.location.pathname))
      }
      setAudioStatus('error')
      return
    }
    setAudioStatus('connecting')
    try {
      // 2026-05-13 Round 1 修复：浏览器内置降噪 / AGC 是为人声通话设计，
      // 会主动剪掉低音量音节、压缩动态范围，FunASR paraformer-zh 训练数据是
      // 干净 16k 录音，对这种"被 RNN 处理过"的音频准确率显著下降。
      // 关闭 NS/AGC 让模型看原始声学信号；仅保留回声消除（多人开会必要）。
      // sampleRate 显式指定 16000 减少重采样误差。
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          channelCount: 1,
          echoCancellation: true,
          noiseSuppression: false,
          autoGainControl: false,
          sampleRate: 16000,
        },
      })
      if (cancelled() || !sameRecordingAccount()) {
        stream.getTracks().forEach(track => track.stop())
        return
      }
      mediaStreamRef.current = stream
      const recordStream = live && !isCloud && typeof AudioContext !== 'undefined' ? createGatedStream(stream) : stream

      if (typeof MediaRecorder === 'undefined') {
        stream.getTracks().forEach(track => track.stop())
        setAudioStatus('error')
        setError('当前浏览器不支持录音编码（MediaRecorder），请使用新版 Chrome、Edge 或 Safari 浏览器。')
        return
      }
      const preferred = 'audio/webm;codecs=opus'
      const mimeType = MediaRecorder.isTypeSupported(preferred) ? preferred : ''
      // 2026-05-13 Round 1 修复：MediaRecorder 默认 opus 码率约 32kbps，
      // 对中文 ASR 是灾难性低码率（语义信息严重丢失）。提到 128kbps 后
      // 听感与 ASR 准确率均显著提升；上行带宽 16KB/s 仍在合理范围。
      const recorderOptions: MediaRecorderOptions = mimeType
        ? { mimeType, audioBitsPerSecond: 128000 }
        : { audioBitsPerSecond: 128000 }
      const recorder = new MediaRecorder(recordStream, recorderOptions)
      if (!live && resumeOffsetMs === undefined) {
        await meetingApi.startRecording(id, recordingIdRef.current)
        if (cancelled()) return
        if (!sameRecordingAccount()) {
          await stopAudioStreaming()
          return
        }
      }
      recordingMimeTypeRef.current = recorder.mimeType || mimeType || 'audio/webm'
      const segment = nextSegmentRef.current
      const key = backupKeyRef.current
      recorder.ondataavailable = (ev: BlobEvent) => {
        if (!ev.data.size) return
        const index = recordedChunksRef.current.push(ev.data) - 1
        lastWriteRef.current = savePart(key, {
          audio: ev.data, index, segment, mimeType: recordingMimeTypeRef.current,
          elapsedMs: closingWsRef.current ? elapsedRef.current : getSessionElapsedMs(),
        }).catch(() => setBackupWarning(true))
        const session = liveSessionRef.current
        if (!session) return
        try { session.flush() } catch { fallBackToRecording(id, session.ws) }
      }
      recorder.onerror = () => void interruptRecording('录音设备出现异常，录音已停止。')
      stream.getAudioTracks().forEach(track => {
        track.onended = () => void interruptRecording('麦克风已断开，录音已停止。')
      })
      const stopped = new Promise<void>(resolve => {
        recorder.addEventListener('stop', () => {
          window.setTimeout(resolve, 0)
          if (!closingWsRef.current) void interruptRecording('录音意外停止，请保存已有录音。')
        }, { once: true })
      })
      recorder.start(live ? (isCloud ? 400 : 2000) : 1000)
      recorderRef.current = { recorder, stopped }
      nextSegmentRef.current++
      sessionStartRef.current = Date.now()
      sessionBaseOffsetMsRef.current = resumeOffsetMs ?? 0
      setMeetingClockBase(sessionBaseOffsetMsRef.current)
      setRecovered(false)
      setAudioStatus('ready')
      if (resumeOffsetMs === undefined) setMeetingStartedAt(new Date(sessionStartRef.current).toISOString())
      if (live) {
        // Start capture before model preparation, and never gate saving on ASR startup.
        try {
          const ws = openLiveTranscription(id, token, isCloud)
          if (!isCloud) void modelApi.ensureRealtime().then(result => {
            if (result.success === false) fallBackToRecording(id, ws)
          }).catch(() => fallBackToRecording(id, ws))
        } catch { fallBackToRecording(id, liveSessionRef.current?.ws ?? null) }
      } else {
        setMode('recording')
      }
    } catch (err) {
      if (cancelled()) return
      await stopAudioStreaming()
      setAudioStatus('error')
      const apiError = (err as { response?: { data?: { error?: string } } })?.response?.data?.error
      setError(apiError || describeMicrophoneError(err))
    }
  }

  async function resumeRecording() {
    if (!meetingId || readOnly || !recovered || cannotResume || resumingRef.current || savingRef.current) return
    if (!sameRecordingAccount()) return
    resumingRef.current = true
    setResuming(true)
    setError('')
    try {
      const { meeting } = await meetingApi.resume(meetingId, elapsedRef.current, recordingIdRef.current)
      if (!activePageRef.current || !sameRecordingAccount()) return
      if (meeting.isOwner === false || meeting.cloudStreamFinalized || hasFinishedRecording(meeting) ||
          (recordingIdRef.current && meeting.recordingId !== recordingIdRef.current)) {
        setStreamFinalized(true)
        setError('会议状态已更改，无法继续录音。请先下载已有录音。')
        return
      }
      const base = Math.max(elapsedRef.current, meeting.resumeOffsetMs || 0)
      // The resume endpoint closes any outstanding focus before new audio starts.
      setSegments(previous => previous.map(segment => {
        if (focusSegmentEndMs(segment) != null) return segment
        const end = Math.max(base, focusSegmentStartMs(segment))
        return { ...segment, endOffsetMs: end, rawEndOffsetMs: end, endReason: 'interrupted', boundaryStatus: 'pending_full_audio' }
      }))
      const live = shouldStream(meeting)
      setMode(live ? 'starting' : 'recording')
      await startAudioStreaming(meetingId, live, meeting.recognitionEngine === 'volcengine',
        () => !activePageRef.current, base)
    } catch (err) {
      const data = (err as { response?: { data?: { error?: string } } })?.response?.data
      setError(data?.error || '暂时无法继续录音，请稍后重试。')
    } finally {
      resumingRef.current = false
      setResuming(false)
    }
  }

  async function endMeeting() {
    if (!meetingId || readOnly || savingRef.current || resumingRef.current) return
    savingRef.current = true
    setIsLeaving(true)
    setRecovered(false)
    setError('')
    setConnectionWarning('')
    try {
      const focusDone = activeSegment && recorderRef.current ? endFocus('meetingEnded') : undefined
      const latest = recorderRef.current ? await stopAudioStreaming() : null
      const audio = latest ? [...recordings, latest] : recordings
      setRecordings(audio)
      await focusDone
      // A cloud session may already be committed even when the ACK was lost.
      // Upload independently; only the server can verify whether the full stream matches.
      if (!cloudLive) await fallbackRef.current
      if (!audio.length) {
        setAudioStatus('error')
        setError('没有采集到声音，会议尚未结束。请检查麦克风后重试。')
        return
      }
      if (audio.length > MAX_RECORDINGS || audio.reduce((n, blob) => n + blob.size, 0) > MAX_RECORDING_BYTES) {
        setError('录音超过 32 段或 200 MiB，无法合并上传，请逐段下载。')
        return
      }
      await uploadRecordedAudio(audio)
      await meetingApi.end(meetingId, recordingIdRef.current)
      await clearRecording(backupKeyRef.current).catch(() => undefined)
      savedRef.current = true
      setRecordings([])
      if (blocker.state === 'blocked') blocker.proceed()
      else navigate(`/summary?meetingId=${encodeURIComponent(meetingId)}`, { replace: true })
    } catch (err) {
      const response = (err as { response?: { status?: number; data?: { error?: string } } })?.response
      setError(response?.status === 401 ? '登录已过期。请先下载录音，再重新登录。'
        : response?.data?.error || (audioUploadedRef.current
          ? '录音已上传，结束会议失败，请重试。'
          : '录音尚未上传。请重试保存，或先下载录音。'))
    } finally {
      setIsLeaving(false)
      savingRef.current = false
      if (!savedRef.current) blocker.reset?.()
    }
  }

  function requestLeave(path: string) {
    if (!savingRef.current && !resumingRef.current) navigate(path)
  }

  useEffect(() => {
    if (!meetingId) {
      navigate('/meetings')
      return
    }
    // StrictMode may clean up during an async load. Never reopen the microphone after unmount.
    let cancelled = false
    activePageRef.current = true
    savedRef.current = false
    transcriptIdsRef.current = new Set()
    transcriptsRef.current = []
    prevPartialRef.current = ''
    setLiveDraftChunks([])
    setTranscripts([])
    const load = async () => {
      const prevStop = stopStreamingPromiseRef.current
      if (prevStop) {
        try {
          await prevStop
        } catch {
          /* ignore */
        }
      }
      if (cancelled) return
      setError('')
      try {
        const detail = await meetingApi.detail(meetingId)
        if (cancelled || !sameRecordingAccount()) return
        setMeetingTitle(detail.title || '实时会议')
        setMeetingStartedAt(detail.startedAt || detail.createdAt || null)
        if (hasFinishedRecording(detail)) {
          navigate(`/summary?meetingId=${encodeURIComponent(meetingId)}`, { replace: true })
          return
        }
        const isCloud = detail.recognitionEngine === 'volcengine'
        const live = shouldStream(detail)
        setCloud(isCloud)
        setCloudLive(isCloudLiveMeeting(detail))
        setAllowFileFallback(detail.cloudFileFallback === true)
        const rows = detail.transcripts || []
        transcriptIdsRef.current = new Set(rows.map(item => item.id))
        setTranscripts(rows)
        setSegments(detail.focusSegments || [])
        if (detail.isOwner === false) {
          setReadOnly(true)
          return
        }
        setStreamFinalized(Boolean(detail.cloudStreamFinalized))
        recordingIdRef.current = detail.recordingId || undefined
        backupKeyRef.current = recordingKey(meetingId, detail.recordingId)
        const resumeRequired = recoveryRequested || needsRecovery(detail) ||
          Boolean(detail.transcripts?.length || detail.focusSegments?.length)
        let backup
        try {
          backup = await recoverRecording(backupKeyRef.current)
        } catch {
          if (cancelled) return
          if (resumeRequired) {
            setAudioStatus('error')
            setError('无法读取本机录音缓存。请回到原浏览器，或检查网站存储权限后重试。')
            return
          }
          setBackupWarning(true)
        }
        if (cancelled || !sameRecordingAccount()) return
        if (backup || resumeRequired) {
          setRecovered(true)
          setRecordings(backup?.recordings || [])
          nextSegmentRef.current = backup?.nextSegment || 0
          setIncompleteBackup(Boolean(backup?.incomplete))
          elapsedRef.current = meetingClockMsRef.current = backup?.elapsedMs || 0
          setMeetingClockMs(elapsedRef.current)
          return
        }
        await startAudioStreaming(meetingId, live, isCloud, () => cancelled)
      } catch (err: unknown) {
        if (cancelled) return
        const message =
          (err as { response?: { data?: { error?: string } } })?.response?.data?.error ||
          '加载实时数据失败'
        setAudioStatus('error')
        setError(message)
      }
    }
    let release: (() => void) | undefined
    // StrictMode replays effects before handing control back to the browser. Only
    // the surviving mount should request the lock, or it can conflict with itself.
    queueMicrotask(() => {
      if (cancelled) return
      if (!navigator.locks || !lockKey) {
        void load()
        return
      }
      void navigator.locks.request(lockKey, { ifAvailable: true }, async lock => {
        if (cancelled) return
        if (!lock) {
          setError('本场会议已在其他标签页打开，请回到原标签页继续录音。')
          setAudioStatus('error')
          return
        }
        const done = new Promise<void>(resolve => { release = resolve })
        // A permission prompt can remain unanswered after navigation. Cleanup
        // releases the lock independently and load() discards any late stream.
        void load()
        await done
      }).catch(() => setError('无法锁定本场录音，请关闭其他录音窗口后重试。'))
    })
    return () => {
      cancelled = true
      activePageRef.current = false
      clearFocusAckTimeout()
      void stopAudioStreaming().finally(() => release?.())
    }
  }, [meetingId, navigate, lockKey, recoveryRequested]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if ((!unsavedAudio || recovered) && audioStatus !== 'ready' && !isLeaving) return
    const handleBeforeUnload = (event: BeforeUnloadEvent) => {
      event.preventDefault()
      event.returnValue = ''
    }
    window.addEventListener('beforeunload', handleBeforeUnload)
    return () => {
      window.removeEventListener('beforeunload', handleBeforeUnload)
    }
  }, [unsavedAudio, audioStatus, isLeaving, recovered])

  useEffect(() => {
    const timer = window.setInterval(() => {
      const audioNowMs = getMeetingClockMs()
      meetingClockMsRef.current = audioNowMs
      setMeetingClockMs(audioNowMs)
      if (activeSegment) {
        setFocusDuration(formatMmSs(Math.max(0, audioNowMs - focusSegmentStartMs(activeSegment))))
      } else {
        setFocusDuration('00:00')
      }
    }, 250)
    return () => window.clearInterval(timer)
  }, [activeSegment])

  useEffect(() => {
    if (!meetingId || mode !== 'recording' || audioStatus !== 'ready') return
    const timer = window.setInterval(async () => {
      try {
        await meetingApi.recordingHeartbeat(meetingId, recordingIdRef.current)
        setConnectionWarning('')
      } catch {
        setConnectionWarning('暂时无法同步录音状态，录音仍保留在本机。')
      }
    }, 45000)
    return () => window.clearInterval(timer)
  }, [meetingId, mode, audioStatus])

  useEffect(() => {
    const id = window.setInterval(() => {
      setLiveDraftChunks((chunks) => trimChunksFromHead(chunks))
    }, LIVE_DRAFT_TRIM_INTERVAL_MS)
    return () => window.clearInterval(id)
  }, [])

  useEffect(() => {
    transcriptsRef.current = transcripts
  }, [transcripts])

  useEffect(() => {
    if (audioStatus === 'ready') scrollToBottom(true)
    else if (streamRef.current) streamRef.current.scrollTop = 0
  }, [transcripts, liveDraftDisplay, segments, audioStatus])

  const waveDelays = [0.1, 0.3, 0.5, 0.2, 0.4, 0.6, 0.3, 0.5, 0.2, 0.1]

  const renderedItems = useMemo(() => {
    type RenderItem =
      | { kind: 'boundary'; id: string; type: 'start' | 'end'; text: string; time: string; offsetMs: number; note?: string }
      | { kind: 'transcript'; item: Transcript; offsetMs: number; highlighted: boolean }
      | { kind: 'placeholder'; id: string; offsetMs: number; highlighted: boolean; title: string; note: string }
    const boundaries = focusBoundariesFromSegments
    const orderedSegments = [...segments].sort(
      (a, b) => focusSegmentStartMs(a) - focusSegmentStartMs(b),
    )
    const orderedTranscripts = [...transcripts].sort(
      (a, b) =>
        Number(a.startMs ?? a.offsetMs ?? 0) - Number(b.startMs ?? b.offsetMs ?? 0),
    )
    const focusSegmentRanges = orderedSegments
      .filter((s) => focusSegmentEndMs(s) != null)
      .map((s) => ({ start: focusSegmentStartMs(s), end: Number(focusSegmentEndMs(s)!) }))
    const currentActiveSegment = orderedSegments.find((s) => focusSegmentEndMs(s) == null) || null
    const activeRange = currentActiveSegment
      ? { start: focusSegmentStartMs(currentActiveSegment), end: Number.POSITIVE_INFINITY }
      : null
    const allRanges = [...focusSegmentRanges]
    if (activeRange) allRanges.push(activeRange)

    const placeholders: RenderItem[] = []
    if (mode === 'live') orderedSegments.forEach((seg, idx) => {
      const startMs = focusSegmentStartMs(seg)
      const endMs = focusSegmentEndMs(seg)
      const nextStartMs =
        idx < orderedSegments.length - 1 ? focusSegmentStartMs(orderedSegments[idx + 1]!) : Number.POSITIVE_INFINITY

      const hasFocusTranscript = orderedTranscripts.some((row) => {
        const rowStart = Number(row.startMs ?? row.offsetMs ?? 0)
        return transcriptIsHighlight(row) && rowStart >= startMs && (endMs == null || rowStart < Number(endMs))
      })
      if (!hasFocusTranscript) {
        placeholders.push({
          kind: 'placeholder',
          id: `placeholder-start-${seg.segmentId}`,
          offsetMs: startMs,
          highlighted: true,
          title: '重点内容将在这里继续',
          note: '开始重点后，新的重点转录会直接写入这张卡片',
        })
      }

      if (endMs != null) {
        const endOffset = Number(endMs)
        const hasNormalTranscript = orderedTranscripts.some((row) => {
          const rowStart = Number(row.startMs ?? row.offsetMs ?? 0)
          return !transcriptIsHighlight(row) && rowStart >= endOffset && rowStart < nextStartMs
        })
        if (!hasNormalTranscript) {
          placeholders.push({
            kind: 'placeholder',
            id: `placeholder-end-${seg.segmentId}`,
            offsetMs: endOffset,
            highlighted: false,
            title: '后续发言将从新卡片开始',
            note: '结束重点后，普通转录会从这里单独继续',
          })
        }
      }
    })

    const items: RenderItem[] = [
      ...boundaries.map((b) => ({ kind: 'boundary' as const, ...b })),
      ...orderedTranscripts.map((item) => ({
        kind: 'transcript' as const,
        item,
        offsetMs: Number(item.startMs ?? item.offsetMs ?? 0),
        highlighted: transcriptIsHighlight(item) || segmentOverlapsFocusRanges(item, allRanges),
      })),
      ...placeholders,
    ]
    items.sort((a, b) => {
      const posA = a.offsetMs
      const posB = b.offsetMs
      if (posA !== posB) return posA - posB
      const subA = a.kind === 'boundary' ? 0 : 1
      const subB = b.kind === 'boundary' ? 0 : 1
      return subA - subB
    })
    return items.map((entry) => {
      if (entry.kind === 'boundary') {
        const isStart = entry.type === 'start'
        return (
          <div key={entry.id} className="focus-boundary">
            <span className="focus-boundary-badge">
              <span className="material-symbols-outlined text-[16px]">{isStart ? 'flag' : 'flag_circle'}</span>
              {isStart ? '重点开始' : '重点结束'}
            </span>
            <div className="min-w-0 flex-1">
              <div className="text-sm font-semibold text-slate-700 truncate">{entry.text}</div>
              <div className="text-[11px] text-slate-400">
                {entry.note || (isStart ? '该时间点之后的内容将被纳入重点总结范围' : '重点标记区间已关闭')}
              </div>
            </div>
            <span className="text-xs font-mono text-slate-400">{entry.time}</span>
          </div>
        )
      }
      if (entry.kind === 'placeholder') {
        return (
          <div key={entry.id} className={`flex gap-3 transcript-item items-start ${entry.highlighted ? 'focus-segment-row' : ''}`}>
            <div className="flex items-center gap-1.5 shrink-0 pt-1 transcript-speaker-meta">
              <div className="w-7 h-7 rounded-lg flex items-center justify-center text-[11px] font-bold text-indigo-500 shrink-0 speaker-avatar avatar-indigo">
                AI
              </div>
              <span className={`text-[11px] font-mono ${entry.highlighted ? 'text-indigo-custom font-bold' : 'text-slate-400 font-bold'}`}>
                {formatHhMmSs(entry.offsetMs)}
              </span>
            </div>
            <div className="flex-1">
              <div className="transcript-bubble border-dashed">
                <p className="text-[14px] leading-relaxed text-slate-700">{entry.title}</p>
                <p className="text-[11px] text-slate-400 mt-1">{entry.note}</p>
              </div>
            </div>
          </div>
        )
      }
      const item = entry.item
      const highlighted = entry.highlighted
      const speaker = speakerViewsByKey.get(transcriptSpeakerKey(item)) || speakerView(item.speaker, transcriptSpeakerIndex(item))
      return (
        <div key={item.id} className={`flex gap-3 group transcript-item items-start ${highlighted ? 'focus-segment-row' : ''}`}>
          <div className="flex items-center gap-1.5 shrink-0 pt-1 transcript-speaker-meta">
            <div className={`w-7 h-7 rounded-lg flex items-center justify-center text-[11px] font-bold ${speaker.textClass} shrink-0 speaker-avatar ${speaker.avatarClass}`}>
              {speaker.avatarName}
            </div>
            <span className={`text-[11px] font-mono ${highlighted ? 'text-indigo-custom font-bold' : 'text-slate-400 font-bold'}`}>
              {transcriptTime(item)}
            </span>
          </div>
          <div className="flex-1">
            <div className="transcript-bubble transcript-bubble-reveal">
              <p className="text-[14px] leading-relaxed text-slate-700 transcript-text-reveal">{item.content}</p>
            </div>
          </div>
        </div>
      )
    })
  }, [focusBoundariesFromSegments, transcripts, segments, speakerViewsByKey, mode])

  const recording = audioStatus === 'ready'
  const statusLabel = readOnly ? '只读' : isLeaving ? '正在保存' : resuming ? '正在恢复'
    : recovered ? (streamFinalized ? '待保存' : '已暂停') : unsavedAudio ? '待保存' : recording ? '正在录音'
    : audioStatus === 'error' ? '未录音' : '准备中'
  const engine = cloud ? '火山引擎' : '本地'
  const offlineLabel = cloudLive ? (allowFileFallback ? '会后补转' : '无会后补转') : `${engine}会后转写`
  const modeLabel = readOnly ? '共享会议 · 仅查看' : !recording ? (cloudLive ? '火山引擎实时转写' : offlineLabel)
    : mode === 'live' ? `${engine}实时转写` : mode === 'recording' ? `仅录音 · ${offlineLabel}` : `正在连接${engine}实时转写…`
  const savedHint = streamFinalized ? '实时转写已结束，可保存或下载录音。' : !cloudLive ? `保存后将由${engine}转写音频。`
    : allowFileFallback ? '实时转写不完整时，将由火山引擎补转完整录音。' : '仅保存录音和已有转写，不再补转。'

  return (
    <div className="realtime-page min-h-screen">
      <div
        className="bg-orb w-[480px] h-[480px] bg-violet-300 top-[-120px] right-[-120px]"
        style={{ opacity: 0.55 }}
      />
      <div
        className="bg-orb w-[560px] h-[560px] bg-cyan-200 bottom-[-150px] left-[-150px]"
        style={{ opacity: 0.5 }}
      />

      {/* ── 导航栏 ── */}
      <nav className="nav-glass h-16 px-3 sm:px-8 flex items-center justify-between relative">
        <div className="flex items-center gap-2.5 min-w-0">
          <BrandLogo />
          <button type="button" aria-label="返回首页" onClick={() => requestLeave('/')} className="text-base sm:text-lg font-bold tracking-tight truncate"><BrandTitle /></button>
        </div>
        <div className="hidden md:flex items-center gap-1 absolute left-1/2 -translate-x-1/2">
          <button
            className="px-4 py-1.5 rounded-full text-sm font-medium hover:bg-white/40 transition-colors"
            onClick={() => requestLeave('/')}
            type="button"
          >
            首页
          </button>
          <button
            className="px-4 py-1.5 rounded-lg text-sm font-medium bg-[#4F46E5]/10 text-[#4F46E5] border border-[#4F46E5]/20"
            onClick={() => requestLeave('/meetings')}
            type="button"
          >
            会议列表
          </button>
        </div>
        <div className="flex items-center gap-1 sm:gap-6">
          <div className="flex items-center gap-2 px-3 py-1.5 glass-card rounded-lg">
            <span className="flex h-2 w-2 relative">
              <span className={`absolute inline-flex h-full w-full rounded-lg opacity-75 ${audioStatus === 'ready' ? 'animate-ping bg-emerald-400' : 'bg-amber-400'}`} />
              <span className={`relative inline-flex rounded-lg h-2 w-2 ${audioStatus === 'ready' ? 'bg-emerald-500' : 'bg-amber-500'}`} />
            </span>
            <span className={`text-xs font-bold uppercase tracking-widest ${audioStatus === 'ready' ? 'text-emerald-600' : 'text-amber-600'}`}>
              {statusLabel}
            </span>
          </div>
          <SettingsMenu variant="plain" onNavigate={requestLeave} />
        </div>
      </nav>

      {/* ── 主内容 ── */}
      <main className="max-w-7xl mx-auto px-3 sm:px-6 pt-4 pb-6 h-[calc(100dvh-4rem)] min-h-[25rem]">
        <div className="grid grid-cols-12 grid-rows-1 lg:gap-8 items-start h-full min-h-0">
          {/* ── 左栏 ── */}
          <div className="col-span-12 lg:col-span-9 flex flex-col gap-3 h-full min-h-0">
            {/* 置顶控制条 */}
            <div className="flex flex-col sm:flex-row sm:items-center gap-3 justify-between px-3 py-3 rounded-xl border border-white/45 bg-white/55 backdrop-blur-xl">
              <div className="min-w-0">
                <h2 className="text-lg sm:text-2xl font-bold truncate" id="meetingTitle" title={meetingTitle}>{meetingTitle}</h2>
                <p className="secondary-text mt-1 flex justify-between gap-2">
                  {modeLabel}
                  <span className="lg:hidden font-mono font-semibold text-indigo-700">{formatHhMmSs(meetingClockMs)}</span>
                </p>
              </div>
              {readOnly ? (
                <button type="button" className="glass-button py-3 px-4 rounded-lg text-sm" onClick={() => navigate('/meetings')}>返回会议列表</button>
              ) : <div className="flex items-center gap-2 shrink-0">
                {recovered ? !cannotResume && (
                  <button type="button" disabled={resuming || isLeaving} onClick={() => void resumeRecording()}
                    className="flex flex-1 sm:flex-none items-center justify-center gap-1 px-3 sm:px-5 py-3 rounded-lg text-sm font-bold bg-primary text-white disabled:opacity-60">
                    <span aria-hidden="true" className="material-symbols-outlined text-xl">mic</span>
                    {resuming ? '正在恢复…' : '继续录音'}
                  </button>
                ) : <button
                  onClick={() => {
                    if (activeSegment) {
                      void endFocus('manual')
                      return
                    }
                    void startFocus()
                  }}
                  className={`flex flex-1 sm:flex-none items-center justify-center gap-1 px-1 sm:px-5 py-3 rounded-lg text-sm font-bold text-white transition-all disabled:opacity-60 disabled:cursor-not-allowed ${
                    activeSegment
                      ? 'btn-danger'
                      : 'bg-[#4F46E5] hover:brightness-110 shadow-lg shadow-[#4F46E5]/20'
                  }`}
                  disabled={isLeaving || focusActionPending !== '' || !recording}
                  type="button"
                >
                  <span className="material-symbols-outlined text-[20px]">
                    {activeSegment ? 'flag_circle' : 'flag'}
                  </span>
                  <span>
                    {focusActionPending === 'start'
                      ? '开始重点中...'
                      : focusActionPending === 'end'
                        ? '结束重点中...'
                        : activeSegment
                          ? `结束重点 ${focusDuration}`
                          : '开始重点'}
                  </span>
                </button>}
                {(!recovered || unsavedAudio) && <button
                  className="flex items-center gap-1 px-3 sm:px-5 py-3 rounded-lg text-sm btn-authority disabled:opacity-60"
                  disabled={resuming || isLeaving || (!recording && !unsavedAudio) || Boolean(focusActionPending)}
                  onClick={() => { void endMeeting() }}
                  type="button"
                >
                  <span className="material-symbols-outlined text-[20px]">stop_circle</span>
                  <span>{isLeaving ? '保存中…' : unsavedAudio ? (recovered ? '保存并结束' : '重试保存') : '结束会议'}</span>
                </button>}
              </div>}
            </div>

            {error && (
              <div role="alert" className="space-y-2">
                <p className="text-sm text-rose-700">{error}</p>
                {micHttpsUrl && (
                  <div className="flex flex-wrap items-center gap-3">
                    <a
                      href={micHttpsUrl}
                      className="inline-flex items-center gap-1.5 rounded-xl bg-primary text-white px-3.5 py-2 text-xs font-bold hover:bg-indigo-700 transition-colors"
                    >
                      <span className="material-symbols-outlined text-base">lock</span>
                      切换到 HTTPS 地址使用麦克风（{micHttpsUrl}）
                    </a>
                    <a
                      href="/olome-ca.crt"
                      download="olome-local-ca.crt"
                      className="inline-flex items-center gap-1 text-xs font-semibold text-primary underline hover:text-indigo-700"
                    >
                      下载信任证书（每台电脑安装一次后永久免提示）
                    </a>
                  </div>
                )}
              </div>
            )}
            {connectionWarning && recording && <p role="status" className="text-sm text-amber-800">{connectionWarning}</p>}
            {backupWarning && recording && <p role="status" className="text-sm text-amber-800">无法完整缓存录音。请保持页面打开，结束时保存或下载。</p>}

            {/* 转写流 */}
            <div
              ref={streamRef}
              className={`glass-panel rounded-xl p-2 space-y-3 flex-1 min-h-0 overflow-y-auto overscroll-contain transcription-stream ${
                activeSegment ? 'focus-active-outline' : ''
              }`}
            >
              {readOnly && <p className="p-3 text-sm text-slate-600">可查看已确认的转写和重点。仅会议创建者可以继续录音。</p>}
              {!readOnly && (!recording || mode !== 'live') && (
                <div className="text-center py-6 px-3 shrink-0">
                  <span aria-hidden="true" className="material-symbols-outlined text-4xl text-indigo-600">{recording ? 'mic' : 'audio_file'}</span>
                  <h3 className="mt-2 text-lg font-bold text-slate-800">
                    {recovered ? (unsavedAudio ? `已找回 ${recordings.length} 段录音` : '本机未找到录音')
                      : unsavedAudio ? '录音已停止' : statusLabel}
                  </h3>
                  <p className="mt-2 mx-auto max-w-md text-sm leading-relaxed text-slate-600">
                    {isLeaving ? '正在保存录音，请保持页面打开。' : recovered && !unsavedAudio
                      ? '请回到原设备的浏览器查看录音。' + (streamFinalized ? '实时转写已结束，请在原设备保存。'
                        : '在这里继续录音将无法合并原设备上未上传的音频。')
                      : unsavedAudio ? `${recovered ? '已恢复本机缓存。' : ''}${savedHint}`
                      : recording ? mode === 'recording' ? `会中可标记重点。${savedHint}` : '录音已开始，正在准备实时转写。'
                        : audioStatus === 'error' ? '请确认设备、网络和浏览器权限。' : '请允许浏览器使用麦克风。'}
                  </p>
                  {recovered && !streamFinalized && cannotResume && (
                    <p role="alert" className="mt-2 text-sm text-amber-800">已达到 32 段或 200 MiB 上限，请保存或逐段下载。</p>
                  )}
                  {incompleteBackup && <p role="alert" className="mt-2 text-sm text-amber-800">部分缓存缺失，仅恢复了每段开头连续的音频。</p>}
                  {unsavedAudio && (
                    <div className="flex flex-wrap justify-center gap-2 mt-4">
                      {recordings.map((blob, index) => (
                        <button type="button" key={index} className="rounded-lg px-4 py-3 text-primary text-sm font-bold bg-white shadow-sm"
                          onClick={() => saveAs(blob, recordingName(blob, index))}>
                          {recordings.length === 1 ? '下载录音' : `下载第 ${index + 1} 段`}
                        </button>
                      ))}
                    </div>
                  )}
                  {!unsavedAudio && !recovered && audioStatus === 'error' && (
                    <button className="mt-3 px-4 py-3 font-semibold text-primary" type="button" onClick={() => window.location.reload()}>重新尝试</button>
                  )}
                </div>
              )}

              {mode === 'live' && recording && transcripts.length === 0 && speakerPendingCount > 0 && (
                <p className="text-sm text-slate-500 text-center py-2">
                  说话人识别中，转写卡片稍后显示…
                </p>
              )}

              {renderedItems}

              {mode === 'live' && recording && <div className={`flex gap-3 transcript-item transcript-live items-start ${activeSegment ? 'focus-segment-row' : ''}`}>
                <div className="flex items-center gap-1.5 shrink-0 pt-1 transcript-speaker-meta">
                  <div className="shrink-0 speaker-resolving" title="说话人识别中" aria-label="说话人识别中">
                    <div className="speaker-resolving-avatar rounded-lg bg-white/35 border border-white/45 flex items-center justify-center">
                      <span className="material-symbols-outlined text-slate-400 text-[24px]">person_search</span>
                    </div>
                  </div>
                  <span className="transcript-live-speaker-spacer shrink-0" aria-hidden="true" />
                </div>
                <div className="flex-1 min-w-0">
                  {(() => {
                    const hasBottomText = liveDraftDisplay.length > 0
                    return (
                      <div className="transcribing-indicator">
                        {hasBottomText && (
                          <span className="transcribing-live-text">
                            {liveDraftDisplay}
                          </span>
                        )}
                        <span className="inline-flex items-center gap-2">
                          {!hasBottomText && (
                            <span className="transcribing-label">
                              实时转录中
                            </span>
                          )}
                          <span className="transcribing-wave">
                            {[0, 0.15, 0.3, 0.45].map((delay) => (
                              <span
                                key={delay}
                                className="transcribing-wave-bar"
                                style={{ animationDelay: `${delay}s` }}
                              />
                            ))}
                          </span>
                        </span>
                      </div>
                    )
                  })()}
                </div>
              </div>}
            </div>
          </div>

          {/* ── 右栏 ── */}
          <div className="hidden lg:block lg:col-span-3 h-full min-h-0 overflow-y-auto">
            <div className="glass-panel rounded-xl p-6 h-full min-h-0 flex flex-col overflow-y-auto">
              <h3 className="text-xs font-bold uppercase tracking-widest text-slate-400 mb-4 flex items-center gap-2">
                <span className="material-symbols-outlined text-[18px]">info</span>
                会议信息
              </h3>
              <div className="font-mono text-3xl font-medium tracking-tighter text-indigo-custom text-center">
                {formatHhMmSs(meetingClockMs)}
              </div>
              {recording && <div className="wave-container h-8 mt-3">
                {waveDelays.map((delay, idx) => (
                  <div key={`wave-${idx}`} className="wave-bar" style={{ animationDelay: `${delay}s` }} />
                ))}
              </div>}
              <div className="mt-5 pt-4 border-t border-white/20 space-y-4">
                <div className="glass-card p-4 rounded-lg">
                  <p className="secondary-text text-[11px] uppercase tracking-wider mb-1">会议开始时间</p>
                  <p className="font-bold text-[#4F46E5]">{formatDateTime(meetingStartedAt)}</p>
                </div>
                {participantSpeakers.length > 0 && (
                  <div className="glass-card p-4 rounded-lg">
                    <p className="secondary-text text-[11px] uppercase tracking-wider mb-3">参会人员</p>
                    <div className="space-y-2.5">
                      {participantSpeakers.map((speaker) => (
                        <div key={speaker.displayName} className="flex items-center gap-2.5">
                          <div className={`w-7 h-7 rounded-lg flex items-center justify-center text-[11px] font-bold ${speaker.textClass} shrink-0 speaker-avatar ${speaker.avatarClass}`}>
                            {speaker.avatarName}
                          </div>
                          <span className="text-sm font-medium truncate">{speaker.displayName}</span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
                <div className="glass-card p-4 rounded-lg">
                  <p className="secondary-text text-[11px] uppercase tracking-wider mb-1">文件信息</p>
                  <div className="flex items-center gap-2 mt-1">
                    <span className="material-symbols-outlined text-[14px] text-slate-400">description</span>
                    <span className="font-mono text-xs text-slate-500 truncate">
                      {readOnly ? '仅创建者可用' : meetingId ? `live_${meetingId.replace(/^m_/, '')}.${recordingExtension(unsavedAudio?.type || recordingMimeTypeRef.current)}` : '-'}
                    </span>
                  </div>
                </div>
                <div className="glass-card p-4 rounded-lg">
                  <p className="secondary-text text-[11px] uppercase tracking-wider mb-1">转写引擎</p>
                  <div className="flex items-center gap-1.5 mt-1">
                    <span className="w-1.5 h-1.5 rounded-lg bg-emerald-500" />
                    <span className="text-sm font-medium">{engine}</span>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </main>

      {/* ── 离开确认弹窗 ── */}
      <Dialog open={blocker.state === 'blocked' && !isLeaving} onClose={() => blocker.reset?.()}>
        <div className="fixed inset-0 z-[100] flex items-center justify-center bg-slate-900/40 backdrop-blur-[1px] px-4">
          <Dialog.Panel className="w-full max-w-md rounded-2xl border border-white/30 bg-white/95 shadow-2xl p-6">
            <Dialog.Title className="text-lg font-bold text-slate-800">保存并离开会议？</Dialog.Title>
            <p className="text-sm text-slate-600 mt-2 leading-relaxed">
              {recording && '将停止录音。'}保存成功后自动离开。{savedHint}
            </p>
            <div className="mt-6 flex items-center justify-end gap-3">
              <button
                type="button"
                className="px-4 py-2 rounded-lg border border-slate-300 text-slate-600 hover:bg-slate-50 transition-colors"
                onClick={() => blocker.reset?.()}
              >
                取消
              </button>
              <button
                type="button"
                className="px-4 py-2 rounded-lg btn-danger font-semibold transition-all"
                onClick={() => { void endMeeting() }}
              >
                保存并离开
              </button>
            </div>
          </Dialog.Panel>
        </div>
      </Dialog>
    </div>
  )
}
