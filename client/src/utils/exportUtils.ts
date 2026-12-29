import {
  Document,
  Packer,
  Paragraph,
  TextRun,
  AlignmentType,
  BorderStyle,
  TableRow,
  TableCell,
  Table,
  WidthType,
  convertInchesToTwip,
} from 'docx'
import { saveAs } from 'file-saver'
import type { SummaryPayload, Transcript, FocusSegment } from '../services/api'

export interface ExportData {
  meetingTitle: string
  meetingId: string
  summary: SummaryPayload | null
  summaryTemplateId?: string | null
  summaryTemplateName?: string | null
  transcripts: Transcript[]
  segments: FocusSegment[]
  audioFileName?: string
  audioDurationSec?: number
}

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

function nowTimeStr(): string {
  return new Date().toLocaleString('zh-CN', {
    year: 'numeric', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit',
  })
}

function downloadBlob(blob: Blob, filename: string) {
  saveAs(blob, filename)
}

interface ZipWriter {
  file(name: string, data: string): ZipWriter
  generateAsync(options: { type: 'blob'; mimeType: string }): Promise<Blob>
}

async function createZipWriter() {
  const module = await import('jszip')
  const ZipCtor = ((module as unknown as { default?: new () => ZipWriter }).default || module) as unknown as new () => ZipWriter
  return new ZipCtor()
}

function extractSpeakers(transcripts: Transcript[]): string {
  const speakers = new Set<string>()
  transcripts.forEach((t) => {
    const name = (t.speaker || '').trim()
    if (name && name !== '发言人') speakers.add(name)
  })
  return speakers.size > 0 ? Array.from(speakers).join('、') : '（自动识别）'
}

function templateName(data: ExportData): string {
  return (data.summaryTemplateName || '').trim()
}

function exportCircleBadge(label: string, color: string, fontSize = 13): string {
  return `<svg width="28" height="28" viewBox="0 0 28 28" xmlns="http://www.w3.org/2000/svg" style="display:block;flex-shrink:0">
    <circle cx="14" cy="14" r="14" fill="${color}"/>
    <text x="14" y="14.4" text-anchor="middle" dominant-baseline="middle" fill="#fff" font-size="${fontSize}" font-weight="700" font-family="-apple-system,BlinkMacSystemFont,'Segoe UI','Noto Sans SC','Microsoft YaHei',Arial,sans-serif">${esc(label)}</text>
  </svg>`
}

const LABEL_WIDTH_DXA = 1987
const VALUE_WIDTH_DXA = 6535
const TOTAL_WIDTH_DXA = LABEL_WIDTH_DXA + VALUE_WIDTH_DXA

const TABLE_BORDERS = {
  top: { style: BorderStyle.SINGLE, size: 1, color: '000000' },
  bottom: { style: BorderStyle.SINGLE, size: 1, color: '000000' },
  left: { style: BorderStyle.SINGLE, size: 1, color: '000000' },
  right: { style: BorderStyle.SINGLE, size: 1, color: '000000' },
  insideHorizontal: { style: BorderStyle.SINGLE, size: 1, color: '000000' },
  insideVertical: { style: BorderStyle.SINGLE, size: 1, color: '000000' },
} as const

function labelCell(text: string): TableCell {
  return new TableCell({
    children: [
      new Paragraph({
        children: [new TextRun({ text, bold: true, size: 28, font: '宋体' })],
      }),
    ],
    width: { size: LABEL_WIDTH_DXA, type: WidthType.DXA },
    verticalMerge: undefined,
  })
}

function valueCell(text: string): TableCell {
  return new TableCell({
    children: [
      new Paragraph({
        children: [new TextRun({ text, size: 28, font: '宋体' })],
      }),
    ],
    width: { size: VALUE_WIDTH_DXA, type: WidthType.DXA },
  })
}

function mergedHeaderCell(text: string): TableCell {
  return new TableCell({
    children: [
      new Paragraph({
        children: [new TextRun({ text, bold: true, size: 28, font: '宋体' })],
      }),
    ],
    columnSpan: 2,
    width: { size: TOTAL_WIDTH_DXA, type: WidthType.DXA },
  })
}

