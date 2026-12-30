import { useEffect, useMemo, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { renderAsync } from 'docx-preview'
import { summaryTemplateApi, type SummaryTemplate } from '../services/api'
import { resolveDefaultTemplateSelection, shouldShowTemplatePlaceholder } from '../utils/summaryTemplates'

interface SummaryTemplateSelectorProps {
  value: string
  onChange: (templateId: string) => void
  compact?: boolean
  variant?: 'meeting' | 'import'
  before?: ReactNode
  after?: ReactNode
}

function templatePromptPreview(template: SummaryTemplate) {
  const text = (template.prompt || template.description || '按标准会议纪要结构提炼核心结论、关键决策和待办事项。').trim()
  return text.length > 72 ? `${text.slice(0, 72)}...` : text
}

export default function SummaryTemplateSelector({
  value,
  onChange,
  variant = 'meeting',
  before,
  after,
}: SummaryTemplateSelectorProps) {
  const [templates, setTemplates] = useState<SummaryTemplate[]>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [previewMessage, setPreviewMessage] = useState('')
  const [previewLoading, setPreviewLoading] = useState(false)
  const previewRef = useRef<HTMLDivElement>(null)
  const onChangeRef = useRef(onChange)
  onChangeRef.current = onChange

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    summaryTemplateApi
      .list({ enabledOnly: true })
      .then((data) => {
        if (cancelled) return
        setTemplates(data.items || [])
        setError('')
      })
      .catch((err: unknown) => {
        if (cancelled) return
        const message = (err as { response?: { data?: { error?: string } } })?.response?.data?.error || '模板加载失败'
        setError(message)
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [])

  useEffect(() => {
    if (value || templates.length === 0) return
    const nextTemplateId = resolveDefaultTemplateSelection(templates, value)
    if (nextTemplateId) onChangeRef.current(nextTemplateId)
  }, [templates, value])

  const activeTemplate = useMemo(
    () => templates.find((item) => item.id === value) || templates.find((item) => item.isDefault) || templates[0],
    [templates, value],
  )

  useEffect(() => {
    let cancelled = false
    if (!activeTemplate) {
      previewRef.current?.replaceChildren()
      setPreviewMessage('')
      setPreviewLoading(false)
      return
    }
    setPreviewLoading(true)
    setPreviewMessage('')
    void (async () => {
      try {
        const blob = await summaryTemplateApi.fileBlob(activeTemplate.id)
        if (cancelled) return
        const stagingEl = document.createElement('div')
        await renderAsync(blob, stagingEl, undefined, {
          className: 'docx-preview-root',
          inWrapper: true,
          ignoreWidth: false,
          ignoreHeight: false,
          ignoreFonts: false,
          breakPages: true,
          renderHeaders: true,
          renderFooters: true,
          renderFootnotes: true,
          renderEndnotes: true,
        })
        if (cancelled || !previewRef.current) return
        previewRef.current.replaceChildren(...Array.from(stagingEl.childNodes))
      } catch (err: unknown) {
        if (cancelled) return
        const message =
          (err as { response?: { status?: number; data?: { error?: string } } })?.response?.status === 404
            ? '当前模版未上传 Word 文件'
            : 'Word 模版预览失败'
        previewRef.current?.replaceChildren()
        setPreviewMessage(message)
      } finally {
        if (!cancelled) setPreviewLoading(false)
      }
    })()
    return () => {
      cancelled = true
    }
  }, [activeTemplate])

  if (shouldShowTemplatePlaceholder(loading, error, templates.length)) {
    return (
      <div className="space-y-3 max-w-2xl mx-auto">
        {before}
        <p className="rounded-xl bg-white border border-dashed border-slate-200 p-3 text-xs text-slate-600">
          {loading ? '总结模板加载中…' : error || '暂无启用模板，将使用系统默认总结规则。'}
        </p>
        {after}
      </div>
    )
  }

  return (
    <div className="grid grid-cols-1 gap-6 overflow-hidden transition-all duration-300 xl:grid-cols-[minmax(0,1fr)_55%]">
      <div className={`${variant === 'import' ? 'space-y-4' : 'space-y-6'} xl:max-h-[min(64vh,650px)] xl:overflow-y-auto pr-1 min-w-0`}>
        {before}
        <div className={variant === 'import' ? '' : 'space-y-3'}>
          <div className={`flex items-center justify-between gap-3 ${variant === 'import' ? 'mb-2' : ''}`}>
            <div>
              <label className={`${variant === 'import' ? 'block text-xs font-semibold text-slate-500 uppercase tracking-wider' : 'block text-sm font-medium text-slate-600'}`}>
                会议总结模版
              </label>
              <p className={`${variant === 'import' ? 'text-[10px]' : 'text-xs'} text-slate-400 mt-1`}>
                {variant === 'import' ? '选择模版后，右侧展示对应 Word 内容' : '选择一个已上传模版，右侧预览对应 Word 内容'}
              </p>
            </div>
            <span className="text-[10px] font-bold text-primary bg-primary/10 border border-primary/20 px-2 py-1 rounded-full">
              {variant === 'meeting' ? `已配置 ${templates.length} 个` : '单选'}
            </span>
          </div>

          <div className={`${variant === 'import' ? 'grid grid-cols-1 sm:grid-cols-3 gap-2' : 'grid grid-cols-1 sm:grid-cols-2 gap-3'}`}>
            {templates.map((template) => {
              const selected = activeTemplate?.id === template.id
              return (
                <button
                  type="button"
                  key={template.id}
                  onClick={() => onChange(template.id)}
                  className={`relative flex items-start gap-3 rounded-xl cursor-pointer transition-colors text-left ${
                    variant === 'import'
                      ? 'px-3 py-2.5 border border-white/60 bg-white/30 hover:bg-white/50'
                      : 'p-3 bg-white border border-slate-100 shadow-sm hover:border-primary/30'
                  } ${selected ? 'border-primary/30 ring-1 ring-primary/20 bg-primary/5' : ''}`}
                >
                  <input
                    type="radio"
                    checked={selected}
                    onChange={() => onChange(template.id)}
                    className="mt-0.5 h-4 w-4 rounded border-slate-300 text-primary focus:ring-primary/20"
                  />
                  <span className="min-w-0">
                    <span className={`${variant === 'import' ? 'font-medium text-slate-700' : 'font-bold text-slate-800'} block text-sm truncate`}>
                      {template.name}
                    </span>
                    <span className={`${variant === 'import' ? 'text-slate-500 mt-0.5' : 'text-slate-400 mt-1'} block text-xs truncate`}>
                      {template.description || templatePromptPreview(template) || template.templateFileName || 'Word 模版'}
                    </span>
                  </span>
                </button>
              )
            })}
          </div>
        </div>
        {after}
      </div>

      <aside className={`${variant === 'import' ? 'bg-white/75 border-white/80' : 'bg-white border-slate-100'} rounded-2xl border shadow-sm p-4 h-[420px] xl:h-[min(64vh,650px)] flex flex-col min-h-0 min-w-0`}>
        <div className="flex items-center justify-between gap-3 mb-3">
          <div className="min-w-0">
            <p className="text-xs font-bold text-slate-400 uppercase tracking-wider">Word 内容预览</p>
            <h4 className="text-base font-bold text-slate-900 mt-1 truncate">{activeTemplate?.name || '请选择模版'}</h4>
          </div>
          <span className="text-[10px] font-bold text-primary bg-primary/10 border border-primary/20 px-2 py-1 rounded-full max-w-[150px] truncate">
            {activeTemplate?.templateFileName || 'Word 预览'}
          </span>
        </div>
        <div className={`${variant === 'import' ? 'bg-white/70 border-white/80' : 'bg-slate-50 border-slate-100'} flex-1 min-h-0 overflow-y-auto overflow-x-hidden rounded-xl border p-3 text-slate-700 shadow-inner`}>
          <div
            ref={previewRef}
            className={`docx-preview-shell min-h-full bg-white rounded-lg overflow-auto ${previewLoading || previewMessage ? 'hidden' : ''}`}
          />
          {previewLoading ? (
            <div className="h-full min-h-[320px] flex flex-col items-center justify-center text-center text-slate-400">
              <span className="material-symbols-outlined text-4xl mb-3">description</span>
              <p className="text-sm font-medium text-slate-500">正在读取 Word 模版内容...</p>
            </div>
          ) : previewMessage ? (
            <div className="h-full min-h-[320px] flex flex-col items-center justify-center text-center text-slate-400">
              <span className="material-symbols-outlined text-4xl mb-3">description</span>
              <p className="text-sm font-medium text-slate-500">选择左侧模版后预览 Word 内容</p>
              <p className="text-xs mt-1">{previewMessage}</p>
            </div>
          ) : null}
        </div>
      </aside>
    </div>
  )
}
