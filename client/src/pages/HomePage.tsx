import { useEffect, useMemo, useState } from 'react'
import { Dialog } from '@headlessui/react'
import { useRecognition } from '../hooks/useRecognition'
import RecognitionSettings from '../components/RecognitionSettings'
import { Link, useNavigate } from 'react-router-dom'
import { meetingApi, type ModelHealthPayload } from '../services/api'
import SummaryTemplateSelector from '../components/SummaryTemplateSelector'
import SettingsMenu from '../components/SettingsMenu'
import BrandLogo from '../components/BrandLogo'
import { useBrand } from '../hooks/useBrand'
import { buildDefaultMeetingTitle } from '../utils/meetingTitle'

const MEETING_IN_PROGRESS_MESSAGE = '当前已有会议进行中，请等待会议结束'

export default function HomePage() {
  const navigate = useNavigate()
  const { brand } = useBrand()
  const [showMeetingModal, setShowMeetingModal] = useState(false)
  const recognition = useRecognition('recording', showMeetingModal)
  const [meetingTitle, setMeetingTitle] = useState(() => buildDefaultMeetingTitle())
  const [meetingNote, setMeetingNote] = useState('')
  const [encrypted, setEncrypted] = useState(false)
  const [meetingPassword, setMeetingPassword] = useState('')
  const [entryMethod, setEntryMethod] = useState('WebRTC 会议室')
  const [taskType, setTaskType] = useState('转写并生成纪要')
  const [selectedSummaryTemplateId, setSelectedSummaryTemplateId] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [submitError, setSubmitError] = useState('')
  const [modelHealth, setModelHealth] = useState<ModelHealthPayload | null>(null)
  const [healthLoading, setHealthLoading] = useState(false)
  const [healthError, setHealthError] = useState('')
  const displayName = useMemo(() => {
    try {
      const raw = localStorage.getItem('user')
      if (!raw) return '未登录用户'
      const user = JSON.parse(raw) as { displayName?: string; username?: string }
      return user.displayName || user.username || '未登录用户'
    } catch {
      return '未登录用户'
    }
  }, [])

  const entryOptions = useMemo(() => ['WebRTC 会议室', '本地麦克风', '外接音频设备'], [])
  const taskOptions = useMemo(() => ['转写并生成纪要', '仅生成逐字稿', '商务洽谈'], [])

  async function refreshModelHealth() {
    setHealthLoading(true)
    setHealthError('')
    try {
      const data = await meetingApi.modelHealth()
      setModelHealth(data)
    } catch (err: unknown) {
      const message =
        (err as { response?: { data?: { error?: string } } })?.response?.data?.error ||
        '模型健康状态获取失败'
      setHealthError(message)
    } finally {
      setHealthLoading(false)
    }
  }

  useEffect(() => {
    void refreshModelHealth()
    const timer = window.setInterval(() => {
      void refreshModelHealth()
    }, 30000)
    return () => {
      window.clearInterval(timer)
    }
  }, [])

  return (
    <div className="min-h-screen">
      <div className="bg-orb w-[480px] h-[480px] bg-violet-300 top-[-120px] right-[-120px]" style={{ opacity: 0.55 }} />
      <div className="bg-orb w-[560px] h-[560px] bg-cyan-200 bottom-[-150px] left-[-150px]" style={{ opacity: 0.5 }} />

      <nav className="sticky top-0 z-40 bg-white/90 backdrop-blur-md border-b border-slate-200/60">
        <div className="relative px-4 sm:px-8 h-16 flex items-center justify-between">
          <div className="flex items-center space-x-3 min-w-0">
            <BrandLogo sizeClass="size-9" />
            <h1 className="text-xl font-bold tracking-tight text-primary truncate">{brand.displayTitle}</h1>
          </div>
          <div className="hidden md:flex items-center space-x-10 text-sm font-medium absolute left-1/2 -translate-x-1/2">
            <Link className="nav-item-active" to="/">首页</Link>
            <Link className="text-slate-500 hover:text-primary transition-colors" to="/meetings">我的会议</Link>
            <Link className="text-slate-500 hover:text-primary transition-colors" to="/settings">系统配置</Link>
          </div>
          <Link className="md:hidden text-sm font-semibold text-primary py-3" to="/meetings">我的会议</Link>
          <div className="flex items-center gap-3">
            <div className="hidden md:flex items-center">
              <div className="flex items-center space-x-4">
                <div className="text-right">
                  <p className="text-sm font-semibold text-slate-800 truncate max-w-32">{displayName}</p>
                  <p className="text-[11px] text-slate-400">系统管理员</p>
                </div>
                <div className="w-10 h-10 rounded-full bg-slate-100 flex items-center justify-center border border-slate-200 shadow-sm overflow-hidden">
                  <span className="material-symbols-outlined text-slate-400">person</span>
                </div>
              </div>
            </div>
            <SettingsMenu variant="glass" />
          </div>
        </div>
      </nav>

      <main className="max-w-7xl mx-auto px-6 py-4">
        <header className="mb-5">
          <h2 className="text-2xl font-bold text-slate-900 mb-2 tracking-tight">欢迎使用</h2>
          <p className="text-slate-500 text-sm">录制新会议，或导入已有的音视频。</p>
        </header>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
            <button
              type="button"
              onClick={() => {
                setMeetingTitle(buildDefaultMeetingTitle())
                setMeetingNote('')
                setSubmitError('')
                setShowMeetingModal(true)
              }}
              className="function-card-gradient-1 group p-6 rounded-2xl shadow-xl shadow-primary/10 hover:shadow-2xl hover:shadow-primary/20 transition-all duration-500 cursor-pointer flex flex-col border border-white/10 text-left"
            >
              <div className="flex justify-between items-start mb-5">
                <div className="w-10 h-10 bg-white/20 backdrop-blur-sm rounded-2xl flex items-center justify-center transition-transform group-hover:scale-105 duration-500">
                  <span className="material-symbols-outlined text-white text-2xl">mic</span>
                </div>
                <span className="text-[11px] px-3 py-1 bg-white/20 text-white rounded-full font-bold uppercase tracking-wider backdrop-blur-md">会议录音</span>
              </div>
              <div className="flex-grow">
                <h3 className="text-2xl font-bold text-white mb-4">开启会议记录</h3>
                <p className="text-blue-50 leading-relaxed mb-8 text-base">
                  保留会议录音，随时标记重点。选择会后转写，或在服务开启时查看实时转写。
                </p>
                <div className="flex flex-wrap gap-3 mb-12">
                  <span className="flex items-center px-4 py-1.5 bg-white/10 backdrop-blur-sm rounded-lg text-xs font-medium text-white border border-white/10">
                    <span className="material-symbols-outlined text-sm mr-1.5">record_voice_over</span>
                    自动声纹识别
                  </span>
                  <span className="flex items-center px-4 py-1.5 bg-white/10 backdrop-blur-sm rounded-lg text-xs font-medium text-white border border-white/10">
                    <span className="material-symbols-outlined text-sm mr-1.5">bolt</span>
                    会后转写
                  </span>
                </div>
              </div>
              <div className="w-full py-4 bg-white text-primary rounded-xl font-bold shadow-lg hover:bg-blue-50 transition-all flex items-center justify-center group/btn">
                立即开启会议
                <span className="material-symbols-outlined ml-2 text-xl transition-transform group-hover/btn:translate-x-1">arrow_right_alt</span>
              </div>
            </button>

            <button
              type="button"
              onClick={() => navigate('/import')}
              className="function-card-gradient-2 group p-6 rounded-2xl shadow-lg border border-blue-200/50 hover:shadow-xl hover:shadow-blue-300/30 transition-all duration-500 cursor-pointer flex flex-col text-left"
            >
              <div className="flex justify-between items-start mb-5">
                <div className="w-10 h-10 bg-white rounded-2xl flex items-center justify-center shadow-sm transition-transform group-hover:scale-105 duration-500 border border-blue-100">
                  <span className="material-symbols-outlined text-primary text-2xl">upload_file</span>
                </div>
                <span className="text-[11px] px-3 py-1 bg-primary/10 text-primary rounded-full font-bold uppercase tracking-wider">复盘模式</span>
              </div>
              <div className="flex-grow">
                <h3 className="text-base font-bold text-slate-900 mb-2">导入本地音视频</h3>
                <p className="text-slate-600 leading-relaxed mb-4 text-sm">
                  上传已有录音或视频，选择转写引擎，自动整理逐字稿和会议纪要。
                </p>
                <div className="flex flex-wrap gap-2 mb-5">
                  <span className="flex items-center px-4 py-1.5 bg-white rounded-lg text-xs font-medium text-slate-700 border border-blue-200/50 shadow-sm">
                    <span className="material-symbols-outlined text-sm mr-1.5">audio_file</span>
                    支持多种格式
                  </span>
                  <span className="flex items-center px-4 py-1.5 bg-white rounded-lg text-xs font-medium text-slate-700 border border-blue-200/50 shadow-sm">
                    <span className="material-symbols-outlined text-sm mr-1.5">history_edu</span>
                    智能摘要提炼
                  </span>
                </div>
              </div>
              <div className="w-full py-4 bg-primary text-white rounded-xl font-bold shadow-lg shadow-primary/20 hover:bg-primary-dark transition-all flex items-center justify-center group/btn">
                上传处理文件
                <span className="material-symbols-outlined ml-2 text-xl transition-transform group-hover/btn:translate-y-[-2px]">file_upload</span>
              </div>
            </button>
          </div>

        <section className="mt-5 pt-4 border-t border-slate-200/60">
            <div className="flex items-center justify-between mb-4">
              <div className="flex items-center space-x-3">
                <span className="w-1 h-6 bg-primary rounded-full" />
                <h3 className="text-xl font-bold text-slate-900 tracking-tight">系统状态监控</h3>
              </div>
              <div className="flex items-center text-slate-400 text-xs font-medium">
                <span className="material-symbols-outlined text-sm mr-1.5">update</span>
                {healthLoading
                  ? '状态刷新中...'
                  : `最后更新：${
                      modelHealth?.updatedAt
                        ? new Date(modelHealth.updatedAt).toLocaleString('zh-CN', { hour12: false })
                        : '暂无数据'
                    }`}
              </div>
            </div>
            {healthError && <p className="mb-4 text-xs text-rose-500">{healthError}</p>}
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-8">
              {[
                ['realtime_asr', '实时转写', 'record_voice_over'],
                ['offline_asr', '本地会后转写', 'audio_file'],
                ['summary', '本地会议纪要', 'description'],
              ].map(([key, label, icon]) => {
                const item = modelHealth?.items.find(row => row.name === key)
                return (
                  <div key={key} className="p-6 bg-white rounded-2xl border border-slate-100 shadow-sm flex items-center gap-5">
                    <div className="w-12 h-12 rounded-xl bg-blue-50 flex items-center justify-center">
                      <span className="material-symbols-outlined text-primary text-2xl">{icon}</span>
                    </div>
                    <div>
                      <p className="text-xs text-slate-500 font-medium mb-1">{label}</p>
                      <div className="flex items-center gap-2">
                        <p className="text-base font-bold text-slate-800">{!item ? '暂无数据' : item.status === 'disabled' ? '已关闭' : item.ok ? '可用' : '暂不可用'}</p>
                        <span className={`w-2 h-2 rounded-full ${!item || item.status === 'disabled' ? 'bg-slate-300' : item.ok ? 'bg-emerald-500' : 'bg-amber-500'}`} />
                      </div>
                    </div>
                  </div>
                )
              })}
            </div>
        </section>
      </main>

      {showMeetingModal && (
        <Dialog open onClose={() => { if (!submitting) setShowMeetingModal(false) }} className="fixed inset-0 z-[90] flex items-center justify-center modal-overlay p-3 md:p-6">
          <Dialog.Panel
            className="relative bg-[#F1F3F5] w-full max-w-[1280px] max-h-[calc(100vh-48px)] rounded-3xl shadow-2xl overflow-hidden flex flex-col"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="p-4 sm:p-5 overflow-y-auto">
              <Dialog.Title className="text-xl font-bold text-slate-900 mb-5">新建会议</Dialog.Title>
              <SummaryTemplateSelector
                value={selectedSummaryTemplateId}
                onChange={setSelectedSummaryTemplateId}
                before={(
                  <>
                <div className="space-y-2">
                  <label className="block text-sm font-medium text-slate-600">会议名称</label>
                  <input
                    aria-label="会议名称"
                    value={meetingTitle}
                    onChange={(e) => setMeetingTitle(e.target.value)}
                    className="w-full h-12 px-4 rounded-xl border-none bg-white text-slate-800 placeholder-slate-400 focus:ring-2 focus:ring-primary/20 shadow-sm"
                    placeholder="会议 2026-01-01 09-00-00"
                    type="text"
                  />
                </div>
                <RecognitionSettings settings={recognition} disabled={submitting} />
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  <div className="space-y-2">
                    <label className="block text-sm font-medium text-slate-600">会议接入方式</label>
                    <div className="relative">
                      <select
                        aria-label="会议接入方式"
                        value={entryMethod}
                        onChange={(e) => setEntryMethod(e.target.value)}
                        className="w-full h-12 pl-4 pr-10 rounded-xl border-none bg-white text-slate-800 appearance-none focus:ring-2 focus:ring-primary/20 shadow-sm"
                      >
                        {entryOptions.map((opt) => (
                          <option key={opt} value={opt}>{opt}</option>
                        ))}
                      </select>
                      <span className="material-symbols-outlined absolute right-3 top-1/2 -translate-y-1/2 text-slate-400 pointer-events-none">expand_more</span>
                    </div>
                  </div>
                  <div className="space-y-2">
                    <label className="block text-sm font-medium text-slate-600">任务类型</label>
                    <div className="relative">
                      <select
                        aria-label="任务类型"
                        value={taskType}
                        onChange={(e) => setTaskType(e.target.value)}
                        className="w-full h-12 pl-4 pr-10 rounded-xl border-none bg-white text-slate-800 appearance-none focus:ring-2 focus:ring-primary/20 shadow-sm"
                      >
                        {taskOptions.map((opt) => (
                          <option key={opt} value={opt}>{opt}</option>
                        ))}
                      </select>
                      <span className="material-symbols-outlined absolute right-3 top-1/2 -translate-y-1/2 text-slate-400 pointer-events-none">expand_more</span>
                    </div>
                  </div>
                </div>
                <div className="space-y-2">
                  <label className="block text-sm font-medium text-slate-600">会议内容备注（可选）</label>
                  <textarea
                    aria-label="会议内容备注"
                    value={meetingNote}
                    onChange={(e) => setMeetingNote(e.target.value)}
                    className="w-full p-4 rounded-xl border-none bg-white text-slate-800 placeholder-slate-400 focus:ring-2 focus:ring-primary/20 shadow-sm resize-none"
                    placeholder=""
                    rows={2}
                  />
                </div>
                  </>
                )}
                after={(
                  <>
                <div className="pt-2 border-t border-slate-200">
                  <div className="flex items-center justify-between">
                    <div>
                      <label className="block text-sm font-medium text-slate-600">访问加密保护</label>
                      <p className="text-xs text-slate-400 mt-1">开启后在列表查看时需验证密码</p>
                    </div>
                    <label className="relative inline-flex items-center cursor-pointer">
                      <input
                        type="checkbox"
                        aria-label="访问加密保护"
                        checked={encrypted}
                        onChange={(e) => {
                          const checked = e.target.checked
                          setEncrypted(checked)
                          if (!checked) setMeetingPassword('')
                        }}
                        className="sr-only peer"
                      />
                      <div className="relative w-11 h-6 bg-slate-200 rounded-full peer-focus-visible:ring-2 peer-focus-visible:ring-indigo-500 after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-white after:border-gray-300 after:border after:rounded-full after:h-5 after:w-5 after:transition-all peer-checked:bg-primary peer-checked:after:translate-x-full peer-checked:after:border-white shadow-inner" />
                    </label>
                  </div>
                  {encrypted && (
                    <div className="mt-4">
                      <div className="relative">
                        <span className="material-symbols-outlined absolute left-4 top-1/2 -translate-y-1/2 text-slate-400 text-lg pointer-events-none">lock</span>
                        <input
                          type="password"
                          value={meetingPassword}
                          onChange={(e) => setMeetingPassword(e.target.value)}
                          className="w-full h-12 pl-12 pr-4 rounded-xl border-none bg-white text-slate-800 placeholder-slate-400 focus:ring-2 focus:ring-primary/20 shadow-sm"
                          placeholder="请设置访问密码（至少6位）"
                        />
                      </div>
                    </div>
                  )}
                </div>
                  </>
                )}
              />
            </div>
            <div className="p-4 sm:px-7 flex justify-end gap-3 border-t border-slate-200">
              <button
                type="button"
                className="px-8 py-3 bg-white text-slate-600 rounded-xl font-medium border border-slate-200 hover:bg-slate-50 transition-colors"
                disabled={submitting}
                onClick={() => setShowMeetingModal(false)}
              >
                取消
              </button>
              <button
                type="button"
                className="px-6 py-3 bg-primary text-white rounded-xl font-bold shadow-lg shadow-primary/20 hover:bg-primary-dark transition-all disabled:opacity-50 disabled:cursor-not-allowed"
                disabled={submitting || !meetingTitle.trim() || !recognition.payload}
                onClick={async () => {
                  if (!recognition.payload || submitting) return
                  setSubmitError('')
                  setSubmitting(true)
                  try {
                    const mapLiveSource: Record<string, string> = {
                      'WebRTC 会议室': 'webrtc',
                      本地麦克风: 'mic',
                      外接音频设备: 'bridge',
                    }
                    const mapTaskType: Record<string, string> = {
                      '转写并生成纪要': 'REALTIME_SUMMARY',
                      仅生成逐字稿: 'TRANSCRIPT_ONLY',
                      商务洽谈: 'BUSINESS',
                    }
                    const meeting = await meetingApi.create({
                      ...recognition.payload,
                      title: meetingTitle.trim(),
                      note: meetingNote,
                      status: 'CREATED',
                      sourceType: 'REALTIME',
                      liveSource: mapLiveSource[entryMethod] || 'webrtc',
                      taskType: mapTaskType[taskType] || 'REALTIME_SUMMARY',
                      summaryTemplateId: selectedSummaryTemplateId || undefined,
                      isEncrypted: encrypted,
                      password: encrypted ? meetingPassword : undefined,
                    })
                    setShowMeetingModal(false)
                    navigate(`/transcript?meetingId=${encodeURIComponent(meeting.id)}`)
                  } catch (err: unknown) {
                    const apiError = (err as { response?: { status?: number; data?: { code?: string; error?: string } } })?.response
                    if (apiError?.status === 409 || apiError?.data?.code === 'MEETING_IN_PROGRESS') {
                      setSubmitError(MEETING_IN_PROGRESS_MESSAGE)
                    } else {
                      const message = apiError?.data?.error || '创建会议失败'
                      setSubmitError(message)
                    }
                  } finally {
                    setSubmitting(false)
                  }
                }}
              >
                {submitting ? '创建中…' : '开始录音'}
              </button>
            </div>
            {submitError && <p role="alert" className="px-8 pb-4 text-sm text-rose-700">{submitError}</p>}
          </Dialog.Panel>
        </Dialog>
      )}
    </div>
  )
}