function mergedContentCell(paragraphs: Paragraph[]): TableCell {
  return new TableCell({
    children: paragraphs.length > 0 ? paragraphs : [new Paragraph({ text: '' })],
    columnSpan: 2,
    width: { size: TOTAL_WIDTH_DXA, type: WidthType.DXA },
  })
}

function contentParagraph(text: string, options?: { bold?: boolean }): Paragraph {
  return new Paragraph({
    children: [
      new TextRun({ text, size: 24, font: '宋体', bold: options?.bold }),
    ],
    spacing: { after: 60, line: 360 },
  })
}

function buildDocTemplate(data: ExportData, contentParagraphs: Paragraph[]): Document {
  const { meetingTitle, summary, transcripts } = data
  const topic = summary?.topic || meetingTitle
  const currentTemplateName = templateName(data)

  const titleParagraph = new Paragraph({
    children: [new TextRun({ text: '会议纪要', bold: true, size: 36, font: '宋体' })],
    alignment: AlignmentType.CENTER,
    spacing: { after: 300 },
  })

  const infoRows = [
    { label: '时间：', value: nowTimeStr() },
    { label: '地点：', value: '线上会议' },
    { label: '主题：', value: topic },
    ...(currentTemplateName ? [{ label: '总结模板：', value: currentTemplateName }] : []),
    { label: '参会部门：', value: '（详见参会人员）' },
    { label: '参会人员：', value: extractSpeakers(transcripts) },
    { label: '记录人：', value: 'AI 智能会议助手' },
  ]

  const tableRows: TableRow[] = infoRows.map(
    (row) => new TableRow({ children: [labelCell(row.label), valueCell(row.value)] }),
  )

  tableRows.push(new TableRow({ children: [mergedHeaderCell('会议内容：')] }))
  tableRows.push(new TableRow({ children: [mergedContentCell(contentParagraphs)] }))

  const table = new Table({
    rows: tableRows,
    width: { size: TOTAL_WIDTH_DXA, type: WidthType.DXA },
    borders: TABLE_BORDERS,
  })

  const footer = new Paragraph({
    children: [
      new TextRun({ text: '※ 本文档由智能会议助手自动生成', size: 18, color: '999999', italics: true, font: '宋体' }),
    ],
    alignment: AlignmentType.CENTER,
    spacing: { before: 300 },
  })

  return new Document({
    sections: [
      {
        properties: {
          page: {
            margin: {
              top: convertInchesToTwip(1),
              right: convertInchesToTwip(1.25),
              bottom: convertInchesToTwip(1),
              left: convertInchesToTwip(1.25),
            },
          },
        },
        children: [titleParagraph, table, footer],
      },
    ],
  })
}

