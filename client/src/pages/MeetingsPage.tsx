import { hasFinishedRecording } from '../utils/recognition'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { meetingApi, summaryApi, type Meeting, type SummaryPayload } from '../services/api'
import SummaryTemplateManager from '../components/SummaryTemplateManager'

function getVerifiedMeetings(): Set<string> {
  try {
    const raw = sessionStorage.getItem('verified_meetings')
    return raw ? new Set(JSON.parse(raw) as string[]) : new Set()
  } catch {
    return new Set()
  }
}

function markMeetingVerified(meetingId: string) {
  const set = getVerifiedMeetings()
  set.add(meetingId)
  sessionStorage.setItem('verified_meetings', JSON.stringify([...set]))
}

type MeetingStatus = 'RECORDING' | 'INTERRUPTED' | 'FAILED' | 'PROCESSING' | 'QUEUED' | 'TRANSCRIBING' | 'COMPLETED'

interface MeetingCard {
  readOnly: boolean
  id: string
  title: string
  status: MeetingStatus
  href: string
  source: '实时语音会议' | '上传音视频'
  date: string
  createdText: string
  durationText: string
  durationSec: number
  speakerCount: number
  speakerCountText: string
  speakers: string[]
  locked: boolean
  keywords: string[]
  errorMessage?: string
}

const STATUS_MAP: Record<MeetingStatus, { dot: string; text: string; color: string; pulse: boolean }> = {
  RECORDING: { dot: 'bg-emerald-500', text: '录音中', color: 'text-emerald-700', pulse: true },
  INTERRUPTED: { dot: 'bg-rose-500', text: '已中断', color: 'text-rose-600', pulse: true },
  FAILED: { dot: 'bg-rose-500', text: '失败', color: 'text-rose-600', pulse: false },
  PROCESSING: { dot: 'bg-indigo-500', text: '处理中', color: 'text-indigo-600', pulse: true },
  QUEUED: { dot: 'bg-sky-500', text: '排队中', color: 'text-sky-600', pulse: true },
  TRANSCRIBING: { dot: 'bg-amber-500', text: '转写中', color: 'text-amber-600', pulse: true },
  COMPLETED: { dot: 'bg-emerald-500', text: '已完成', color: 'text-emerald-600', pulse: false },
}

const KEYWORD_DICT = [
  '战略', '规划', '预算', '进度', '运营', '安全', '适配', '汇报', '评估',
  '分析', '复盘', '效能', '客户', '信创', '国产化', '数据', '技术', '产品',
  '供应链', '营销', '合规', '审计', '风险', '交付', '测试', '发布', '优化',
  '培训', '协调', '验收', '迭代', '架构', '设计', '需求', '排期', '招聘',
  '绩效', '成本', '市场', '竞品', '用户', '研发', '运维', '部署', '安防',
  '采购', '质量', '流程', '标准', '品牌', '渠道', '转型', '升级', '方案',
  '讨论', '决策', '总结', '报告', '计划', '目标', '指标', '里程碑',
]

function extractTitleKeywords(title: string): string[] {
  const found = KEYWORD_DICT.filter((w) => title.includes(w))
  if (found.length >= 2) return found.slice(0, 2)
  if (found.length === 1) return found
  const chinese = title.replace(/[^\u4e00-\u9fff]/g, '')
  if (chinese.length >= 4) return [chinese.slice(0, 2), chinese.slice(2, 4)]
  if (chinese.length >= 2) return [chinese.slice(0, 2)]
  return ['会议']
}

function relativeTime(dateStr: string | null | undefined): string {
  if (!dateStr) return '--'
  const now = Date.now()
  const ts = new Date(dateStr).getTime()
  if (Number.isNaN(ts)) return dateStr.slice(0, 10)
  const diffMs = now - ts
  const diffMin = Math.floor(diffMs / 60000)
  const diffHr = Math.floor(diffMs / 3600000)
  const diffDay = Math.floor(diffMs / 86400000)
  if (diffMin < 1) return '刚刚'
  if (diffMin < 60) return `${diffMin}分钟前`
  if (diffHr < 24) return `${diffHr}小时前`
  if (diffDay === 1) return '昨天'
  if (diffDay < 30) return `${diffDay}天前`
  return dateStr.slice(0, 10)
}

