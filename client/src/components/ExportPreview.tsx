import { forwardRef, useCallback, useEffect, useImperativeHandle, useRef, useState } from 'react'
import { DocxEditor, type DocxEditorRef } from '@eigenpal/docx-editor-react'
import '@eigenpal/docx-editor-react/styles.css'
import { summaryApi } from '../services/api'
import { buildWordDocxBlob, type ExportData } from '../utils/exportUtils'
import { shouldFallbackToBuiltinWordTemplate } from '../utils/exportTemplateFallback'

const docxMime = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'

export type WordEditorHandle = {
  save: () => Promise<void>
  isDirty: () => boolean
}

type ExportType = 'fullText' | 'word' | 'summaryDiagram' | 'mindMap'

function formatOffsetMs(ms: number): string {
  const totalSec = Math.max(0, Math.floor(ms / 1000))
  const hh = String(Math.floor(totalSec / 3600)).padStart(2, '0')
  const mm = String(Math.floor((totalSec % 3600) / 60)).padStart(2, '0')
  const ss = String(totalSec % 60).padStart(2, '0')
  return `${hh}:${mm}:${ss}`
}

function todayStr(): string {
  return new Date().toLocaleDateString('zh-CN', { year: 'numeric', month: '2-digit', day: '2-digit' })
}

