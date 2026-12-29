import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { DocxEditor, type DocxEditorRef } from '@eigenpal/docx-editor-react'
import '@eigenpal/docx-editor-react/styles.css'
import {
  summaryTemplateApi,
  type SummaryTemplate,
  type TemplatePlaceholderMapping,
  type TemplatePlaceholderOption,
} from '../services/api'

interface SummaryTemplateManagerProps {
  open: boolean
  onClose: () => void
}

const emptyForm = {
  id: '',
  name: '',
  description: '',
  prompt: '',
  enabled: true,
  isDefault: false,
  placeholderSchema: '',
  templateFileName: '',
  file: null as File | null,
}

const docxMime = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'

function normalizeDocxFileName(name?: string | null) {
  const value = (name || '').trim()
  if (!value) return `summary-template-${Date.now()}.docx`
  return value.toLowerCase().endsWith('.docx') ? value : `${value}.docx`
}

async function toArrayBuffer(input: Blob | File | ArrayBuffer | null) {
  if (!input) return null
  if (input instanceof ArrayBuffer) return input
  return input.arrayBuffer()
}

const defaultPlaceholders: TemplatePlaceholderOption[] = [
  { key: '模板名称', placeholder: '{模板名称}', description: '当前总结模板名称' },
  { key: '模板描述', placeholder: '{模板描述}', description: '当前总结模板说明' },
  { key: '模板提示词', placeholder: '{模板提示词}', description: '当前总结模板提示词' },
  { key: '会议主题', placeholder: '{会议主题}', description: '会议总结主题' },
  { key: '会议日期', placeholder: '{会议日期}', description: '会议日期' },
  { key: '地点', placeholder: '{地点}', description: '会议地点，未配置时默认为线上会议' },
  { key: '参会人', placeholder: '{参会人}', description: '参会人员' },
  { key: '会议内容', placeholder: '{会议内容}', description: '结构化纪要正文' },
  { key: '核心结论', placeholder: '{核心结论}', description: '核心结论列表' },
  { key: '关键决策', placeholder: '{关键决策}', description: '关键决策列表' },
  { key: '待办事项', placeholder: '{待办事项}', description: '待办事项列表' },
  { key: '完整转录', placeholder: '{完整转录}', description: '完整转录文本' },
]

function parsePlaceholderSchema(raw?: string | null) {
  if (!raw) return { mappings: [] as TemplatePlaceholderMapping[], warnings: [] as string[], placeholders: defaultPlaceholders }
  try {
    const data = JSON.parse(raw)
    return {
      mappings: Array.isArray(data.mappings) ? data.mappings as TemplatePlaceholderMapping[] : [],
      warnings: Array.isArray(data.warnings) ? data.warnings.map(String) : [],
      placeholders: Array.isArray(data.placeholders) && data.placeholders.length > 0 ? data.placeholders as TemplatePlaceholderOption[] : defaultPlaceholders,
    }
  } catch {
    return { mappings: [] as TemplatePlaceholderMapping[], warnings: ['占位符 schema 解析失败'], placeholders: defaultPlaceholders }
  }
}

function stringifyPlaceholderSchema(
  mappings: TemplatePlaceholderMapping[],
  warnings: string[],
  placeholders: TemplatePlaceholderOption[],
) {
  return JSON.stringify({
    version: 1,
    provider: 'frontend',
    placeholders,
    mappings,
    warnings,
    updatedAt: new Date().toISOString(),
  })
}

