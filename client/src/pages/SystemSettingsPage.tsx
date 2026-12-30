import { useCallback, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import SettingsMenu from '../components/SettingsMenu'
import BrandLogo from '../components/BrandLogo'
import { useBrand } from '../hooks/useBrand'
import {
  brandApi,
  hotwordApi,
  systemSettingsApi,
  type HotwordConfig,
  type SystemSettings,
  type SystemSettingsProbeResult,
} from '../services/api'
import {
  LOGO_ACCEPT,
  formatDisplayTitle,
  validateCustomerNameInput,
  validateLogoFile,
} from '../utils/brand'
import {
  dedupeHotwordText,
  downloadHotwordCsv,
  mergeHotwordContent,
  parseHotwordEntries,
} from '../utils/hotwords'
import {
  DEFAULT_SYSTEM_SETTINGS,
  buildModelSettingsPayload,
  onlineUsesLocalAddress,
  validateSystemSettings,
} from '../utils/systemSettings'

type ProbeItem = SystemSettingsProbeResult['summary']
type RealtimeField = 'realtimeAllowed' | 'realtimeDefault'

function getApiErrorMessage(err: unknown, fallback: string) {
  return (err as { response?: { data?: { error?: string } } })?.response?.data?.error || fallback
}

function ProbeStatusCard({ title, item, loading }: { title: string; item?: ProbeItem; loading: boolean }) {
  const dotClass = loading
    ? 'bg-amber-400 animate-pulse'
    : item
      ? item.ok ? 'bg-emerald-500' : 'bg-amber-500'
      : 'bg-slate-300'
  const statusText = loading
    ? '正在测试…'
    : item
      ? item.ok ? '连接正常' : '连接异常'
      : '尚未测试'
  const statusTextClass = loading || !item
    ? 'text-slate-500'
    : item.ok ? 'text-emerald-700' : 'text-amber-700'

  return (
    <div className="rounded-xl bg-white/70 border border-white/80 p-3.5 space-y-2">
      <div className="flex items-center justify-between gap-3">
        <span className="text-sm font-bold text-slate-700">{title}</span>
        <span className={`inline-flex items-center gap-1.5 text-xs font-semibold ${statusTextClass}`}>
          <span className={`h-2 w-2 rounded-full ${dotClass}`} />
          {statusText}
        </span>
      </div>
      <p className="text-xs text-slate-500">
        {item ? `模型：${item.model || '—'} · 延迟：${Math.round(Number(item.latencyMs || 0))} ms` : '测试前会先保存当前模型与接口配置'}
      </p>
      {item?.detail && <p className="text-xs text-slate-600 leading-relaxed break-words">{item.detail}</p>}
    </div>
  )
}

export default function SystemSettingsPage() {
  const { brand, apply: applyBrand } = useBrand()
  const [settings, setSettings] = useState<SystemSettings>(DEFAULT_SYSTEM_SETTINGS)
  const [onlineSummaryApiKeyInput, setOnlineSummaryApiKeyInput] = useState('')
  const [onlineAsrApiKeyInput, setOnlineAsrApiKeyInput] = useState('')
  const [loaded, setLoaded] = useState(false)
  const [loading, setLoading] = useState(false)
  const [savingModel, setSavingModel] = useState(false)
  const [probing, setProbing] = useState(false)
  const [savingRealtime, setSavingRealtime] = useState<RealtimeField | null>(null)
  const [error, setError] = useState('')
  const [modelNotice, setModelNotice] = useState('')
  const [realtimeNotice, setRealtimeNotice] = useState('')
  const [probeResult, setProbeResult] = useState<SystemSettingsProbeResult | null>(null)
  const [customerNameInput, setCustomerNameInput] = useState(brand.customerName)
  const [logoFile, setLogoFile] = useState<File | null>(null)
  const [logoPreviewFailed, setLogoPreviewFailed] = useState(false)
  const [uploadingLogo, setUploadingLogo] = useState(false)
  const [savingBrand, setSavingBrand] = useState(false)
  const [logoNotice, setLogoNotice] = useState('')
  const [nameNotice, setNameNotice] = useState('')
  const [brandError, setBrandError] = useState('')
  const logoInputRef = useRef<HTMLInputElement>(null)
  const [hwConfig, setHwConfig] = useState<HotwordConfig>({ enabled: true, lists: [] })
  const [hwLoaded, setHwLoaded] = useState(false)
  const [hwSaving, setHwSaving] = useState(false)
  const [hwNotice, setHwNotice] = useState('')
  const [hwError, setHwError] = useState('')
  const [selectedHwListId, setSelectedHwListId] = useState('')
  const [hwDropdownOpen, setHwDropdownOpen] = useState(false)
  const hwDropdownRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!hwDropdownOpen) return
    function handleOutside(event: MouseEvent | TouchEvent) {
      if (hwDropdownRef.current && !hwDropdownRef.current.contains(event.target as Node)) {
        setHwDropdownOpen(false)
      }
    }
    function handleKey(event: KeyboardEvent) {
      if (event.key === 'Escape') setHwDropdownOpen(false)
    }
    document.addEventListener('mousedown', handleOutside)
    document.addEventListener('touchstart', handleOutside)
    document.addEventListener('keydown', handleKey)
    return () => {
      document.removeEventListener('mousedown', handleOutside)
      document.removeEventListener('touchstart', handleOutside)
      document.removeEventListener('keydown', handleKey)
    }
  }, [hwDropdownOpen])

  useEffect(() => {
    setCustomerNameInput(brand.customerName)
  }, [brand.customerName])

  useEffect(() => {
    setLogoPreviewFailed(false)
  }, [brand.logoUrl])

  const loadSettings = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      const data = await systemSettingsApi.get()
      setSettings({ ...DEFAULT_SYSTEM_SETTINGS, ...data })
      setOnlineSummaryApiKeyInput('')
      setOnlineAsrApiKeyInput('')
      setLoaded(true)
    } catch (err) {
      setLoaded(false)
      setError(getApiErrorMessage(err, '系统配置加载失败，请重试'))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void loadSettings()
  }, [loadSettings])

  const loadHotwords = useCallback(async () => {
    setHwError('')
    try {
      const data = await hotwordApi.get()
      const lists = data.lists || []
      setHwConfig({ enabled: data.enabled, lists, effectiveCount: data.effectiveCount })
      setSelectedHwListId((prev) => (prev && lists.some((item) => item.id === prev) ? prev : lists[0]?.id || ''))
      setHwLoaded(true)
    } catch (err) {
      setHwLoaded(false)
      setHwError(getApiErrorMessage(err, '热词配置加载失败'))
    }
  }, [])

  useEffect(() => {
    void loadHotwords()
  }, [loadHotwords])

  function countHotwordLines(content: string) {
    return content.split('\n').filter((line) => line.split('#')[0].trim()).length
  }

  function updateHotwordList(id: string, patch: Partial<HotwordConfig['lists'][number]>) {
    setHwConfig((prev) => ({
      ...prev,
      lists: prev.lists.map((item) => (item.id === id ? { ...item, ...patch } : item)),
    }))
    setHwNotice('')
  }

  function addHotwordList() {
    const localId = `hw_${Date.now().toString(36)}`
    setHwConfig((prev) => ({
      ...prev,
      lists: [
        ...prev.lists,
        { id: localId, name: `自定义热词表 ${prev.lists.length + 1}`, enabled: true, content: '' },
      ],
    }))
    setSelectedHwListId(localId)
    setHwDropdownOpen(false)
    setHwNotice('')
  }

  function removeHotwordList(id: string) {
    if (!window.confirm('确定删除这张热词表吗？保存后生效。')) return
    const remaining = hwConfig.lists.filter((item) => item.id !== id)
    setHwConfig((prev) => ({ ...prev, lists: prev.lists.filter((item) => item.id !== id) }))
    if (selectedHwListId === id) {
      setSelectedHwListId(remaining[0]?.id || '')
    }
    setHwNotice('')
  }

  async function importHotwordCsv(listId: string, file: File | null) {
    if (!file) return
    setHwError('')
    try {
      const text = await file.text()
      const target = hwConfig.lists.find((item) => item.id === listId)
      if (!target) return
      const merged = mergeHotwordContent(target.content, text)
      updateHotwordList(listId, { content: merged })
      setHwNotice(`已导入「${file.name}」并自动去重，点击“保存热词配置”生效`)
    } catch {
      setHwError('CSV 文件读取失败，请重试')
    }
  }

  async function saveHotwords() {
    setHwSaving(true)
    setHwError('')
    try {
      const cleanLists = hwConfig.lists.map((item) => ({ ...item, content: dedupeHotwordText(item.content) }))
      const saved = await hotwordApi.save({ enabled: hwConfig.enabled, lists: cleanLists })
      setHwConfig({ enabled: saved.enabled, lists: saved.lists, effectiveCount: saved.effectiveCount })
      setHwNotice('热词配置已保存，立即生效')
    } catch (err) {
      setHwError(getApiErrorMessage(err, '热词配置保存失败'))
    } finally {
      setHwSaving(false)
    }
  }

  function updateModelField<K extends keyof SystemSettings>(key: K, value: SystemSettings[K]) {
    setSettings((prev) => ({ ...prev, [key]: value }))
    setModelNotice('')
  }

  function applySavedModel(saved: SystemSettings) {
    setSettings((prev) => ({
      ...prev,
      ...saved,
      onlineSummaryHasKey: Boolean(saved.onlineSummaryHasKey),
      onlineAsrHasKey: Boolean(saved.onlineAsrHasKey),
    }))
    setOnlineSummaryApiKeyInput('')
    setOnlineAsrApiKeyInput('')
    setLoaded(true)
  }

  function modelFormValues() {
    return {
      ...settings,
      onlineSummaryApiKey: onlineSummaryApiKeyInput,
      onlineAsrApiKey: onlineAsrApiKeyInput,
    }
  }

  async function saveModelFields() {
    const fields = modelFormValues()
    const validationError = validateSystemSettings(fields)
    if (validationError) {
      setError(validationError)
      return null
    }
    const payload = buildModelSettingsPayload(fields)
    const saved = await systemSettingsApi.save(payload)
    applySavedModel(saved)
    return saved
  }

  async function handleSaveModel() {
    setError('')
    setModelNotice('')
    const validationError = validateSystemSettings(modelFormValues())
    if (validationError) {
      setError(validationError)
      return
    }
    setSavingModel(true)
    try {
      const saved = await saveModelFields()
      if (saved) setModelNotice('已保存，立即生效')
    } catch (err) {
      setError(getApiErrorMessage(err, '模型配置保存失败'))
    } finally {
      setSavingModel(false)
    }
  }

  async function handleProbe() {
    setError('')
    setModelNotice('')
    const validationError = validateSystemSettings(modelFormValues())
    if (validationError) {
      setError(validationError)
      return
    }
    setProbing(true)
    try {
      const saved = await saveModelFields()
      if (!saved) return
      const result = await systemSettingsApi.probe()
      setProbeResult(result)
      setModelNotice('配置已保存，连接测试完成')
    } catch (err) {
      setError(getApiErrorMessage(err, '连接测试失败'))
    } finally {
      setProbing(false)
    }
  }

  function selectModelMode(mode: 'local' | 'online') {
    setSettings((prev) => ({ ...prev, modelMode: mode }))
    setModelNotice('已切换选择，请点击底部“保存模型配置”生效')
    setError('')
  }

  async function handleRealtimeToggle(field: RealtimeField, next: boolean) {
    if (!loaded || savingRealtime) return
    const previous = settings[field]
    setSettings((old) => ({ ...old, [field]: next }))
    setSavingRealtime(field)
    setError('')
    setRealtimeNotice('')
    try {
      const saved = await systemSettingsApi.save({ [field]: next })
      setSettings((old) => ({
        ...old,
        [field]: typeof saved?.[field] === 'boolean' ? saved[field] : next,
      }))
      setRealtimeNotice('已保存，对新建会议立即生效')
    } catch (err) {
      setSettings((old) => ({ ...old, [field]: previous }))
      setError(getApiErrorMessage(err, '实时转写配置保存失败'))
    } finally {
      setSavingRealtime(null)
    }
  }

  function handleLogoFileChange(file: File | null) {
    setLogoNotice('')
    if (!file) {
      setLogoFile(null)
      return
    }
    const validationError = validateLogoFile(file)
    if (validationError) {
      setBrandError(validationError)
      setLogoFile(null)
      if (logoInputRef.current) logoInputRef.current.value = ''
      return
    }
    setBrandError('')
    setLogoFile(file)
  }

  async function handleUploadLogo() {
    setBrandError('')
    setLogoNotice('')
    if (!logoFile) {
      setBrandError('请先选择要上传的 Logo 图片')
      return
    }
    const validationError = validateLogoFile(logoFile)
    if (validationError) {
      setBrandError(validationError)
      return
    }
    setUploadingLogo(true)
    try {
      const saved = await brandApi.uploadLogo(logoFile)
      applyBrand(saved)
      setLogoFile(null)
      if (logoInputRef.current) logoInputRef.current.value = ''
      setLogoNotice('Logo 已更新')
    } catch (err) {
      setBrandError(getApiErrorMessage(err, 'Logo 上传失败'))
    } finally {
      setUploadingLogo(false)
    }
  }

  async function handleSaveBrand() {
    const validationError = validateCustomerNameInput(customerNameInput)
    if (validationError) {
      setBrandError(validationError)
      setNameNotice('')
      return
    }
    setSavingBrand(true)
    setBrandError('')
    setNameNotice('')
    try {
      const saved = await brandApi.save(customerNameInput.trim())
      applyBrand(saved)
      setCustomerNameInput(saved.customerName)
      setNameNotice('客户名称已保存')
    } catch (err) {
      setBrandError(getApiErrorMessage(err, '品牌名称保存失败'))
    } finally {
      setSavingBrand(false)
    }
  }

  const modelBusy = savingModel || probing

  return (
    <div className="min-h-screen font-display text-slate-800">
      <div className="bg-orb w-[480px] h-[480px] bg-violet-300 top-[-120px] right-[-120px]" style={{ opacity: 0.55 }} />
      <div className="bg-orb w-[560px] h-[560px] bg-cyan-200 bottom-[-150px] left-[-150px]" style={{ opacity: 0.5 }} />

      <header className="flex items-center justify-between px-4 sm:px-8 h-16 glass-panel sticky top-0 z-50 border-b-0 relative rounded-none">
        <div className="flex items-center gap-3 min-w-0">
          <BrandLogo />
          <h2 className="text-slate-800 text-lg font-bold tracking-tight truncate">{brand.displayTitle}</h2>
        </div>
        <nav className="hidden md:flex items-center gap-8 absolute left-1/2 -translate-x-1/2">
          <Link className="text-slate-600 text-sm font-medium hover:text-primary transition-colors" to="/">首页</Link>
          <Link className="text-slate-600 text-sm font-medium hover:text-primary transition-colors" to="/meetings">我的会议</Link>
          <span className="text-primary text-sm font-semibold relative after:content-[''] after:absolute after:-bottom-2 after:left-0 after:w-full after:h-0.5 after:bg-primary after:rounded-full">系统配置</span>
        </nav>
        <div className="flex items-center gap-2.5">
          <SettingsMenu variant="glass" />
          <Link
            to="/meetings"
            className="glass-button px-3 h-9 rounded-lg flex items-center gap-1.5 text-sm text-slate-600 hover:text-primary transition-colors"
          >
            <span className="material-symbols-outlined text-base">arrow_back</span>
            <span className="hidden sm:inline">返回我的会议</span>
          </Link>
        </div>
      </header>

      <main className="max-w-5xl mx-auto px-4 sm:px-6 py-6 space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="flex items-center gap-2">
              <span className="material-symbols-outlined text-primary text-2xl">settings_suggest</span>
              <h1 className="text-2xl font-bold text-slate-800">系统配置</h1>
            </div>
            <p className="text-sm text-slate-500 mt-1">配置模型运行模式、离线识别接口与实时转写策略，保存后对新建会议生效。</p>
          </div>
          {loading && <span className="text-xs text-slate-500">正在加载配置…</span>}
          {!loading && !loaded && (
            <button type="button" onClick={() => void loadSettings()} className="glass-button px-3 py-2 rounded-xl text-xs font-semibold text-primary">
              重新加载
            </button>
          )}
        </div>

        <section className="glass-panel rounded-2xl p-4 sm:p-6 space-y-5">
          <div>
            <div className="flex items-center gap-2">
              <span className="material-symbols-outlined text-primary">branding_watermark</span>
              <h2 className="text-lg font-bold text-slate-800">品牌与标题</h2>
            </div>
            <p className="text-xs text-slate-500 mt-2">自定义左上角 Logo、客户名称和浏览器标签页标题；标题格式为“客户名称 · 智能会议助手”，客户名称留空时仅显示系统名称。</p>
          </div>

          {brandError && (
            <div role="alert" className="rounded-xl border border-rose-200/70 bg-rose-500/10 px-4 py-2.5 text-xs text-rose-700">
              {brandError}
            </div>
          )}

          <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
            <div className="rounded-xl bg-white/55 border border-white/80 p-4 space-y-4">
              <div className="flex items-center gap-4">
                <div className="size-16 rounded-xl border border-slate-200 bg-white flex items-center justify-center overflow-hidden shrink-0 shadow-sm">
                  {brand.logoUrl && !logoPreviewFailed ? (
                    <img
                      src={brand.logoUrl}
                      alt={brand.displayTitle}
                      className="size-full object-contain rounded-xl bg-white p-1"
                      onError={() => setLogoPreviewFailed(true)}
                    />
                  ) : (
                    <span className="material-symbols-outlined text-primary text-3xl">image</span>
                  )}
                </div>
                <div className="min-w-0">
                  <p className="text-sm font-bold text-slate-800">品牌 Logo</p>
                  <p className="text-xs text-slate-500 mt-1 leading-relaxed">支持 PNG、JPG、JPEG、WEBP，文件不超过 2MB。</p>
                </div>
              </div>

              <input
                ref={logoInputRef}
                type="file"
                accept={LOGO_ACCEPT}
                disabled={uploadingLogo}
                onChange={(e) => handleLogoFileChange(e.target.files?.[0] || null)}
                className="block w-full text-xs text-slate-600 file:mr-3 file:rounded-lg file:border-0 file:bg-primary/10 file:px-3 file:py-2 file:text-xs file:font-semibold file:text-primary hover:file:bg-primary/15 cursor-pointer"
              />
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div aria-live="polite" className="text-xs text-emerald-700 font-medium">
                  {logoNotice || (logoFile ? `已选择：${logoFile.name}` : '')}
                </div>
                <button
                  type="button"
                  disabled={uploadingLogo || !logoFile}
                  onClick={() => void handleUploadLogo()}
                  className="px-4 py-2 rounded-xl bg-primary text-white text-xs font-bold shadow-lg shadow-primary/20 hover:bg-indigo-700 transition-all disabled:opacity-60"
                >
                  {uploadingLogo ? '上传中…' : '上传 Logo'}
                </button>
              </div>
            </div>

            <div className="rounded-xl bg-white/55 border border-white/80 p-4 space-y-4">
              <label className="block space-y-2">
                <span className="block text-xs font-bold text-slate-600">客户名称</span>
                <input
                  type="text"
                  maxLength={120}
                  value={customerNameInput}
                  onChange={(e) => {
                    setCustomerNameInput(e.target.value)
                    setNameNotice('')
                    setBrandError('')
                  }}
                  placeholder="请输入客户或单位名称（可留空）"
                  className="glass-input w-full px-3 py-2.5 text-sm text-slate-700 bg-white/60"
                />
              </label>
              <div className="rounded-xl bg-indigo-50/70 border border-primary/15 px-3 py-2.5">
                <p className="text-[11px] font-semibold text-slate-500">标题预览</p>
                <p className="text-sm font-bold text-primary mt-1 break-words">{formatDisplayTitle(customerNameInput)}</p>
              </div>
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div aria-live="polite" className="text-xs text-emerald-700 font-medium">{nameNotice}</div>
                <button
                  type="button"
                  disabled={savingBrand}
                  onClick={() => void handleSaveBrand()}
                  className="px-4 py-2 rounded-xl bg-primary text-white text-xs font-bold shadow-lg shadow-primary/20 hover:bg-indigo-700 transition-all disabled:opacity-60"
                >
                  {savingBrand ? '保存中…' : '保存品牌'}
                </button>
              </div>
            </div>
          </div>
        </section>

        {error && (
          <div role="alert" className="rounded-xl border border-rose-200/70 bg-rose-500/10 px-4 py-3 text-sm text-rose-700 flex items-center justify-between gap-3">
            <span>{error}</span>
            <button type="button" onClick={() => setError('')} className="text-xs font-semibold shrink-0 hover:underline">关闭</button>
          </div>
        )}

        <section className="glass-panel rounded-2xl p-4 sm:p-6 space-y-5">
          <div>
            <div className="flex items-center gap-2">
              <span className="material-symbols-outlined text-primary">model_training</span>
              <h2 className="text-lg font-bold text-slate-800">模型配置</h2>
            </div>
            <div className="text-xs text-slate-600 leading-relaxed mt-2 max-w-3xl space-y-1.5">
              <p>
                <span className="font-semibold text-slate-800">本地模型（默认）</span>：模型运行在本机（127.0.0.1），即使通过本机 HTTP 接口调用也属于本地模型。默认使用本机 vLLM 托管的 <code className="font-mono">qwen3.5-4b-awq</code>（总结）与 <code className="font-mono">qwen3-asr-1.7b-awq</code>（离线转写）。
              </p>
              <p>
                <span className="font-semibold text-slate-800">在线/外部模型</span>：特指公网或局域网其他机器上的模型服务，可配置独立的接口地址、模型名、接口协议与 API Key；两套地址分开保存，来回切换不会互相覆盖。
              </p>
            </div>
          </div>

          <fieldset className="space-y-3">
            <legend className="text-sm font-medium text-slate-700">模型运行模式</legend>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3" role="radiogroup" aria-label="模型运行模式">
              <label className={`flex items-start gap-3 rounded-xl border p-4 cursor-pointer transition-colors ${
                settings.modelMode === 'local' ? 'border-primary/50 bg-indigo-50/70 ring-1 ring-primary/15' : 'border-white/80 bg-white/55 hover:bg-white/75'
              }`}>
                <input
                  type="radio"
                  name="modelMode"
                  value="local"
                  checked={settings.modelMode === 'local'}
                  onChange={() => selectModelMode('local')}
                  className="mt-1 h-4 w-4 accent-primary shrink-0"
                />
                <span>
                  <span className="block text-sm font-bold text-slate-800">本地模型</span>
                  <span className="block text-xs text-slate-500 mt-1 leading-relaxed">模型在本机运行，默认连接本机 vLLM 的总结与离线转写接口（127.0.0.1），也是默认模式。</span>
                </span>
              </label>
              <label className={`flex items-start gap-3 rounded-xl border p-4 cursor-pointer transition-colors ${
                settings.modelMode === 'online' ? 'border-primary/50 bg-indigo-50/70 ring-1 ring-primary/15' : 'border-white/80 bg-white/55 hover:bg-white/75'
              }`}>
                <input
                  type="radio"
                  name="modelMode"
                  value="online"
                  checked={settings.modelMode === 'online'}
                  onChange={() => selectModelMode('online')}
                  className="mt-1 h-4 w-4 accent-primary shrink-0"
                />
                <span>
                  <span className="block text-sm font-bold text-slate-800">在线/外部模型</span>
                  <span className="block text-xs text-slate-500 mt-1 leading-relaxed">调用公网或局域网其他机器的模型服务，需填全总结与 ASR 接口地址及模型名，按需配置 API Key。</span>
                </span>
              </label>
            </div>
          </fieldset>

          <div className={`rounded-2xl border p-4 space-y-4 transition-colors ${
            settings.modelMode === 'local' ? 'border-primary/40 bg-indigo-50/40 ring-1 ring-primary/15' : 'border-white/80 bg-white/45'
          }`}>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-sm font-bold text-slate-800">本地模型服务配置（本机）</h3>
              {settings.modelMode === 'local' && (
                <span className="rounded-full bg-primary/10 px-2.5 py-0.5 text-xs font-semibold text-primary">当前使用</span>
              )}
            </div>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <label className="space-y-2">
                <span className="block text-xs font-bold text-slate-600">本机总结接口 Base URL</span>
                <input
                  type="url"
                  value={settings.localSummaryBaseUrl}
                  onChange={(e) => updateModelField('localSummaryBaseUrl', e.target.value)}
                  className="glass-input w-full px-3 py-2.5 text-sm text-slate-700 bg-white/50 focus:bg-white/80"
                  placeholder="http://127.0.0.1:8000/v1"
                />
              </label>
              <label className="space-y-2">
                <span className="block text-xs font-bold text-slate-600">本机总结模型名称</span>
                <input
                  type="text"
                  value={settings.localSummaryModel}
                  onChange={(e) => updateModelField('localSummaryModel', e.target.value)}
                  className="glass-input w-full px-3 py-2.5 text-sm text-slate-700 bg-white/50 focus:bg-white/80"
                  placeholder="qwen3.5-4b-awq"
                />
              </label>
              <label className="space-y-2">
                <span className="block text-xs font-bold text-slate-600">本机离线 ASR 接口地址</span>
                <input
                  type="url"
                  value={settings.localAsrEndpoint}
                  onChange={(e) => updateModelField('localAsrEndpoint', e.target.value)}
                  className="glass-input w-full px-3 py-2.5 text-sm text-slate-700 bg-white/50 focus:bg-white/80"
                  placeholder="http://127.0.0.1:8002/v1/audio/transcriptions"
                />
              </label>
              <label className="space-y-2">
                <span className="block text-xs font-bold text-slate-600">本机 ASR 模型名称</span>
                <input
                  type="text"
                  value={settings.localAsrModel}
                  onChange={(e) => updateModelField('localAsrModel', e.target.value)}
                  className="glass-input w-full px-3 py-2.5 text-sm text-slate-700 bg-white/50 focus:bg-white/80"
                  placeholder="qwen3-asr-1.7b-awq"
                />
              </label>
            </div>
          </div>

          <div className={`rounded-2xl border p-4 space-y-4 transition-colors ${
            settings.modelMode === 'online' ? 'border-primary/40 bg-indigo-50/40 ring-1 ring-primary/15' : 'border-white/80 bg-white/45'
          }`}>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-sm font-bold text-slate-800">在线/外部模型服务配置</h3>
              {settings.modelMode === 'online' && (
                <span className="rounded-full bg-primary/10 px-2.5 py-0.5 text-xs font-semibold text-primary">当前使用</span>
              )}
            </div>
            <p className="text-xs text-slate-500">用于公网（如 https://api.example.com/v1）或局域网其他机器的服务。启用在线模式前须完整填写 4 项接口与模型配置。</p>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <label className="space-y-2">
                <span className="block text-xs font-bold text-slate-600">在线总结接口 Base URL</span>
                <input
                  type="url"
                  value={settings.onlineSummaryBaseUrl}
                  onChange={(e) => updateModelField('onlineSummaryBaseUrl', e.target.value)}
                  className="glass-input w-full px-3 py-2.5 text-sm text-slate-700 bg-white/50 focus:bg-white/80"
                  placeholder="http://192.168.1.100:8000/v1"
                />
              </label>
              <label className="space-y-2">
                <span className="block text-xs font-bold text-slate-600">在线总结模型名称</span>
                <input
                  type="text"
                  value={settings.onlineSummaryModel}
                  onChange={(e) => updateModelField('onlineSummaryModel', e.target.value)}
                  className="glass-input w-full px-3 py-2.5 text-sm text-slate-700 bg-white/50 focus:bg-white/80"
                  placeholder="模型名称，如 qwen3.5-4b-awq"
                />
              </label>
              <label className="space-y-2">
                <span className="block text-xs font-bold text-slate-600">在线离线 ASR 接口地址</span>
                <input
                  type="url"
                  value={settings.onlineAsrEndpoint}
                  onChange={(e) => updateModelField('onlineAsrEndpoint', e.target.value)}
                  className="glass-input w-full px-3 py-2.5 text-sm text-slate-700 bg-white/50 focus:bg-white/80"
                  placeholder="https://.../v1/audio/transcriptions"
                />
              </label>
              <label className="space-y-2">
                <span className="block text-xs font-bold text-slate-600">在线 ASR 模型名称</span>
                <input
                  type="text"
                  value={settings.onlineAsrModel}
                  onChange={(e) => updateModelField('onlineAsrModel', e.target.value)}
                  className="glass-input w-full px-3 py-2.5 text-sm text-slate-700 bg-white/50 focus:bg-white/80"
                  placeholder="模型名称，如 qwen3-asr-1.7b-awq"
                />
              </label>
              <label className="space-y-2">
                <span className="block text-xs font-bold text-slate-600">在线 ASR 接口协议</span>
                <select
                  value={settings.onlineAsrApiStyle}
                  onChange={(e) => updateModelField('onlineAsrApiStyle', e.target.value as 'openai' | 'vllm')}
                  className="glass-input w-full px-3 py-2.5 text-sm text-slate-700 bg-white/50 focus:bg-white/80"
                >
                  <option value="openai">openai（标准 multipart 转写）</option>
                  <option value="vllm">vllm（vLLM 扩展转写协议）</option>
                </select>
              </label>
            </div>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <label className="space-y-2">
                <span className="block text-xs font-bold text-slate-600">总结接口 API Key</span>
                <input
                  type="password"
                  autoComplete="new-password"
                  value={onlineSummaryApiKeyInput}
                  onChange={(e) => {
                    setOnlineSummaryApiKeyInput(e.target.value)
                    setModelNotice('')
                  }}
                  className="glass-input w-full px-3 py-2.5 text-sm text-slate-700 bg-white/50 focus:bg-white/80"
                  placeholder={settings.onlineSummaryHasKey ? '已保存密钥，留空则不修改' : '未设置（如接口免密可留空）'}
                />
              </label>
              <label className="space-y-2">
                <span className="block text-xs font-bold text-slate-600">离线 ASR API Key</span>
                <input
                  type="password"
                  autoComplete="new-password"
                  value={onlineAsrApiKeyInput}
                  onChange={(e) => {
                    setOnlineAsrApiKeyInput(e.target.value)
                    setModelNotice('')
                  }}
                  className="glass-input w-full px-3 py-2.5 text-sm text-slate-700 bg-white/50 focus:bg-white/80"
                  placeholder={settings.onlineAsrHasKey ? '已保存密钥，留空则不修改' : '未设置（如接口免密可留空）'}
                />
              </label>
            </div>
            {settings.modelMode === 'online' && onlineUsesLocalAddress(settings) && (
              <div className="rounded-xl border border-amber-200/70 bg-amber-50/80 px-3 py-2">
                <p className="text-amber-700 text-xs">检测到在线配置中填写了 127.0.0.1/localhost 本机地址；按系统定义本机接口属于本地模型，建议切换到“本地模型”模式。</p>
              </div>
            )}
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            <ProbeStatusCard title="总结服务" item={probeResult?.summary} loading={probing} />
            <ProbeStatusCard title="离线 ASR 服务" item={probeResult?.asr} loading={probing} />
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
            <div aria-live="polite" className="text-xs text-emerald-700 font-medium">{modelNotice}</div>
            <div className="flex flex-wrap items-center gap-3 ml-auto">
              <button
                type="button"
                disabled={modelBusy}
                onClick={() => void handleProbe()}
                className="glass-button px-4 py-2.5 rounded-xl text-sm font-semibold text-primary disabled:opacity-60"
              >
                {probing ? '测试中…' : '测试连接'}
              </button>
              <button
                type="button"
                disabled={modelBusy}
                onClick={() => void handleSaveModel()}
                className="px-5 py-2.5 rounded-xl bg-primary text-white text-sm font-bold shadow-lg shadow-primary/20 hover:bg-indigo-700 transition-all disabled:opacity-60"
              >
                {savingModel ? '保存中…' : '保存模型配置'}
              </button>
            </div>
          </div>
        </section>

        <section className="glass-panel rounded-2xl p-4 sm:p-6 space-y-5">
          <div>
            <div className="flex items-center gap-2">
              <span className="material-symbols-outlined text-primary">subtitles</span>
              <h2 className="text-lg font-bold text-slate-800">实时转写配置</h2>
            </div>
            <p className="text-xs text-slate-500 mt-2">开关点击后自动保存；识别选项在页面加载时读取，对新建会议立即生效。</p>
          </div>

          {realtimeNotice && <p aria-live="polite" className="text-xs text-emerald-700 font-medium">{realtimeNotice}</p>}

          <div className="space-y-4">
            <label className={`flex items-center justify-between gap-4 rounded-xl bg-white/55 border border-white/80 p-4 ${loaded && !savingRealtime ? 'cursor-pointer' : ''}`}>
              <span>
                <span className="block text-sm font-bold text-slate-800">允许实时转写</span>
                <span className="block text-xs text-slate-500 mt-1 leading-relaxed">关闭后服务端拒绝所有实时字幕连接，会议仅录音，仍可会后转写。</span>
              </span>
              <input
                type="checkbox"
                role="switch"
                aria-label="允许实时转写"
                checked={settings.realtimeAllowed}
                disabled={!loaded || savingRealtime !== null}
                onChange={(e) => void handleRealtimeToggle('realtimeAllowed', e.target.checked)}
                className="sr-only peer"
              />
              <span className="relative shrink-0 w-11 h-6 rounded-full bg-slate-400 peer-checked:bg-primary peer-disabled:bg-slate-300 peer-focus-visible:ring-2 peer-focus-visible:ring-offset-2 peer-focus-visible:ring-indigo-500 after:absolute after:top-0.5 after:left-0.5 after:w-5 after:h-5 after:bg-white after:rounded-full after:transition-transform peer-checked:after:translate-x-full" />
            </label>

            <label className={`flex items-center justify-between gap-4 rounded-xl bg-white/55 border border-white/80 p-4 ${
              loaded && settings.realtimeAllowed && !savingRealtime ? 'cursor-pointer' : ''
            }`}>
              <span>
                <span className="block text-sm font-bold text-slate-800">新会议默认开启实时转写</span>
                <span className="block text-xs text-slate-500 mt-1 leading-relaxed">开启后新建会议默认勾选实时转写；关闭则默认只录音。</span>
              </span>
              <input
                type="checkbox"
                role="switch"
                aria-label="新会议默认开启实时转写"
                checked={settings.realtimeAllowed && settings.realtimeDefault}
                disabled={!loaded || savingRealtime !== null || !settings.realtimeAllowed}
                onChange={(e) => void handleRealtimeToggle('realtimeDefault', e.target.checked)}
                className="sr-only peer"
              />
              <span className="relative shrink-0 w-11 h-6 rounded-full bg-slate-400 peer-checked:bg-primary peer-disabled:bg-slate-300 peer-focus-visible:ring-2 peer-focus-visible:ring-offset-2 peer-focus-visible:ring-indigo-500 after:absolute after:top-0.5 after:left-0.5 after:w-5 after:h-5 after:bg-white after:rounded-full after:transition-transform peer-checked:after:translate-x-full" />
            </label>
          </div>
        </section>

        <section className="glass-panel rounded-2xl p-4 sm:p-6 space-y-5">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div>
              <div className="flex items-center gap-2">
                <span className="material-symbols-outlined text-primary">menu_book</span>
                <h2 className="text-lg font-bold text-slate-800">热词表配置</h2>
              </div>
              <p className="text-xs text-slate-500 mt-2">通过下拉选择要编辑的热词表，菜单中直接显示各表启用状态；每张表有独立启用开关，启用多张即合并生效。保存后无需重启。</p>
            </div>
            <label className={`flex items-center gap-3 shrink-0 rounded-xl bg-white/55 border border-white/80 px-4 py-3 ${hwLoaded && !hwSaving ? 'cursor-pointer' : ''}`}>
              <span className="text-sm font-bold text-slate-800">启用热词</span>
              <input
                type="checkbox"
                role="switch"
                aria-label="启用热词"
                checked={hwConfig.enabled}
                disabled={!hwLoaded || hwSaving}
                onChange={(e) => {
                  setHwConfig((prev) => ({ ...prev, enabled: e.target.checked }))
                  setHwNotice('')
                }}
                className="sr-only peer"
              />
              <span className="relative w-11 h-6 rounded-full bg-slate-400 peer-checked:bg-primary peer-disabled:bg-slate-300 after:absolute after:top-0.5 after:left-0.5 after:w-5 after:h-5 after:bg-white after:rounded-full after:transition-transform peer-checked:after:translate-x-full" />
            </label>
          </div>

          {hwError && <p className="text-xs text-red-600 font-medium">{hwError}</p>}
          {hwNotice && <p aria-live="polite" className="text-xs text-emerald-700 font-medium">{hwNotice}</p>}

          {(() => {
            const selectedList = hwConfig.lists.find((item) => item.id === selectedHwListId) || null
            return (
              <div className={`space-y-4 ${hwConfig.enabled ? '' : 'opacity-55'}`}>
                <div className="flex flex-wrap items-center gap-2.5">
                  <div ref={hwDropdownRef} className="relative flex-1 min-w-[240px] max-w-xl">
                    <button
                      type="button"
                      aria-haspopup="listbox"
                      aria-expanded={hwDropdownOpen}
                      aria-label="选择热词表"
                      disabled={!hwLoaded || hwSaving}
                      onClick={() => setHwDropdownOpen((open) => !open)}
                      className="w-full flex items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white/80 px-3.5 py-2.5 text-left hover:border-primary/40 transition-colors disabled:opacity-60"
                    >
                      {selectedList ? (
                        <span className="flex items-center gap-2.5 min-w-0">
                          <span className={`h-2 w-2 rounded-full shrink-0 ${selectedList.enabled ? 'bg-emerald-500' : 'bg-slate-400'}`} />
                          <span className="text-sm font-semibold text-slate-800 truncate">{selectedList.name}</span>
                          <span className={`shrink-0 rounded-md px-2 py-0.5 text-[11px] font-semibold ${selectedList.enabled ? 'bg-emerald-50 text-emerald-700' : 'bg-slate-100 text-slate-500'}`}>
                            {selectedList.enabled ? '已启用' : '未启用'}
                          </span>
                        </span>
                      ) : (
                        <span className="text-sm text-slate-500">暂无热词表，请点击右侧新增</span>
                      )}
                      <span className="material-symbols-outlined text-slate-400 text-lg shrink-0">
                        {hwDropdownOpen ? 'expand_less' : 'expand_more'}
                      </span>
                    </button>

                    {hwDropdownOpen && (
                      <div
                        role="listbox"
                        aria-label="热词表列表"
                        className="absolute z-30 mt-1.5 w-full rounded-xl border border-slate-200 bg-white shadow-xl py-1 max-h-72 overflow-y-auto"
                      >
                        {hwConfig.lists.length === 0 ? (
                          <p className="px-3.5 py-3 text-xs text-slate-500">暂无热词表</p>
                        ) : hwConfig.lists.map((opt) => (
                          <button
                            key={opt.id}
                            type="button"
                            role="option"
                            aria-selected={opt.id === selectedList?.id}
                            onClick={() => {
                              setSelectedHwListId(opt.id)
                              setHwDropdownOpen(false)
                            }}
                            className={`w-full flex items-center justify-between gap-3 px-3.5 py-2.5 text-left transition-colors hover:bg-indigo-50/60 ${opt.id === selectedList?.id ? 'bg-indigo-50/40' : ''}`}
                          >
                            <span className="flex items-center gap-2.5 min-w-0">
                              <span className={`h-2 w-2 rounded-full shrink-0 ${opt.enabled ? 'bg-emerald-500' : 'bg-slate-400'}`} />
                              <span className="text-sm font-medium text-slate-800 truncate">{opt.name}</span>
                            </span>
                            <span className="flex items-center gap-2 shrink-0">
                              <span className={`rounded-md px-2 py-0.5 text-[11px] font-semibold ${opt.enabled ? 'bg-emerald-50 text-emerald-700' : 'bg-slate-100 text-slate-500'}`}>
                                {opt.enabled ? '已启用' : '未启用'}
                              </span>
                              {opt.id === selectedList?.id && (
                                <span className="material-symbols-outlined text-primary text-base">check</span>
                              )}
                            </span>
                          </button>
                        ))}
                      </div>
                    )}
                  </div>

                  <button
                    type="button"
                    onClick={addHotwordList}
                    disabled={!hwLoaded || hwSaving}
                    className="px-4 py-2.5 rounded-xl bg-primary/10 text-primary text-xs font-bold hover:bg-primary/15 transition-all disabled:opacity-60"
                  >
                    新增热词表
                  </button>
                </div>

                {selectedList ? (
                  <div key={selectedList.id} className="rounded-xl bg-white/55 border border-white/80 p-4 space-y-3">
                    <div className="flex flex-wrap items-center justify-between gap-3">
                      <div className="flex flex-wrap items-center gap-2.5 flex-1 min-w-[220px]">
                        <input
                          type="text"
                          value={selectedList.name}
                          aria-label="热词表名称"
                          disabled={!hwLoaded || hwSaving}
                          onChange={(e) => updateHotwordList(selectedList.id, { name: e.target.value })}
                          placeholder="热词表名称"
                          className="flex-1 min-w-[160px] max-w-xs rounded-lg border border-slate-200 bg-white/80 px-3 py-1.5 text-sm font-semibold text-slate-800 focus:border-primary focus:outline-none"
                        />
                        <span className="text-xs text-slate-500 shrink-0">{countHotwordLines(selectedList.content)} 行词条</span>
                        <button
                          type="button"
                          onClick={() => removeHotwordList(selectedList.id)}
                          disabled={!hwLoaded || hwSaving}
                          className="px-2.5 py-1 rounded-lg text-xs font-semibold text-red-600 hover:bg-red-50 transition-colors disabled:opacity-50"
                        >
                          删除此表
                        </button>
                      </div>

                      <label className={`flex items-center gap-3 shrink-0 rounded-xl bg-white/70 border border-white/80 px-3.5 py-2 ${hwLoaded && !hwSaving ? 'cursor-pointer' : ''}`}>
                        <span className="text-xs font-bold text-slate-700">启用「{selectedList.name || '未命名热词表'}」</span>
                        <input
                          type="checkbox"
                          role="switch"
                          aria-label={`启用「${selectedList.name || '未命名热词表'}」`}
                          checked={selectedList.enabled}
                          disabled={!hwLoaded || hwSaving}
                          onChange={(e) => updateHotwordList(selectedList.id, { enabled: e.target.checked })}
                          className="sr-only peer"
                        />
                        <span className="relative shrink-0 w-11 h-6 rounded-full bg-slate-400 peer-checked:bg-primary peer-disabled:bg-slate-300 peer-focus-visible:ring-2 peer-focus-visible:ring-offset-2 peer-focus-visible:ring-indigo-500 after:absolute after:top-0.5 after:left-0.5 after:w-5 after:h-5 after:bg-white after:rounded-full after:transition-transform peer-checked:after:translate-x-full" />
                      </label>
                    </div>

                    <textarea
                      rows={7}
                      value={selectedList.content}
                      aria-label={`${selectedList.name}词条`}
                      disabled={!hwLoaded || hwSaving}
                      onChange={(e) => updateHotwordList(selectedList.id, { content: e.target.value })}
                      placeholder={'每行一个热词，可附 0-100 权重（不填默认 100），支持空格、等号、逗号分隔或 CSV 导入。例如：\n掘进头 100\n探放水 90'}
                      className="w-full rounded-xl border border-slate-200 bg-white/80 px-3 py-2.5 font-mono text-xs text-slate-700 leading-relaxed focus:border-primary focus:outline-none"
                    />
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <p className="text-[11px] text-slate-400">导入/编辑时支持逗号或空格分隔及可选权重，自动按词去重并保留最高权重。</p>
                      <div className="flex items-center gap-2">
                        <button
                          type="button"
                          onClick={() => updateHotwordList(selectedList.id, { content: dedupeHotwordText(selectedList.content) })}
                          disabled={!hwLoaded || hwSaving}
                          className="px-2.5 py-1.5 rounded-lg text-xs font-semibold text-slate-600 bg-white/70 border border-slate-200 hover:bg-white transition-colors disabled:opacity-50"
                        >
                          去重
                        </button>
                        <label className={`px-2.5 py-1.5 rounded-lg text-xs font-semibold text-primary bg-primary/10 hover:bg-primary/15 transition-colors ${!hwLoaded || hwSaving ? 'opacity-50 pointer-events-none' : 'cursor-pointer'}`}>
                          导入 CSV
                          <input
                            type="file"
                            accept=".csv,.txt,text/csv,text/plain"
                            className="hidden"
                            disabled={!hwLoaded || hwSaving}
                            onChange={(e) => {
                              const file = e.target.files?.[0] || null
                              e.target.value = ''
                              void importHotwordCsv(selectedList.id, file)
                            }}
                          />
                        </label>
                        <button
                          type="button"
                          onClick={() => downloadHotwordCsv(selectedList.name || '热词表', selectedList.content)}
                          disabled={!hwLoaded || hwSaving}
                          className="px-2.5 py-1.5 rounded-lg text-xs font-semibold text-primary bg-primary/10 hover:bg-primary/15 transition-colors disabled:opacity-50"
                        >
                          导出 CSV
                        </button>
                      </div>
                    </div>
                  </div>
                ) : (
                  <p className="text-xs text-slate-500 text-center py-4">暂无选中的热词表，请点击“新增热词表”创建。</p>
                )}
              </div>
            )
          })()}

          <div className="flex flex-wrap items-center justify-between gap-3">
            <span className="text-xs text-slate-500">
              {(() => {
                const enabledLists = hwConfig.lists.filter((item) => item.enabled)
                const wordSet = new Set<string>()
                enabledLists.forEach((item) => parseHotwordEntries(item.content).forEach((e) => {
                  if (e.weight > 0) wordSet.add(e.word)
                }))
                return `已勾选启用 ${enabledLists.length} / ${hwConfig.lists.length} 张热词表${hwConfig.enabled ? ` · 合并后共 ${wordSet.size} 个生效热词` : ' · 总开关已关闭'}`
              })()}
            </span>
            <button
              type="button"
              onClick={() => void saveHotwords()}
              disabled={!hwLoaded || hwSaving}
              className="px-4 py-2 rounded-xl bg-primary text-white text-xs font-bold shadow-lg shadow-primary/20 hover:bg-indigo-700 transition-all disabled:opacity-60"
            >
              {hwSaving ? '保存中…' : '保存热词配置'}
            </button>
          </div>
        </section>

        <section className="glass-panel rounded-2xl p-4 sm:p-6">
          <div className="flex items-center gap-2 mb-4">
            <span className="material-symbols-outlined text-primary">quick_reference_all</span>
            <h2 className="text-base font-bold text-slate-800">相关配置</h2>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
            {[
              { label: '会议总结模板管理', desc: '上传与编辑纪要 Word 模板', icon: 'article', to: '/meetings?openTemplates=1' },
              { label: '声纹管理', desc: '注册说话人声纹与标注设置', icon: 'record_voice_over', to: '/voiceprint' },
              { label: '渠道管理', desc: '企业微信与钉钉推送配置', icon: 'hub', to: '/summary?openChannelConfig=1' },
            ].map((item) => (
              <Link
                key={item.to}
                to={item.to}
                className="flex items-center gap-3 rounded-xl bg-white/55 border border-white/80 p-4 hover:bg-white/80 hover:border-primary/30 transition-colors group"
              >
                <span className="size-10 rounded-xl bg-primary/10 text-primary flex items-center justify-center shrink-0">
                  <span className="material-symbols-outlined">{item.icon}</span>
                </span>
                <span className="min-w-0 flex-1">
                  <span className="block text-sm font-bold text-slate-800 group-hover:text-primary transition-colors">{item.label}</span>
                  <span className="block text-xs text-slate-500 mt-0.5">{item.desc}</span>
                </span>
                <span className="material-symbols-outlined text-slate-400 text-lg">chevron_right</span>
              </Link>
            ))}
          </div>
        </section>
      </main>
    </div>
  )
}