function computeDurationSec(row: Meeting): number {
  if (row.audioDurationSec && row.audioDurationSec > 0) return row.audioDurationSec
  if (row.startedAt && row.endedAt) {
    const diff = new Date(row.endedAt).getTime() - new Date(row.startedAt).getTime()
    if (diff > 0) return Math.floor(diff / 1000)
  }
  return 0
}

function formatDuration(sec: number): string {
  if (!sec || sec <= 0) return '--'
  const hours = Math.floor(sec / 3600)
  const minutes = Math.floor((sec % 3600) / 60)
  const secs = sec % 60
  if (hours > 0) return `${hours}小时${minutes > 0 ? `${minutes}分` : ''}`
  if (minutes > 0) return `${minutes}分钟`
  return `${secs}秒`
}

function mapMeetingToCard(row: Meeting): MeetingCard {
  const statusMap: Record<string, MeetingStatus> = {
    RECORDING: 'RECORDING',
    INTERRUPTED: 'INTERRUPTED',
    FAILED: 'FAILED',
    CREATED: 'PROCESSING',
    UPLOADED: 'PROCESSING',
    QUEUED: 'QUEUED',
    PAUSED: 'INTERRUPTED',
    PROCESSING: 'PROCESSING',
    TRANSCRIBING: 'TRANSCRIBING',
    COMPLETED: 'COMPLETED',
  }
  const status = statusMap[row.status] || 'PROCESSING'
  const hrefMap: Record<MeetingStatus, string> = {
    RECORDING: '/transcript',
    INTERRUPTED: '/summary',
    FAILED: '/summary',
    PROCESSING: '/summary',
    QUEUED: '/summary',
    TRANSCRIBING: '/summary',
    COMPLETED: '/summary',
  }
  const speakerNames = row.speakerNames || []
  const speakerCount = row.speakerCount ?? speakerNames.length
  const durationSec = computeDurationSec(row)

  return {
    id: row.id,
    readOnly: row.isOwner === false,
    title: row.title,
    status,
    href: `${hasFinishedRecording(row) ? hrefMap[status] : '/transcript'}?meetingId=${encodeURIComponent(row.id)}`,
    source: row.sourceType === 'REALTIME' ? '实时语音会议' : '上传音视频',
    date: (row.createdAt || '').slice(0, 10) || '--',
    createdText: relativeTime(row.createdAt),
    durationText: formatDuration(durationSec),
    durationSec,
    speakerCount,
    speakerCountText: speakerCount > 0 ? `${speakerCount}人` : `${row.transcriptCount ?? 0}条转录`,
    speakers: speakerNames.length > 0 ? speakerNames : [],
    locked: Boolean(row.isEncrypted && row.hasPassword),
    keywords: extractTitleKeywords(row.title),
    errorMessage: row.errorMessage || undefined,
  }
}

const PAGE_SIZE = 12

