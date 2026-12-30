import RecognitionSettings from '../components/RecognitionSettings'
import SettingsMenu from '../components/SettingsMenu'
import BrandLogo from '../components/BrandLogo'
import { useBrand } from '../hooks/useBrand'
import { useRecognition } from '../hooks/useRecognition'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  settingsApi,
  type SpeakerProfileItem,
  type VoiceprintSettings,
} from '../services/api'

const MAX_FILE_SIZE_MB = 10
const ACCEPT_TYPES = '.mp3,.wav,.m4a,.webm,.ogg,audio/*'

function fileToBase64(file: File): Promise<{ data: string; format: string }> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onerror = () => reject(reader.error)
    reader.onload = () => {
      const result = String(reader.result || '')
      const idx = result.indexOf('base64,')
      const data = idx >= 0 ? result.slice(idx + 'base64,'.length) : result
      const ext = (file.name.split('.').pop() || '').toLowerCase()
      resolve({ data, format: ext || '' })
    }
    reader.readAsDataURL(file)
  })
}

function formatDateTime(value?: string | null) {
  if (!value) return '--'
  try {
    return new Date(value).toLocaleString('zh-CN', { hour12: false })
  } catch {
    return value
  }
}

function getApiErrorMessage(err: unknown, fallback: string) {
  return (err as { response?: { data?: { error?: string } } })?.response?.data?.error || fallback
}

