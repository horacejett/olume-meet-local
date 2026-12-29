import { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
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
  const navigate = useNavigate()
  const [searchParams] = useSearchParams()
  const meetingId = searchParams.get('meetingId') || ''
  const [meetingClockMs, setMeetingClockMs] = useState(0)
  const [focusDuration, setFocusDuration] = useState('00:00')
  const [transcripts, setTranscripts] = useState<Transcript[]>([])
  const [segments, setSegments] = useState<FocusSegment[]>([])
  const [meetingTitle, setMeetingTitle] = useState('实时会议')
  const [meetingStartedAt, setMeetingStartedAt] = useState<string | null>(null)
  const [meetingStatus, setMeetingStatus] = useState('TRANSCRIBING')
  const [showLeaveConfirm, setShowLeaveConfirm] = useState(false)
  const [pendingLeavePath, setPendingLeavePath] = useState<string | null>(null)
  const [isLeaving, setIsLeaving] = useState(false)
  const [error, setError] = useState('')
  const [speakerPendingCount, setSpeakerPendingCount] = useState(0)
  /** 底部实时转录滚动缓冲（约 5s 窗口，每 2s 剔除最早 chunk） */
  const [liveDraftChunks, setLiveDraftChunks] = useState<LiveDraftChunk[]>([])
  const liveDraftDisplay = useMemo(() => displayLiveDraft(liveDraftChunks), [liveDraftChunks])
  const prevPartialRef = useRef('')
  const [audioStatus, setAudioStatus] = useState<'idle' | 'connecting' | 'ready' | 'error'>('idle')
  const [focusActionPending, setFocusActionPending] = useState<'' | 'start' | 'end'>('')
  const sessionStartRef = useRef(Date.now())
  const sessionBaseOffsetMsRef = useRef(0)
  const meetingElapsedBaseMsRef = useRef(0)
  const meetingReadyWallTimeRef = useRef<number | null>(null)
  const meetingClockMsRef = useRef(0)
  const wsRef = useRef<WebSocket | null>(null)
  const mediaStreamRef = useRef<MediaStream | null>(null)
  const recorderRef = useRef<MediaRecorder | null>(null)
  const closingWsRef = useRef(false)
  const wsRejectedRef = useRef(false)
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
    return Math.max(0, Date.now() - sessionStartRef.current)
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
    el.scrollTo({ top: el.scrollHeight, behavior: smooth ? 'smooth' : 'auto' })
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
    const ws = wsRef.current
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

  async function uploadRecordedAudio(meetingIdValue: string, recordedBlob: Blob | null) {
    if (!meetingIdValue || !recordedBlob || recordedBlob.size === 0 || audioUploadedRef.current) {
      return
    }
    const mimeType = recordedBlob.type || recordingMimeTypeRef.current || 'audio/webm'
    const ext = recordingExtension(mimeType)
    const file = new File([recordedBlob], `realtime-${meetingIdValue}-${Date.now()}.${ext}`, {
      type: mimeType,
    })
    audioUploadedRef.current = true
    try {
      await meetingApi.uploadRealtimeAudio(meetingIdValue, file, Math.floor(getSessionElapsedMs() / 1000))
    } catch (err) {
      audioUploadedRef.current = false
      throw err
    }
  }

  async function stopAudioStreaming() {
    if (stopStreamingPromiseRef.current) {
      return stopStreamingPromiseRef.current
    }
    closingWsRef.current = true
    clearFocusAckTimeout()
    setFocusActionPending('')
    const recorder = recorderRef.current
    const mediaStream = mediaStreamRef.current
    const ws = wsRef.current
    recorderRef.current = null
    mediaStreamRef.current = null

    const stopPromise = (async () => {
      const recordedBlob = await new Promise<Blob | null>((resolve) => {
        const finalize = () => {
          const mimeType =
            recordingMimeTypeRef.current ||
            recorder?.mimeType ||
            recordedChunksRef.current[0]?.type ||
            'audio/webm'
          const blob =
            recordedChunksRef.current.length > 0
              ? new Blob(recordedChunksRef.current, { type: mimeType })
              : null
          resolve(blob && blob.size > 0 ? blob : null)
        }
        if (recorder && recorder.state !== 'inactive') {
          recorder.addEventListener(
            'stop',
            () => {
              window.setTimeout(finalize, 0)
            },
            { once: true },
          )
          try {
            recorder.stop()
          } catch {
            finalize()
          }
        } else {
          finalize()
        }
      })
      mediaStream?.getTracks().forEach((track) => track.stop())
      if (noiseGateTimerRef.current != null) {
        window.clearInterval(noiseGateTimerRef.current)
        noiseGateTimerRef.current = null
      }
      if (audioCtxRef.current) {
        void audioCtxRef.current.close()
        audioCtxRef.current = null
      }
      if (ws && ws.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify({ type: 'end' }))
      }
      ws?.close()
      wsRef.current = null
      prevPartialRef.current = ''
      setLiveDraftChunks([])
      return recordedBlob
    })()

    stopStreamingPromiseRef.current = stopPromise
    try {
      return await stopPromise
    } finally {
      stopStreamingPromiseRef.current = null
    }
  }

  async function startAudioStreaming(id: string) {
    closingWsRef.current = false
    recordedChunksRef.current = []
    audioUploadedRef.current = false
    const token = localStorage.getItem('token')
    if (!token) {
      setError('登录态已失效，请重新登录')
      return
    }
    if (!navigator.mediaDevices?.getUserMedia) {
      setError('当前浏览器不支持麦克风采集')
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
      mediaStreamRef.current = stream

      const wsUrl = buildRealtimeWsUrl(id, token)
      wsRejectedRef.current = false
      const ws = new WebSocket(wsUrl)
      wsRef.current = ws
      ws.onopen = () => {
        setAudioStatus('connecting')
        ws.send(JSON.stringify({ type: 'start', meetingId: id }))
      }
      ws.onerror = () => {
        setAudioStatus('error')
        setError('WebSocket 连接失败，请检查后端服务')
      }
      ws.onclose = () => {
        if (!closingWsRef.current && !wsRejectedRef.current) {
          setAudioStatus('error')
          setError('实时通道已断开，请检查后端服务状态')
        }
        clearFocusAckTimeout()
        setFocusActionPending('')
      }
      ws.onmessage = (event) => {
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
            setAudioStatus('ready')
            setMeetingStatus(payload.status || 'TRANSCRIBING')
            const base = payload.sessionBaseOffsetMs
            if (typeof base === 'number' && Number.isFinite(base)) {
              sessionBaseOffsetMsRef.current = base
            }
            const elapsedMs = typeof payload.meetingElapsedMs === 'number' ? payload.meetingElapsedMs : base || 0
            setMeetingClockBase(Math.max(elapsedMs, base || 0))
            if (payload.activeFocusSegment) {
              setSegments((old) => replaceOrAppendSegment(old, payload.activeFocusSegment!))
            }
            sessionStartRef.current = Date.now()
            return
          }
          if (payload.type === 'error') {
            if (payload.code === 'MEETING_IN_PROGRESS') {
              wsRejectedRef.current = true
              setAudioStatus('error')
              setError(MEETING_IN_PROGRESS_MESSAGE)
              void stopAudioStreaming()
              return
            }
            setError(payload.message || '实时通道异常')
          }
        } catch {
          // ignore parse error
        }
      }

      const audioCtx = new AudioContext()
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

      const recordStream = destination.stream
      const preferred = 'audio/webm;codecs=opus'
      const mimeType = MediaRecorder.isTypeSupported(preferred) ? preferred : ''
      // 2026-05-13 Round 1 修复：MediaRecorder 默认 opus 码率约 32kbps，
      // 对中文 ASR 是灾难性低码率（语义信息严重丢失）。提到 128kbps 后
      // 听感与 ASR 准确率均显著提升；上行带宽 16KB/s 仍在合理范围。
      const recorderOptions: MediaRecorderOptions = mimeType
        ? { mimeType, audioBitsPerSecond: 128000 }
        : { audioBitsPerSecond: 128000 }
      const recorder = new MediaRecorder(recordStream, recorderOptions)
      recorderRef.current = recorder
      recordingMimeTypeRef.current = recorder.mimeType || mimeType || 'audio/webm'
      recorder.ondataavailable = async (ev: BlobEvent) => {
        if (!ev.data || ev.data.size === 0) return
        recordedChunksRef.current.push(ev.data)
        if (!wsRef.current || wsRef.current.readyState !== WebSocket.OPEN) return
        const buffer = await ev.data.arrayBuffer()
        wsRef.current.send(buffer)
      }
      recorder.start(2000)
    } catch {
      setAudioStatus('error')
      setError('麦克风权限被拒绝或设备不可用，请检查浏览器权限设置')
    }
  }

  async function endMeeting() {
    if (!meetingId) return
    if (activeSegment) {
      await endFocus('meetingEnded')
    }
    const recordedBlob = await stopAudioStreaming()
    try {
      await uploadRecordedAudio(meetingId, recordedBlob)
    } catch (err: unknown) {
      const message =
        (err as { response?: { data?: { error?: string } } })?.response?.data?.error ||
        '会议录音保存失败，但会议已正常结束'
      setError(message)
    }
    await meetingApi.end(meetingId)
    navigate(`/summary?meetingId=${encodeURIComponent(meetingId)}`)
  }

  function requestLeave(path: string) {
    if (isLeaving || meetingStatus === 'COMPLETED') {
      navigate(path)
      return
    }
    setPendingLeavePath(path)
    setShowLeaveConfirm(true)
  }

  async function confirmLeave() {
    const targetPath = pendingLeavePath || '/meetings'
    setShowLeaveConfirm(false)
    setPendingLeavePath(null)
    setIsLeaving(true)
    setError('')
    try {
      if (activeSegment) {
        await endFocus('meetingEnded')
      }
    } catch {
      // ignore focus finalize error and continue leaving flow
    }
    try {
      const recordedBlob = await stopAudioStreaming()
      if (meetingId) {
        await uploadRecordedAudio(meetingId, recordedBlob)
      }
    } catch {
      // ignore local media cleanup or upload error to avoid blocking leave flow
    }
    try {
      if (meetingId) {
        await meetingApi.end(meetingId)
      }
    } catch {
      // ignore backend end error to avoid blocking page leave
    } finally {
      navigate(targetPath)
    }
  }

  useEffect(() => {
    if (!meetingId) {
      navigate('/meetings')
      return
    }
    // React 18 <StrictMode> 在开发模式下会**主动双调用** useEffect 来检验副作用幂等。
    // 旧实现直接 `void load()`，setup 一进来就建 WebSocket / getUserMedia，cleanup
    // 又是 async（stopAudioStreaming 内部还要 await mediaRecorder.stop），结果第二
    // 次 setup 已经把第二条 WS 建好了，第一条还没完成 stop，**funasr_server 同时收
    // 到两条 streaming session**（详见后端 backend.log "FunASR-streaming-client
    // connected" 总是成对出现），共享单进程 WS worker + GPU 推理后 flush_ack 时常
    // 超过 8s → 客户端把对方判死并 close → 前端"实时通道已断开"。
    //
    // 修复要点：
    //   1. `cancelled` 标志在 cleanup 时立刻置 true，setup 内部所有 await 之后必须
    //      检查 cancelled，发现已取消直接 return，不再 startAudioStreaming。
    //   2. setup 启动前先 await 上一轮的 stopStreamingPromise，确保 WS / 麦克风
    //      资源已经彻底释放再开始新会话，避免和上一轮的 stop 竞争。
    //   3. 万一 await 之间发生交错、startAudioStreaming 已经建立了 WS 才发现
    //      cancelled，再触发一次 stopAudioStreaming 兜底回收。
    let cancelled = false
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
        if (cancelled) return
        setMeetingTitle(detail.title || '实时会议')
        setMeetingStartedAt(detail.startedAt || detail.createdAt || null)
        setMeetingStatus(detail.status || 'TRANSCRIBING')
        if (detail.startedAt) {
          const startedAtMs = new Date(detail.startedAt).getTime()
          if (Number.isFinite(startedAtMs)) {
            setMeetingClockBase(Math.max(0, Date.now() - startedAtMs))
          }
        }
        await refreshRealtimeData(meetingId)
        if (cancelled) return
        await startAudioStreaming(meetingId)
        if (cancelled) {
          // 极少数情况：startAudioStreaming 完成后才发现整个 effect 已被取消
          // （StrictMode cleanup 与 setup 的微妙交错），立刻回收资源
          void stopAudioStreaming()
          return
        }
        void modelApi.ensureRealtime().catch((err: unknown) => {
          const message =
            (err as { response?: { data?: { error?: string } } })?.response?.data?.error ||
            '实时模型切换失败，请稍后重试'
          setError(message)
        })
      } catch (err: unknown) {
        if (cancelled) return
        const message =
          (err as { response?: { data?: { error?: string } } })?.response?.data?.error ||
          '加载实时数据失败'
        setError(message)
      }
    }
    void load()
    return () => {
      cancelled = true
      clearFocusAckTimeout()
      void stopAudioStreaming()
    }
  }, [meetingId, navigate]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const hasRunningSession =
      Boolean(meetingId) &&
      !isLeaving &&
      meetingStatus !== 'COMPLETED' &&
      (audioStatus === 'connecting' || audioStatus === 'ready')
    if (!hasRunningSession) {
      return undefined
    }
    const handleBeforeUnload = (event: BeforeUnloadEvent) => {
      void stopAudioStreaming()
      event.preventDefault()
      event.returnValue = ''
    }
    window.addEventListener('beforeunload', handleBeforeUnload)
    return () => {
      window.removeEventListener('beforeunload', handleBeforeUnload)
    }
  }, [meetingId, meetingStatus, audioStatus, isLeaving]) // eslint-disable-line react-hooks/exhaustive-deps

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
    if (!meetingId) return undefined
    const timer = window.setInterval(async () => {
      try {
        const status = await meetingApi.processingStatus(meetingId)
        setMeetingStatus(status.status)
      } catch {
        // ignore polling error
      }
    }, 3000)
    return () => window.clearInterval(timer)
  }, [meetingId])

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
    scrollToBottom(true)
  }, [transcripts, liveDraftDisplay, segments])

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
    orderedSegments.forEach((seg, idx) => {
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
  }, [focusBoundariesFromSegments, transcripts, segments, speakerViewsByKey])

  return (
    <div className="realtime-page h-screen overflow-hidden">
      <div
        className="bg-orb w-[480px] h-[480px] bg-violet-300 top-[-120px] right-[-120px]"
        style={{ opacity: 0.55 }}
      />
      <div
        className="bg-orb w-[560px] h-[560px] bg-cyan-200 bottom-[-150px] left-[-150px]"
        style={{ opacity: 0.5 }}
      />

      {/* ── 导航栏 ── */}
      <nav className="nav-glass h-16 px-8 flex items-center justify-between relative">
        <div className="flex items-center gap-2.5">
          <div className="w-8 h-8 bg-[#4F46E5] rounded-lg flex items-center justify-center">
            <span className="material-symbols-outlined text-white text-[20px]">graphic_eq</span>
          </div>
          <h1 className="text-lg font-bold tracking-tight">智能会议助手</h1>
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
        <div className="flex items-center gap-6">
          <div className="flex items-center gap-2 px-3 py-1.5 glass-card rounded-lg">
            <span className="flex h-2 w-2 relative">
              <span className={`absolute inline-flex h-full w-full rounded-lg opacity-75 ${audioStatus === 'ready' ? 'animate-ping bg-emerald-400' : 'bg-amber-400'}`} />
              <span className={`relative inline-flex rounded-lg h-2 w-2 ${audioStatus === 'ready' ? 'bg-emerald-500' : 'bg-amber-500'}`} />
            </span>
            <span className={`text-xs font-bold uppercase tracking-widest ${audioStatus === 'ready' ? 'text-emerald-600' : 'text-amber-600'}`}>
              {audioStatus === 'ready' ? '正在录音' : audioStatus === 'connecting' ? '连接中' : '等待连接'}
            </span>
          </div>
          <div className="relative group">
            <button className="p-2 rounded-lg hover:bg-white/40 transition-colors" type="button">
              <span className="material-symbols-outlined text-slate-500">settings</span>
            </button>
            <div className="absolute right-0 top-full mt-2 w-44 py-2 rounded-xl bg-white/95 border border-white/60 shadow-xl opacity-0 invisible group-hover:opacity-100 group-hover:visible transition-all duration-200 z-50 backdrop-blur">
              <button
                type="button"
                className="flex w-full items-center gap-2 px-4 py-2.5 text-sm text-slate-600 hover:text-[#4F46E5] hover:bg-white/70 transition-colors"
                onClick={() => requestLeave('/voiceprint')}
              >
                <span className="material-symbols-outlined text-base">record_voice_over</span>
                声纹管理
              </button>
              <button
                type="button"
                className="flex w-full items-center gap-2 px-4 py-2.5 text-sm text-slate-600 hover:text-[#4F46E5] hover:bg-white/70 transition-colors"
                onClick={() => requestLeave('/meetings')}
              >
                <span className="material-symbols-outlined text-base">hub</span>
                渠道管理
              </button>
            </div>
          </div>
        </div>
      </nav>

      {/* ── 主内容 ── */}
      <main className="max-w-7xl mx-auto px-6 pt-4 pb-20 h-[calc(100vh-4rem)] overflow-hidden">
        <div className="grid grid-cols-12 gap-8 items-start h-full min-h-0">
          {/* ── 左栏 ── */}
          <div className="col-span-12 lg:col-span-9 flex flex-col gap-3 h-full min-h-0">
            {/* 置顶控制条 */}
            <div className="flex items-center justify-between px-3 py-2 rounded-xl border border-white/45 bg-white/55 backdrop-blur-xl">
              <div>
                <h2 className="text-2xl font-bold relative cursor-pointer" id="meetingTitle">{meetingTitle}</h2>
                <p className="secondary-text mt-1">本地化离线转写引擎已就绪</p>
              </div>
              <div className="flex items-center gap-3">
                <button
                  onClick={() => {
                    if (activeSegment) {
                      void endFocus('manual')
                      return
                    }
                    void startFocus()
                  }}
                  className={`flex items-center gap-2 px-6 py-2 rounded-lg text-sm font-bold text-white transition-all disabled:opacity-60 disabled:cursor-not-allowed ${
                    activeSegment
                      ? 'btn-danger'
                      : 'bg-[#4F46E5] hover:brightness-110 shadow-lg shadow-[#4F46E5]/20'
                  }`}
                  disabled={focusActionPending !== '' || audioStatus !== 'ready'}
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
                </button>
                <button
                  className="flex items-center gap-2 px-6 py-2 rounded-lg text-sm btn-authority"
                  onClick={() => { void endMeeting() }}
                  type="button"
                >
                  <span className="material-symbols-outlined text-[20px]">stop_circle</span>
                  <span>结束会议</span>
                </button>
              </div>
            </div>

            {/* 转写流 */}
            <div
              ref={streamRef}
              className={`glass-panel rounded-xl p-2 space-y-3 flex-1 min-h-0 overflow-y-auto overscroll-contain transcription-stream ${
                activeSegment ? 'focus-active-outline' : ''
              }`}
            >
              {error && <p className="text-sm text-rose-500">{error}</p>}

              {transcripts.length === 0 && speakerPendingCount > 0 && (
                <p className="text-sm text-slate-500 text-center py-2">
                  说话人识别中，转写卡片稍后显示…
                </p>
              )}

              {renderedItems}

              <div className={`flex gap-3 transcript-item transcript-live items-start ${activeSegment ? 'focus-segment-row' : ''}`}>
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
              </div>
            </div>
          </div>

          {/* ── 右栏 ── */}
          <div className="col-span-12 lg:col-span-3 h-full min-h-0">
            <div className="glass-panel rounded-xl p-6 h-full min-h-0 flex flex-col sticky top-[5rem]">
              <h3 className="text-xs font-bold uppercase tracking-widest text-slate-400 mb-4 flex items-center gap-2">
                <span className="material-symbols-outlined text-[18px]">info</span>
                会议信息
              </h3>
              <div className="font-mono text-3xl font-medium tracking-tighter text-indigo-custom text-center">
                {formatHhMmSs(meetingClockMs)}
              </div>
              <div className="wave-container h-8 mt-3">
                {waveDelays.map((delay, idx) => (
                  <div key={`wave-${idx}`} className="wave-bar" style={{ animationDelay: `${delay}s` }} />
                ))}
              </div>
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
                      {meetingId ? `live_${meetingId.replace(/^m_/, '')}.wav` : '-'}
                    </span>
                  </div>
                </div>
                <div className="glass-card p-4 rounded-lg">
                  <p className="secondary-text text-[11px] uppercase tracking-wider mb-1">安全状态</p>
                  <div className="flex items-center gap-1.5 mt-1">
                    <span className="w-1.5 h-1.5 rounded-lg bg-emerald-500" />
                    <span className="text-sm font-medium">端到端加密</span>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </main>

      {/* ── 离开确认弹窗 ── */}
      {showLeaveConfirm && (
        <div className="fixed inset-0 z-[100] flex items-center justify-center bg-slate-900/40 backdrop-blur-[1px] px-4">
          <div className="w-full max-w-md rounded-2xl border border-white/30 bg-white/95 shadow-2xl p-6">
            <h4 className="text-lg font-bold text-slate-800">确认离开实时会议？</h4>
            <p className="text-sm text-slate-600 mt-2 leading-relaxed">
              离开后将停止麦克风采集并关闭实时通道，当前会议会被标记为已结束。
            </p>
            <div className="mt-6 flex items-center justify-end gap-3">
              <button
                type="button"
                className="px-4 py-2 rounded-lg border border-slate-300 text-slate-600 hover:bg-slate-50 transition-colors"
                onClick={() => {
                  setShowLeaveConfirm(false)
                  setPendingLeavePath(null)
                }}
              >
                取消
              </button>
              <button
                type="button"
                className="px-4 py-2 rounded-lg btn-danger font-semibold transition-all"
                onClick={() => { void confirmLeave() }}
              >
                确认离开
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