export default function MeetingsPage() {
  const navigate = useNavigate()
  const [keyword, setKeyword] = useState('')
  const [debouncedKeyword, setDebouncedKeyword] = useState('')
  const [date, setDate] = useState('')
  const [source, setSource] = useState('全部来源')
  const [meetings, setMeetings] = useState<MeetingCard[]>([])
  const [total, setTotal] = useState(0)
  const [page, setPage] = useState(1)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [showSummaryTemplateManager, setShowSummaryTemplateManager] = useState(false)
  const debounceRef = useRef<ReturnType<typeof setTimeout> | null>(null)

  const [hoverSummaries, setHoverSummaries] = useState<Record<string, string>>({})
  const fetchingRef = useRef<Set<string>>(new Set())

  const [passwordModal, setPasswordModal] = useState<{
    meetingId: string
    title: string
    href: string
  } | null>(null)
  const [passwordInput, setPasswordInput] = useState('')
  const [passwordError, setPasswordError] = useState('')
  const [passwordChecking, setPasswordChecking] = useState(false)

  const totalPages = useMemo(() => Math.max(1, Math.ceil(total / PAGE_SIZE)), [total])

  const pageNumbers = useMemo(() => {
    const pages: number[] = []
    const maxShow = 5
    let start = Math.max(1, page - Math.floor(maxShow / 2))
    const end = Math.min(totalPages, start + maxShow - 1)
    start = Math.max(1, end - maxShow + 1)
    for (let i = start; i <= end; i++) pages.push(i)
    return pages
  }, [page, totalPages])

  useEffect(() => {
    if (debounceRef.current) clearTimeout(debounceRef.current)
    debounceRef.current = setTimeout(() => {
      setDebouncedKeyword(keyword)
      setPage(1)
    }, 350)
    return () => {
      if (debounceRef.current) clearTimeout(debounceRef.current)
    }
  }, [keyword])

  useEffect(() => {
    setPage(1)
  }, [date, source])

  const fetchMeetings = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      const resp = await meetingApi.list({
        keyword: debouncedKeyword || undefined,
        date: date || undefined,
        sourceType: source === '全部来源' ? undefined : source === '实时语音会议' ? 'REALTIME' : 'UPLOAD',
        page,
        pageSize: PAGE_SIZE,
      })
      setMeetings(resp.items.map(mapMeetingToCard))
      setTotal(resp.total)
    } catch (err: unknown) {
      const message = (err as { response?: { data?: { error?: string } } })?.response?.data?.error || '加载会议失败'
      setError(message)
    } finally {
      setLoading(false)
    }
  }, [debouncedKeyword, date, source, page])

  useEffect(() => {
    void fetchMeetings()
  }, [fetchMeetings])

  useEffect(() => {
    const queuedNotice = sessionStorage.getItem('meeting_queue_notice')
    if (queuedNotice) {
      setNotice(queuedNotice)
      sessionStorage.removeItem('meeting_queue_notice')
    }
  }, [])

  function buildSummaryText(s: SummaryPayload): string {
    const parts: string[] = []
    if (s.conclusions?.length) parts.push(s.conclusions.join('；'))
    if (s.decisions?.length) parts.push(s.decisions.join('；'))
    if (s.todos?.length) {
      parts.push('待办：' + s.todos.map((t) => t.title).join('、'))
    }
    return parts.join('。') || '暂无摘要内容，请先生成会议总结。'
  }

  function handleCardMouseEnter(meetingId: string, locked: boolean) {
    if (locked && !getVerifiedMeetings().has(meetingId)) return
    if (hoverSummaries[meetingId] !== undefined || fetchingRef.current.has(meetingId)) return
    fetchingRef.current.add(meetingId)
    summaryApi
      .getSummary(meetingId, 'all')
      .then((data) => {
        setHoverSummaries((prev) => ({ ...prev, [meetingId]: buildSummaryText(data) }))
      })
      .catch(() => {
        setHoverSummaries((prev) => ({ ...prev, [meetingId]: '暂无摘要内容，请查看会议详情。' }))
      })
  }

  function requirePassword(meeting: MeetingCard): boolean {
    if (!meeting.locked || getVerifiedMeetings().has(meeting.id)) return false
    setPasswordModal({
      meetingId: meeting.id,
      title: meeting.title,
      href: meeting.href,
    })
    setPasswordInput('')
    setPasswordError('')
    return true
  }

  async function handlePasswordSubmit() {
    if (!passwordModal || !passwordInput.trim()) {
      setPasswordError('请输入密码')
      return
    }
    setPasswordChecking(true)
    setPasswordError('')
    try {
      const result = await meetingApi.verifyPassword(passwordModal.meetingId, passwordInput.trim())
      if (result.ok) {
        markMeetingVerified(passwordModal.meetingId)
        const { href } = passwordModal
        setPasswordModal(null)
        navigate(href)
      } else {
        setPasswordError(result.message || '密码错误')
      }
    } catch (err: unknown) {
      const message = (err as { response?: { data?: { message?: string } } })?.response?.data?.message || '验证失败，请重试'
      setPasswordError(message)
    } finally {
      setPasswordChecking(false)
    }
  }

  useEffect(() => {
    function handleEsc(e: KeyboardEvent) {
      if (e.key === 'Escape') {
        setPasswordModal(null)
      }
    }
    document.addEventListener('keydown', handleEsc)
    return () => document.removeEventListener('keydown', handleEsc)
  }, [])

  const displayStart = Math.min((page - 1) * PAGE_SIZE + 1, total)
  const displayEnd = Math.min(page * PAGE_SIZE, total)

  return (
    <div className="min-h-screen font-display text-slate-800">
      <div className="bg-orb w-[480px] h-[480px] bg-violet-300 top-[-120px] right-[-120px]" style={{ opacity: 0.55 }} />
      <div className="bg-orb w-[560px] h-[560px] bg-cyan-200 bottom-[-150px] left-[-150px]" style={{ opacity: 0.5 }} />

      <header className="flex items-center justify-between px-8 h-16 glass-panel sticky top-0 z-50 border-b-0 relative">
        <div className="flex items-center gap-3">
          <div className="size-8 bg-primary rounded-lg flex items-center justify-center shadow-lg shadow-primary/20">
            <span className="material-symbols-outlined text-white text-xl">blur_on</span>
          </div>
          <h2 className="text-slate-800 text-lg font-bold tracking-tight">智能会议助手</h2>
        </div>
        <nav className="hidden md:flex items-center gap-8 absolute left-1/2 -translate-x-1/2">
          <Link className="text-slate-600 text-sm font-medium hover:text-primary transition-colors" to="/">
            首页
          </Link>
          <Link className="text-primary text-sm font-semibold relative after:content-[''] after:absolute after:-bottom-2 after:left-0 after:w-full after:h-0.5 after:bg-primary after:rounded-full" to="/meetings">
            会议列表
          </Link>
        </nav>
        <div className="flex items-center gap-5">
          <div className="relative group">
            <button className="glass-button size-9 rounded-full flex items-center justify-center" type="button">
              <span className="material-symbols-outlined text-[20px] text-slate-600">settings</span>
            </button>
            <div className="absolute right-0 top-full mt-2 w-44 py-2 rounded-xl glass-dropdown opacity-0 invisible group-hover:opacity-100 group-hover:visible group-focus-within:opacity-100 group-focus-within:visible transition-all duration-200 z-50">
              <Link
                to="/voiceprint"
                className="flex items-center gap-2 px-4 py-2.5 text-sm text-slate-600 hover:text-primary hover:bg-white/40 transition-colors"
              >
                <span className="material-symbols-outlined text-base">record_voice_over</span>
                声纹管理
              </Link>
              <Link
                to="/summary?openChannelConfig=1"
                className="flex items-center gap-2 px-4 py-2.5 text-sm text-slate-600 hover:text-primary hover:bg-white/40 transition-colors"
              >
                <span className="material-symbols-outlined text-base">hub</span>
                渠道管理
              </Link>
              <button
                type="button"
                onClick={() => setShowSummaryTemplateManager(true)}
                className="w-full flex items-center gap-2 px-4 py-2.5 text-sm text-left text-slate-600 hover:text-primary hover:bg-white/40 transition-colors"
              >
                <span className="material-symbols-outlined text-base">article</span>
                会议总结模板管理
              </button>
            </div>
          </div>
        </div>
      </header>

      <main className="max-w-7xl mx-auto px-6 py-4">
        {/* Search / Filter Bar */}
        <div className="glass-panel rounded-xl p-4 mb-6 flex flex-wrap gap-4 items-end">
          <div className="flex-1 min-w-[280px]">
            <label className="block text-xs font-semibold text-slate-500 mb-2 uppercase tracking-wider ml-1">会议名称检索</label>
            <div className="relative">
              <span className="material-symbols-outlined absolute left-3 top-1/2 -translate-y-1/2 text-slate-400 text-xl">search</span>
              <input
                value={keyword}
                onChange={(e) => setKeyword(e.target.value)}
                className="glass-input w-full pl-10 pr-4 py-2.5 rounded-lg text-sm placeholder:text-slate-400"
                placeholder="请输入关键词搜索..."
                type="text"
              />
            </div>
          </div>
          <div className="w-56">
            <label className="block text-xs font-semibold text-slate-500 mb-2 uppercase tracking-wider ml-1">日期范围</label>
            <div className="relative">
              <span className="material-symbols-outlined absolute left-3 top-1/2 -translate-y-1/2 text-slate-400 text-xl">calendar_today</span>
              <input value={date} onChange={(e) => setDate(e.target.value)} className="glass-input w-full pl-10 pr-4 py-2.5 rounded-lg text-sm text-slate-600" type="date" />
            </div>
          </div>
          <div className="w-56">
            <label className="block text-xs font-semibold text-slate-500 mb-2 uppercase tracking-wider ml-1">来源渠道</label>
            <div className="relative">
              <select
                value={source}
                onChange={(e) => setSource(e.target.value)}
                className="glass-input w-full px-4 py-2.5 rounded-lg text-sm appearance-none text-slate-600"
              >
                <option>全部来源</option>
                <option>实时语音会议</option>
                <option>上传音视频</option>
              </select>
              <span className="material-symbols-outlined absolute right-3 top-1/2 -translate-y-1/2 text-slate-400 pointer-events-none">expand_more</span>
            </div>
          </div>
          <button
            className="px-6 py-2.5 bg-white/50 hover:bg-white/70 text-slate-600 font-medium rounded-xl transition-all text-sm border border-white/40 backdrop-blur-sm"
            onClick={() => {
              setKeyword('')
              setDebouncedKeyword('')
              setDate('')
              setSource('全部来源')
              setPage(1)
            }}
          >
            重置筛选
          </button>
        </div>

        {/* Meeting Cards Grid */}
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-8 mb-8">
          {meetings.map((meeting) => {
            const statusCfg = STATUS_MAP[meeting.status]
            const progressPercent =
              meeting.durationSec > 0 ? Math.min(95, Math.max(5, Math.round((meeting.durationSec / 5400) * 100))) : 60
            const isLive = meeting.source === '实时语音会议'
            const hoverSummary = hoverSummaries[meeting.id]
            const isVerified = !meeting.locked || getVerifiedMeetings().has(meeting.id)

            return (
              <div
                key={meeting.id}
                className="glass-meeting-card group has-accent"
                onMouseEnter={() => {
                  if (meeting.status === 'RECORDING') return
                  if (meeting.status === 'FAILED' && meeting.errorMessage) return
                  handleCardMouseEnter(meeting.id, meeting.locked)
                }}
              >
                <div className="cassette-serial">MC-{meeting.id.slice(0, 8).toUpperCase()}</div>

                <div className="card-face">
                  <div className="face-lines" />
                  <div className="relative z-10">
                    <div className="card-header flex justify-between items-center" style={{ background: '#7e80f7' }}>
                      {meeting.locked ? (
                        <h3
                          className="font-bold text-lg leading-tight flex-1 drop-shadow-sm font-sans flex items-center gap-1.5 truncate pr-2"
                          title={meeting.title}
                        >
                          <span className="material-symbols-outlined text-[18px] shrink-0">lock</span>
                          <span className="truncate">{meeting.title}</span>
                        </h3>
                      ) : (
                        <h3 className="font-bold text-lg leading-tight flex-1 drop-shadow-sm font-sans truncate pr-2" title={meeting.title}>
                          {meeting.title}
                        </h3>
                      )}
                      {isLive ? (
                        <span className="card-source-badge is-live shrink-0" aria-label="来源：会议">
                          <span className="card-source-dot" />
                          <span>会议</span>
                        </span>
                      ) : (
                        <span className="card-source-badge is-file shrink-0" aria-label="来源：录音">
                          <span className="material-symbols-outlined">audio_file</span>
                          <span>录音</span>
                        </span>
                      )}
                    </div>
                  </div>
                </div>

                <div className="card-progress">
                  <div className="reel-hole">
                    <div className="reel-teeth spin-hover" />
                  </div>
                  <div className="progress-window" style={{ '--progress': `${progressPercent}%` } as React.CSSProperties}>
                    <div className="progress-window-fill" />
                    <span className="progress-window-time">{meeting.durationText}</span>
                  </div>
                  <div className="reel-hole">
                    <div className="reel-teeth spin-hover" />
                  </div>
                </div>

                <div className="px-4 py-2 flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    <span className="speaker-meta-chip">
                      {meeting.speakerCount > 0 ? `${meeting.speakerCount}人参会` : meeting.speakerCountText}
                    </span>
                    <div className="speaker-avatars">
                      {meeting.speakers.length > 0 ? (
                        <div className="speaker-avatars-track">
                          {[...meeting.speakers, ...meeting.speakers].map((speaker, idx) => (
                            <div key={`${meeting.id}-${speaker}-${idx}`} className="speaker-avatar">
                              {speaker}
                            </div>
                          ))}
                        </div>
                      ) : (
                        <span className="text-[10px] text-slate-400 font-medium">暂无说话人</span>
                      )}
                    </div>
                  </div>
                  <span className="text-[10px] font-mono tracking-wider uppercase text-slate-500">{meeting.createdText}</span>
                </div>

                <div className="bottom-info">
                  <div className="flex items-center gap-1.5">
                    <span className="text-[9px] font-bold text-slate-400 uppercase tracking-widest mr-1">关键词</span>
                    {meeting.keywords.map((kw) => (
                      <span key={kw} className="px-2 py-0.5 rounded-full text-[10px] font-semibold bg-white/55 text-slate-600 border border-white/65">
                        {kw}
                      </span>
                    ))}
                  </div>
                  <div className="flex items-center gap-2">
                    <span className={`w-2 h-2 rounded-full ${statusCfg.dot} ${statusCfg.pulse ? 'animate-pulse' : ''}`} />
                    <span className={`text-[10px] font-bold ${statusCfg.color} tracking-wider`}>{statusCfg.text}</span>
                  </div>
                </div>

                {/* Hover Overlay */}
                <div className="card-hover-overlay">
                  <div className="card-hover-summary">
                    <div className="card-hover-summary-title">摘要信息</div>
                    <div className="card-hover-summary-text">
                      {!isVerified
                        ? '该会议已加密，请先验证密码。'
                        : meeting.status === 'RECORDING'
                          ? '会议正在录音，结束后可回听。'
                          : meeting.status === 'FAILED' && meeting.errorMessage
                          ? meeting.errorMessage
                          : hoverSummary ?? '加载中...'}
                    </div>
                  </div>
                  <div className="card-hover-actions">
                    <button
                      type="button"
                      className="card-hover-action is-primary"
                      onClick={() => {
                        if (!requirePassword(meeting)) {
                          navigate(meeting.href)
                        }
                      }}
                    >
                      {meeting.readOnly ? '只读查看' : meeting.href.startsWith('/transcript') ? '进入会议' : '查看'}
                    </button>
                    {!meeting.readOnly && <button
                      type="button"
                      className="card-hover-action"
                      onClick={async () => {
                        try {
                          if (!window.confirm(`确认删除会议「${meeting.title}」？删除后将无法继续录音或恢复本场会议。`)) return
                          await meetingApi.remove(meeting.id)
                          setMeetings((old) => old.filter((item) => item.id !== meeting.id))
                          setTotal((old) => Math.max(0, old - 1))
                        } catch (err: unknown) {
                          const message = (err as { response?: { data?: { error?: string } } })?.response?.data?.error || '删除失败'
                          setError(message)
                        }
                      }}
                    >
                      删除
                    </button>}
                  </div>
                </div>
              </div>
            )
          })}
        </div>

        {loading && <p className="text-sm text-slate-500 mb-4">加载中...</p>}
        {notice && <p className="text-sm text-sky-600 mb-4">{notice}</p>}
        {error && <p className="text-sm text-rose-500 mb-4">{error}</p>}
        {!loading && meetings.length === 0 && !error && (
          <p className="text-sm text-slate-400 mb-4 text-center">
            {debouncedKeyword || date || source !== '全部来源' ? '没有找到匹配的会议' : '暂无会议记录'}
          </p>
        )}

        {/* Pagination */}
        <div className="glass-panel rounded-xl px-4 py-3 flex items-center justify-between">
          <p className="text-[13px] text-slate-500 font-medium">
            {total > 0 ? `显示 ${displayStart} 到 ${displayEnd} 共 ${total} 条会议记录` : '暂无数据'}
          </p>
          {totalPages > 1 && (
            <div className="flex items-center space-x-2">
              <button
                className="w-9 h-9 flex items-center justify-center rounded-lg border border-white/50 text-slate-400 hover:bg-white/60 transition-all disabled:opacity-40 disabled:cursor-not-allowed"
                disabled={page <= 1}
                onClick={() => setPage((p) => Math.max(1, p - 1))}
              >
                <span className="material-symbols-outlined text-xl">chevron_left</span>
              </button>
              {pageNumbers.map((p) => (
                <button
                  key={p}
                  className={`w-9 h-9 rounded-lg text-[13px] font-medium transition-all ${
                    p === page
                      ? 'bg-primary text-white font-bold shadow-lg shadow-primary/20'
                      : 'hover:bg-white/60 text-slate-600'
                  }`}
                  onClick={() => setPage(p)}
                >
                  {p}
                </button>
              ))}
              <button
                className="w-9 h-9 flex items-center justify-center rounded-lg border border-white/50 text-slate-400 hover:bg-white/60 transition-all disabled:opacity-40 disabled:cursor-not-allowed"
                disabled={page >= totalPages}
                onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
              >
                <span className="material-symbols-outlined text-xl">chevron_right</span>
              </button>
            </div>
          )}
        </div>
      </main>
      <footer className="max-w-7xl mx-auto px-6 py-3 text-center text-slate-400 text-xs tracking-wide">© 2026 智能会议助手 · 安全合规本地化会议解决方案</footer>

      {/* Password Modal */}
      {passwordModal && (
        <>
          <div className="fixed inset-0 z-[60] bg-slate-900/35 backdrop-blur-sm" onClick={() => setPasswordModal(null)} />
          <div className="fixed inset-0 z-[61] flex items-center justify-center pointer-events-none">
            <div className="relative glass-panel w-full max-w-sm rounded-2xl p-6 border-white/60 mx-4 pointer-events-auto">
              <button
                className="absolute top-3 right-3 w-7 h-7 rounded-full flex items-center justify-center text-slate-400 hover:bg-black/5 hover:text-slate-600 transition-all"
                onClick={() => setPasswordModal(null)}
              >
                <span className="material-symbols-outlined text-lg">close</span>
              </button>
              <div className="flex items-center gap-3 mb-4">
                <div className="w-10 h-10 rounded-full bg-amber-100 flex items-center justify-center">
                  <span className="material-symbols-outlined text-amber-600 text-xl">lock</span>
                </div>
                <div>
                  <h3 className="text-slate-800 text-base font-bold">访问加密保护</h3>
                  <p className="text-[11px] text-slate-500 mt-0.5 truncate max-w-[200px]">{passwordModal.title}</p>
                </div>
              </div>
              <p className="text-sm text-slate-600 mb-4">该会议已开启访问加密保护，请输入密码后查看详情。</p>
              <div className="space-y-3">
                <div className="relative">
                  <span className="material-symbols-outlined absolute left-3 top-1/2 -translate-y-1/2 text-slate-400 text-lg">key</span>
                  <input
                    type="password"
                    value={passwordInput}
                    onChange={(e) => {
                      setPasswordInput(e.target.value)
                      setPasswordError('')
                    }}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') void handlePasswordSubmit()
                    }}
                    className="glass-input w-full pl-10 pr-4 py-2.5 rounded-lg text-sm placeholder:text-slate-400"
                    placeholder="请输入会议密码"
                    autoFocus
                  />
                </div>
                {passwordError && (
                  <p className="text-xs text-rose-500 flex items-center gap-1">
                    <span className="material-symbols-outlined text-sm">error</span>
                    {passwordError}
                  </p>
                )}
                <button
                  className="w-full h-10 rounded-lg bg-primary text-white text-sm font-bold hover:bg-primary/90 transition-colors shadow-lg shadow-primary/20 disabled:opacity-50"
                  onClick={() => void handlePasswordSubmit()}
                  disabled={passwordChecking}
                >
                  {passwordChecking ? '验证中...' : '确认访问'}
                </button>
              </div>
            </div>
          </div>
        </>
      )}
      <SummaryTemplateManager open={showSummaryTemplateManager} onClose={() => setShowSummaryTemplateManager(false)} />
    </div>
  )
}