export default function VoiceprintPage() {
  const { brand } = useBrand()
  const [voiceprint, setVoiceprint] = useState<VoiceprintSettings | null>(null)
  const [speakers, setSpeakers] = useState<SpeakerProfileItem[]>([])
  const [loading, setLoading] = useState(false)
  const [savingSettings, setSavingSettings] = useState(false)
  const [uploading, setUploading] = useState(false)
  const [pendingDeleteId, setPendingDeleteId] = useState<number | null>(null)
  const [pendingRenameId, setPendingRenameId] = useState<number | null>(null)
  const [renameDraft, setRenameDraft] = useState('')
  const recognition = useRecognition('voiceprint')
  const { payload, setConsent } = recognition
  const [name, setName] = useState('')
  const [file, setFile] = useState<File | null>(null)
  const [error, setError] = useState('')
  const [toast, setToast] = useState('')
  const fileInputRef = useRef<HTMLInputElement | null>(null)
  const toastTimerRef = useRef<number | null>(null)

  const showToast = useCallback((message: string) => {
    setToast(message)
    if (toastTimerRef.current) window.clearTimeout(toastTimerRef.current)
    toastTimerRef.current = window.setTimeout(() => setToast(''), 3000)
  }, [])

  useEffect(() => {
    return () => {
      if (toastTimerRef.current) window.clearTimeout(toastTimerRef.current)
    }
  }, [])

  const load = useCallback(async () => {
    setLoading(true)
    try {
      const [vp, list] = await Promise.all([
        settingsApi.getVoiceprintSettings(),
        settingsApi.listSpeakers(),
      ])
      setVoiceprint(vp)
      setSpeakers(list)
    } catch (err) {
      setError(getApiErrorMessage(err, '加载声纹数据失败'))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  const fileSizeText = useMemo(() => {
    if (!file) return ''
    const mb = file.size / (1024 * 1024)
    return mb >= 1 ? `${mb.toFixed(1)} MB` : `${(file.size / 1024).toFixed(0)} KB`
  }, [file])

  const handleSaveSettings = useCallback(
    async (next: Partial<VoiceprintSettings>) => {
      if (!voiceprint) return
      const optimistic = { ...voiceprint, ...next }
      setVoiceprint(optimistic)
      setSavingSettings(true)
      try {
        const saved = await settingsApi.saveVoiceprintSettings({
          autoLabelEnabled: optimistic.autoLabelEnabled,
          syncLabelsEnabled: optimistic.syncLabelsEnabled,
        })
        setVoiceprint(saved)
      } catch (err) {
        setVoiceprint(voiceprint)
        setError(getApiErrorMessage(err, '设置保存失败'))
      } finally {
        setSavingSettings(false)
      }
    },
    [voiceprint],
  )

  const handlePickFile = useCallback(() => {
    fileInputRef.current?.click()
  }, [])

  const handleFileChange = useCallback((e: React.ChangeEvent<HTMLInputElement>) => {
    setError('')
    setConsent(false)
    setFile(null)
    const picked = e.target.files?.[0] || null
    if (!picked) {
      setFile(null)
      return
    }
    if (picked.size > MAX_FILE_SIZE_MB * 1024 * 1024) {
      setError(`音频文件过大（${(picked.size / 1024 / 1024).toFixed(1)} MB），请选择 ≤ ${MAX_FILE_SIZE_MB} MB 的样本`)
      e.target.value = ''
      return
    }
    setFile(picked)
  }, [setConsent])

  const handleSubmit = useCallback(async () => {
    setError('')
    const trimmed = name.trim()
    if (!trimmed) {
      setError('请输入说话人名称')
      return
    }
    if (!file) {
      setError('请先选择音频样本')
      return
    }
    if (!payload) return
    setUploading(true)
    try {
      const { data, format } = await fileToBase64(file)
      const created = await settingsApi.registerSpeaker({
        name: trimmed,
        recognitionEngine: payload.recognitionEngine,
        cloudConsent: payload.cloudConsent,
        audio_base64: data,
        format: format || undefined,
      })
      setSpeakers((old) => [created, ...old.filter((item) => item.id !== created.id)])
      showToast(`已为「${created.name}」注册${payload.cloudConsent ? '火山引擎' : '本地'}声纹`)
      setConsent(false)
      setName('')
      setFile(null)
      if (fileInputRef.current) fileInputRef.current.value = ''
      try {
        const vp = await settingsApi.getVoiceprintSettings()
        setVoiceprint(vp)
      } catch {
        // ignore: 声纹设置刷新失败不影响主流程
      }
    } catch (err) {
      setError(getApiErrorMessage(err, '声纹注册失败，请稍后再试'))
    } finally {
      setUploading(false)
    }
  }, [name, file, showToast, payload, setConsent])

  const handleDelete = useCallback(async (speaker: SpeakerProfileItem) => {
    if (!window.confirm(`确认删除${speaker.recognitionEngine === 'volcengine' ? '火山引擎' : '本地'}声纹「${speaker.name}」？删除后下一场会议将不再自动标注。`)) {
      return
    }
    setPendingDeleteId(speaker.id)
    try {
      await settingsApi.deleteSpeaker(speaker.id)
      setSpeakers((old) => old.filter((item) => item.id !== speaker.id))
      showToast(`已删除声纹：${speaker.name}`)
    } catch (err) {
      setError(getApiErrorMessage(err, '删除失败'))
    } finally {
      setPendingDeleteId(null)
    }
  }, [showToast])

  const handleStartRename = useCallback((speaker: SpeakerProfileItem) => {
    setPendingRenameId(speaker.id)
    setRenameDraft(speaker.name)
    setError('')
  }, [])

  const handleCancelRename = useCallback(() => {
    setPendingRenameId(null)
    setRenameDraft('')
  }, [])

  const handleConfirmRename = useCallback(async (speaker: SpeakerProfileItem) => {
    const next = renameDraft.trim()
    if (!next) {
      setError('请输入新的名称')
      return
    }
    if (next === speaker.name) {
      handleCancelRename()
      return
    }
    try {
      const updated = await settingsApi.updateSpeaker(speaker.id, { name: next })
      setSpeakers((old) => old.map((item) => (item.id === updated.id ? updated : item)))
      showToast(`已更新声纹名称：${updated.name}`)
      handleCancelRename()
    } catch (err) {
      setError(getApiErrorMessage(err, '改名失败'))
    }
  }, [renameDraft, handleCancelRename, showToast])

  return (
    <div className="min-h-screen font-display text-slate-800">
      <div className="bg-orb w-[480px] h-[480px] bg-violet-300 top-[-120px] right-[-120px]" style={{ opacity: 0.55 }} />
      <div className="bg-orb w-[560px] h-[560px] bg-cyan-200 bottom-[-150px] left-[-150px]" style={{ opacity: 0.5 }} />

      <header className="flex items-center justify-between px-4 sm:px-8 h-16 glass-panel sticky top-0 z-50 border-b-0 relative">
        <div className="flex items-center gap-3 min-w-0">
          <BrandLogo />
          <h2 className="text-slate-800 text-lg font-bold tracking-tight truncate">{brand.displayTitle}</h2>
        </div>
        <nav className="hidden md:flex items-center gap-8 absolute left-1/2 -translate-x-1/2">
          <Link className="text-slate-600 text-sm font-medium hover:text-primary transition-colors" to="/">
            首页
          </Link>
          <Link className="text-slate-600 text-sm font-medium hover:text-primary transition-colors" to="/meetings">
            会议列表
          </Link>
          <span className="text-primary text-sm font-semibold relative after:content-[''] after:absolute after:-bottom-2 after:left-0 after:w-full after:h-0.5 after:bg-primary after:rounded-full">
            声纹管理
          </span>
        </nav>
        <div className="flex items-center gap-2.5">
          <SettingsMenu variant="glass" />
          <Link
            to="/meetings"
            className="glass-button px-3 h-9 rounded-lg flex items-center gap-1.5 text-sm text-slate-600 hover:text-primary transition-colors"
          >
            <span className="material-symbols-outlined text-base">arrow_back</span>
            返回
          </Link>
        </div>
      </header>

      <main className="max-w-6xl mx-auto px-3 sm:px-6 py-6">
        <div className="glass-panel rounded-2xl p-3 sm:p-6 md:p-7 mb-6">
          <div className="flex items-start justify-between gap-4 mb-4">
            <div>
              <div className="flex items-center gap-2 mb-2">
                <span className="material-symbols-outlined text-primary text-xl">record_voice_over</span>
                <h3 className="text-slate-800 text-xl font-bold">声纹管理</h3>
              </div>
              <p className="text-[12px] leading-relaxed text-slate-500 max-w-2xl">
                本地和火山引擎的声纹分别注册、独立使用。无法匹配时保留匿名说话人标签。
              </p>
            </div>
            {loading && <span className="text-[12px] text-slate-400">加载中…</span>}
          </div>

          {error && (
            <div className="mb-4 rounded-xl border border-rose-200/70 bg-rose-500/10 px-4 py-2.5 text-[12px] text-rose-700">
              {error}
            </div>
          )}

          <div className="grid grid-cols-1 xl:grid-cols-[1.05fr_0.95fr] gap-4">
            {/* Left column - 设置开关 + 同步状态 */}
            <div className="space-y-4">
              <div className="glass-card rounded-xl p-5 space-y-4">
                <div className="flex items-start justify-between gap-4">
                  <div>
                    <span className="text-slate-800 text-base font-bold block mb-1">自动标注说话人</span>
                    <p className="text-[12px] text-slate-500 leading-relaxed">开启后，系统将自动用已录入的声纹替换会议中的发言人标签。</p>
                  </div>
                  <button
                    type="button"
                    role="switch"
                    aria-label="自动标注说话人"
                    aria-checked={Boolean(voiceprint?.autoLabelEnabled)}
                    disabled={savingSettings || !voiceprint}
                    className={`relative inline-flex h-7 w-12 items-center rounded-full transition-colors disabled:opacity-60 ${
                      voiceprint?.autoLabelEnabled ? 'bg-primary shadow-inner shadow-primary/20' : 'bg-slate-300/70'
                    }`}
                    onClick={() => voiceprint && void handleSaveSettings({ autoLabelEnabled: !voiceprint.autoLabelEnabled })}
                  >
                    <span
                      className={`inline-block h-5 w-5 rounded-full bg-white shadow transition-transform ${
                        voiceprint?.autoLabelEnabled ? 'translate-x-6' : 'translate-x-1'
                      }`}
                    />
                  </button>
                </div>
                <div className="rounded-xl border border-white/20 bg-white/10 p-4">
                  <div className="flex items-center gap-2 mb-2">
                    <span className="material-symbols-outlined text-primary text-base">privacy_tip</span>
                    <span className="text-sm font-bold text-slate-800">你的说话人数据由你掌控</span>
                  </div>
                  <p className="text-[12px] text-slate-500 leading-relaxed">
                    声音样本与说话人标签仅用于后续录音中的自动识别与标注，可随时删除单个声纹或关闭自动标注开关。
                  </p>
                </div>
              </div>

              <div className="glass-card rounded-xl p-5 space-y-4">
                <div className="flex items-start justify-between gap-4">
                  <div>
                    <span className="text-slate-800 text-base font-bold block mb-1">同步说话人标签</span>
                    <p className="text-[12px] text-slate-500 leading-relaxed">在网页端和移动端同步说话人标签，用于提升自动标注效果。</p>
                  </div>
                  <button
                    type="button"
                    disabled={savingSettings || !voiceprint}
                    className={`relative inline-flex h-7 w-12 items-center rounded-full transition-colors disabled:opacity-60 ${
                      voiceprint?.syncLabelsEnabled ? 'bg-primary shadow-inner shadow-primary/20' : 'bg-slate-300/70'
                    }`}
                    onClick={() => voiceprint && void handleSaveSettings({ syncLabelsEnabled: !voiceprint.syncLabelsEnabled })}
                  >
                    <span
                      className={`inline-block h-5 w-5 rounded-full bg-white shadow transition-transform ${
                        voiceprint?.syncLabelsEnabled ? 'translate-x-6' : 'translate-x-1'
                      }`}
                    />
                  </button>
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                  <div className="rounded-xl border border-white/20 bg-white/10 px-4 py-3">
                    <div className="text-[10px] font-bold text-slate-400 uppercase tracking-widest mb-1">已录入声纹</div>
                    <div className="text-sm font-bold text-slate-800">{speakers.length} 个</div>
                  </div>
                  <div className="rounded-xl border border-white/20 bg-white/10 px-4 py-3">
                    <div className="text-[10px] font-bold text-slate-400 uppercase tracking-widest mb-1">已上传样本</div>
                    <div className="text-sm font-bold text-slate-800">{voiceprint?.sampleCount ?? 0} 份</div>
                  </div>
                  <div className="rounded-xl border border-white/20 bg-white/10 px-4 py-3">
                    <div className="text-[10px] font-bold text-slate-400 uppercase tracking-widest mb-1">最近更新</div>
                    <div className="text-sm font-bold text-slate-800">{formatDateTime(voiceprint?.lastSampleAt)}</div>
                  </div>
                </div>
              </div>
            </div>

            {/* Right column - 上传表单 */}
            <div className="space-y-4">
              <div className="glass-card rounded-xl p-5 space-y-4">
                <div>
                  <span className="text-slate-800 text-base font-bold block mb-1">上传声纹样本</span>
                  <p className="text-[12px] text-slate-500 leading-relaxed">
                    选择一段 {recognition.engine === 'volcengine' ? '5–30 秒' : '至少 3 秒'}的清晰人声音频文件（支持 mp3/wav/m4a/webm/ogg，单个不超过 {MAX_FILE_SIZE_MB} MB）。
                  </p>
                </div>

                <label className="block">
                  <span className="text-[12px] font-semibold text-slate-500 mb-1.5 block">说话人姓名</span>
                  <input
                    type="text"
                    value={name}
                    maxLength={64}
                    disabled={uploading}
                    onChange={(e) => { setName(e.target.value); setConsent(false) }}
                    placeholder="例如：张三"
                    className="glass-input w-full px-3 py-2.5 rounded-lg text-sm placeholder:text-slate-400"
                  />
                </label>

                <div>
                  <span className="text-[12px] font-semibold text-slate-500 mb-1.5 block">音频样本</span>
                  <input
                    ref={fileInputRef}
                    type="file"
                    accept={ACCEPT_TYPES}
                    className="hidden"
                    onChange={handleFileChange}
                  />
                  <button
                    type="button"
                    onClick={handlePickFile}
                    className="w-full rounded-xl border border-dashed border-primary/30 bg-white/15 hover:bg-white/25 transition-colors px-4 py-4 text-left"
                  >
                    {file ? (
                      <div className="flex items-center gap-3">
                        <div className="size-10 rounded-xl bg-primary/10 flex items-center justify-center shrink-0">
                          <span className="material-symbols-outlined text-primary">graphic_eq</span>
                        </div>
                        <div className="min-w-0">
                          <div className="text-sm font-bold text-slate-800 truncate">{file.name}</div>
                          <div className="text-[12px] text-slate-500">{fileSizeText} · 点击重新选择</div>
                        </div>
                      </div>
                    ) : (
                      <div className="flex items-center gap-3">
                        <div className="size-10 rounded-xl bg-primary/10 flex items-center justify-center shrink-0">
                          <span className="material-symbols-outlined text-primary">upload_file</span>
                        </div>
                        <div>
                          <div className="text-sm font-bold text-slate-800">点击选择音频文件</div>
                          <div className="text-[12px] text-slate-500">单人持续说话效果更好</div>
                        </div>
                      </div>
                    )}
                  </button>
                </div>

                <RecognitionSettings settings={recognition} disabled={uploading} />
                <button
                  type="button"
                  disabled={uploading || !name.trim() || !file || !payload}
                  onClick={() => void handleSubmit()}
                  className="h-10 w-full rounded-lg bg-primary text-white text-sm font-bold hover:bg-primary/90 transition-colors shadow-lg shadow-primary/20 disabled:opacity-60 disabled:cursor-not-allowed"
                >
                  {uploading ? '上传中…' : '注册声纹'}
                </button>
              </div>
            </div>
          </div>
        </div>

        <div className="glass-panel rounded-2xl p-6 md:p-7">
          <div className="flex items-center justify-between mb-4">
            <div>
              <h3 className="text-slate-800 text-lg font-bold">我的声音库</h3>
              <p className="text-[12px] text-slate-500 mt-0.5">开启自动标注后，会议仅匹配同一引擎的声纹。</p>
            </div>
            <span className="text-[12px] text-slate-500">共 {speakers.length} 个</span>
          </div>

          {speakers.length === 0 ? (
            <div className="rounded-xl border border-dashed border-slate-300/70 bg-white/30 p-8 text-center">
              <div className="mx-auto size-12 rounded-2xl bg-primary/10 flex items-center justify-center mb-3">
                <span className="material-symbols-outlined text-primary">graphic_eq</span>
              </div>
              <div className="text-sm font-bold text-slate-800 mb-1">还没有声纹</div>
              <div className="text-[12px] text-slate-500">
                在右上方上传一段成员的音频样本，下次会议中即可自动把发言人替换成真实姓名。
              </div>
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3">
              {speakers.map((speaker) => {
                const isRenaming = pendingRenameId === speaker.id
                const isDeleting = pendingDeleteId === speaker.id
                return (
                  <div
                    key={speaker.id}
                    className="glass-card rounded-xl p-4 flex items-start gap-3"
                  >
                    <div className="size-11 rounded-xl bg-primary/10 flex items-center justify-center shrink-0">
                      <span className="material-symbols-outlined text-primary">person</span>
                    </div>
                    <div className="flex-1 min-w-0">
                      {isRenaming ? (
                        <div className="space-y-2">
                          <input
                            aria-label="修改说话人姓名"
                            value={renameDraft}
                            onChange={(e) => setRenameDraft(e.target.value)}
                            maxLength={64}
                            autoFocus
                            className="glass-input w-full px-2.5 py-1.5 rounded-md text-sm"
                          />
                          <div className="flex justify-end gap-2">
                            <button
                              type="button"
                              onClick={handleCancelRename}
                              className="text-[12px] text-slate-500 hover:text-slate-700 px-2 py-1 rounded"
                            >
                              取消
                            </button>
                            <button
                              type="button"
                              onClick={() => void handleConfirmRename(speaker)}
                              className="text-[12px] text-primary font-bold px-2 py-1 rounded hover:bg-primary/10"
                            >
                              保存
                            </button>
                          </div>
                        </div>
                      ) : (
                        <>
                          <div className="flex items-center gap-2 mb-0.5">
                            <span className="text-sm font-bold text-slate-800 truncate">{speaker.name}</span>
                            <span className="shrink-0 text-xs text-slate-600">{speaker.recognitionEngine === 'volcengine' ? '火山引擎' : '本地'}</span>
                            {speaker.hasEmbedding ? (
                              <span className="text-[10px] font-bold uppercase tracking-wider text-emerald-600 bg-emerald-500/10 px-1.5 py-0.5 rounded">
                                已就绪
                              </span>
                            ) : (
                              <span className="text-[10px] font-bold uppercase tracking-wider text-amber-600 bg-amber-500/10 px-1.5 py-0.5 rounded">
                                待补样本
                              </span>
                            )}
                          </div>
                          <div className="text-[12px] text-slate-500">注册于 {formatDateTime(speaker.createdAt)}</div>
                          <div className="mt-2 flex gap-3">
                            <button
                              type="button"
                              onClick={() => handleStartRename(speaker)}
                              className="text-[12px] text-slate-500 hover:text-primary"
                            >
                              改名
                            </button>
                            <button
                              type="button"
                              disabled={isDeleting}
                              onClick={() => void handleDelete(speaker)}
                              className="text-[12px] text-rose-500 hover:text-rose-600 disabled:opacity-60"
                            >
                              {isDeleting ? '删除中…' : '删除'}
                            </button>
                          </div>
                        </>
                      )}
                    </div>
                  </div>
                )
              })}
            </div>
          )}
        </div>
      </main>

      {toast && (
        <div className="fixed top-20 left-1/2 -translate-x-1/2 z-[80]">
          <div className="glass-panel rounded-xl px-4 py-2.5 text-[13px] font-medium text-slate-700 shadow-lg flex items-center gap-2">
            <span className="material-symbols-outlined text-primary text-base">check_circle</span>
            {toast}
          </div>
        </div>
      )}
    </div>
  )
}
