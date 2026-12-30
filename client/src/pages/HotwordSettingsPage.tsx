import { useCallback, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import SettingsMenu from '../components/SettingsMenu'
import BrandLogo from '../components/BrandLogo'
import { useBrand } from '../hooks/useBrand'
import { hotwordApi, type HotwordConfig } from '../services/api'
import {
  dedupeHotwordText,
  downloadHotwordCsv,
  mergeHotwordContent,
  parseHotwordEntries,
} from '../utils/hotwords'

function getApiErrorMessage(err: unknown, fallback: string) {
  return (err as { response?: { data?: { error?: string } } })?.response?.data?.error || fallback
}

export default function HotwordSettingsPage() {
  const { brand } = useBrand()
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
          <Link
            to="/settings"
            className="text-primary text-sm font-semibold relative after:content-[''] after:absolute after:-bottom-2 after:left-0 after:w-full after:h-0.5 after:bg-primary after:rounded-full"
          >
            系统配置
          </Link>
        </nav>
        <div className="flex items-center gap-2.5">
          <SettingsMenu variant="glass" />
          <Link
            to="/settings"
            className="glass-button px-3 h-9 rounded-lg flex items-center gap-1.5 text-sm text-slate-600 hover:text-primary transition-colors"
          >
            <span className="material-symbols-outlined text-base">arrow_back</span>
            <span className="hidden sm:inline">返回系统配置</span>
          </Link>
        </div>
      </header>

      <main className="max-w-5xl mx-auto px-4 sm:px-6 py-6 space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="flex items-center gap-2">
              <span className="material-symbols-outlined text-primary text-2xl">menu_book</span>
              <h1 className="text-2xl font-bold text-slate-800">热词表配置</h1>
            </div>
            <p className="text-sm text-slate-500 mt-1">管理多张 ASR 热词表与启用开关，支持 CSV 导入导出，保存后立即生效。</p>
          </div>
          {!hwLoaded && (
            <button type="button" onClick={() => void loadHotwords()} className="glass-button px-3 py-2 rounded-xl text-xs font-semibold text-primary">
              重新加载
            </button>
          )}
        </div>

        <section className="glass-panel rounded-2xl p-4 sm:p-6 space-y-5">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div>
              <div className="flex items-center gap-2">
                <span className="material-symbols-outlined text-primary">menu_book</span>
                <h2 className="text-lg font-bold text-slate-800">热词表启用与内容</h2>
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
                      rows={18}
                      value={selectedList.content}
                      aria-label={`${selectedList.name}词条`}
                      disabled={!hwLoaded || hwSaving}
                      onChange={(e) => updateHotwordList(selectedList.id, { content: e.target.value })}
                      placeholder={'每行一个热词，可附 0-100 权重（不填默认 100），支持空格、等号、逗号分隔或 CSV 导入。例如：\n掘进头 100\n探放水 90'}
                      className="w-full h-[52vh] min-h-[380px] max-h-[78vh] resize-y rounded-xl border border-slate-200 bg-white/80 px-3.5 py-3 font-mono text-[13px] text-slate-700 leading-6 focus:border-primary focus:outline-none"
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
      </main>
    </div>
  )
}