// ─── 1. 全程撰写 (Full Narrative Text → Word) ───
export async function exportFullText(data: ExportData) {
  const { meetingTitle, summary, transcripts } = data
  const s = summary
  const paragraphs: Paragraph[] = []
  const currentTemplateName = templateName(data)

  if (currentTemplateName) {
    paragraphs.push(contentParagraph(`总结模板：${currentTemplateName}`, { bold: true }))
    paragraphs.push(contentParagraph(''))
  }

  if (s?.topic) {
    paragraphs.push(contentParagraph(`会议主题：${s.topic}`, { bold: true }))
    paragraphs.push(contentParagraph(''))
  }

  if (transcripts.length === 0) {
    paragraphs.push(contentParagraph('（暂无转录内容）'))
  } else {
    let lastSpeaker = ''
    transcripts.forEach((item) => {
      const time = item.timestamp || formatOffsetMs(item.startMs ?? item.offsetMs ?? 0)
      const speaker = (item.speaker || '发言人').trim()

      if (speaker !== lastSpeaker) {
        paragraphs.push(
          new Paragraph({
            children: [
              new TextRun({ text: `${speaker}`, bold: true, size: 24, font: '宋体' }),
              new TextRun({ text: `（${time}）`, size: 20, color: '888888', font: '宋体' }),
              new TextRun({ text: '：', size: 24, font: '宋体' }),
            ],
            spacing: { before: 120, after: 40, line: 360 },
          }),
        )
        lastSpeaker = speaker
      }

      paragraphs.push(
        new Paragraph({
          children: [new TextRun({ text: item.content, size: 24, font: '宋体' })],
          spacing: { after: 60, line: 360 },
          indent: { firstLine: 480 },
        }),
      )
    })
  }

  if (s?.conclusions?.length || s?.decisions?.length || s?.todos?.length) {
    paragraphs.push(contentParagraph(''))
    paragraphs.push(contentParagraph('— 以下为 AI 自动整理的摘要 —', { bold: true }))
    paragraphs.push(contentParagraph(''))

    if (s?.conclusions?.length) {
      paragraphs.push(contentParagraph('核心结论：', { bold: true }))
      s.conclusions.forEach((c, i) => paragraphs.push(contentParagraph(`${i + 1}）${c}`)))
      paragraphs.push(contentParagraph(''))
    }

    if (s?.decisions?.length) {
      paragraphs.push(contentParagraph('核心决策：', { bold: true }))
      s.decisions.forEach((d, i) => paragraphs.push(contentParagraph(`${i + 1}）${d}`)))
      paragraphs.push(contentParagraph(''))
    }

    if (s?.todos?.length) {
      paragraphs.push(contentParagraph('待办事项：', { bold: true }))
      s.todos.forEach((t) => {
        const parts = [t.title]
        if (t.owner) parts.push(`负责人: ${t.owner}`)
        if (t.deadline) parts.push(`截止: ${t.deadline}`)
        paragraphs.push(contentParagraph(`- ${parts.join(' | ')}`))
      })
    }
  }

  const doc = buildDocTemplate(data, paragraphs)
  const blob = await Packer.toBlob(doc)
  downloadBlob(blob, `${meetingTitle}_全程撰写.docx`)
}

function buildWordParagraphs(data: ExportData): Paragraph[] {
  const { summary: s, transcripts, segments } = data
  const paragraphs: Paragraph[] = []

  if (s?.conclusions?.length) {
    paragraphs.push(contentParagraph('一、核心结论', { bold: true }))
    s.conclusions.forEach((c, i) => paragraphs.push(contentParagraph(`${i + 1}）${c}`)))
    paragraphs.push(contentParagraph(''))
  }

  if (s?.decisions?.length) {
    paragraphs.push(contentParagraph('二、核心决策', { bold: true }))
    s.decisions.forEach((d, i) => paragraphs.push(contentParagraph(`${i + 1}）${d}`)))
    paragraphs.push(contentParagraph(''))
  }

  if (s?.todos?.length) {
    paragraphs.push(contentParagraph('三、待办事项', { bold: true }))
    s.todos.forEach((t, i) => {
      const parts = [`${i + 1}）${t.title}`]
      if (t.owner) parts.push(`负责人：${t.owner}`)
      if (t.deadline) parts.push(`截止时间：${t.deadline}`)
      paragraphs.push(contentParagraph(parts.join('，')))
    })
    paragraphs.push(contentParagraph(''))
  }

  if (segments.length > 0) {
    paragraphs.push(contentParagraph('四、重点段标记', { bold: true }))
    segments.forEach((seg, idx) => {
      const startStr = formatOffsetMs(seg.startOffsetMs || 0)
      const endStr = seg.endOffsetMs != null ? formatOffsetMs(seg.endOffsetMs) : '进行中'
      const reason = seg.endReason === 'meetingEnded' ? '（会议结束自动收口）' : ''
      paragraphs.push(contentParagraph(`段 #${idx + 1}：${startStr} ~ ${endStr}${reason}`))
    })
    paragraphs.push(contentParagraph(''))
  }

  const sectionNum = segments.length > 0 ? '五' : (s?.todos?.length ? '四' : (s?.decisions?.length ? '三' : (s?.conclusions?.length ? '二' : '一')))
  paragraphs.push(contentParagraph(`${sectionNum}、全程转录记录`, { bold: true }))

  if (transcripts.length === 0) {
    paragraphs.push(contentParagraph('（暂无转录内容）'))
  } else {
    transcripts.forEach((item) => {
      const time = item.timestamp || formatOffsetMs(item.startMs ?? item.offsetMs ?? 0)
      const speaker = (item.speaker || '发言人').trim()
      paragraphs.push(
        new Paragraph({
          children: [
            new TextRun({ text: `[${time}] `, size: 20, color: '888888', font: '宋体' }),
            new TextRun({ text: `${speaker}：`, bold: true, size: 24, font: '宋体' }),
            new TextRun({ text: item.content, size: 24, font: '宋体' }),
          ],
          spacing: { after: 60, line: 360 },
        }),
      )
    })
  }

  return paragraphs
}