export default function SummaryTemplateManager({ open, onClose }: SummaryTemplateManagerProps) {
  const [templates, setTemplates] = useState<SummaryTemplate[]>([])
  const [form, setForm] = useState(emptyForm)
  const [showForm, setShowForm] = useState(false)
  const [loading, setLoading] = useState(false)
  const [saving, setSaving] = useState(false)
  const [analyzing, setAnalyzing] = useState(false)
  const [applying, setApplying] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [keyword, setKeyword] = useState('')
  const [mappings, setMappings] = useState<TemplatePlaceholderMapping[]>([])
  const [schemaWarnings, setSchemaWarnings] = useState<string[]>([])
  const [placeholderOptions, setPlaceholderOptions] = useState<TemplatePlaceholderOption[]>(defaultPlaceholders)
  const [editorBuffer, setEditorBuffer] = useState<ArrayBuffer | null>(null)
  const [editorDirty, setEditorDirty] = useState(false)
  const [editorLoading, setEditorLoading] = useState(false)
  const [editorMessage, setEditorMessage] = useState('')
  const [placeholderPreviewRequested, setPlaceholderPreviewRequested] = useState(false)
  const previewMappingsKey = useMemo(
    () => JSON.stringify(mappings.map((item) => ({
      key: item.key,
      sourceText: item.sourceText,
      placeholder: item.placeholder,
      enabled: item.enabled !== false,
    }))),
    [mappings],
  )
  const editorRef = useRef<DocxEditorRef>(null)
  const placeholderBaseRef = useRef<ArrayBuffer | null>(null)
  const formRef = useRef(form)
  const editorBufferRef = useRef<ArrayBuffer | null>(null)
  // 仅在“首次挂载编辑器”时作为 documentBuffer 传入；之后所有刷新都走 loadDocumentBuffer，
  // 避免 ProseMirror 视图 destroy 后异步回调访问 null 触发 matchesNode 报错。
  const initialEditorBufferRef = useRef<ArrayBuffer | null>(null)
  const isFirstEditorMountRef = useRef(true)

  useEffect(() => {
    formRef.current = form
  }, [form])

  useEffect(() => {
    editorBufferRef.current = editorBuffer
    if (!editorBuffer) {
      // 没有 buffer 时编辑器会被卸载，下次挂载需要重新作为“首挂载”处理
      isFirstEditorMountRef.current = true
      initialEditorBufferRef.current = null
      return
    }
    if (isFirstEditorMountRef.current) {
      // 编辑器第一次挂载，由 documentBuffer prop 完成初始解析；避免再走 loadDocumentBuffer
      initialEditorBufferRef.current = editorBuffer
      isFirstEditorMountRef.current = false
      return
    }
    const ref = editorRef.current
    if (!ref) return
    let cancelled = false
    void (async () => {
      try {
        await ref.loadDocumentBuffer(editorBuffer)
        if (!cancelled) setEditorMessage('')
      } catch (err) {
        if (cancelled) return
        const message = err instanceof Error ? err.message : String(err)
        setEditorMessage(`Word 在线编辑器加载失败：${message || '未知错误'}`)
      }
    })()
    return () => {
      cancelled = true
    }
  }, [editorBuffer])

  async function loadTemplates() {
    setLoading(true)
    setError('')
    try {
      const data = await summaryTemplateApi.list()
      setTemplates(data.items || [])
    } catch (err: unknown) {
      const message = (err as { response?: { data?: { error?: string } } })?.response?.data?.error || '模板列表加载失败'
      setError(message)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    if (open) void loadTemplates()
  }, [open])

  function startCreate() {
    setForm(emptyForm)
    setMappings([])
    setSchemaWarnings([])
    setPlaceholderOptions(defaultPlaceholders)
    setEditorBuffer(null)
    setEditorDirty(false)
    setEditorMessage('上传或编辑已有模版后，可在这里直接编辑 Word 内容')
    setPlaceholderPreviewRequested(false)
    placeholderBaseRef.current = null
    setShowForm(true)
  }

  function startEdit(template: SummaryTemplate) {
    const schema = parsePlaceholderSchema(template.placeholderSchema)
    setForm({
      id: template.id,
      name: template.name,
      description: template.description || '',
      prompt: template.prompt || '',
      enabled: template.enabled,
      isDefault: template.isDefault,
      placeholderSchema: template.placeholderSchema || '',
      templateFileName: template.templateFileName || '',
      file: null,
    })
    setMappings(schema.mappings)
    setSchemaWarnings(schema.warnings)
    setPlaceholderOptions(schema.placeholders)
    setEditorBuffer(null)
    setEditorDirty(false)
    setEditorMessage('')
    setPlaceholderPreviewRequested(false)
    placeholderBaseRef.current = null
    setShowForm(true)
    void loadEditorBuffer(template.id)
  }

  async function loadEditorBuffer(templateId: string) {
    setEditorLoading(true)
    setEditorMessage('')
    try {
      const blob = await summaryTemplateApi.fileBlob(templateId)
      const buffer = await blob.arrayBuffer()
      setEditorBuffer(buffer)
      setEditorDirty(false)
    } catch {
      setEditorBuffer(null)
      setEditorDirty(false)
      setEditorMessage('Word 模版文件读取失败')
    } finally {
      setEditorLoading(false)
    }
  }

  async function persistTemplate(options?: { closeAfterSave?: boolean; fileOverride?: File | null }) {
    if (!form.name.trim()) {
      setError('模板名称不能为空')
      return null
    }
    setSaving(true)
    setError('')
    try {
      const payload = {
        name: form.name.trim(),
        description: form.description.trim(),
        prompt: form.prompt.trim(),
        enabled: form.enabled,
        isDefault: form.isDefault,
        placeholderSchema: form.placeholderSchema,
        file: options && 'fileOverride' in options ? options.fileOverride : form.file,
      }
      const saved = form.id
        ? await summaryTemplateApi.update(form.id, payload)
        : await summaryTemplateApi.create(payload)
      setForm((old) => ({
        ...old,
        id: saved.id,
        templateFileName: saved.templateFileName || options?.fileOverride?.name || old.file?.name || old.templateFileName,
        placeholderSchema: saved.placeholderSchema || old.placeholderSchema,
        file: null,
      }))
      if (options?.closeAfterSave ?? true) {
        setForm(emptyForm)
        setShowForm(false)
      }
      await loadTemplates()
      return saved
    } catch (err: unknown) {
      const message = (err as { response?: { data?: { error?: string } } })?.response?.data?.error || '保存模板失败'
      setError(message)
      return null
    } finally {
      setSaving(false)
    }
  }

  const captureEditorFile = useCallback(async () => {
    const currentForm = formRef.current
    const currentBuffer = editorBufferRef.current
    const fileName = normalizeDocxFileName(currentForm.file?.name || currentForm.templateFileName || currentForm.name)
    if (editorRef.current) {
      const buffer = await editorRef.current.save({ selective: false })
      if (buffer) return new File([buffer], fileName, { type: docxMime })
    }
    if (currentBuffer) return new File([currentBuffer], fileName, { type: docxMime })
    return currentForm.file
  }, [])

  async function toggleEnabled(template: SummaryTemplate) {
    await summaryTemplateApi.updateStatus(template.id, { enabled: !template.enabled })
    await loadTemplates()
  }

  async function copyTemplate(template: SummaryTemplate) {
    await summaryTemplateApi.copy(template.id)
    await loadTemplates()
  }

  async function deleteTemplate(template: SummaryTemplate) {
    const ok = window.confirm(`确认删除模板「${template.name}」吗？删除后，已绑定该模板的会议会解除模板关联。`)
    if (!ok) return
    setError('')
    try {
      await summaryTemplateApi.remove(template.id)
      if (form.id === template.id) {
        setForm(emptyForm)
        setMappings([])
        setSchemaWarnings([])
        setPlaceholderOptions(defaultPlaceholders)
        setEditorBuffer(null)
        setEditorDirty(false)
        setEditorMessage('')
        placeholderBaseRef.current = null
        setShowForm(false)
      }
      await loadTemplates()
    } catch (err: unknown) {
      const message = (err as { response?: { data?: { error?: string } } })?.response?.data?.error || '删除模板失败'
      setError(message)
    }
  }

  function syncMappings(nextMappings: TemplatePlaceholderMapping[], nextWarnings = schemaWarnings, nextPlaceholders = placeholderOptions) {
    setMappings(nextMappings)
    setSchemaWarnings(nextWarnings)
    setPlaceholderOptions(nextPlaceholders)
    setForm((old) => ({
      ...old,
      placeholderSchema: stringifyPlaceholderSchema(nextMappings, nextWarnings, nextPlaceholders),
    }))
  }

  async function analyzeTemplate() {
    if (!form.file && !form.id) {
      setError('请先上传或选择一个 Word 模版文件')
      return
    }
    setAnalyzing(true)
    setError('')
    try {
      const result = form.file
        ? await summaryTemplateApi.analyzePreview(form.file, { name: form.name, prompt: form.prompt })
        : await summaryTemplateApi.analyzePlaceholders(form.id)
      setForm((old) => ({ ...old, placeholderSchema: result.placeholderSchema }))
      setMappings(result.mappings || [])
      setSchemaWarnings(result.warnings || [])
      setPlaceholderOptions(result.placeholders?.length ? result.placeholders : defaultPlaceholders)
      setPlaceholderPreviewRequested(false)
      setNotice('占位符识别完成，请确认映射后点击“应用模板化”生成右侧 Word 预览')
    } catch (err: unknown) {
      const message = (err as { response?: { data?: { error?: string } } })?.response?.data?.error || '占位符识别失败'
      setError(message)
    } finally {
      setAnalyzing(false)
    }
  }

  async function applyPlaceholders() {
    if (mappings.filter((item) => item.enabled !== false).length === 0) {
      setError('请至少启用一个占位符映射')
      return
    }
    setError('')
    setPlaceholderPreviewRequested(true)
    setNotice('模板化效果已在右侧预览，点击底部“保存”后才会写入模板文件')
  }

  async function saveManagementChanges() {
    if (!showForm) {
      onClose()
      return
    }
    setApplying(true)
    setError('')
    setNotice('')
    try {
      const fileOverride = editorDirty || form.file ? await captureEditorFile() : undefined
      const saved = await persistTemplate({ closeAfterSave: false, fileOverride })
      if (!saved?.id) return
      setEditorBuffer(null)
      setEditorDirty(false)
      setEditorMessage('')
      setPlaceholderPreviewRequested(false)
      placeholderBaseRef.current = null
      await loadTemplates()
      setForm(emptyForm)
      setShowForm(false)
      onClose()
    } catch (err: unknown) {
      const message = (err as { response?: { data?: { error?: string } } })?.response?.data?.error || '保存模板配置失败'
      setError(message)
    } finally {
      setApplying(false)
    }
  }

  function updateMapping(index: number, patch: Partial<TemplatePlaceholderMapping>) {
    const next = mappings.map((item, idx) => (idx === index ? { ...item, ...patch } : item))
    syncMappings(next)
    setPlaceholderPreviewRequested(true)
  }

  function restoreOriginalEditorBuffer() {
    if (!placeholderBaseRef.current) return
    setEditorBuffer(placeholderBaseRef.current.slice(0))
    setEditorMessage('')
    setEditorLoading(false)
  }

  function handleEditorLoadError(error: Error) {
    setEditorMessage(`Word 在线编辑器加载失败：${error.message || '未知错误'}`)
  }

  async function handleTemplateFileChange(file: File | null) {
    setForm((old) => ({ ...old, file }))
    setMappings([])
    setSchemaWarnings([])
    setNotice('')
    setEditorBuffer(await toArrayBuffer(file))
    setEditorDirty(Boolean(file))
    setEditorLoading(false)
    setEditorMessage(file ? '' : '上传或编辑已有模版后，可在这里直接编辑 Word 内容')
    setPlaceholderPreviewRequested(false)
    placeholderBaseRef.current = null
    if (!file) {
      return
    }
  }

  const hasEditorBuffer = Boolean(editorBuffer)

  useEffect(() => {
    if (!showForm) return
    if (!placeholderPreviewRequested) return
    const activeMappings = mappings.filter((item) => item.enabled !== false)
    if (activeMappings.length === 0) {
      if (placeholderBaseRef.current) {
        setEditorBuffer(placeholderBaseRef.current.slice(0))
        setEditorDirty(true)
        placeholderBaseRef.current = null
      }
      return
    }
    let cancelled = false
    const refreshPlaceholderPreview = async () => {
      if (!hasEditorBuffer && !formRef.current.file) return
      setEditorLoading(true)
      setEditorMessage('')
      try {
        const baseFile = placeholderBaseRef.current
          ? new File(
            [placeholderBaseRef.current],
            normalizeDocxFileName(formRef.current.file?.name || formRef.current.templateFileName || formRef.current.name),
            { type: docxMime },
          )
          : await captureEditorFile()
        if (!baseFile) return
        if (!placeholderBaseRef.current) placeholderBaseRef.current = await baseFile.arrayBuffer()
        const blob = await summaryTemplateApi.previewPlaceholdersFromFile(baseFile, { mappings })
        if (cancelled) return
        setEditorBuffer(await blob.arrayBuffer())
        setEditorDirty(true)
      } catch {
        if (!cancelled) {
          setEditorMessage('占位符预览生成失败')
        }
      } finally {
        if (!cancelled) setEditorLoading(false)
      }
    }
    void refreshPlaceholderPreview()
    return () => {
      cancelled = true
    }
  }, [showForm, placeholderPreviewRequested, previewMappingsKey, hasEditorBuffer, mappings, captureEditorFile])

  const filteredTemplates = useMemo(() => {
    const value = keyword.trim()
    if (!value) return templates
    return templates.filter((item) => item.name.includes(value) || (item.description || '').includes(value))
  }, [keyword, templates])

  const rowIconClass = (template: SummaryTemplate, index: number) => {
    if (template.isDefault) return { wrap: 'bg-primary/10 text-primary', icon: 'article' }
    if (index % 3 === 1) return { wrap: 'bg-cyan-100 text-cyan-700', icon: 'assignment' }
    if (index % 3 === 2) return { wrap: 'bg-amber-100 text-amber-700', icon: 'article_shortcut' }
    return { wrap: 'bg-primary/10 text-primary', icon: 'article' }
  }

  if (!open) return null

  return (
    <div className="fixed inset-0 z-[101] flex items-center justify-center p-6">
      <button type="button" className="absolute inset-0 bg-slate-900/35 backdrop-blur-sm" onClick={onClose} aria-label="关闭模板管理" />
      <div className="relative w-full max-w-[calc(100vw-48px)] 2xl:max-w-[1680px] max-h-[calc(100vh-48px)] overflow-y-auto bg-white/90 backdrop-blur-xl border border-white/70 rounded-3xl shadow-2xl p-6">
        <div className="flex items-start justify-between gap-5 mb-5">
          <div>
            <div className="flex items-center gap-2 mb-2">
              <span className="material-symbols-outlined text-primary">article</span>
              <h3 className="text-xl font-bold text-slate-800">会议总结模版管理</h3>
            </div>
            <p className="text-sm text-slate-500 leading-relaxed">实施人员可上传 Word 模版，并为不同会议场景配置总结提示词。创建实时或离线会议时，可选择一个模版参与纪要生成。</p>
          </div>
          <button type="button" onClick={onClose} className="w-9 h-9 flex items-center justify-center rounded-xl bg-white/70 text-slate-400 hover:text-slate-700 hover:bg-white transition-all">
            <span className="material-symbols-outlined text-lg">close</span>
          </button>
        </div>

        <div className="rounded-2xl bg-white/60 border border-white/70 overflow-hidden">
          <div className="flex flex-col md:flex-row md:items-center justify-between gap-3 px-4 py-3 border-b border-white/70">
            <div className="flex items-center gap-2 min-w-0">
              <span className="material-symbols-outlined text-primary text-lg">view_list</span>
              <span className="text-sm font-bold text-slate-800">模版列表</span>
              <span className="text-[10px] font-bold text-slate-500 bg-white/70 border border-white/80 px-2 py-1 rounded-full">已上传 {templates.length} 个</span>
            </div>
            <div className="flex items-center gap-2">
              <div className="hidden sm:flex items-center gap-2 w-56 rounded-xl bg-white/70 border border-white/80 px-3 py-2">
                <span className="material-symbols-outlined text-slate-400 text-lg">search</span>
                <input
                  type="text"
                  value={keyword}
                  onChange={(e) => setKeyword(e.target.value)}
                  className="w-full bg-transparent text-xs text-slate-600 placeholder:text-slate-400 outline-none"
                  placeholder="搜索模版名称"
                />
              </div>
              <button type="button" onClick={startCreate} className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl bg-primary text-white text-xs font-bold shadow-lg shadow-primary/20 hover:bg-indigo-700 transition-all">
                <span className="material-symbols-outlined text-base">add</span>
                新建模版
              </button>
            </div>
          </div>

          <div className="overflow-x-auto">
            <div className="min-w-[760px]">
              <div className="grid grid-cols-[1.15fr_1fr_1.6fr_92px_190px] gap-3 px-4 py-2.5 bg-slate-50/70 text-[11px] font-bold text-slate-400">
                <div>模版名称</div>
                <div>Word 文件</div>
                <div>提示词摘要</div>
                <div>状态</div>
                <div className="text-right">操作</div>
              </div>
              <div className="divide-y divide-white/70">
                {loading && <p className="px-4 py-4 text-sm text-slate-400">加载中...</p>}
                {!loading && filteredTemplates.length === 0 && <p className="px-4 py-4 text-sm text-slate-400">暂无模版，请先新建。</p>}
                {filteredTemplates.map((template, index) => {
                  const icon = rowIconClass(template, index)
                  return (
                  <div key={template.id} className="grid grid-cols-[1.15fr_1fr_1.6fr_92px_190px] gap-3 items-center px-4 py-3 hover:bg-white/50 transition-colors">
                    <div className="min-w-0">
                      <div className="flex items-center gap-2">
                        <span className={`w-8 h-8 rounded-xl flex items-center justify-center shrink-0 ${icon.wrap}`}>
                          <span className="material-symbols-outlined text-lg">{icon.icon}</span>
                        </span>
                        <div className="min-w-0">
                          <div className="text-sm font-bold text-slate-800 truncate">{template.name}</div>
                          <div className="text-[11px] text-slate-400">{template.isDefault ? '默认模版' : template.description || '自定义模版'}</div>
                        </div>
                      </div>
                    </div>
                    <div className="text-xs text-slate-500 truncate">{template.templateFileName || '未上传'}</div>
                    <div className="text-xs text-slate-500 truncate">{template.prompt || '使用系统默认总结提示词'}</div>
                    <div>
                      <span className={`text-[10px] font-bold px-2 py-1 rounded-full border ${template.enabled ? 'text-emerald-700 bg-emerald-100 border-emerald-200' : 'text-slate-500 bg-slate-100 border-slate-200'}`}>
                        {template.enabled ? '已启用' : '已停用'}
                      </span>
                    </div>
                    <div className="flex items-center justify-end gap-1.5">
                      <button type="button" className="px-2.5 py-1.5 rounded-lg bg-white/70 border border-white/80 text-xs font-medium text-primary hover:bg-primary/10 transition-colors" onClick={() => startEdit(template)}>编辑</button>
                      <button type="button" className="px-2.5 py-1.5 rounded-lg bg-white/70 border border-white/80 text-xs font-medium text-slate-500 hover:bg-white transition-colors" onClick={() => void copyTemplate(template)}>复制</button>
                      <button type="button" className="px-2.5 py-1.5 rounded-lg bg-white/70 border border-white/80 text-xs font-medium text-rose-500 hover:bg-rose-50 transition-colors" onClick={() => void deleteTemplate(template)}>删除</button>
                      <button
                        type="button"
                        className={`px-2.5 py-1.5 rounded-lg bg-white/70 border border-white/80 text-xs font-medium transition-colors ${template.enabled ? 'text-slate-500 hover:bg-white' : 'text-emerald-700 hover:bg-emerald-50'}`}
                        onClick={() => void toggleEnabled(template)}
                      >
                        {template.enabled ? '停用' : '启用'}
                      </button>
                    </div>
                  </div>
                  )
                })}
              </div>
            </div>
          </div>
        </div>

        {showForm && (
          <div className="mt-4 rounded-2xl bg-white/60 border border-primary/20 shadow-inner shadow-primary/5 p-4">
            <div className="grid grid-cols-1 2xl:grid-cols-[minmax(420px,560px)_minmax(760px,1fr)] gap-4 items-start">
              <div className="min-w-0 space-y-4">
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <label className="space-y-2">
                <span className="text-xs font-bold text-slate-600">模版名称</span>
                <input value={form.name} onChange={(e) => setForm((old) => ({ ...old, name: e.target.value }))} className="w-full rounded-xl border border-white/80 bg-white/75 px-3 py-2.5 text-sm text-slate-700 focus:outline-none focus:ring-2 focus:ring-primary/20" placeholder="例如：客户拜访纪要" />
              </label>
              <div className="space-y-2">
                <span className="text-xs font-bold text-slate-600">Word 模版文件</span>
                <label className="flex items-center justify-between gap-3 rounded-xl bg-white/75 border border-dashed border-primary/25 px-3 py-2.5 cursor-pointer hover:bg-white transition-all">
                  <span className="flex items-center gap-2 min-w-0">
                    <span className="material-symbols-outlined text-primary text-lg">upload_file</span>
                    <span className="text-sm text-slate-500 truncate">{form.file?.name || form.templateFileName || '选择 .docx 文件'}</span>
                  </span>
                  <span className="text-xs font-bold text-primary">上传</span>
                  <input
                    type="file"
                    accept=".docx"
                    onChange={(e) => {
                      void handleTemplateFileChange(e.target.files?.[0] || null)
                      e.currentTarget.value = ''
                    }}
                    className="hidden"
                  />
                </label>
              </div>
              <label className="space-y-2 md:col-span-2">
                <span className="text-xs font-bold text-slate-600">模版说明</span>
                <input value={form.description} onChange={(e) => setForm((old) => ({ ...old, description: e.target.value }))} className="w-full rounded-xl border border-white/80 bg-white/75 px-3 py-2.5 text-sm text-slate-700 focus:outline-none focus:ring-2 focus:ring-primary/20" placeholder="例如：项目复盘、政企汇报、客户拜访" />
              </label>
              <label className="space-y-2 md:col-span-2">
                <span className="text-xs font-bold text-slate-600">总结提示词</span>
                <textarea value={form.prompt} onChange={(e) => setForm((old) => ({ ...old, prompt: e.target.value }))} rows={5} className="w-full rounded-xl border border-white/80 bg-white/75 px-3 py-3 text-sm text-slate-700 leading-relaxed resize-none focus:outline-none focus:ring-2 focus:ring-primary/20" placeholder="请输入生成会议纪要时的提示词，例如需要输出哪些章节、是否提取待办、是否保留风险项等。" />
              </label>
            </div>

            <div className="rounded-2xl bg-white/70 border border-white/80 p-4">
                <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-3 mb-3">
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="material-symbols-outlined text-primary text-lg">auto_awesome</span>
                      <h4 className="text-sm font-bold text-slate-800">智能模板化</h4>
                    </div>
                    <p className="text-xs text-slate-500 mt-1">识别示例 Word 中的字段，确认后生成带占位符的模板文件。</p>
                  </div>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() => void analyzeTemplate()}
                      disabled={analyzing || (!form.file && !form.id)}
                      className="px-3 py-2 rounded-xl bg-primary/10 text-primary text-xs font-bold hover:bg-primary/15 disabled:opacity-50 transition-colors"
                    >
                      {analyzing ? '识别中...' : '识别占位符'}
                    </button>
                    <button
                      type="button"
                      onClick={() => void applyPlaceholders()}
                      disabled={applying}
                      className={`px-3 py-2 rounded-xl text-white text-xs font-bold transition-colors ${
                        form.id && mappings.length > 0 ? 'bg-emerald-600 hover:bg-emerald-700' : 'bg-emerald-600/55 hover:bg-emerald-600/70'
                      } disabled:opacity-50`}
                    >
                      {applying ? '生成中...' : '应用模板化'}
                    </button>
                  </div>
                </div>

                {schemaWarnings.length > 0 && (
                  <div className="mb-3 rounded-xl bg-amber-50 border border-amber-100 px-3 py-2 text-xs text-amber-700 space-y-1">
                    {schemaWarnings.map((item, idx) => <p key={`${item}-${idx}`}>{item}</p>)}
                  </div>
                )}

                <div className="space-y-2">
                  {mappings.length === 0 ? (
                    <p className="rounded-xl bg-slate-50 border border-slate-100 px-3 py-4 text-xs text-slate-400">暂无识别结果。上传 Word 后点击“识别占位符”。</p>
                  ) : mappings.map((item, index) => (
                    <div key={`${item.key}-${index}`} className="rounded-xl bg-slate-50/80 border border-slate-100 p-3">
                      <div className="flex flex-col gap-2">
                        <label className="inline-flex items-center gap-2 text-xs font-medium text-slate-600 min-w-[84px]">
                          <input
                            type="checkbox"
                            checked={item.enabled !== false}
                            onChange={(e) => updateMapping(index, { enabled: e.target.checked })}
                            className="w-4 h-4 rounded border-slate-300 text-primary focus:ring-primary/20"
                          />
                          启用
                        </label>
                        <select
                          value={item.key}
                          onChange={(e) => updateMapping(index, { key: e.target.value, placeholder: `{${e.target.value}}` })}
                          className="rounded-lg border border-white/80 bg-white px-2 py-1.5 text-xs text-slate-700 outline-none focus:ring-2 focus:ring-primary/20"
                        >
                          {placeholderOptions.map((option) => (
                            <option key={option.key} value={option.key}>{option.placeholder}</option>
                          ))}
                        </select>
                        <input
                          value={item.sourceText}
                          onChange={(e) => updateMapping(index, { sourceText: e.target.value })}
                          className="flex-1 min-w-0 rounded-lg border border-white/80 bg-white px-2 py-1.5 text-xs text-slate-700 outline-none focus:ring-2 focus:ring-primary/20"
                          placeholder="Word 示例原文"
                        />
                        <span className="text-[10px] text-slate-400 min-w-[62px]">
                          置信度 {Math.round((item.confidence || 0) * 100)}%
                        </span>
                      </div>
                      {item.reason && <p className="mt-2 text-[11px] text-slate-400">{item.reason}</p>}
                    </div>
                  ))}
                </div>
            </div>

            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 mt-4">
              <div className="flex flex-wrap gap-2 text-xs text-slate-500">
                {placeholderOptions.map((item) => (
                  <span key={item.key} className="px-2 py-1 rounded-lg bg-white/70 border border-white/80">{item.placeholder}</span>
                ))}
              </div>
              <div className="flex items-center justify-end gap-2">
                <label className="inline-flex items-center gap-2 text-xs font-medium text-slate-600">
                  <input type="checkbox" checked={form.enabled} onChange={(e) => setForm((old) => ({ ...old, enabled: e.target.checked }))} className="w-4 h-4 rounded border-slate-300 text-primary focus:ring-primary/20" />
                  启用
                </label>
                <label className="inline-flex items-center gap-2 text-xs font-medium text-slate-600">
                  <input type="checkbox" checked={form.isDefault} onChange={(e) => setForm((old) => ({ ...old, isDefault: e.target.checked }))} className="w-4 h-4 rounded border-slate-300 text-primary focus:ring-primary/20" />
                  默认
                </label>
              </div>
            </div>
              </div>

              <div className="rounded-2xl bg-white/75 border border-white/80 p-4 h-[calc(100vh-240px)] min-h-[620px] flex flex-col sticky top-0">
                <div className="flex items-center justify-between gap-3 mb-3">
                  <div className="min-w-0">
                    <p className="text-xs font-bold text-slate-400 uppercase tracking-wider">Word 在线编辑</p>
                    <p className="text-sm font-bold text-slate-800 truncate">{form.file?.name || (form.id ? '已保存模板文件' : '未选择文件')}</p>
                    <p className="text-[11px] text-slate-400 mt-1">可直接编辑 Word 内容和格式；占位符启用状态会同步生成可编辑的临时模板，点击底部保存后写入文件。</p>
                  </div>
                  <span className={`shrink-0 text-[10px] font-bold border px-2 py-1 rounded-full ${
                    editorDirty
                      ? 'text-amber-700 bg-amber-50 border-amber-100'
                      : 'text-primary bg-primary/10 border-primary/20'
                  }`}>
                    {editorLoading ? '读取中' : editorDirty ? '未保存' : '在线编辑'}
                  </span>
                </div>
                <div className="flex-1 min-h-0 overflow-hidden rounded-xl border border-slate-100 bg-slate-50 relative">
                  {editorBuffer ? (
                    <DocxEditor
                      ref={editorRef}
                      documentBuffer={initialEditorBufferRef.current || editorBuffer}
                      mode="editing"
                      author="实施人员"
                      documentName={form.file?.name || form.templateFileName || form.name || '会议纪要模板.docx'}
                      documentNameEditable={false}
                      showToolbar
                      showRuler
                      showZoomControl
                      initialZoom={0.85}
                      className="h-full bg-white"
                      onChange={() => setEditorDirty(true)}
                      onError={handleEditorLoadError}
                    />
                  ) : (
                    <div className="h-full min-h-[520px] flex flex-col items-center justify-center text-center text-slate-400">
                      <span className="material-symbols-outlined text-4xl mb-3">description</span>
                      <p className="text-sm font-medium text-slate-500">{editorMessage || '上传或选择 Word 模版后，可在这里在线编辑'}</p>
                      {placeholderBaseRef.current && (
                        <button
                          type="button"
                          onClick={restoreOriginalEditorBuffer}
                          className="mt-4 px-3 py-2 rounded-xl bg-primary text-white text-xs font-bold hover:bg-indigo-700 transition-colors"
                        >
                          恢复到模板化前的 Word
                        </button>
                      )}
                    </div>
                  )}
                  {editorBuffer && editorLoading && (
                    <div className="absolute inset-0 z-10 flex flex-col items-center justify-center bg-white/70 backdrop-blur-[1px] text-slate-500">
                      <span className="material-symbols-outlined text-3xl mb-2 animate-pulse">hourglass_top</span>
                      <p className="text-sm font-medium">正在生成模板化后的 Word 预览...</p>
                    </div>
                  )}
                  {editorBuffer && editorMessage && (
                    <div className="absolute inset-0 z-10 flex flex-col items-center justify-center bg-white/85 backdrop-blur-[1px] text-center px-6 text-rose-600">
                      <span className="material-symbols-outlined text-3xl mb-2">error</span>
                      <p className="text-sm font-medium leading-relaxed">{editorMessage}</p>
                      <div className="flex items-center gap-2 mt-3">
                        {placeholderBaseRef.current && (
                          <button
                            type="button"
                            onClick={restoreOriginalEditorBuffer}
                            className="px-3 py-2 rounded-xl bg-primary text-white text-xs font-bold hover:bg-indigo-700 transition-colors"
                          >
                            恢复到模板化前的 Word
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() => setEditorMessage('')}
                          className="px-3 py-2 rounded-xl bg-slate-100 text-slate-600 text-xs font-bold hover:bg-slate-200 transition-colors"
                        >
                          忽略并继续编辑
                        </button>
                      </div>
                    </div>
                  )}
                </div>
              </div>
            </div>
          </div>
        )}

        {notice && <p className="mt-3 text-xs text-emerald-600">{notice}</p>}
        {error && <p className="mt-3 text-xs text-rose-500">{error}</p>}
        <div className="flex justify-end gap-3 pt-4">
          <button type="button" onClick={onClose} className="px-5 py-2.5 rounded-xl bg-slate-100 text-slate-600 text-sm font-medium hover:bg-slate-200 transition-all">关闭</button>
          <button type="button" onClick={() => void saveManagementChanges()} disabled={saving || applying} className="px-5 py-2.5 rounded-xl bg-primary text-white text-sm font-bold shadow-lg shadow-primary/20 hover:bg-indigo-700 transition-all disabled:opacity-60">{saving || applying ? '保存中...' : '保存'}</button>
        </div>
      </div>
    </div>
  )
}
