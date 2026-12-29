import { useCallback, useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { meetingApi, modelApi } from '../services/api'
import SummaryTemplateSelector from '../components/SummaryTemplateSelector'

export default function ImportPage() {
  const navigate = useNavigate()
  const [taskType, setTaskType] = useState<'regular' | 'dialect'>('regular')
  const [selectedSummaryTemplateId, setSelectedSummaryTemplateId] = useState('')
  const [encrypted, setEncrypted] = useState(false)
  const [meetingPassword, setMeetingPassword] = useState('')

  const [file, setFile] = useState<File | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [toast, setToast] = useState('')
  const fileInputRef = useRef<HTMLInputElement>(null)
  const toastTimerRef = useRef<number | null>(null)

  const showToast = useCallback((message: string) => {
    setToast(message)
    if (toastTimerRef.current) window.clearTimeout(toastTimerRef.current)
    toastTimerRef.current = window.setTimeout(() => setToast(''), 3000)
  }, [])

  useEffect(() => () => {
    if (toastTimerRef.current) window.clearTimeout(toastTimerRef.current)
  }, [])

  return (
    <div className="min-h-screen relative overflow-hidden">
      <div className="bg-orb w-[480px] h-[480px] bg-violet-300 top-[-120px] right-[-120px]" style={{ opacity: 0.55 }} />
      <div className="bg-orb w-[560px] h-[560px] bg-cyan-200 bottom-[-150px] left-[-150px]" style={{ opacity: 0.5 }} />

      <nav className="sticky top-0 z-40 bg-white/90 backdrop-blur-md border-b border-slate-200/60">
        <div className="relative max-w-7xl mx-auto px-8 h-16 flex items-center justify-between">
          <div className="flex items-center space-x-3">
            <div className="w-9 h-9 bg-primary rounded-lg flex items-center justify-center shadow-md shadow-primary/20">
              <span className="material-symbols-outlined text-white text-xl">auto_awesome</span>
            </div>
            <h1 className="text-xl font-bold tracking-tight text-primary">智能会议助手</h1>
          </div>
          <div className="hidden md:flex items-center space-x-10 text-sm font-medium absolute left-1/2 -translate-x-1/2">
            <button type="button" className="nav-item-active" onClick={() => navigate('/')}>
              首页
            </button>
            <button type="button" className="text-slate-500 hover:text-primary transition-colors" onClick={() => navigate('/meetings')}>
              我的会议
            </button>
          </div>
          <div className="flex items-center space-x-4">
            <div className="text-right">
              <p className="text-sm font-semibold text-slate-800">张主任</p>
              <p className="text-[11px] text-slate-400">系统管理员</p>
            </div>
            <div className="w-10 h-10 rounded-full bg-slate-100 flex items-center justify-center border border-slate-200 shadow-sm overflow-hidden">
              <span className="material-symbols-outlined text-slate-400">person</span>
            </div>
          </div>
        </div>
      </nav>

      <main className="max-w-7xl mx-auto px-8 py-10 filter blur-sm">
        <header className="mb-14">
          <h2 className="text-4xl font-bold text-slate-900 mb-3 tracking-tight">欢迎使用</h2>
          <p className="text-slate-500 text-lg">基于离线AI处理技术，全面保障政企会议数据资产安全</p>
        </header>
      </main>

      <div className="fixed inset-0 z-50 flex items-center justify-center p-6">
        <button type="button" className="absolute inset-0 bg-slate-900/30 backdrop-blur-md" onClick={() => navigate('/')} />
        <div
          className="relative w-full max-w-[1280px] max-h-[calc(100vh-48px)] overflow-y-auto"
          onClick={(e) => e.stopPropagation()}
          style={{
            background: 'rgba(255,255,255,0.55)',
            backdropFilter: 'blur(32px)',
            WebkitBackdropFilter: 'blur(32px)',
            border: '1px solid rgba(255,255,255,0.65)',
            borderRadius: 20,
            boxShadow: '0 20px 60px rgba(79,70,229,0.12),0 4px 20px rgba(0,0,0,0.06)',
          }}
        >
          <div className="flex justify-between items-center px-7 pt-6 pb-5 border-b border-white/40">
            <div className="flex items-center gap-3">
              <div className="w-8 h-8 bg-indigo-600 rounded-lg flex items-center justify-center shadow-md shadow-indigo-500/20">
                <span className="material-symbols-outlined text-white text-lg">upload_file</span>
              </div>
              <h3 className="text-base font-bold text-slate-800">导入本地音视频</h3>
            </div>
            <button
              type="button"
              className="w-7 h-7 flex items-center justify-center rounded-full hover:bg-slate-100/60 text-slate-400 hover:text-slate-600 transition-colors"
              onClick={() => navigate('/')}
            >
              <span className="material-symbols-outlined text-lg">close</span>
            </button>
          </div>

          <div className="px-7 py-5">
            <SummaryTemplateSelector
              value={selectedSummaryTemplateId}
              onChange={setSelectedSummaryTemplateId}
              variant="import"
              before={(
                <>
            <button
              type="button"
              className="group w-full border-2 border-dashed border-indigo-600/30 rounded-2xl p-8 flex flex-col items-center justify-center bg-white/20 hover:bg-white/40 hover:border-indigo-600/60 transition-all cursor-pointer"
              onClick={() => fileInputRef.current?.click()}
            >
              <input
                ref={fileInputRef}
                type="file"
                accept=".mp3,.wav,.mp4,.m4a,.aac,.flac,.ogg"
                className="hidden"
                onChange={(e) => setFile(e.target.files?.[0] || null)}
              />
              <div className="w-12 h-12 bg-white/70 rounded-full flex items-center justify-center shadow-sm mb-3 group-hover:scale-110 transition-transform duration-300">
                <span className="material-symbols-outlined text-indigo-600 text-2xl">cloud_upload</span>
              </div>
              <p className="text-slate-700 font-medium text-sm mb-1">{file ? file.name : '点击或拖拽音视频文件至此'}</p>
              <p className="text-slate-400 text-xs">支持 mp3, wav, mp4, m4a 等主流格式</p>
            </button>

            <div>
              <label className="block text-xs font-semibold text-slate-500 mb-2 uppercase tracking-wider">任务类型</label>
              <div className="grid grid-cols-2 gap-3">
                <button
                  className={`relative flex items-start py-2.5 px-4 border rounded-xl cursor-pointer ${
                    taskType === 'regular'
                      ? 'border-indigo-600 bg-indigo-600/5 ring-1 ring-indigo-600/40'
                      : 'border-white/60 bg-white/30 hover:bg-white/50'
                  }`}
                  onClick={() => setTaskType('regular')}
                >
                  <div className="min-w-0 flex-1 text-sm text-left">
                    <p className={`font-bold ${taskType === 'regular' ? 'text-indigo-600' : 'text-slate-700'} text-sm`}>普通会议</p>
                    <p className="text-slate-500 text-xs mt-0.5">适用于标准普通话会议</p>
                  </div>
                  <span className={`material-symbols-outlined text-lg ${taskType === 'regular' ? 'text-indigo-600' : 'text-slate-300'}`}>
                    radio_button_checked
                  </span>
                </button>
                <button
                  className={`relative flex items-start py-2.5 px-4 border rounded-xl cursor-pointer ${
                    taskType === 'dialect'
                      ? 'border-indigo-600 bg-indigo-600/5 ring-1 ring-indigo-600/40'
                      : 'border-white/60 bg-white/30 hover:bg-white/50'
                  }`}
                  onClick={() => setTaskType('dialect')}
                >
                  <div className="min-w-0 flex-1 text-sm text-left">
                    <p className={`font-bold ${taskType === 'dialect' ? 'text-indigo-600' : 'text-slate-700'} text-sm`}>方言会议</p>
                    <p className="text-slate-400 text-xs mt-0.5">仅支持陕西话</p>
                  </div>
                  <span className={`material-symbols-outlined text-lg ${taskType === 'dialect' ? 'text-indigo-600' : 'text-slate-300'}`}>
                    radio_button_checked
                  </span>
                </button>
              </div>
            </div>

                </>
              )}
              after={(
                <>

            <div className="pt-2">
              <div className="flex items-center justify-between">
                <div>
                  <label className="block text-xs font-semibold text-slate-500 uppercase tracking-wider">访问加密保护</label>
                  <p className="text-[10px] text-slate-400 mt-1">开启后在列表查看时需验证密码</p>
                </div>
                <button
                  type="button"
                  onClick={() =>
                    setEncrypted((old) => {
                      if (old) setMeetingPassword('')
                      return !old
                    })
                  }
                  className={`relative w-10 h-5 rounded-full border border-white/40 shadow-inner transition-colors ${encrypted ? 'bg-indigo-600' : 'bg-slate-200/80'}`}
                >
                  <span className={`absolute top-[2px] w-4 h-4 rounded-full bg-white border border-gray-300 transition-all ${encrypted ? 'left-[22px]' : 'left-[2px]'}`} />
                </button>
              </div>
              {encrypted && (
                <div className="mt-3">
                  <div className="relative">
                    <span className="material-symbols-outlined absolute left-3 top-1/2 -translate-y-1/2 text-slate-400 text-lg pointer-events-none">lock</span>
                    <input
                      type="password"
                      value={meetingPassword}
                      onChange={(e) => setMeetingPassword(e.target.value)}
                      className="w-full bg-white/60 border border-white/70 rounded-xl pl-10 pr-4 py-2 text-sm text-slate-800 placeholder:text-slate-400 focus:ring-2 focus:ring-primary/20 focus:border-primary/50 outline-none transition-all shadow-sm"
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

          <div className="px-7 pb-5 flex justify-end gap-3 border-t border-white/30 pt-4">
            <button
              type="button"
              className="px-5 py-2.5 text-sm font-medium text-slate-600 bg-white/70 border border-white/80 rounded-xl hover:bg-white/90 transition-all shadow-sm"
              onClick={() => navigate('/meetings')}
            >
              取消
            </button>
            <button
              type="button"
              className="px-6 py-2.5 text-sm font-bold text-white bg-indigo-600 rounded-xl hover:bg-indigo-700 transition-all shadow-lg shadow-indigo-500/25 flex items-center gap-2"
              onClick={async () => {
                setError('')
                if (!file) {
                  setError('请先选择音视频文件')
                  return
                }
                setLoading(true)
                try {
                  // 仅在真正开始离线任务时切换模型，避免页面访问即关闭实时模型。
                  // 离线模型首次冷启动较慢，未就绪时后端会返回 status==='error'（HTTP 仍为 200），
                  // 此时直接提示用户稍后重试，避免创建出无法解析的空会议。
                  let offline
                  try {
                    offline = await modelApi.ensureOffline()
                  } catch {
                    showToast('离线模型服务连接失败，请稍后重试')
                    return
                  }
                  if (!offline.success || offline.status === 'error') {
                    showToast(offline.error || '离线模型正在启动，请稍后重试')
                    return
                  }

                  let meetingId = ''
                  try {
                    const meeting = await meetingApi.create({
                      title: file.name.replace(/\.[^/.]+$/, '') || '导入会议',
                      status: 'CREATED',
                      sourceType: 'UPLOAD',
                      taskType: taskType === 'dialect' ? 'DIALECT' : 'REALTIME_SUMMARY',
                      summaryTemplateId: selectedSummaryTemplateId || undefined,
                      isEncrypted: encrypted,
                      password: encrypted ? meetingPassword : undefined,
                    })
                    meetingId = meeting.id
                    await meetingApi.uploadAudio(meeting.id, file)
                    const result = await meetingApi.startProcessing(meeting.id)
                    if (result.queued) {
                      // 离线引擎繁忙（前序会议占用资源），已入队，跳转后在会议列表展示提示
                      showToast(result.message || '离线引擎繁忙，已加入队列，等待前序会议结束后自动处理')
                      sessionStorage.setItem('meeting_queue_notice', result.message)
                      window.setTimeout(() => navigate('/meetings'), 1200)
                      return
                    }
                    navigate('/meetings')
                  } catch (err: unknown) {
                    if (meetingId) {
                      try {
                        await meetingApi.update(meetingId, {
                          status: 'FAILED',
                          errorCode: 'AUDIO_UPLOAD_INCOMPLETE',
                          errorMessage: '音频未完整上传',
                        })
                      } catch {
                        // ignore cleanup failure
                      }
                    }
                    throw err
                  }
                } catch (err: unknown) {
                  const message = (err as { response?: { data?: { error?: string } } })?.response?.data?.error || '导入失败'
                  setError(message)
                } finally {
                  setLoading(false)
                }
              }}
            >
              <span className="material-symbols-outlined text-base">analytics</span>
              {loading ? '处理中...' : '开始解析'}
            </button>
          </div>
          {error && <p className="px-7 -mt-2 pb-4 text-xs text-rose-500">{error}</p>}
        </div>
      </div>
      {toast && (
        <div className="fixed top-20 left-1/2 -translate-x-1/2 z-[80]">
          <div className="glass-panel rounded-xl px-4 py-2.5 text-[13px] font-medium text-slate-700 shadow-lg flex items-center gap-2">
            <span className="material-symbols-outlined text-primary text-base">info</span>
            {toast}
          </div>
        </div>
      )}
    </div>
  )
}
