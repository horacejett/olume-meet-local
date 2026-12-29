import { canRetryFromFile, isCloudLiveMeeting } from '../utils/recognition'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { saveAs } from 'file-saver'
import {
  meetingApi,
  settingsApi,
  summaryApi,
  type FocusSegment,
  type SummaryPayload,
  type Transcript,
} from '../services/api'
import {
  exportFullText,
  exportWord,
  exportSummaryWithDiagram,
  exportMindMap,
} from '../utils/exportUtils'
import ExportPreviewModal from '../components/ExportPreview'

function listToText(list: string[]) {
  return (list || []).join('\n')
}

function textToList(text: string) {
  return text
    .split('\n')
    .map((item) => item.trim())
    .filter(Boolean)
}

function formatMmSs(ms: number) {
  const totalSec = Math.max(0, Math.floor(ms / 1000))
  const mm = String(Math.floor(totalSec / 60)).padStart(2, '0')
  const ss = String(totalSec % 60).padStart(2, '0')
  return `${mm}:${ss}`
}

function formatAudioTime(sec: number) {
  const m = Math.floor(sec / 60)
  const s = Math.floor(sec % 60)
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`
}

function PanelGeneratingOverlay({
  show,
  message,
}: {
  show: boolean
  message: string
}) {
  if (!show) return null
  return (
    <div className="absolute inset-0 z-10 flex flex-col items-center justify-center rounded-xl bg-white/80 backdrop-blur-[2px] border border-white/60">
      <span className="material-symbols-outlined text-primary text-3xl animate-spin">progress_activity</span>
      <p className="mt-3 text-sm font-semibold text-primary">{message}</p>
    </div>
  )
}

function getProcessingOverlayMessage(summaryStatus: string, meetingStatus: string) {
  if (summaryStatus === 'GENERATING') return 'AI 总结生成中...'
  if (meetingStatus === 'QUEUED') return '录音已保存，正在排队等待转写…'
  if (meetingStatus === 'TRANSCRIBING') return '会议转写中...'
  return '加载中...'
}

const QA_WELCOME =
  '可以问我本次会议的主题、核心结论、关键决策和待办与截止时间；我也能理解追问（例如「第二个是谁负责」）。下面是几个常见问题可直接点点试试：'

const QA_QUICK_PROMPTS = [
  '本次会议的核心结论和决策有哪些？',
  '有哪些待办事项？负责人和截止时间分别是什么？',
  '会议后半段提到的风险或顾虑是什么？',
  '下一步建议怎么推进？',
]

export default function SummaryPage() {
  const [searchParams] = useSearchParams()
  const meetingId = searchParams.get('meetingId') || ''
  const [mode, setMode] = useState<'all' | 'focus' | 'transcript'>('all')
  const [cloud, setCloud] = useState(false)
  const [cloudLive, setCloudLive] = useState(false)
  const [fileRetryAllowed, setFileRetryAllowed] = useState(false)
  const engineLabel = cloudLive ? '火山引擎实时转写' : cloud ? '火山引擎转写' : '本地转写'
  const [retrying, setRetrying] = useState(false)
  const [meetingTitle, setMeetingTitle] = useState('会议纪要详情')
  const [meetingAudioUrl, setMeetingAudioUrl] = useState('')
  const [meetingAudioFileName, setMeetingAudioFileName] = useState('')
  const [meetingAudioDurationSec, setMeetingAudioDurationSec] = useState(0)
  const [meetingSummaryTemplateId, setMeetingSummaryTemplateId] = useState<string | null>(null)
  const [meetingSummaryTemplateName, setMeetingSummaryTemplateName] = useState<string | null>(null)
  const [segments, setSegments] = useState<FocusSegment[]>([])
  const [transcripts, setTranscripts] = useState<Transcript[]>([])
  const [allSummary, setAllSummary] = useState<SummaryPayload | null>(null)
  const [focusSummary, setFocusSummary] = useState<SummaryPayload | null>(null)
  const [topicDraft, setTopicDraft] = useState('')
  const [conclusionsDraft, setConclusionsDraft] = useState('')
  const [decisionsDraft, setDecisionsDraft] = useState('')
  const [todoDraft, setTodoDraft] = useState('')
  const [statusText, setStatusText] = useState('')
  const [meetingProcessingStatus, setMeetingProcessingStatus] = useState('')
  const [summaryProcessingStatus, setSummaryProcessingStatus] = useState('')
  const [loading, setLoading] = useState(false)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [editing, setEditing] = useState(false)
  const [editingTitle, setEditingTitle] = useState(false)
  const [titleDraft, setTitleDraft] = useState('')
  const [savingTitle, setSavingTitle] = useState(false)
  const [showExport, setShowExport] = useState(false)
  const [showTodoPush, setShowTodoPush] = useState(false)
  const [showChannelConfig, setShowChannelConfig] = useState(false)
  const [qaInput, setQaInput] = useState('')
  const [qaLoading, setQaLoading] = useState(false)
  const [qaMessages, setQaMessages] = useState<Array<{ role: 'assistant' | 'user'; text: string }>>([
    { role: 'assistant', text: QA_WELCOME },
  ])
  const [selectedTodos, setSelectedTodos] = useState<boolean[]>([true, true])
  const [todoPushResult, setTodoPushResult] = useState('')
  const [channelTab, setChannelTab] = useState<'wechat' | 'dingtalk'>('wechat')
  const [channelForm, setChannelForm] = useState({
    wechat: { appKey: '', appSecret: '', testedText: '' },
    dingtalk: { appKey: '', appSecret: '', testedText: '' },
  })
  const [channelSaveText, setChannelSaveText] = useState('')

  const audioRef = useRef<HTMLAudioElement>(null)
  const progressBarRef = useRef<HTMLDivElement>(null)
  const isSeekingRef = useRef(false)
  const [audioPlaying, setAudioPlaying] = useState(false)
  const [audioCurrentTime, setAudioCurrentTime] = useState(0)
  const [audioDuration, setAudioDuration] = useState(0)
  const [audioVolume, setAudioVolume] = useState(0.7)
  const [audioPlaybackRate, setAudioPlaybackRate] = useState(1.0)
  const [showSpeedMenu, setShowSpeedMenu] = useState(false)
  const [focusPlayingSegmentId, setFocusPlayingSegmentId] = useState<string | null>(null)
  const focusPlayEndTimeRef = useRef<number | null>(null)

  const activeSummary = mode === 'focus' ? focusSummary : allSummary

  const showContentOverlay = useMemo(() => {
    if (loading) return true
    if (summaryProcessingStatus === 'GENERATING') return true
    if (['QUEUED', 'TRANSCRIBING'].includes(meetingProcessingStatus)) return true
    return false
  }, [loading, summaryProcessingStatus, meetingProcessingStatus])

  const contentOverlayMessage = useMemo(
    () => getProcessingOverlayMessage(summaryProcessingStatus, meetingProcessingStatus),
    [summaryProcessingStatus, meetingProcessingStatus],
  )

  const focusMeta = useMemo(() => {
    if (!segments.length) return '未标记重点段'
    const active = segments.filter((s) => s.endOffsetMs == null)
    const activeText = active.length ? ` · 进行中 ${active.length} 段` : ''
    return `已标记 ${segments.length} 段重点${activeText}`
  }, [segments])

  const currentTodos = useMemo(() => {
    const rows = activeSummary?.todos || []
    return rows
  }, [activeSummary])

  useEffect(() => {
    if (!activeSummary) return
    setTopicDraft(activeSummary.topic || '')
    setConclusionsDraft(listToText(activeSummary.conclusions || []))
    setDecisionsDraft(listToText(activeSummary.decisions || []))
    setTodoDraft(
      (activeSummary.todos || [])
        .map((item) => `${item.title}${item.owner ? `|${item.owner}` : ''}${item.deadline ? `|${item.deadline}` : ''}`)
        .join('\n'),
    )
  }, [activeSummary])

  const load = useCallback(async () => {
    if (!meetingId) return
    setLoading(true)
    setError('')
    try {
      const detail = await meetingApi.detail(meetingId)
      setCloud(detail.recognitionEngine === 'volcengine')
      setCloudLive(isCloudLiveMeeting(detail))
      setFileRetryAllowed(canRetryFromFile(detail))
      setMeetingProcessingStatus(detail.status)
      setSummaryProcessingStatus(detail.summaryStatus || 'IDLE')
      setMeetingTitle(detail.title || '会议纪要详情')
      setMeetingAudioUrl(detail.audioUrl || '')
      setMeetingAudioFileName(detail.audioFileName || '')
      setMeetingAudioDurationSec(Number(detail.audioDurationSec || 0))
      setMeetingSummaryTemplateId(detail.summaryTemplateId || null)
      setMeetingSummaryTemplateName(detail.summaryTemplateName || null)
      setSegments(detail.focusSegments || [])
      setTranscripts(detail.transcripts || [])
      if (detail.status === 'FAILED') setError(detail.errorMessage || '转写失败，请重试')
      if ((detail.status === 'FAILED' && isCloudLiveMeeting(detail)) ||
          (detail.taskType === 'TRANSCRIPT_ONLY' && detail.summaryStatus !== 'COMPLETED')) {
        setMode('transcript')
        return
      }
      if (['QUEUED', 'TRANSCRIBING', 'FAILED'].includes(detail.status)) return
      const [allResp, focusResp] = await Promise.all([
        summaryApi.getSummary(meetingId, 'all'),
        summaryApi.getSummary(meetingId, 'focus'),
      ])
      setAllSummary(allResp)
      setFocusSummary(focusResp)
    } catch (err: unknown) {
      const message = (err as { response?: { data?: { error?: string } } })?.response?.data?.error || '加载纪要失败'
      setError(message)
    } finally {
      setLoading(false)
    }
  }, [meetingId])

  useEffect(() => {
    if (!meetingId) return
    void load()
  }, [meetingId, load])

  useEffect(() => {
    setSelectedTodos(currentTodos.map(() => true))
  }, [currentTodos])

  useEffect(() => {
    if (searchParams.get('openChannelConfig') === '1') setShowChannelConfig(true)
  }, [searchParams])

  useEffect(() => {
    if (!showChannelConfig) return
    const loadChannel = async () => {
      try {
        const [wechat, dingtalk] = await Promise.all([
          settingsApi.getChannelConfig('wechat'),
          settingsApi.getChannelConfig('dingtalk'),
        ])
        setChannelForm((old) => ({
          ...old,
          wechat: { ...old.wechat, appKey: wechat.appKey || '' },
          dingtalk: { ...old.dingtalk, appKey: dingtalk.appKey || '' },
        }))
      } catch {
        // ignore load failure for optional setup data
      }
    }
    void loadChannel()
  }, [showChannelConfig])

  const prevStatusRef = useRef<string | null>(null)
  const prevSummaryStatusRef = useRef<string | null>(null)

  async function retryTranscription() {
    if (!meetingId || retrying || !fileRetryAllowed) return
    setRetrying(true)
    try {
      const { meeting } = await meetingApi.startProcessing(meetingId)
      setMeetingProcessingStatus(meeting.status)
      prevStatusRef.current = meeting.status
      setError('')
      if (meeting.status === 'COMPLETED') await load()
    } catch (err) {
      setError((err as { response?: { data?: { error?: string } } })?.response?.data?.error || '提交转写失败，请稍后重试')
    } finally {
      setRetrying(false)
    }
  }

  const applyProcessingStatus = useCallback(
    (status: {
      status: string
      summaryStatus: string
      errorCode?: string | null
      errorMessage?: string | null
    }) => {
      setMeetingProcessingStatus(status.status)
      setSummaryProcessingStatus(status.summaryStatus)

      if (status.status === 'FAILED' || status.summaryStatus === 'FAILED') {
        if (status.errorCode === 'CLOUD_LIVE_INCOMPLETE') {
          setFileRetryAllowed(false)
          if (prevStatusRef.current && prevStatusRef.current !== 'FAILED') void load()
        }
        setError(status.errorMessage || (status.status === 'FAILED' ? '转写失败，请重试' : 'AI 总结生成失败，可重试'))
        prevSummaryStatusRef.current = status.summaryStatus
        prevStatusRef.current = status.status
        return
      }

      if (status.summaryStatus === 'GENERATING') {
        setError('')
      }

      const summaryJustCompleted =
        prevSummaryStatusRef.current === 'GENERATING' && status.summaryStatus === 'COMPLETED'
      const meetingJustCompleted = status.status === 'COMPLETED' && ['TRANSCRIBING', 'QUEUED'].includes(prevStatusRef.current || '')
      if (summaryJustCompleted || meetingJustCompleted) void load()

      prevSummaryStatusRef.current = status.summaryStatus
      prevStatusRef.current = status.status
    },
    [load],
  )

  useEffect(() => {
    if (!meetingId) return
    void meetingApi.processingStatus(meetingId).then(applyProcessingStatus).catch(() => {
      // ignore initial status fetch failure
    })
  }, [meetingId, applyProcessingStatus])

  useEffect(() => {
    if (!meetingId) return
    const timer = window.setInterval(async () => {
      try {
        const status = await meetingApi.processingStatus(meetingId)
        applyProcessingStatus(status)
      } catch {
        // ignore polling errors
      }
    }, 2500)
    return () => window.clearInterval(timer)
  }, [meetingId, applyProcessingStatus])

  useEffect(() => {
    const el = audioRef.current
    if (!el) return
    const onTimeUpdate = () => {
      setAudioCurrentTime(el.currentTime)
      const endTime = focusPlayEndTimeRef.current
      if (endTime != null && el.currentTime >= endTime) {
        el.pause()
        setAudioPlaying(false)
        setFocusPlayingSegmentId(null)
        focusPlayEndTimeRef.current = null
      }
    }
    const onDurationChange = () => setAudioDuration(el.duration || 0)
    const onEnded = () => {
      setAudioPlaying(false)
      setFocusPlayingSegmentId(null)
      focusPlayEndTimeRef.current = null
    }
    el.addEventListener('timeupdate', onTimeUpdate)
    el.addEventListener('durationchange', onDurationChange)
    el.addEventListener('ended', onEnded)
    return () => {
      el.removeEventListener('timeupdate', onTimeUpdate)
      el.removeEventListener('durationchange', onDurationChange)
      el.removeEventListener('ended', onEnded)
    }
  }, [meetingAudioUrl])

  function startPlayback(el: HTMLAudioElement) {
    // The server-signed URL must reach the audio element with its full query string.
    void el.play().then(() => setAudioPlaying(!el.paused)).catch(() => {
      setAudioPlaying(false)
      setFocusPlayingSegmentId(null)
      focusPlayEndTimeRef.current = null
      setError('无法播放录音。若播放链接已过期，请刷新页面后重试。')
    })
  }

  function togglePlay() {
    const el = audioRef.current
    if (!el) return
    if (audioPlaying) {
      el.pause()
      setAudioPlaying(false)
      setFocusPlayingSegmentId(null)
      focusPlayEndTimeRef.current = null
    } else {
      startPlayback(el)
    }
  }

  function seekBy(delta: number) {
    const el = audioRef.current
    if (!el) return
    el.currentTime = Math.max(0, Math.min(el.currentTime + delta, el.duration || 0))
  }

  function getSeekRatio(clientX: number) {
    const bar = progressBarRef.current
    if (!bar) return 0
    const rect = bar.getBoundingClientRect()
    if (rect.width <= 0) return 0
    return Math.max(0, Math.min(1, (clientX - rect.left) / rect.width))
  }

  function seekTo(ratio: number, fromUser = false) {
    const el = audioRef.current
    const duration = el?.duration || audioDuration || meetingAudioDurationSec
    if (!el || !duration || !Number.isFinite(duration)) return
    const time = ratio * duration
    el.currentTime = time
    setAudioCurrentTime(time)
    if (fromUser) {
      focusPlayEndTimeRef.current = null
      setFocusPlayingSegmentId(null)
    }
  }

  function handleProgressPointerDown(e: React.PointerEvent<HTMLDivElement>) {
    const duration = audioDuration || meetingAudioDurationSec
    if (!duration) return
    isSeekingRef.current = true
    e.currentTarget.setPointerCapture(e.pointerId)
    seekTo(getSeekRatio(e.clientX), true)
  }

  function handleProgressPointerMove(e: React.PointerEvent<HTMLDivElement>) {
    if (!isSeekingRef.current) return
    seekTo(getSeekRatio(e.clientX), true)
  }

  function endProgressSeek(e: React.PointerEvent<HTMLDivElement>) {
    if (!isSeekingRef.current) return
    isSeekingRef.current = false
    if (e.currentTarget.hasPointerCapture(e.pointerId)) {
      e.currentTarget.releasePointerCapture(e.pointerId)
    }
  }

  function changePlaybackRate(rate: number) {
    setAudioPlaybackRate(rate)
    if (audioRef.current) audioRef.current.playbackRate = rate
    setShowSpeedMenu(false)
  }

  function changeVolume(v: number) {
    setAudioVolume(v)
    if (audioRef.current) audioRef.current.volume = v
  }

  function playFocusSegment(segmentId: string, startMs: number, endMs: number | null) {
    const el = audioRef.current
    if (!el || !meetingAudioUrl) return
    if (focusPlayingSegmentId === segmentId && audioPlaying) {
      el.pause()
      setAudioPlaying(false)
      setFocusPlayingSegmentId(null)
      focusPlayEndTimeRef.current = null
      return
    }
    el.currentTime = Math.max(0, startMs / 1000)
    focusPlayEndTimeRef.current = endMs != null ? endMs / 1000 : null
    setFocusPlayingSegmentId(segmentId)
    startPlayback(el)
  }

  async function regenerate() {
    if (!meetingId) return
    setError('')
    try {
      await summaryApi.generateSummary(meetingId)
      setSummaryProcessingStatus('GENERATING')
      setError('')
    } catch (err: unknown) {
      const message = (err as { response?: { data?: { error?: string } } })?.response?.data?.error || '触发重生成失败'
      setError(message)
    }
  }

  function startEditTitle() {
    setTitleDraft(meetingTitle)
    setEditingTitle(true)
  }

  async function saveTitle() {
    if (!meetingId) return
    const next = titleDraft.trim()
    if (!next) {
      setError('会议名称不能为空')
      return
    }
    if (next === meetingTitle) {
      setEditingTitle(false)
      return
    }
    setSavingTitle(true)
    setError('')
    try {
      const updated = await meetingApi.update(meetingId, { title: next })
      setMeetingTitle(updated.title || next)
      setEditingTitle(false)
      setStatusText('会议名称已更新')
      window.setTimeout(() => setStatusText(''), 1500)
    } catch (err: unknown) {
      const message = (err as { response?: { data?: { error?: string } } })?.response?.data?.error || '修改会议名称失败'
      setError(message)
    } finally {
      setSavingTitle(false)
    }
  }

  async function saveCurrent() {
    if (!meetingId) return
    setSaving(true)
    setError('')
    try {
      const todos = todoDraft
        .split('\n')
        .map((line) => line.trim())
        .filter(Boolean)
        .map((line) => {
          const [title, owner, deadline] = line.split('|').map((item) => item.trim())
          return { title, owner, deadline }
        })
      const saveMode = mode === 'transcript' ? 'all' : mode
      const payload = {
        mode: saveMode,
        topic: topicDraft.trim(),
        conclusions: textToList(conclusionsDraft),
        decisions: textToList(decisionsDraft),
        todos,
      }
      const saved = await summaryApi.saveSummary(meetingId, payload)
      if (mode === 'all') setAllSummary(saved)
      else setFocusSummary(saved)
      setEditing(false)
      setStatusText('已保存')
      window.setTimeout(() => setStatusText(''), 1500)
    } catch (err: unknown) {
      const message = (err as { response?: { data?: { error?: string } } })?.response?.data?.error || '保存失败'
      setError(message)
    } finally {
      setSaving(false)
    }
  }

  async function handleAskQuestion(questionRaw: string) {
    if (!meetingId || qaLoading) return
    const text = questionRaw.trim()
    if (!text) return

    const historyPayload = qaMessages
      .filter((m) => m.role === 'user' || m.role === 'assistant')
      .slice(-12)
      .map((m) => ({ role: m.role, text: m.text }))

    setQaMessages((old) => [...old, { role: 'user', text }])
    setQaInput('')
    setQaLoading(true)
    try {
      const result = await summaryApi.askQuestion(meetingId, text, historyPayload.length ? historyPayload : undefined)
      setQaMessages((old) => [...old, { role: 'assistant', text: result.answer || '未获取到回答' }])
    } catch (err: unknown) {
      const status = (err as { response?: { status?: number } })?.response?.status
      const apiErr = (err as { response?: { data?: { error?: string } } })?.response?.data?.error
      let message = apiErr || 'AI 回答失败，请稍后重试'
      if (status === 503) {
        message = apiErr || 'AI 总结服务暂时不可用，请确认 summary 模型已启动后重试。'
      } else if ((err as { code?: string })?.code === 'ECONNABORTED') {
        message = '回答超时，请稍后重试或缩短问题。'
      }
      setQaMessages((old) => [...old, { role: 'assistant', text: message }])
    } finally {
      setQaLoading(false)
    }
  }

  async function pushTodos() {
    if (!meetingId) return
    const rows = currentTodos.filter((_, idx) => selectedTodos[idx])
    if (rows.length === 0) {
      setTodoPushResult('请至少选择一条待办后再推送。')
      return
    }
    try {
      const resp = await summaryApi.pushTodos(meetingId, {
        channel: 'wechat',
        todos: rows.map((item) => ({ title: item.title, owner: item.owner, deadline: item.deadline })),
      })
      setTodoPushResult(resp.message)
    } catch (err: unknown) {
      const message = (err as { response?: { data?: { error?: string } } })?.response?.data?.error || '推送失败'
      setTodoPushResult(message)
    }
  }

  async function testChannel(channel: 'wechat' | 'dingtalk') {
    try {
      const resp = await settingsApi.testChannelConfig(channel)
      setChannelForm((old) => ({ ...old, [channel]: { ...old[channel], testedText: resp.message } }))
    } catch (err: unknown) {
      const message = (err as { response?: { data?: { error?: string } } })?.response?.data?.error || '测试失败'
      setChannelForm((old) => ({ ...old, [channel]: { ...old[channel], testedText: message } }))
    }
  }

  async function saveChannel(channel: 'wechat' | 'dingtalk') {
    const payload = channelForm[channel]
    try {
      await settingsApi.saveChannelConfig(channel, { appKey: payload.appKey, appSecret: payload.appSecret, enabled: true })
      setChannelSaveText(`${channel === 'wechat' ? '企业微信' : '钉钉'}配置已保存`)
    } catch (err: unknown) {
      const message = (err as { response?: { data?: { error?: string } } })?.response?.data?.error || '保存配置失败'
      setChannelSaveText(message)
    }
  }

  const [exportingType, setExportingType] = useState<string>('')
  const [previewType, setPreviewType] = useState<'fullText' | 'word' | 'summaryDiagram' | 'mindMap' | null>(null)

  function buildExportData() {
    return {
      meetingTitle,
      meetingId,
      summary: activeSummary,
      summaryTemplateId: meetingSummaryTemplateId,
      summaryTemplateName: meetingSummaryTemplateName,
      transcripts,
      segments,
      audioFileName: meetingAudioFileName,
      audioDurationSec: meetingAudioDurationSec,
    }
  }

  async function handleExport(type: 'fullText' | 'word' | 'summaryDiagram' | 'mindMap') {
    setExportingType(type)
    try {
      const data = buildExportData()
      switch (type) {
        case 'fullText':
          await exportFullText(data)
          break
        case 'word': {
          const summaryMode = activeSummary?.mode === 'focus' ? 'focus' : 'all'
          const saved = await summaryApi.getSavedWord(meetingId, summaryMode)
          if (saved) {
            saveAs(saved.blob, `${meetingTitle}_会议纪要.docx`)
            break
          }
          if (meetingSummaryTemplateId) {
            try {
              const blob = await summaryApi.exportTemplateWord(meetingId, summaryMode)
              saveAs(blob, `${meetingTitle}_会议纪要.docx`)
              break
            } catch {
              await exportWord(data)
              break
            }
          }
          await exportWord(data)
          break
        }
        case 'summaryDiagram':
          await exportSummaryWithDiagram(data)
          break
        case 'mindMap':
          await exportMindMap(data)
          break
      }
      setStatusText('导出成功')
      window.setTimeout(() => setStatusText(''), 2000)
      setShowExport(false)
      setPreviewType(null)
    } catch {
      setError('导出失败，请稍后重试')
    } finally {
      setExportingType('')
    }
  }

  function copyFullText() {
    const s = activeSummary
    if (!s) return
    const lines = [
      `会议主题：${s.topic || ''}`,
      '',
      '核心结论：',
      ...(s.conclusions || []).map((c, i) => `${i + 1}. ${c}`),
      '',
      '核心决策：',
      ...(s.decisions || []).map((d, i) => `${i + 1}. ${d}`),
      '',
      '待办事项：',
      ...(s.todos || []).map((t) => `- ${t.title}${t.owner ? ` / ${t.owner}` : ''}${t.deadline ? ` / ${t.deadline}` : ''}`),
    ]
    void navigator.clipboard.writeText(lines.join('\n'))
    setStatusText('已复制到剪贴板')
    window.setTimeout(() => setStatusText(''), 1500)
  }

  const effectiveDuration = audioDuration || meetingAudioDurationSec
  const progressRatio = effectiveDuration > 0 ? audioCurrentTime / effectiveDuration : 0

  return (
    <div className="min-h-screen">
      <div className="bg-orb w-[480px] h-[480px] bg-violet-300 top-[-120px] right-[-120px]" style={{ opacity: 0.55 }} />
      <div className="bg-orb w-[560px] h-[560px] bg-cyan-200 bottom-[-150px] left-[-150px]" style={{ opacity: 0.5 }} />

      <div className="relative flex min-h-screen w-full flex-col">
        {/* ── Navigation Header ── */}
        <header className="flex items-center justify-between px-8 h-16 glass-panel sticky top-0 z-50 border-b-0 relative rounded-none">
          <div className="flex items-center gap-3">
            <div className="size-8 bg-primary rounded-lg flex items-center justify-center shadow-lg shadow-primary/20">
              <span className="material-symbols-outlined text-white text-xl">blur_on</span>
            </div>
            <h2 className="text-slate-800 text-lg font-bold tracking-tight">智能会议助手</h2>
          </div>
          <nav className="hidden md:flex items-center gap-8 absolute left-1/2 -translate-x-1/2">
            <Link className="text-slate-600 text-sm font-medium hover:text-primary transition-colors" to="/">首页</Link>
            <Link
              className="text-primary text-sm font-semibold relative after:content-[''] after:absolute after:-bottom-2 after:left-0 after:w-full after:h-0.5 after:bg-primary after:rounded-full"
              to="/meetings"
            >
              会议列表
            </Link>
          </nav>
          <div className="flex items-center gap-5">
            <div className="relative group">
              <button className="glass-button size-9 rounded-full flex items-center justify-center">
                <span className="material-symbols-outlined text-[20px] text-slate-600">settings</span>
              </button>
              <div className="absolute right-0 top-full mt-2 w-44 py-2 rounded-xl glass-dropdown opacity-0 invisible group-hover:opacity-100 group-hover:visible transition-all duration-200 z-50">
                <Link
                  to="/voiceprint"
                  className="flex items-center gap-2 px-4 py-2.5 text-sm text-slate-600 hover:text-primary hover:bg-white/40 transition-colors"
                >
                  <span className="material-symbols-outlined text-base">record_voice_over</span>
                  声纹管理
                </Link>
                <button
                  className="w-full flex items-center gap-2 px-4 py-2.5 text-sm text-slate-600 hover:text-primary hover:bg-white/40 transition-colors text-left"
                  onClick={() => setShowChannelConfig(true)}
                >
                  <span className="material-symbols-outlined text-base">hub</span>
                  渠道管理
                </button>
              </div>
            </div>
          </div>
        </header>

        {/* ── Main Content ── */}
        <main className="flex-1 max-w-7xl mx-auto w-full px-6 py-4 pb-32">
          {/* Title Section */}
          <div className="flex flex-col md:flex-row justify-between items-start md:items-end gap-4 mb-4">
            <div className="space-y-3 min-w-0 max-w-full">
              <div className="inline-flex items-center gap-2 px-3 py-1 glass-button rounded-full">
                <span className="material-symbols-outlined text-primary text-sm">verified_user</span>
                <span className="text-[10px] font-bold text-primary tracking-wider uppercase">{loading ? '会议转写' : engineLabel}</span>
              </div>
              {editingTitle ? (
                <div className="flex items-center gap-2">
                  <input
                    autoFocus
                    className="glass-input text-slate-800 text-2xl font-bold tracking-tight px-3 py-1.5 rounded-lg min-w-[280px]"
                    value={titleDraft}
                    onChange={(e) => setTitleDraft(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') {
                        e.preventDefault()
                        void saveTitle()
                      } else if (e.key === 'Escape') {
                        setEditingTitle(false)
                      }
                    }}
                  />
                  <button
                    className="h-9 px-4 rounded-lg bg-primary text-white text-sm font-bold hover:bg-primary/90 transition-colors disabled:opacity-50"
                    onClick={() => void saveTitle()}
                    disabled={savingTitle}
                  >
                    {savingTitle ? '保存中...' : '保存'}
                  </button>
                  <button
                    className="h-9 px-4 rounded-lg glass-button text-sm font-medium text-slate-600"
                    onClick={() => setEditingTitle(false)}
                    disabled={savingTitle}
                  >
                    取消
                  </button>
                </div>
              ) : (
                <div className="flex items-center gap-2">
                  <h1 className="header-glow text-slate-800 text-3xl font-bold tracking-tight">{meetingTitle}</h1>
                  <button
                    className="glass-button size-8 rounded-lg flex items-center justify-center text-slate-500 hover:text-primary transition-colors"
                    onClick={startEditTitle}
                    title="编辑会议名称"
                  >
                    <span className="material-symbols-outlined text-lg">edit</span>
                  </button>
                </div>
              )}
              <div className="flex flex-wrap items-center gap-3 text-slate-500 text-sm [overflow-wrap:anywhere]">
                <span className="flex items-center gap-2">
                  <span className="material-symbols-outlined text-base">calendar_today</span>
                  {allSummary?.updatedAt ? new Date(allSummary.updatedAt).toLocaleDateString('zh-CN') : '---'}
                </span>
                <span className="flex items-center gap-2">
                  <span className="material-symbols-outlined text-base">location_on</span>
                  {meetingAudioFileName || '会议录音'}
                  {meetingAudioDurationSec > 0 ? ` · ${meetingAudioDurationSec}秒` : ''}
                </span>
                {meetingSummaryTemplateName && (
                  <span className="flex items-center gap-2">
                    <span className="material-symbols-outlined text-base">article</span>
                    {meetingSummaryTemplateName}
                  </span>
                )}
              </div>
            </div>
            <div className="flex items-center gap-3">
              <button
                className="glass-button h-9 px-4 rounded-lg text-sm font-medium text-slate-600 hover:text-primary transition-colors"
                disabled={showContentOverlay || meetingProcessingStatus === 'FAILED'}
                onClick={() => void regenerate()}
              >
                重新生成
              </button>
              <button
                className="btn-shimmer bg-primary hover:bg-primary/90 text-white h-11 px-6 rounded-lg text-sm font-semibold flex items-center gap-2 shadow-lg shadow-primary/20 transition-all"
                onClick={() => setShowExport(true)}
              >
                <span className="material-symbols-outlined text-lg">download</span> 导出
              </button>
            </div>
          </div>

          {statusText && <p className="text-xs text-primary mb-2">{statusText}</p>}
          {cloudLive && !fileRetryAllowed && meetingProcessingStatus === 'FAILED' && meetingAudioUrl
            ? <p className="text-sm text-amber-800 mb-2" role="alert">实时转写未完成，已保留录音和收到的转写内容。本场未授权会后补转，可回听录音。</p>
            : error && !showContentOverlay && <p className="text-sm text-rose-700 mb-2" role="alert">{error}</p>}
          {fileRetryAllowed && ['FAILED', 'UPLOADED'].includes(meetingProcessingStatus) && meetingAudioUrl && (
            <button type="button" className="glass-button mb-3 text-primary px-4 py-2 rounded-lg text-sm font-bold" disabled={retrying}
              onClick={() => void retryTranscription()}>
              {retrying ? '正在提交…' : meetingProcessingStatus === 'FAILED' ? '重试转写' : '开始转写'}
            </button>
          )}

          {/* ── Grid Layout ── */}
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
            {/* ── Left: AI Summary (col-5) ── */}
            <div className="lg:col-span-5 -mt-1 flex flex-col gap-3 min-h-[600px] h-[calc(100vh-160px)] lg:h-[calc(100vh-160px)] overflow-y-auto custom-scrollbar lg:pr-2 pb-36">
              {/* Section heading */}
              <div className="flex items-center justify-between px-2">
                <h3 className="text-slate-800 text-base font-bold flex items-center gap-2">
                  <span className="w-1.5 h-1.5 rounded-full bg-primary" />
                  AI 智能总结
                </h3>
                <div className="flex items-center gap-2">
                  <span className="text-[10px] font-bold text-slate-400 bg-white/40 border border-white/60 px-2 py-0.5 rounded">
                    本地总结
                  </span>
                  <button
                    className="glass-button px-3 py-1 rounded-md text-xs font-bold text-primary flex items-center gap-1.5"
                    onClick={copyFullText}
                  >
                    <span className="material-symbols-outlined text-base">content_copy</span>
                    复制全文
                  </button>
                </div>
              </div>

              {/* Tab switcher */}
              <div className="-mt-1 px-2 flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-1 sm:gap-2 whitespace-nowrap glass-button rounded-full p-1 border border-white/60">
                  <button
                    className={`px-2 sm:px-3 py-1.5 rounded-full text-xs font-extrabold ${mode === 'all' ? 'bg-primary text-white shadow shadow-primary/20' : 'text-slate-500 hover:text-primary transition-colors'}`}
                    onClick={() => setMode('all')}
                  >
                    全程总结
                  </button>
                  <button
                    className={`px-2 sm:px-3 py-1.5 rounded-full text-xs font-extrabold ${mode === 'focus' ? 'bg-primary text-white shadow shadow-primary/20' : 'text-slate-500 hover:text-primary transition-colors'}`}
                    onClick={() => setMode('focus')}
                  >
                    重点总结
                  </button>
                  <button
                    className={`px-2 sm:px-3 py-1.5 rounded-full text-xs font-extrabold ${mode === 'transcript' ? 'bg-primary text-white shadow shadow-primary/20' : 'text-slate-500 hover:text-primary transition-colors'}`}
                    onClick={() => setMode('transcript')}
                  >
                    全程转录
                  </button>
                </div>
                <div className="text-[11px] text-slate-400 font-medium truncate">{focusMeta}</div>
              </div>

              {/* ── All Summary Tab ── */}
              {mode === 'all' && !editing && (
                <div className="space-y-4">
                  <div className="glass-panel rounded-xl p-5 space-y-4 relative min-h-[320px]">
                    <PanelGeneratingOverlay show={showContentOverlay} message={contentOverlayMessage} />
                    {!showContentOverlay && (
                      <>
                    {/* 会议主题 */}
                    <section>
                      <span className="text-[10px] font-bold text-slate-400 uppercase tracking-widest block mb-3">会议主题</span>
                      <p className="text-slate-800 text-lg font-bold leading-tight">{activeSummary?.topic || '暂无主题'}</p>
                    </section>

                    {(activeSummary?.conclusions?.length ?? 0) > 0 && (
                      <>
                        <div className="h-px bg-gradient-to-r from-transparent via-slate-300/30 to-transparent" />
                        <section>
                          <span className="text-[10px] font-bold text-slate-400 uppercase tracking-widest block mb-4">核心结论</span>
                          <div className="space-y-4">
                            {(activeSummary?.conclusions || []).map((c, i) => (
                              <div key={`c-${i}`} className="flex gap-4">
                                <span className="material-symbols-outlined text-primary text-xl mt-0.5">stars</span>
                                <p className="text-sm leading-relaxed text-slate-600">{c}</p>
                              </div>
                            ))}
                          </div>
                        </section>
                      </>
                    )}

                    <div className="h-px bg-gradient-to-r from-transparent via-slate-300/30 to-transparent" />

                    {/* 核心决策 */}
                    <section>
                      <span className="text-[10px] font-bold text-slate-400 uppercase tracking-widest block mb-4">核心决策</span>
                      <div className="space-y-4">
                        {(activeSummary?.decisions || []).length === 0 && (
                          <p className="text-sm text-slate-500">暂无决策内容</p>
                        )}
                        {(activeSummary?.decisions || []).map((d, i) => (
                          <div key={`d-${i}`} className="flex gap-4">
                            <span className="material-symbols-outlined text-primary text-xl mt-0.5">check_circle</span>
                            <p className="text-sm leading-relaxed text-slate-600">{d}</p>
                          </div>
                        ))}
                      </div>
                    </section>

                    <div className="h-px bg-gradient-to-r from-transparent via-slate-300/30 to-transparent" />

                    {/* 待办事项 */}
                    <section>
                      <div className="flex items-center justify-between gap-3 mb-4">
                        <span className="text-[10px] font-bold text-slate-400 uppercase tracking-widest block">待办事项</span>
                        <button
                          className="glass-button h-8 px-3 rounded-lg text-slate-600 text-[11px] font-bold flex items-center gap-1.5"
                          onClick={() => setShowTodoPush(true)}
                        >
                          <span className="material-symbols-outlined text-base">task</span> 转为企业微信待办
                        </button>
                      </div>
                      <div className="space-y-3">
                        {currentTodos.map((item, idx) => (
                          <div key={`todo-${idx}`} className="glass-card-inner flex items-center gap-4">
                            <span className="material-symbols-outlined text-slate-400">check_box_outline_blank</span>
                            <div>
                              <p className="text-sm font-bold text-slate-800">{item.title}</p>
                              <p className="text-[11px] text-slate-500">
                                负责人: {item.owner || '待补充'} · 截止{item.deadline || '待补充'}
                              </p>
                            </div>
                          </div>
                        ))}
                      </div>
                    </section>

                    {/* Tags */}
                    <div className="pt-2 flex flex-wrap gap-2">
                      <span className="px-2 py-1 rounded-md bg-white/40 border border-white/60 text-[10px] font-bold text-slate-500">#会议纪要</span>
                      <span className="px-2 py-1 rounded-md bg-white/40 border border-white/60 text-[10px] font-bold text-slate-500">#AI总结</span>
                    </div>
                      </>
                    )}
                  </div>

                  {/* Edit button */}
                  <button
                    className="glass-button px-4 py-2 rounded-lg text-sm font-bold text-primary flex items-center gap-2"
                    onClick={() => setEditing(true)}
                    disabled={showContentOverlay}
                  >
                    <span className="material-symbols-outlined text-base">edit</span>
                    编辑总结
                  </button>

                  {/* 音频处理方式 */}
                  <div className="glass-panel bg-primary/5 rounded-xl p-5 flex items-start gap-4 border-primary/10">
                    <span className="material-symbols-outlined text-primary text-2xl">shield_person</span>
                    <div className="text-[12px] leading-relaxed">
                      <span className="font-bold text-slate-800 block mb-1">音频处理方式</span>
                      {cloudLive ? '本场已授权火山引擎实时转写，纪要由本地模型生成。'
                        : cloud ? '音频经临时中转发送至火山引擎转写并区分说话人，纪要由本地模型生成。' : '音频转写和纪要生成均在本地完成。'}
                    </div>
                  </div>
                </div>
              )}

              {/* ── All Summary Edit Mode ── */}
              {mode === 'all' && editing && (
                <div className="glass-panel rounded-xl p-5 space-y-4">
                  <div className="flex items-center justify-between mb-2">
                    <span className="text-[10px] font-bold text-slate-400 uppercase tracking-widest">编辑模式</span>
                    <button
                      className="text-xs text-slate-500 hover:text-primary transition-colors"
                      onClick={() => setEditing(false)}
                    >
                      取消编辑
                    </button>
                  </div>
                  <label className="block text-xs text-slate-500">主题</label>
                  <input className="w-full px-3 py-2 rounded-lg glass-input text-sm" value={topicDraft} onChange={(e) => setTopicDraft(e.target.value)} />
                  <label className="block text-xs text-slate-500">结论（每行一条）</label>
                  <textarea className="w-full px-3 py-2 rounded-lg glass-input text-sm min-h-24" value={conclusionsDraft} onChange={(e) => setConclusionsDraft(e.target.value)} />
                  <label className="block text-xs text-slate-500">决策（每行一条）</label>
                  <textarea className="w-full px-3 py-2 rounded-lg glass-input text-sm min-h-24" value={decisionsDraft} onChange={(e) => setDecisionsDraft(e.target.value)} />
                  <label className="block text-xs text-slate-500">待办（格式：标题|负责人|截止日期）</label>
                  <textarea className="w-full px-3 py-2 rounded-lg glass-input text-sm min-h-24" value={todoDraft} onChange={(e) => setTodoDraft(e.target.value)} />
                  <button
                    className="h-10 px-5 rounded-lg bg-primary text-white text-sm font-bold hover:bg-primary/90 transition-colors"
                    onClick={() => void saveCurrent()}
                  >
                    {saving ? '保存中...' : '保存总结'}
                  </button>
                </div>
              )}

              {/* ── Focus Summary Tab ── */}
              {mode === 'focus' && !editing && (
                <div className="space-y-4">
                  <div className="relative space-y-4 min-h-[320px]">
                    <PanelGeneratingOverlay show={showContentOverlay} message={contentOverlayMessage} />
                    {!showContentOverlay && (
                      <>
                  <div className="glass-panel rounded-xl p-5 space-y-4">
                    <section className="flex items-start justify-between gap-4">
                      <div>
                        <span className="text-[10px] font-bold text-slate-400 uppercase tracking-widest block mb-2">重点范围</span>
                        <p className="text-slate-800 text-base font-bold leading-tight">仅汇总被标记为"重点段"的内容</p>
                        <p className="text-[12px] text-slate-500 mt-1">若未标记重点段，将无法生成重点总结。</p>
                      </div>
                      <div className="bg-rose-500/10 text-rose-600 border border-rose-200/60 px-3 py-1.5 rounded-full text-[10px] font-extrabold tracking-widest whitespace-nowrap">
                        FOCUS MODE
                      </div>
                    </section>
                    <div className="h-px bg-gradient-to-r from-transparent via-slate-300/30 to-transparent" />
                    <section>
                      <span className="text-[10px] font-bold text-slate-400 uppercase tracking-widest block mb-3">重点段列表</span>
                      {segments.length === 0 && (
                        <div className="mt-3 bg-white/40 border border-white/60 rounded-xl p-4">
                          <div className="flex items-start gap-3">
                            <span className="material-symbols-outlined text-rose-600 text-xl">flag</span>
                            <div className="text-[12px] text-slate-600 leading-relaxed">
                              <div className="font-extrabold text-slate-800 mb-1">当前会议未标记重点段</div>
                              建议在实时录音详情页点击「开始重点」，在关键讨论结束时点击「结束重点」，再回到此页查看重点总结。
                            </div>
                          </div>
                        </div>
                      )}
                      <div className="space-y-2">
                        {segments
                          .slice()
                          .sort((a, b) => (a.startOffsetMs || 0) - (b.startOffsetMs || 0))
                          .map((s, idx) => {
                            const startHm = s.startClockHm || '--:--'
                            const endMs = s.endOffsetMs == null ? null : Number(s.endOffsetMs)
                            const startMs = Number(s.startOffsetMs || 0)
                            const durationMs = endMs == null ? null : Math.max(0, endMs - startMs)
                            const boundaryText =
                              s.boundaryStatus === 'processing'
                                ? '边界校准中'
                                : s.boundaryStatus === 'pending_full_audio'
                                  ? '边界校准将在完整录音上传后完成'
                                  : s.boundaryStatus === 'failed'
                                    ? '边界校准失败，当前先使用原始打点'
                                    : s.boundaryStatus === 'resolved'
                                      ? `已按${s.boundarySource === 'uploaded_audio' ? '完整录音' : '实时缓冲'}校准边界`
                                      : ''
                            return (
                              <div key={s.segmentId} className="bg-white/40 border border-white/60 rounded-xl px-4 py-3 flex items-center justify-between gap-3">
                                <div className="min-w-0">
                                  <div className="flex items-center gap-2">
                                    <span className="text-[10px] font-extrabold tracking-widest bg-rose-500/10 text-rose-600 border border-rose-200/60 px-2 py-0.5 rounded-full">
                                      段 #{String(idx + 1).padStart(2, '0')}
                                    </span>
                                    <span className="text-sm font-bold text-slate-800 truncate">开始：{startHm}</span>
                                    {endMs == null && (
                                      <span className="text-[10px] font-extrabold bg-amber-500/10 text-amber-700 border border-amber-200/60 px-2 py-0.5 rounded-full">进行中</span>
                                    )}
                                  </div>
                                  <div className="text-[11px] text-slate-500 mt-1">
                                    {endMs == null ? '未结束：请回到实时页点击「结束重点」或「结束会议」自动收口' : `时长：${formatMmSs(durationMs!)}`}
                                  </div>
                                  {boundaryText && (
                                    <div className="text-[11px] text-slate-400 mt-1">{boundaryText}</div>
                                  )}
                                </div>
                                <div className="shrink-0 flex items-center gap-3">
                                  <span className="text-[11px] text-slate-400 font-mono">+{formatMmSs(startMs)}</span>
                                  <div className="h-4 w-px bg-slate-200" />
                                  <div className="flex items-center gap-1">
                                    <button
                                      className={`w-6 h-6 flex items-center justify-center rounded-md transition-colors ${
                                        focusPlayingSegmentId === s.segmentId && audioPlaying
                                          ? 'bg-primary/10 text-primary'
                                          : 'hover:bg-slate-200/50 text-slate-400 hover:text-primary'
                                      }`}
                                      title={focusPlayingSegmentId === s.segmentId && audioPlaying ? '暂停' : '播放此段落'}
                                      onClick={() => playFocusSegment(s.segmentId, startMs, endMs)}
                                      disabled={!meetingAudioUrl}
                                    >
                                      <span className="material-symbols-outlined text-[16px]">
                                        {focusPlayingSegmentId === s.segmentId && audioPlaying ? 'pause' : 'play_arrow'}
                                      </span>
                                    </button>
                                    <button className="w-6 h-6 flex items-center justify-center rounded-md hover:bg-rose-50 text-slate-400 hover:text-rose-500 transition-colors" title="删除">
                                      <span className="material-symbols-outlined text-[14px]">delete</span>
                                    </button>
                                  </div>
                                </div>
                              </div>
                            )
                          })}
                      </div>
                    </section>
                  </div>

                  <div className="glass-panel rounded-xl p-5 space-y-4">
                    {/* 重点结论 */}
                    <section>
                      <span className="text-[10px] font-bold text-slate-400 uppercase tracking-widest block mb-3">重点结论</span>
                      <div className="space-y-3">
                        {(focusSummary?.conclusions || []).length === 0 && (
                          <div className="flex gap-4">
                            <span className="material-symbols-outlined text-primary text-xl mt-0.5">stars</span>
                            <p className="text-sm leading-relaxed text-slate-600">暂无重点结论，请先标记重点段后生成总结。</p>
                          </div>
                        )}
                        {(focusSummary?.conclusions || []).map((c, i) => (
                          <div key={`fc-${i}`} className="flex gap-4">
                            <span className="material-symbols-outlined text-primary text-xl mt-0.5">stars</span>
                            <p className="text-sm leading-relaxed text-slate-600">{c}</p>
                          </div>
                        ))}
                      </div>
                    </section>
                    <div className="h-px bg-gradient-to-r from-transparent via-slate-300/30 to-transparent" />
                    {/* 重点决策 */}
                    <section>
                      <span className="text-[10px] font-bold text-slate-400 uppercase tracking-widest block mb-4">重点决策</span>
                      <div className="space-y-3">
                        {(focusSummary?.decisions || []).length === 0 && (
                          <div className="glass-card-inner flex items-start gap-4">
                            <span className="material-symbols-outlined text-slate-400 mt-0.5">task_alt</span>
                            <div>
                              <p className="text-sm font-bold text-slate-800">暂无重点决策</p>
                              <p className="text-[11px] text-slate-500">来源：重点段内出现的明确决定/结论</p>
                            </div>
                          </div>
                        )}
                        {(focusSummary?.decisions || []).map((d, i) => (
                          <div key={`fd-${i}`} className="glass-card-inner flex items-start gap-4">
                            <span className="material-symbols-outlined text-slate-400 mt-0.5">task_alt</span>
                            <div>
                              <p className="text-sm font-bold text-slate-800">{d}</p>
                            </div>
                          </div>
                        ))}
                      </div>
                    </section>
                    <div className="h-px bg-gradient-to-r from-transparent via-slate-300/30 to-transparent" />
                    {/* 重点待办 */}
                    <section>
                      <span className="text-[10px] font-bold text-slate-400 uppercase tracking-widest block mb-4">重点待办</span>
                      <div className="space-y-3">
                        {(focusSummary?.todos || []).length === 0 && (
                          <div className="glass-card-inner flex items-start gap-4">
                            <span className="material-symbols-outlined text-slate-400 mt-0.5">assignment</span>
                            <div>
                              <p className="text-sm font-bold text-slate-800">暂无重点待办</p>
                              <p className="text-[11px] text-slate-500">负责人/截止时间可由识别规则或人工补充</p>
                            </div>
                          </div>
                        )}
                        {(focusSummary?.todos || []).map((t, i) => (
                          <div key={`ft-${i}`} className="glass-card-inner flex items-start gap-4">
                            <span className="material-symbols-outlined text-slate-400 mt-0.5">assignment</span>
                            <div>
                              <p className="text-sm font-bold text-slate-800">{t.title}</p>
                              <p className="text-[11px] text-slate-500">
                                {t.owner ? `负责人: ${t.owner}` : ''}{t.deadline ? ` · 截止${t.deadline}` : ''}
                              </p>
                            </div>
                          </div>
                        ))}
                      </div>
                    </section>
                  </div>
                      </>
                    )}
                  </div>

                  <button
                    className="glass-button px-4 py-2 rounded-lg text-sm font-bold text-primary flex items-center gap-2"
                    onClick={() => setEditing(true)}
                    disabled={showContentOverlay}
                  >
                    <span className="material-symbols-outlined text-base">edit</span>
                    编辑总结
                  </button>
                </div>
              )}

              {/* ── Focus Summary Edit Mode ── */}
              {mode === 'focus' && editing && (
                <div className="glass-panel rounded-xl p-5 space-y-4">
                  <div className="flex items-center justify-between mb-2">
                    <span className="text-[10px] font-bold text-slate-400 uppercase tracking-widest">编辑模式 · 重点总结</span>
                    <button className="text-xs text-slate-500 hover:text-primary transition-colors" onClick={() => setEditing(false)}>
                      取消编辑
                    </button>
                  </div>
                  <label className="block text-xs text-slate-500">主题</label>
                  <input className="w-full px-3 py-2 rounded-lg glass-input text-sm" value={topicDraft} onChange={(e) => setTopicDraft(e.target.value)} />
                  <label className="block text-xs text-slate-500">结论（每行一条）</label>
                  <textarea className="w-full px-3 py-2 rounded-lg glass-input text-sm min-h-24" value={conclusionsDraft} onChange={(e) => setConclusionsDraft(e.target.value)} />
                  <label className="block text-xs text-slate-500">决策（每行一条）</label>
                  <textarea className="w-full px-3 py-2 rounded-lg glass-input text-sm min-h-24" value={decisionsDraft} onChange={(e) => setDecisionsDraft(e.target.value)} />
                  <label className="block text-xs text-slate-500">待办（格式：标题|负责人|截止日期）</label>
                  <textarea className="w-full px-3 py-2 rounded-lg glass-input text-sm min-h-24" value={todoDraft} onChange={(e) => setTodoDraft(e.target.value)} />
                  <button
                    className="h-10 px-5 rounded-lg bg-primary text-white text-sm font-bold hover:bg-primary/90 transition-colors"
                    onClick={() => void saveCurrent()}
                  >
                    {saving ? '保存中...' : '保存总结'}
                  </button>
                </div>
              )}

              {/* ── Transcript Tab ── */}
              {mode === 'transcript' && (
                <div className="glass-panel rounded-xl overflow-hidden flex flex-col relative min-h-[320px]">
                  <PanelGeneratingOverlay show={showContentOverlay} message={contentOverlayMessage} />
                  <div className="flex items-center justify-between px-4 py-3 border-b border-white/30">
                    <h4 className="text-slate-800 text-sm font-bold flex items-center gap-2">
                      <span className="w-1.5 h-1.5 rounded-full bg-primary" />
                      全程转录
                    </h4>
                    <div className="flex gap-2">
                      <button className="glass-button size-8 rounded-lg flex items-center justify-center">
                        <span className="material-symbols-outlined text-lg text-slate-500">search</span>
                      </button>
                      <button className="glass-button size-8 rounded-lg flex items-center justify-center">
                        <span className="material-symbols-outlined text-lg text-slate-500">more_horiz</span>
                      </button>
                    </div>
                  </div>
                  <div className="overflow-y-auto custom-scrollbar p-5 space-y-6 max-h-[calc(100vh-320px)]">
                    {!showContentOverlay && transcripts.length === 0 && <p className="text-sm text-slate-500">暂无转录内容</p>}
                    {!showContentOverlay &&
                      transcripts.map((item) => (
                      <div key={item.id} className="flex gap-6 group">
                        <div className="w-12 text-right shrink-0 pt-1">
                          <span className={`text-[11px] font-bold tabular-nums ${item.isHighlight ? 'text-indigo-500' : 'text-slate-400'}`}>
                            {item.timestamp || '--:--'}
                          </span>
                        </div>
                        <div className="flex-1 space-y-2">
                          <div className="flex items-center gap-2">
                            <span className="text-xs font-bold text-primary px-2 py-0.5 bg-primary/5 rounded-md">
                              {item.speaker || '发言人'}
                            </span>
                            {item.role && <span className="text-[10px] text-slate-400">{item.role}</span>}
                          </div>
                          <div
                            className={`text-slate-600 text-[15px] leading-relaxed bg-white/30 p-4 rounded-xl border transition-colors ${
                              item.isHighlight
                                ? 'border-indigo-200/50 bg-indigo-50/30 group-hover:bg-indigo-50/50'
                                : 'border-white/20 group-hover:bg-white/50'
                            }`}
                          >
                            {item.content}
                          </div>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>

            {/* ── Right: Q&A (col-7) ── */}
            <div className="lg:col-span-7 flex flex-col gap-4 min-h-[520px] h-[calc(100vh-240px)] lg:h-[calc(100vh-240px)] pb-36">
              <div className="flex items-center justify-between px-2">
                <h3 className="text-slate-800 text-base font-bold flex items-center gap-2">
                  <span className="w-1.5 h-1.5 rounded-full bg-primary" />
                  会议问答
                </h3>
                <span className="text-[10px] font-bold text-slate-400 bg-white/40 border border-white/60 px-2 py-0.5 rounded">
                  基于当前会议内容
                </span>
              </div>

              <div className="glass-panel mt-10 flex-1 rounded-xl overflow-hidden flex flex-col">
                {/* Messages */}
                <div className="flex-1 overflow-y-auto custom-scrollbar p-4 space-y-3">
                  {qaMessages.map((msg, idx) => (
                    <div key={`${msg.role}-${idx}`} className={msg.role === 'assistant' ? 'flex justify-start' : 'flex justify-end'}>
                      <div
                        className={
                          msg.role === 'assistant'
                            ? 'max-w-[90%] bg-white/45 border border-white/70 rounded-2xl rounded-tl-md px-4 py-3'
                            : 'max-w-[90%] bg-primary text-white rounded-2xl rounded-tr-md px-4 py-3'
                        }
                      >
                        {msg.role === 'assistant' && <p className="text-[12px] font-bold text-primary mb-1">会议助手</p>}
                        <p className={msg.role === 'assistant' ? 'text-sm leading-relaxed text-slate-600' : 'text-sm leading-relaxed'}>
                          {msg.text}
                        </p>
                      </div>
                    </div>
                  ))}
                  {qaLoading && (
                    <div className="flex justify-start">
                      <div className="max-w-[90%] bg-white/45 border border-white/70 rounded-2xl rounded-tl-md px-4 py-3">
                        <p className="text-[12px] font-bold text-primary mb-1">会议助手</p>
                        <p className="text-sm text-slate-400 animate-pulse">正在思考中...</p>
                      </div>
                    </div>
                  )}
                </div>

                {/* Input */}
                <div className="border-t border-white/40 p-3">
                  <div className="flex flex-wrap gap-2 mb-3">
                    {QA_QUICK_PROMPTS.map((q) => (
                      <button
                        key={q}
                        type="button"
                        className="text-xs px-3 py-1.5 rounded-full bg-white/50 border border-white/70 text-slate-600 hover:bg-white/80 hover:border-primary/30 transition-colors disabled:opacity-50"
                        disabled={qaLoading}
                        onClick={() => void handleAskQuestion(q)}
                      >
                        {q.length > 22 ? `${q.slice(0, 22)}…` : q}
                      </button>
                    ))}
                  </div>
                  <div className="flex items-end gap-2">
                    <textarea
                      rows={2}
                      value={qaInput}
                      onChange={(e) => setQaInput(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' && !e.shiftKey) {
                          e.preventDefault()
                          void handleAskQuestion(qaInput)
                        }
                      }}
                      className="glass-input flex-1 resize-none rounded-xl border-white/60 text-sm text-slate-700 placeholder:text-slate-400 focus:ring-primary/40 px-3 py-2"
                      placeholder="输入你的问题，例如：本次会议有哪些待办事项？"
                      disabled={qaLoading}
                    />
                    <button
                      className="h-10 px-4 rounded-xl bg-primary text-white text-sm font-semibold hover:bg-primary/90 transition-colors disabled:opacity-50"
                      disabled={qaLoading}
                      onClick={() => void handleAskQuestion(qaInput)}
                    >
                      {qaLoading ? '...' : '发送'}
                    </button>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </main>

        {/* ── Bottom Audio Player Bar ── */}
        {meetingAudioUrl && (
          <div className="fixed bottom-12 sm:bottom-0 left-0 right-0 p-2 sm:p-6 z-50 pointer-events-none">
            <div className="max-w-4xl mx-auto pointer-events-auto">
              <div className="glass-panel rounded-2xl px-3 sm:px-8 py-3 sm:py-4 flex items-center gap-3 sm:gap-8 shadow-2xl border-white/50">
                <div className="flex items-center gap-1 sm:gap-4 shrink-0">
                  <button aria-label="后退十秒" className="text-slate-500 hover:text-primary transition-colors" onClick={() => seekBy(-10)}>
                    <span className="material-symbols-outlined text-2xl">replay_10</span>
                  </button>
                  <button
                    className="btn-shimmer size-12 rounded-full bg-primary text-white flex items-center justify-center hover:scale-105 active:scale-95 transition-all shadow-lg shadow-primary/30"
                    aria-label={audioPlaying ? '暂停录音' : '播放录音'}
                    onClick={togglePlay}
                  >
                    <span className="material-symbols-outlined text-3xl fill-1">{audioPlaying ? 'pause' : 'play_arrow'}</span>
                  </button>
                  <button aria-label="前进十秒" className="text-slate-500 hover:text-primary transition-colors" onClick={() => seekBy(10)}>
                    <span className="material-symbols-outlined text-2xl">forward_10</span>
                  </button>
                </div>

                <div className="min-w-0 flex-1 flex flex-col gap-1.5">
                  <div className="flex justify-between items-center text-[10px] font-bold text-slate-400 tabular-nums">
                    <span>{formatAudioTime(audioCurrentTime)}</span>
                    <span className="text-slate-800 hidden md:inline truncate px-2">{meetingTitle}</span>
                    <span>{formatAudioTime(audioDuration || meetingAudioDurationSec)}</span>
                  </div>
                  <div
                    ref={progressBarRef}
                    className="relative h-2 w-full bg-slate-200/50 rounded-full overflow-visible cursor-pointer select-none touch-none"
                    onPointerDown={handleProgressPointerDown}
                    onPointerMove={handleProgressPointerMove}
                    onPointerUp={endProgressSeek}
                    onPointerCancel={endProgressSeek}
                  >
                    <div
                      className="absolute top-0 left-0 h-full bg-primary rounded-full shadow-[0_0_8px_rgba(79,70,229,0.5)] pointer-events-none"
                      style={{ width: `${progressRatio * 100}%` }}
                    />
                    <div
                      className="absolute top-1/2 -translate-y-1/2 size-3 rounded-full bg-primary shadow-md pointer-events-none"
                      style={{ left: `calc(${progressRatio * 100}% - 6px)` }}
                    />
                  </div>
                </div>

                <div className="flex items-center gap-6 shrink-0">
                  <div className="hidden md:flex items-center gap-2">
                    <span className="material-symbols-outlined text-slate-400 text-xl">volume_up</span>
                    <div
                      className="w-16 h-1 bg-slate-200/50 rounded-full cursor-pointer relative"
                      onClick={(e) => {
                        const rect = e.currentTarget.getBoundingClientRect()
                        const v = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width))
                        changeVolume(v)
                      }}
                    >
                      <div className="h-full bg-slate-500 rounded-full" style={{ width: `${audioVolume * 100}%` }} />
                    </div>
                  </div>
                  <div className="hidden md:block h-8 w-px bg-slate-300/30" />
                  <div className="relative">
                    <button
                      className="flex items-center gap-1 glass-button px-2 py-1 rounded-lg text-[10px] font-bold text-slate-600 cursor-pointer hover:bg-white/50"
                      onClick={() => setShowSpeedMenu(!showSpeedMenu)}
                    >
                      <span>{audioPlaybackRate}x</span>
                      <span className="material-symbols-outlined text-sm">expand_more</span>
                    </button>
                    {showSpeedMenu && (
                      <div className="absolute bottom-full right-0 mb-2 w-20 py-2 rounded-xl glass-dropdown z-50">
                        {[2.0, 1.5, 1.0, 0.5].map((rate) => (
                          <div
                            key={rate}
                            className={`px-3 py-1.5 hover:bg-white/60 hover:text-primary transition-colors cursor-pointer text-center text-[10px] font-bold ${audioPlaybackRate === rate ? 'text-primary bg-primary/5' : 'text-slate-600'}`}
                            onClick={() => changePlaybackRate(rate)}
                          >
                            {rate}x
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                </div>
              </div>
            </div>
          </div>
        )}
      </div>

      {/* Hidden audio element */}
      {meetingAudioUrl && (
        <audio ref={audioRef} src={meetingAudioUrl} preload="metadata" className="hidden" />
      )}

      {/* ── Export Modal ── */}
      {showExport && (
        <div className="fixed inset-0 z-[70] flex items-center justify-center">
          <div className="absolute inset-0 bg-slate-900/35 backdrop-blur-sm" onClick={() => setShowExport(false)} />
          <div className="relative glass-panel w-full max-w-4xl rounded-2xl p-6 md:p-7 border-white/60 mx-4">
            <div className="flex items-center justify-between gap-3 mb-5">
              <div>
                <h3 className="text-slate-800 text-xl font-bold">导出纪要</h3>
                <p className="text-[12px] text-slate-500 mt-1">请选择导出形式</p>
              </div>
              <button
                className="glass-button size-9 rounded-lg flex items-center justify-center text-slate-500 hover:text-primary transition-colors"
                onClick={() => setShowExport(false)}
              >
                <span className="material-symbols-outlined text-lg">close</span>
              </button>
            </div>
            <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
              {([
                { title: '全程撰写', desc: '完整会议文本', fmt: '.docx', icon: 'article', type: 'fullText' as const },
                { title: 'Word', desc: '文档格式导出', fmt: '.docx', icon: 'description', type: 'word' as const },
                { title: '摘要&图', desc: '摘要和图示', fmt: '.png', icon: 'insert_chart', type: 'summaryDiagram' as const },
                { title: '脑图', desc: 'XMind 脑图', fmt: '.xmind', icon: 'account_tree', type: 'mindMap' as const },
              ]).map((item) => (
                <div
                  key={item.title}
                  className={`glass-button rounded-xl p-4 text-left border border-white/60 ${exportingType === item.type ? 'ring-2 ring-primary/30' : ''}`}
                >
                  <span className="material-symbols-outlined text-primary text-xl mb-2 block">{item.icon}</span>
                  <div className="text-sm font-bold text-slate-800">{item.title}</div>
                  <div className="text-[11px] text-slate-500 mt-1">{item.desc}</div>
                  <div className="text-[10px] text-slate-400 mt-0.5">格式：{item.fmt}</div>
                  <div className="flex items-center gap-2 mt-3">
                    <button
                      className="flex-1 h-8 rounded-lg text-[12px] font-bold text-slate-600 border border-slate-200/60 hover:border-primary/30 hover:text-primary transition-colors flex items-center justify-center gap-1"
                      onClick={() => setPreviewType(item.type)}
                    >
                      <span className="material-symbols-outlined text-sm">preview</span>
                      预览
                    </button>
                    <button
                      className="flex-1 h-8 rounded-lg bg-primary text-white text-[12px] font-bold hover:bg-primary/90 transition-colors flex items-center justify-center gap-1 disabled:opacity-50"
                      onClick={() => void handleExport(item.type)}
                      disabled={Boolean(exportingType)}
                    >
                      <span className="material-symbols-outlined text-sm">download</span>
                      {exportingType === item.type ? '...' : '导出'}
                    </button>
                  </div>
                </div>
              ))}
            </div>
            <div className="flex justify-end mt-6">
              <button className="glass-button h-10 px-5 rounded-lg text-slate-600 text-sm font-medium" onClick={() => setShowExport(false)}>
                取消
              </button>
            </div>
          </div>
        </div>
      )}

      {/* ── Export Preview Modal ── */}
      {previewType && (
        <ExportPreviewModal
          type={previewType}
          data={buildExportData()}
          exporting={Boolean(exportingType)}
          onExport={() => void handleExport(previewType)}
          onClose={() => setPreviewType(null)}
        />
      )}

      {/* ── Todo Push Modal ── */}
      {showTodoPush && (
        <div className="fixed inset-0 z-[72] flex items-center justify-center">
          <div className="absolute inset-0 bg-slate-900/35 backdrop-blur-sm" onClick={() => setShowTodoPush(false)} />
          <div className="relative glass-panel w-full max-w-5xl rounded-2xl p-6 md:p-7 border-white/60 mx-4 max-h-[calc(100vh-48px)] overflow-y-auto custom-scrollbar">
            <div className="flex items-start justify-between gap-4 mb-5">
              <div>
                <div className="flex items-center gap-2 mb-2">
                  <span className="material-symbols-outlined text-primary text-xl">outbox</span>
                  <h3 className="text-slate-800 text-xl font-bold">转为企业微信待办</h3>
                </div>
                <p className="text-[12px] leading-relaxed text-slate-500 max-w-2xl">
                  简化实现：系统不内建待办管理模块，仅将会议纪要中识别出的待办事项整理后，通过 API 推送到企业微信。
                </p>
              </div>
              <div className="flex items-center gap-3 shrink-0">
                <div className="text-[11px] font-bold text-primary bg-primary/[0.08] border border-primary/[0.15] px-3 py-1.5 rounded-full">
                  已选 {selectedTodos.filter(Boolean).length} / {currentTodos.length}
                </div>
                <button
                  className="glass-button size-9 rounded-lg flex items-center justify-center text-slate-500 hover:text-primary transition-colors"
                  onClick={() => setShowTodoPush(false)}
                >
                  <span className="material-symbols-outlined text-lg">close</span>
                </button>
              </div>
            </div>

            <div className="grid grid-cols-1 xl:grid-cols-[1.15fr_0.85fr] gap-4">
              {/* Left: Todo items */}
              <div className="space-y-3">
                <div className="flex items-center justify-between">
                  <span className="text-[10px] font-bold text-slate-400 uppercase tracking-widest">待推送事项</span>
                  <button
                    className="text-[11px] font-semibold text-primary hover:text-primary/80 transition-colors"
                    onClick={() => {
                      const allSelected = selectedTodos.every(Boolean)
                      setSelectedTodos(currentTodos.map(() => !allSelected))
                    }}
                  >
                    {selectedTodos.every(Boolean) ? '取消全选' : '全选'}
                  </button>
                </div>
                {currentTodos.map((item, idx) => (
                  <label key={`${item.title}-${idx}`} className="glass-card rounded-xl p-4 flex items-start gap-3 cursor-pointer border border-white/20 block">
                    <input
                      type="checkbox"
                      className="mt-1 rounded border-white/50"
                      checked={Boolean(selectedTodos[idx])}
                      onChange={(e) => {
                        setSelectedTodos((old) => {
                          const next = [...old]
                          next[idx] = e.target.checked
                          return next
                        })
                      }}
                    />
                    <div className="flex-1 min-w-0">
                      <div className="flex items-center justify-between gap-3">
                        <p className="text-sm font-bold text-slate-800">{item.title}</p>
                        <span
                          className={`text-[10px] font-bold px-2 py-1 rounded-full ${
                            item.owner && item.deadline
                              ? 'text-emerald-600 bg-emerald-500/10 border border-emerald-200/60'
                              : 'text-amber-600 bg-amber-500/10 border border-amber-200/60'
                          }`}
                        >
                          {item.owner && item.deadline ? '信息完整' : '待确认'}
                        </span>
                      </div>
                      <p className="text-[12px] text-slate-500 mt-1">来源：AI 总结待办事项</p>
                      <div className="mt-3 grid grid-cols-1 sm:grid-cols-2 gap-2">
                        <input
                          className="glass-input rounded-lg px-3 py-2 text-sm"
                          defaultValue={item.owner || ''}
                          placeholder="负责人"
                          onClick={(e) => e.stopPropagation()}
                        />
                        <input
                          className="glass-input rounded-lg px-3 py-2 text-sm"
                          defaultValue={item.deadline || ''}
                          placeholder="截止时间"
                          onClick={(e) => e.stopPropagation()}
                        />
                      </div>
                    </div>
                  </label>
                ))}
              </div>

              {/* Right: Push config */}
              <div className="space-y-3">
                <div className="rounded-xl border border-white/25 bg-white/10 p-4 space-y-4 backdrop-blur-xl">
                  <div>
                    <span className="text-[10px] font-bold text-slate-400 uppercase tracking-widest block mb-2">推送配置</span>
                    <div className="space-y-2">
                      <div className="flex items-center justify-between rounded-lg bg-white/[0.12] border border-white/20 px-3 py-2">
                        <span className="text-sm text-slate-600">目标系统</span>
                        <span className="text-sm font-bold text-slate-800">企业微信待办 API</span>
                      </div>
                      <div className="flex items-center justify-between rounded-lg bg-white/[0.12] border border-white/20 px-3 py-2">
                        <span className="text-sm text-slate-600">推送方式</span>
                        <span className="text-sm font-bold text-slate-800">逐条创建待办</span>
                      </div>
                      <div className="flex items-center justify-between rounded-lg bg-white/[0.12] border border-white/20 px-3 py-2">
                        <span className="text-sm text-slate-600">内部存储</span>
                        <span className="text-sm font-bold text-rose-600">不保留待办模块</span>
                      </div>
                    </div>
                  </div>
                  <div>
                    <span className="text-[10px] font-bold text-slate-400 uppercase tracking-widest block mb-2">接口映射</span>
                    <div className="space-y-2 text-[12px] text-slate-600 leading-relaxed">
                      <div className="rounded-lg bg-white/[0.12] border border-white/20 px-3 py-2">标题：待办事项标题</div>
                      <div className="rounded-lg bg-white/[0.12] border border-white/20 px-3 py-2">负责人：会议纪要识别负责人</div>
                      <div className="rounded-lg bg-white/[0.12] border border-white/20 px-3 py-2">描述：会议主题 + 纪要链接 + 来源片段</div>
                    </div>
                  </div>
                  <button
                    className="w-full h-11 rounded-xl bg-primary text-white text-sm font-bold hover:bg-primary/90 transition-colors shadow-lg shadow-primary/20"
                    onClick={() => void pushTodos()}
                  >
                    推送到企业微信
                  </button>
                </div>
                {todoPushResult && (
                  <div className="rounded-xl border border-emerald-200/70 bg-emerald-500/10 px-4 py-3 text-[12px] leading-relaxed text-emerald-700">
                    {todoPushResult}
                  </div>
                )}
              </div>
            </div>
          </div>
        </div>
      )}

      {/* ── Channel Config Modal ── */}
      {showChannelConfig && (
        <div className="fixed inset-0 z-[74] flex items-center justify-center">
          <div className="absolute inset-0 bg-slate-900/35 backdrop-blur-sm" onClick={() => setShowChannelConfig(false)} />
          <div className="relative glass-panel w-full max-w-4xl rounded-2xl p-6 md:p-7 border-white/60 mx-4 max-h-[calc(100vh-48px)] overflow-y-auto custom-scrollbar">
            <div className="flex items-start justify-between gap-4 mb-5">
              <div>
                <div className="flex items-center gap-2 mb-2">
                  <span className="material-symbols-outlined text-primary text-xl">hub</span>
                  <h3 className="text-slate-800 text-xl font-bold">渠道管理</h3>
                </div>
                <p className="text-[12px] leading-relaxed text-slate-500 max-w-2xl">
                  配置消息渠道的应用凭证，用于会议待办推送与通知能力。敏感字段默认不回显明文。
                </p>
              </div>
              <button
                className="glass-button size-9 rounded-lg flex items-center justify-center text-slate-500 hover:text-primary transition-colors shrink-0"
                onClick={() => setShowChannelConfig(false)}
              >
                <span className="material-symbols-outlined text-lg">close</span>
              </button>
            </div>

            {/* Channel Tabs */}
            <div className="glass-card rounded-xl p-2 border border-white/55 mb-4 inline-flex items-center gap-2">
              <button
                className={`px-4 py-2 rounded-lg text-xs font-extrabold ${channelTab === 'wechat' ? 'bg-primary text-white shadow shadow-primary/20' : 'text-slate-500 hover:text-primary transition-colors'}`}
                onClick={() => setChannelTab('wechat')}
              >
                企业微信
              </button>
              <button
                className={`px-4 py-2 rounded-lg text-xs font-extrabold ${channelTab === 'dingtalk' ? 'bg-primary text-white shadow shadow-primary/20' : 'text-slate-500 hover:text-primary transition-colors'}`}
                onClick={() => setChannelTab('dingtalk')}
              >
                钉钉
              </button>
            </div>

            {/* Wechat Panel */}
            {channelTab === 'wechat' && (
              <section className="space-y-4">
                <div className="glass-card rounded-xl p-5 border border-white/55">
                  <div className="flex items-center justify-between gap-3 mb-4">
                    <div>
                      <div className="text-sm font-bold text-slate-800">企业微信渠道配置</div>
                      <div className="text-[12px] text-slate-500 mt-1">用于推送会议待办、纪要通知与审批提醒</div>
                    </div>
                    <span className="text-[10px] font-bold text-emerald-700 bg-emerald-500/10 border border-emerald-200/70 px-2.5 py-1 rounded-full">建议启用</span>
                  </div>
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                    <div>
                      <label className="text-[12px] font-bold text-slate-700 block mb-2">企业微信 AppKey</label>
                      <input
                        type="text"
                        placeholder="例如：wxwork_app_key_xxx"
                        className="w-full h-11 px-3 rounded-lg border border-white/60 bg-white/30 text-sm text-slate-700 placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-primary/20"
                        value={channelForm.wechat.appKey}
                        onChange={(e) => setChannelForm((old) => ({ ...old, wechat: { ...old.wechat, appKey: e.target.value } }))}
                      />
                    </div>
                    <div>
                      <label className="text-[12px] font-bold text-slate-700 block mb-2">企业微信 Secret</label>
                      <input
                        type="password"
                        placeholder="请输入 Secret"
                        className="w-full h-11 px-3 rounded-lg border border-white/60 bg-white/30 text-sm text-slate-700 placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-primary/20"
                        value={channelForm.wechat.appSecret}
                        onChange={(e) => setChannelForm((old) => ({ ...old, wechat: { ...old.wechat, appSecret: e.target.value } }))}
                      />
                    </div>
                  </div>
                  <div className="mt-4 grid grid-cols-1 md:grid-cols-[1fr_auto] gap-3">
                    <div className="rounded-lg border border-white/60 bg-white/20 px-3 py-2 text-[12px] text-slate-600">
                      回调地址：<span className="font-mono text-[11px]">/api/channel/wecom/callback</span>
                    </div>
                    <button
                      className="h-10 px-4 rounded-lg glass-button text-[12px] font-bold text-slate-700"
                      onClick={() => void testChannel('wechat')}
                    >
                      测试连接
                    </button>
                  </div>
                  {channelForm.wechat.testedText && (
                    <div className="mt-3 rounded-lg border border-emerald-200/70 bg-emerald-500/10 px-3 py-2 text-[12px] text-emerald-700">
                      {channelForm.wechat.testedText}
                    </div>
                  )}
                </div>
              </section>
            )}

            {/* DingTalk Panel */}
            {channelTab === 'dingtalk' && (
              <section className="space-y-4">
                <div className="glass-card rounded-xl p-5 border border-white/55">
                  <div className="flex items-center justify-between gap-3 mb-4">
                    <div>
                      <div className="text-sm font-bold text-slate-800">钉钉渠道配置</div>
                      <div className="text-[12px] text-slate-500 mt-1">用于推送待办、消息通知与流程提醒</div>
                    </div>
                    <span className="text-[10px] font-bold text-amber-700 bg-amber-500/10 border border-amber-200/70 px-2.5 py-1 rounded-full">按需启用</span>
                  </div>
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                    <div>
                      <label className="text-[12px] font-bold text-slate-700 block mb-2">钉钉 AppKey</label>
                      <input
                        type="text"
                        placeholder="例如：ding_app_key_xxx"
                        className="w-full h-11 px-3 rounded-lg border border-white/60 bg-white/30 text-sm text-slate-700 placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-primary/20"
                        value={channelForm.dingtalk.appKey}
                        onChange={(e) => setChannelForm((old) => ({ ...old, dingtalk: { ...old.dingtalk, appKey: e.target.value } }))}
                      />
                    </div>
                    <div>
                      <label className="text-[12px] font-bold text-slate-700 block mb-2">钉钉 Secret</label>
                      <input
                        type="password"
                        placeholder="请输入 Secret"
                        className="w-full h-11 px-3 rounded-lg border border-white/60 bg-white/30 text-sm text-slate-700 placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-primary/20"
                        value={channelForm.dingtalk.appSecret}
                        onChange={(e) => setChannelForm((old) => ({ ...old, dingtalk: { ...old.dingtalk, appSecret: e.target.value } }))}
                      />
                    </div>
                  </div>
                  <div className="mt-4 grid grid-cols-1 md:grid-cols-[1fr_auto] gap-3">
                    <div className="rounded-lg border border-white/60 bg-white/20 px-3 py-2 text-[12px] text-slate-600">
                      回调地址：<span className="font-mono text-[11px]">/api/channel/dingtalk/callback</span>
                    </div>
                    <button
                      className="h-10 px-4 rounded-lg glass-button text-[12px] font-bold text-slate-700"
                      onClick={() => void testChannel('dingtalk')}
                    >
                      测试连接
                    </button>
                  </div>
                  {channelForm.dingtalk.testedText && (
                    <div className="mt-3 rounded-lg border border-emerald-200/70 bg-emerald-500/10 px-3 py-2 text-[12px] text-emerald-700">
                      {channelForm.dingtalk.testedText}
                    </div>
                  )}
                </div>
              </section>
            )}

            {channelSaveText && (
              <div className="mt-4 rounded-xl border border-emerald-200/70 bg-emerald-500/10 px-4 py-3 text-[12px] leading-relaxed text-emerald-700">
                {channelSaveText}
              </div>
            )}

            <div className="flex justify-end gap-3 mt-6">
              <button
                className="glass-button h-10 px-5 rounded-lg text-slate-600 text-sm font-medium"
                onClick={() => setShowChannelConfig(false)}
              >
                取消
              </button>
              <button
                className="h-10 px-5 rounded-lg bg-primary text-white text-sm font-bold hover:bg-primary/90 transition-colors shadow-lg shadow-primary/20"
                onClick={() => void saveChannel(channelTab)}
              >
                保存配置
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