// ─── Full Text Preview ───
function FullTextPreview({ data }: { data: ExportData }) {
  const { summary: s, transcripts } = data

  return (
    <div className="space-y-6">
      {s?.topic && (
        <div>
          <h3 className="text-lg font-bold text-slate-800 mb-1">会议主题：{s.topic}</h3>
        </div>
      )}

      <div className="space-y-1">
        <h4 className="text-[11px] font-bold text-slate-400 uppercase tracking-widest mb-3">全程转录</h4>
        {transcripts.length === 0 && <p className="text-sm text-slate-500">（暂无转录内容）</p>}
        {transcripts.map((item, idx) => {
          const time = item.timestamp || formatOffsetMs(item.startMs ?? item.offsetMs ?? 0)
          const speaker = (item.speaker || '发言人').trim()
          return (
            <div key={item.id || idx} className="flex gap-3 py-2 border-b border-slate-100 last:border-0">
              <span className="text-[11px] text-slate-400 font-mono shrink-0 pt-1 w-16 text-right">{time}</span>
              <div className="min-w-0">
                <span className="text-xs font-bold text-primary">{speaker}</span>
                <p className="text-sm text-slate-600 leading-relaxed mt-0.5">{item.content}</p>
              </div>
            </div>
          )
        })}
      </div>

      {(s?.conclusions?.length || s?.decisions?.length || s?.todos?.length) ? (
        <div className="border-t-2 border-dashed border-slate-200 pt-5 space-y-5">
          <h4 className="text-sm font-bold text-slate-700">— AI 自动整理的摘要 —</h4>
          {(s?.conclusions?.length ?? 0) > 0 && (
            <div>
              <h5 className="text-[11px] font-bold text-slate-400 uppercase tracking-widest mb-2">核心结论</h5>
              <div className="space-y-2">
                {s!.conclusions.map((c, i) => (
                  <div key={i} className="flex gap-3 items-start">
                    <span className="w-6 h-6 rounded-full bg-primary text-white text-xs flex items-center justify-center shrink-0 mt-0.5">{i + 1}</span>
                    <p className="text-sm text-slate-600 leading-relaxed">{c}</p>
                  </div>
                ))}
              </div>
            </div>
          )}
          {(s?.decisions?.length ?? 0) > 0 && (
            <div>
              <h5 className="text-[11px] font-bold text-slate-400 uppercase tracking-widest mb-2">核心决策</h5>
              <div className="space-y-2">
                {s!.decisions.map((d, i) => (
                  <div key={i} className="flex gap-3 items-start">
                    <span className="w-6 h-6 rounded-full bg-cyan-600 text-white text-xs flex items-center justify-center shrink-0 mt-0.5">{i + 1}</span>
                    <p className="text-sm text-slate-600 leading-relaxed">{d}</p>
                  </div>
                ))}
              </div>
            </div>
          )}
          {(s?.todos?.length ?? 0) > 0 && (
            <div>
              <h5 className="text-[11px] font-bold text-slate-400 uppercase tracking-widest mb-2">待办事项</h5>
              <div className="space-y-2">
                {s!.todos.map((t, i) => (
                  <div key={i} className="bg-amber-50 border border-amber-200/60 rounded-lg px-3 py-2">
                    <p className="text-sm font-bold text-slate-800">{t.title}</p>
                    <p className="text-xs text-slate-500 mt-1">
                      {t.owner ? `负责人: ${t.owner}` : ''}{t.deadline ? ` · 截止: ${t.deadline}` : ''}
                    </p>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      ) : null}
    </div>
  )
}

function formatSavedAtLabel(savedAt: string | null) {
  if (!savedAt) return ''
  const date = new Date(savedAt)
  if (Number.isNaN(date.getTime())) return ''
  return date.toLocaleString('zh-CN', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  })
}

// ─── Word 可编辑预览 ───
const WordPreview = forwardRef<WordEditorHandle, {
  data: ExportData
  onNoticeChange?: (message: string) => void
}>(function WordPreview({ data, onNoticeChange }, ref) {
  const summaryMode = data.summary?.mode === 'focus' ? 'focus' : 'all'
  const documentName = `${data.meetingTitle || '会议纪要'}.docx`

  const editorRef = useRef<DocxEditorRef>(null)
  const initialEditorBufferRef = useRef<ArrayBuffer | null>(null)
  const isFirstEditorMountRef = useRef(true)

  const [editorBuffer, setEditorBuffer] = useState<ArrayBuffer | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [dirty, setDirty] = useState(false)
  const [savedAt, setSavedAt] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)

  const updateDirty = useCallback((value: boolean) => {
    setDirty(value)
  }, [])

  const updateSavedAt = useCallback((value: string | null) => {
    setSavedAt(value)
  }, [])

  useEffect(() => {
    if (!editorBuffer) {
      isFirstEditorMountRef.current = true
      initialEditorBufferRef.current = null
      return
    }
    if (isFirstEditorMountRef.current) {
      initialEditorBufferRef.current = editorBuffer
      isFirstEditorMountRef.current = false
      return
    }
    const editor = editorRef.current
    if (!editor) return
    let cancelled = false
    void editor.loadDocumentBuffer(editorBuffer).catch((err: unknown) => {
      if (cancelled) return
      const message = err instanceof Error ? err.message : 'Word 加载失败'
      setError(message)
    })
    return () => {
      cancelled = true
    }
  }, [editorBuffer])

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setError('')
    updateDirty(false)
    setEditorBuffer(null)

    const loadDocument = async () => {
      try {
        const saved = await summaryApi.getSavedWord(data.meetingId, summaryMode)
        if (cancelled) return
        if (saved) {
          const buffer = await saved.blob.arrayBuffer()
          if (cancelled) return
          setEditorBuffer(buffer)
          updateSavedAt(saved.savedAt)
          return
        }

        let blob: Blob
        if (data.summaryTemplateId) {
          try {
            blob = await summaryApi.exportTemplateWord(data.meetingId, summaryMode)
          } catch (err) {
            if (!shouldFallbackToBuiltinWordTemplate(err)) throw err
            blob = await buildWordDocxBlob(data)
          }
        } else {
          blob = await buildWordDocxBlob(data)
        }
        if (cancelled) return
        setEditorBuffer(await blob.arrayBuffer())
        updateSavedAt(null)
      } catch (err: unknown) {
        if (cancelled) return
        const message = (err as { response?: { data?: { error?: string } } })?.response?.data?.error
          || (err instanceof Error ? err.message : 'Word 文档加载失败')
        setError(message)
      } finally {
        if (!cancelled) setLoading(false)
      }
    }

    void loadDocument()
    return () => {
      cancelled = true
    }
  }, [data.meetingId, data.summary?.mode, data.summaryTemplateId, summaryMode, updateDirty, updateSavedAt])

  const persistDocument = useCallback(async () => {
    if (!editorRef.current) {
      throw new Error('编辑器尚未就绪')
    }
    setSaving(true)
    try {
      const buffer = await editorRef.current.save({ selective: false })
      if (!buffer) {
        throw new Error('无法读取当前 Word 内容')
      }
      const file = new File([buffer], documentName, { type: docxMime })
      const result = await summaryApi.saveSavedWord(data.meetingId, summaryMode, file)
      updateSavedAt(result.savedAt)
      updateDirty(false)
      onNoticeChange?.('Word 纪要已保存')
    } finally {
      setSaving(false)
    }
  }, [data.meetingId, documentName, onNoticeChange, summaryMode, updateDirty, updateSavedAt])

  useImperativeHandle(ref, () => ({
    save: persistDocument,
    isDirty: () => dirty,
  }), [dirty, persistDocument])

  if (loading) {
    return (
      <div className="min-h-[520px] flex flex-col items-center justify-center text-center text-slate-400">
        <span className="material-symbols-outlined text-4xl mb-3 animate-pulse">description</span>
        <p className="text-sm font-medium text-slate-500">正在加载 Word 纪要...</p>
      </div>
    )
  }

  if (error) {
    return (
      <div className="min-h-[520px] flex flex-col items-center justify-center text-center text-slate-400">
        <span className="material-symbols-outlined text-4xl mb-3">error</span>
        <p className="text-sm font-medium text-slate-500">{error}</p>
      </div>
    )
  }

  return (
    <div className="word-editor-shell min-h-[520px] flex flex-col">
      <div className="flex items-center justify-between gap-3 mb-3">
        <div className="min-w-0">
          <p className="text-xs font-bold text-slate-400 uppercase tracking-wider">Word 在线编辑</p>
          <p className="text-sm font-bold text-slate-800 truncate">{documentName}</p>
          <p className="text-[11px] text-slate-400 mt-1">
            {savedAt ? `已保存于 ${formatSavedAtLabel(savedAt)}` : '尚未保存，编辑后请点击右上角保存'}
          </p>
        </div>
        <span className={`shrink-0 text-[10px] font-bold border px-2 py-1 rounded-full ${
          saving
            ? 'text-slate-500 bg-slate-100 border-slate-200'
            : dirty
              ? 'text-amber-700 bg-amber-50 border-amber-100'
              : 'text-primary bg-primary/10 border-primary/20'
        }`}>
          {saving ? '保存中' : dirty ? '未保存' : '已同步'}
        </span>
      </div>
      <div className="flex-1 min-h-[520px] overflow-hidden rounded-xl border border-slate-100 bg-white relative">
        {editorBuffer ? (
          <DocxEditor
            ref={editorRef}
            documentBuffer={initialEditorBufferRef.current || editorBuffer}
            mode="editing"
            author="会议助手"
            documentName={documentName}
            documentNameEditable={false}
            showToolbar
            showRuler
            showZoomControl
            initialZoom={0.85}
            className="h-full min-h-[520px] bg-white"
            onChange={() => updateDirty(true)}
            onError={(error) => setError(error.message || 'Word 编辑器加载失败')}
          />
        ) : null}
      </div>
    </div>
  )
})

// ─── Summary & Diagram Preview ───
function SummaryDiagramPreview({ data }: { data: ExportData }) {
  const { meetingTitle, summary: s, segments } = data

  const statsCards = [
    { label: '核心结论', count: s?.conclusions?.length || 0, color: '#4F46E5', bg: 'bg-indigo-50' },
    { label: '核心决策', count: s?.decisions?.length || 0, color: '#0891B2', bg: 'bg-cyan-50' },
    { label: '待办事项', count: s?.todos?.length || 0, color: '#D97706', bg: 'bg-amber-50' },
    { label: '重点段', count: segments.length, color: '#EF4444', bg: 'bg-rose-50' },
  ]

  return (
    <div className="space-y-5" style={{ background: 'linear-gradient(180deg,#EEF2FF 0%,#E0F2FE 40%,#F0FDF4 100%)', borderRadius: 16, padding: '32px 28px' }}>
      <div className="text-center mb-2">
        <span className="inline-flex items-center gap-2 bg-primary text-white px-4 py-1 rounded-full text-[11px] font-bold tracking-wide">
          AI 会议摘要
        </span>
      </div>
      <h2 className="text-2xl font-extrabold text-center text-slate-800">{meetingTitle}</h2>
      <p className="text-center text-slate-500 text-sm">{todayStr()} · 智能会议助手自动生成</p>

      <div className="grid grid-cols-4 gap-3 mt-4">
        {statsCards.map((c) => (
          <div key={c.label} className={`${c.bg} rounded-xl p-4 text-center border`} style={{ borderColor: c.color + '20' }}>
            <div className="text-3xl font-extrabold" style={{ color: c.color }}>{c.count}</div>
            <div className="text-xs text-slate-500 mt-1 font-semibold">{c.label}</div>
          </div>
        ))}
      </div>

      {segments.length > 0 && (
        <div className="bg-white rounded-xl p-5 border border-slate-200">
          <h4 className="text-[11px] font-bold text-slate-400 uppercase tracking-widest mb-3">重点段时间线</h4>
          <div className="flex gap-2 flex-wrap">
            {segments.map((seg, i) => (
              <span key={seg.segmentId} className="inline-flex items-center gap-1.5 bg-rose-100 text-rose-600 text-xs font-bold px-3 py-1.5 rounded-full">
                #{i + 1} {formatOffsetMs(seg.startOffsetMs || 0)}
                {seg.endOffsetMs != null ? ` ~ ${formatOffsetMs(seg.endOffsetMs)}` : ' (进行中)'}
              </span>
            ))}
          </div>
        </div>
      )}

      {s?.topic && (
        <div className="bg-white rounded-xl p-5 border border-slate-200">
          <h4 className="text-[11px] font-bold text-slate-400 uppercase tracking-widest mb-2">会议主题</h4>
          <p className="text-lg font-bold text-slate-800">{s.topic}</p>
        </div>
      )}

      {(s?.conclusions?.length ?? 0) > 0 && (
        <div className="bg-white rounded-xl p-5 border border-slate-200">
          <h4 className="text-[11px] font-bold text-slate-400 uppercase tracking-widest mb-3">核心结论</h4>
          <div className="space-y-3">
            {s!.conclusions.map((c, i) => (
              <div key={i} className="flex gap-3 items-start">
                <span className="w-7 h-7 rounded-full bg-primary text-white text-xs flex items-center justify-center shrink-0">{i + 1}</span>
                <p className="text-sm text-slate-600 leading-relaxed pt-1">{c}</p>
              </div>
            ))}
          </div>
        </div>
      )}

      {(s?.decisions?.length ?? 0) > 0 && (
        <div className="bg-white rounded-xl p-5 border border-slate-200">
          <h4 className="text-[11px] font-bold text-slate-400 uppercase tracking-widest mb-3">核心决策</h4>
          <div className="space-y-3">
            {s!.decisions.map((d, i) => (
              <div key={i} className="flex gap-3 items-start">
                <span className="w-7 h-7 rounded-full bg-cyan-600 text-white text-xs flex items-center justify-center shrink-0">{i + 1}</span>
                <p className="text-sm text-slate-600 leading-relaxed pt-1">{d}</p>
              </div>
            ))}
          </div>
        </div>
      )}

      {(s?.todos?.length ?? 0) > 0 && (
        <div className="bg-white rounded-xl p-5 border border-slate-200">
          <h4 className="text-[11px] font-bold text-slate-400 uppercase tracking-widest mb-3">待办事项</h4>
          <div className="space-y-3">
            {s!.todos.map((t, i) => (
              <div key={i} className="flex gap-3 items-start">
                <span className="w-7 h-7 rounded-full bg-amber-500 text-white text-xs flex items-center justify-center shrink-0">✓</span>
                <div className="pt-0.5">
                  <p className="text-sm font-bold text-slate-800">{t.title}</p>
                  <p className="text-xs text-slate-500 mt-1">
                    {t.owner ? `负责人: ${t.owner}` : ''}{t.deadline ? ` · 截止: ${t.deadline}` : ''}
                  </p>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      <p className="text-center text-slate-400 text-xs italic mt-4">※ 本图由智能会议助手自动生成 · 数据安全离线处理</p>
    </div>
  )
}

// ─── Mind Map Preview (SVG - horizontal tree layout) ───
function MindMapPreview({ data }: { data: ExportData }) {
  const { meetingTitle, summary: s, segments } = data
  const conclusions = s?.conclusions || []
  const decisions = s?.decisions || []
  const todos = s?.todos || []

  const branches: Array<{ label: string; items: string[]; color: string }> = []
  if (conclusions.length > 0)
    branches.push({ label: '核心结论', items: conclusions.map((c, i) => `${i + 1}. ${c.length > 36 ? c.slice(0, 36) + '...' : c}`), color: '#4F46E5' })
  if (decisions.length > 0)
    branches.push({ label: '核心决策', items: decisions.map((d, i) => `${i + 1}. ${d.length > 36 ? d.slice(0, 36) + '...' : d}`), color: '#0891B2' })
  if (todos.length > 0)
    branches.push({ label: '待办事项', items: todos.map((t) => `${t.title.length > 30 ? t.title.slice(0, 30) + '...' : t.title}${t.owner ? ` (${t.owner})` : ''}`), color: '#D97706' })
  if (segments.length > 0)
    branches.push({ label: '重点段', items: segments.map((seg, i) => `#${i + 1} ${formatOffsetMs(seg.startOffsetMs || 0)}${seg.endOffsetMs != null ? ' ~ ' + formatOffsetMs(seg.endOffsetMs) : ' (进行中)'}`), color: '#EF4444' })

  const topicText = s?.topic || meetingTitle

  if (branches.length === 0) {
    return (
      <div className="flex items-center justify-center py-20 text-slate-400 text-sm">
        暂无足够数据生成脑图预览
      </div>
    )
  }

  const leafH = 26
  const leafGap = 4
  const branchGap = 24
  const maxLeaves = 6
  const rootX = 30
  const branchLabelX = 220
  const leafX = 430

  const branchSizes = branches.map((br) => {
    const count = Math.min(br.items.length, maxLeaves)
    return Math.max(36, count * (leafH + leafGap) - leafGap)
  })
  const totalHeight = branchSizes.reduce((a, b) => a + b, 0) + (branches.length - 1) * branchGap + 60
  const svgHeight = Math.max(200, totalHeight)
  const svgWidth = 900
  const rootY = svgHeight / 2

  let cursorY = 30

  return (
    <div className="bg-white rounded-xl border border-slate-200 p-5 overflow-x-auto">
      <svg viewBox={`0 0 ${svgWidth} ${svgHeight}`} xmlns="http://www.w3.org/2000/svg" className="w-full min-w-[600px]">
        <defs>
          <radialGradient id="preview-glow" cx="50%" cy="50%" r="50%">
            <stop offset="0%" stopColor="#4F46E5" stopOpacity="0.10" />
            <stop offset="100%" stopColor="#4F46E5" stopOpacity="0" />
          </radialGradient>
        </defs>

        <circle cx={rootX + 80} cy={rootY} r={90} fill="url(#preview-glow)" />
        <rect x={rootX} y={rootY - 20} width={160} height={40} rx={20} fill="#4F46E5" />
        <text x={rootX + 80} y={rootY + 5} textAnchor="middle" fill="white" fontSize="13" fontWeight="800">
          {topicText.length > 12 ? topicText.slice(0, 12) + '...' : topicText}
        </text>

        {branches.map((br, bIdx) => {
          const blockH = branchSizes[bIdx]
          const branchMidY = cursorY + blockH / 2
          const leaves = br.items.slice(0, maxLeaves)

          const group = (
            <g key={bIdx}>
              <path
                d={`M${rootX + 160},${rootY} C${branchLabelX - 30},${rootY} ${branchLabelX - 30},${branchMidY} ${branchLabelX},${branchMidY}`}
                fill="none" stroke={br.color} strokeWidth="2" opacity="0.45"
              />
              <rect x={branchLabelX} y={branchMidY - 15} width={110} height={30} rx={15} fill={br.color} />
              <text x={branchLabelX + 55} y={branchMidY + 5} textAnchor="middle" fill="white" fontSize="11" fontWeight="700">
                {br.label}
              </text>

              <line x1={branchLabelX + 110} y1={branchMidY} x2={leafX - 10} y2={branchMidY} stroke={br.color} strokeWidth="1.5" opacity="0.3" />

              {leaves.map((item, lIdx) => {
                const ly = cursorY + lIdx * (leafH + leafGap) + leafH / 2
                return (
                  <g key={lIdx}>
                    <line x1={leafX - 10} y1={branchMidY} x2={leafX} y2={ly} stroke={br.color} strokeWidth="1" opacity="0.2" />
                    <rect x={leafX} y={ly - leafH / 2} width={440} height={leafH} rx={6}
                      fill={br.color} fillOpacity="0.06" stroke={br.color} strokeWidth="0.5" strokeOpacity="0.18" />
                    <text x={leafX + 12} y={ly + 4} fill="#475569" fontSize="11" dominantBaseline="middle">
                      {item}
                    </text>
                  </g>
                )
              })}
              {br.items.length > maxLeaves && (
                <text x={leafX + 12} y={cursorY + leaves.length * (leafH + leafGap) + 10} fill="#94A3B8" fontSize="10">
                  ... 还有 {br.items.length - maxLeaves} 项
                </text>
              )}
            </g>
          )

          cursorY += blockH + branchGap
          return group
        })}
      </svg>
    </div>
  )
}

// ─── Export type labels ───
const EXPORT_LABELS: Record<ExportType, string> = {
  fullText: '全程撰写',
  word: 'Word 纪要',
  summaryDiagram: '摘要&图',
  mindMap: '脑图',
}

const EXPORT_FILE_HINTS: Record<ExportType, string> = {
  fullText: '.docx',
  word: '.docx',
  summaryDiagram: '.png',
  mindMap: '.xmind',
}

// ─── Main Preview Modal ───
export default function ExportPreviewModal({
  type,
  data,
  exporting,
  onExport,
  onClose,
}: {
  type: ExportType
  data: ExportData
  exporting: boolean
  onExport: () => void
  onClose: () => void
}) {
  const wordEditorRef = useRef<WordEditorHandle>(null)
  const [wordSaving, setWordSaving] = useState(false)
  const [wordNotice, setWordNotice] = useState('')

  const requestClose = () => {
    if (type === 'word' && wordEditorRef.current?.isDirty()) {
      const ok = window.confirm('当前 Word 纪要尚未保存，确定关闭吗？')
      if (!ok) return
    }
    onClose()
  }

  const handleSaveWord = async () => {
    if (!wordEditorRef.current) return
    setWordSaving(true)
    setWordNotice('')
    try {
      await wordEditorRef.current.save()
    } catch (err: unknown) {
      const message = (err as { response?: { data?: { error?: string } } })?.response?.data?.error
        || (err instanceof Error ? err.message : '保存失败')
      setWordNotice(message)
    } finally {
      setWordSaving(false)
    }
  }

  return (
    <div className="fixed inset-0 z-[75] flex flex-col">
      <div className="absolute inset-0 bg-slate-900/40 backdrop-blur-sm" onClick={requestClose} />

      <div className="relative flex flex-col w-full h-full max-w-5xl mx-auto my-4 md:my-8 px-4">
        {/* Header */}
        <div className="glass-panel rounded-t-2xl px-6 py-4 flex items-center justify-between gap-4 border-b border-white/30 shrink-0">
          <div className="flex items-center gap-3">
            <span className="material-symbols-outlined text-primary text-xl">{type === 'word' ? 'edit_document' : 'preview'}</span>
            <div>
              <h3 className="text-slate-800 text-base font-bold">
                {type === 'word' ? 'Word 纪要 编辑' : `${EXPORT_LABELS[type]} 预览`}
              </h3>
              <p className="text-[11px] text-slate-500 mt-0.5">
                导出格式：{EXPORT_FILE_HINTS[type]} · {data.meetingTitle}
                {type === 'word' && wordNotice ? ` · ${wordNotice}` : ''}
              </p>
            </div>
          </div>
          <div className="flex items-center gap-3">
            {type === 'word' && (
              <button
                className="h-9 px-5 rounded-lg bg-emerald-600 text-white text-sm font-bold hover:bg-emerald-700 transition-colors shadow-lg shadow-emerald-600/20 flex items-center gap-2 disabled:opacity-50"
                onClick={() => void handleSaveWord()}
                disabled={wordSaving || exporting}
              >
                <span className="material-symbols-outlined text-base">save</span>
                {wordSaving ? '保存中...' : '保存'}
              </button>
            )}
            <button
              className="h-9 px-5 rounded-lg bg-primary text-white text-sm font-bold hover:bg-primary/90 transition-colors shadow-lg shadow-primary/20 flex items-center gap-2 disabled:opacity-50"
              onClick={onExport}
              disabled={exporting || wordSaving}
            >
              <span className="material-symbols-outlined text-base">download</span>
              {exporting ? '导出中...' : '导出文件'}
            </button>
            <button
              className="glass-button size-9 rounded-lg flex items-center justify-center text-slate-500 hover:text-primary transition-colors"
              onClick={requestClose}
            >
              <span className="material-symbols-outlined text-lg">close</span>
            </button>
          </div>
        </div>

        {/* Content */}
        <div className="glass-panel rounded-b-2xl flex-1 overflow-y-auto custom-scrollbar">
          <div className={`${type === 'word' ? 'max-w-5xl h-full' : 'max-w-3xl'} mx-auto p-6 md:p-8`}>
            {/* Document header */}
            <div className={`mb-6 pb-4 border-b border-slate-200/60 ${type === 'word' ? 'hidden' : ''}`}>
              <h2 className="text-xl font-bold text-slate-800">{data.meetingTitle}</h2>
              <p className="text-xs text-slate-500 mt-1">{todayStr()} · 预览模式（实际导出为 {EXPORT_FILE_HINTS[type]} 文件）</p>
            </div>

            {type === 'fullText' && <FullTextPreview data={data} />}
            {type === 'word' && (
              <WordPreview
                ref={wordEditorRef}
                data={data}
                onNoticeChange={setWordNotice}
              />
            )}
            {type === 'summaryDiagram' && <SummaryDiagramPreview data={data} />}
            {type === 'mindMap' && <MindMapPreview data={data} />}
          </div>
        </div>
      </div>
    </div>
  )
}