export async function buildWordDocxBlob(data: ExportData): Promise<Blob> {
  const doc = buildDocTemplate(data, buildWordParagraphs(data))
  return Packer.toBlob(doc)
}

// ─── 2. Word 导出（结构化纪要 → Word）───
export async function exportWord(data: ExportData) {
  const blob = await buildWordDocxBlob(data)
  downloadBlob(blob, `${data.meetingTitle}_会议纪要.docx`)
}

// ─── 3. 摘要&图 (Summary + Diagram → PNG Long Image) ───
export async function exportSummaryWithDiagram(data: ExportData) {
  const html2canvas = (await import('html2canvas')).default

  const { meetingTitle, summary, segments } = data
  const s = summary
  const currentTemplateName = templateName(data)
  const subtitle = `${todayStr()} · 智能会议助手自动生成${currentTemplateName ? ` · 总结模板：${currentTemplateName}` : ''}`

  const conclusionsHtml = (s?.conclusions || [])
    .map((c, i) => `<div style="display:flex;gap:12px;align-items:flex-start;margin-bottom:14px">${exportCircleBadge(String(i + 1), '#4F46E5')}<div style="font-size:15px;line-height:1.8;color:#475569;padding-top:3px">${esc(c)}</div></div>`)
    .join('')

  const decisionsHtml = (s?.decisions || [])
    .map((d, i) => `<div style="display:flex;gap:12px;align-items:flex-start;margin-bottom:14px">${exportCircleBadge(String(i + 1), '#0891B2')}<div style="font-size:15px;line-height:1.8;color:#475569;padding-top:3px">${esc(d)}</div></div>`)
    .join('')

  const todosHtml = (s?.todos || [])
    .map(
      (t) => `<div style="display:flex;gap:12px;align-items:flex-start;margin-bottom:14px">
        ${exportCircleBadge('✓', '#D97706', 15)}
        <div style="padding-top:2px"><div style="font-size:15px;font-weight:700;color:#1E293B">${esc(t.title)}</div><div style="font-size:13px;color:#64748B;margin-top:3px">${t.owner ? `负责人: ${esc(t.owner)}` : ''}${t.deadline ? ` · 截止: ${esc(t.deadline)}` : ''}</div></div>
      </div>`,
    )
    .join('')

  const segmentBars = segments.map((seg) => {
    const startMin = (seg.startOffsetMs || 0) / 60000
    const endMin = seg.endOffsetMs != null ? seg.endOffsetMs / 60000 : startMin + 2
    const duration = Math.max(0.5, endMin - startMin)
    return { startMin, duration }
  })

  const maxMin = Math.max(10, ...segmentBars.map((b) => b.startMin + b.duration + 2))

  const focusSvgBars = segmentBars
    .map((b, i) => {
      const x = (b.startMin / maxMin) * 700 + 20
      const w = Math.max(10, (b.duration / maxMin) * 700)
      return `<rect x="${x}" y="25" width="${w}" height="30" rx="5" fill="#EF4444" opacity="0.75"/>
        <text x="${x + w / 2}" y="45" text-anchor="middle" fill="white" font-size="12" font-weight="bold">#${i + 1}</text>`
    })
    .join('\n')

  const timeLabels = Array.from({ length: Math.ceil(maxMin / 5) + 1 }, (_, i) => i * 5)
    .filter((m) => m <= maxMin)
    .map((m) => {
      const x = (m / maxMin) * 700 + 20
      return `<text x="${x}" y="78" text-anchor="middle" fill="#94A3B8" font-size="12">${m}min</text>`
    })
    .join('\n')

  const statsCards = [
    { label: '核心结论', count: s?.conclusions?.length || 0, color: '#4F46E5', bg: '#EEF2FF' },
    { label: '核心决策', count: s?.decisions?.length || 0, color: '#0891B2', bg: '#ECFEFF' },
    { label: '待办事项', count: s?.todos?.length || 0, color: '#D97706', bg: '#FFFBEB' },
    { label: '重点段', count: segments.length, color: '#EF4444', bg: '#FEF2F2' },
  ]

  const statsHtml = statsCards
    .map(
      (c) => `<div style="flex:1;background:${c.bg};border-radius:14px;padding:20px 16px;text-align:center;border:1px solid ${c.color}20">
        <div style="font-size:36px;font-weight:800;color:${c.color}">${c.count}</div>
        <div style="font-size:13px;color:#64748B;margin-top:6px;font-weight:600">${c.label}</div>
      </div>`,
    )
    .join('')

  const sectionStyle = 'background:#fff;border-radius:16px;padding:28px;margin-bottom:20px;border:1px solid #E2E8F0'
  const sectionTitle = (text: string) =>
    `<div style="font-size:12px;font-weight:800;text-transform:uppercase;letter-spacing:2.5px;color:#94A3B8;margin-bottom:18px">${text}</div>`

  const container = document.createElement('div')
  container.style.cssText = 'position:fixed;left:-9999px;top:0;z-index:-1;width:800px;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","Noto Sans SC","Microsoft YaHei",sans-serif;color:#1E293B'
  container.innerHTML = `
    <div style="background:linear-gradient(180deg,#EEF2FF 0%,#E0F2FE 40%,#F0FDF4 100%);padding:48px 40px;min-height:100px">
      <div style="text-align:center;margin-bottom:12px">
        <div style="display:inline-flex;align-items:center;gap:8px;background:#4F46E5;color:#fff;padding:6px 16px;border-radius:20px;font-size:11px;font-weight:700;letter-spacing:1px">
          <span style="font-size:14px">📋</span> AI 会议摘要
        </div>
      </div>
      <h1 style="font-size:32px;font-weight:800;text-align:center;margin:0 0 8px;color:#1E293B">${esc(meetingTitle)}</h1>
      <div style="text-align:center;color:#64748B;font-size:14px;margin-bottom:36px">${esc(subtitle)}</div>

      <div style="display:flex;gap:14px;margin-bottom:24px">${statsHtml}</div>

      ${segments.length > 0 ? `
      <div style="${sectionStyle}">
        ${sectionTitle('重点段时间线')}
        <svg viewBox="0 0 740 90" xmlns="http://www.w3.org/2000/svg" width="100%" style="display:block">
          <rect x="20" y="36" width="700" height="10" rx="5" fill="#E2E8F0"/>
          ${focusSvgBars}
          ${timeLabels}
        </svg>
      </div>` : ''}

      ${s?.topic ? `<div style="${sectionStyle}">
        ${sectionTitle('会议主题')}
        <p style="font-size:20px;font-weight:700;color:#1E293B;margin:0;line-height:1.5">${esc(s.topic)}</p>
      </div>` : ''}

      ${conclusionsHtml ? `<div style="${sectionStyle}">${sectionTitle('核心结论')}${conclusionsHtml}</div>` : ''}

      ${decisionsHtml ? `<div style="${sectionStyle}">${sectionTitle('核心决策')}${decisionsHtml}</div>` : ''}

      ${todosHtml ? `<div style="${sectionStyle}">${sectionTitle('待办事项')}${todosHtml}</div>` : ''}

      <div style="text-align:center;color:#94A3B8;font-size:12px;margin-top:28px;font-style:italic;padding-bottom:8px">※ 本图由智能会议助手自动生成 · 数据安全离线处理</div>
    </div>
  `

  document.body.appendChild(container)

  try {
    await new Promise((r) => window.setTimeout(r, 100))
    const canvas = await html2canvas(container, {
      scale: 2,
      useCORS: true,
      backgroundColor: null,
      width: 800,
      windowWidth: 800,
    })
    canvas.toBlob((blob) => {
      if (blob) downloadBlob(blob, `${meetingTitle}_摘要图示.png`)
    }, 'image/png')
  } finally {
    document.body.removeChild(container)
  }
}

// ─── 4. 脑图导出 (Mind Map → .xmind) ───
export async function exportMindMap(data: ExportData) {
  const { meetingTitle, summary, segments } = data
  const s = summary
  const currentTemplateName = templateName(data)

  const conclusions = s?.conclusions || []
  const decisions = s?.decisions || []
  const todos = s?.todos || []

  let idCounter = 1
  const uid = () => `topic-${idCounter++}`

  const rootId = uid()
  const rootTopic: XMindTopic = {
    id: rootId,
    class: 'topic',
    title: s?.topic || meetingTitle,
    structureClass: 'org.xmind.ui.map.unbalanced',
    children: { attached: [] },
  }

  if (currentTemplateName) {
    rootTopic.children!.attached.push({
      id: uid(),
      class: 'topic',
      title: '总结模板',
      children: {
        attached: [
          {
            id: uid(),
            class: 'topic',
            title: currentTemplateName,
          },
        ],
      },
    })
  }

  if (conclusions.length > 0) {
    const branch: XMindTopic = {
      id: uid(),
      class: 'topic',
      title: '核心结论',
      children: {
        attached: conclusions.map((c, i) => ({
          id: uid(),
          class: 'topic' as const,
          title: `${i + 1}. ${c}`,
        })),
      },
    }
    rootTopic.children!.attached.push(branch)
  }

  if (decisions.length > 0) {
    const branch: XMindTopic = {
      id: uid(),
      class: 'topic',
      title: '核心决策',
      children: {
        attached: decisions.map((d, i) => ({
          id: uid(),
          class: 'topic' as const,
          title: `${i + 1}. ${d}`,
        })),
      },
    }
    rootTopic.children!.attached.push(branch)
  }

  if (todos.length > 0) {
    const branch: XMindTopic = {
      id: uid(),
      class: 'topic',
      title: '待办事项',
      children: {
        attached: todos.map((t) => {
          const parts = [t.title]
          if (t.owner) parts.push(`负责人: ${t.owner}`)
          if (t.deadline) parts.push(`截止: ${t.deadline}`)
          return {
            id: uid(),
            class: 'topic' as const,
            title: parts.join(' | '),
          }
        }),
      },
    }
    rootTopic.children!.attached.push(branch)
  }

  if (segments.length > 0) {
    const branch: XMindTopic = {
      id: uid(),
      class: 'topic',
      title: '重点段',
      children: {
        attached: segments.map((seg, i) => ({
          id: uid(),
          class: 'topic' as const,
          title: `#${i + 1} ${formatOffsetMs(seg.startOffsetMs || 0)}${seg.endOffsetMs != null ? ' ~ ' + formatOffsetMs(seg.endOffsetMs) : ' (进行中)'}`,
        })),
      },
    }
    rootTopic.children!.attached.push(branch)
  }

  const content = [
    {
      id: 'sheet-1',
      class: 'sheet',
      title: meetingTitle,
      rootTopic,
    },
  ]

  const metadata = {
    creator: {
      name: '智能会议助手',
      version: '1.0.0',
    },
  }

  const manifest = {
    'file-entries': {
      'content.json': {},
      'metadata.json': {},
    },
  }

  const zip = await createZipWriter()
  zip.file('content.json', JSON.stringify(content))
  zip.file('metadata.json', JSON.stringify(metadata))
  zip.file('manifest.json', JSON.stringify(manifest))

  const blob = await zip.generateAsync({ type: 'blob', mimeType: 'application/x-xmind' })
  downloadBlob(blob, `${meetingTitle}_脑图.xmind`)
}

interface XMindTopic {
  id: string
  class: 'topic'
  title: string
  structureClass?: string
  children?: {
    attached: XMindTopic[]
  }
}

function esc(text: string): string {
  return text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
}
