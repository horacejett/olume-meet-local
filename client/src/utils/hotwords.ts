export interface ParsedHotword {
  word: string
  weight: number
}

const DEFAULT_WEIGHT = 100

function isWeightToken(token: string): boolean {
  return /^\d+(?:\.\d+)?$/.test(token)
}

function clampWeight(value: string): number {
  const n = Number(value)
  if (!Number.isFinite(n)) return DEFAULT_WEIGHT
  return Math.max(0, Math.min(100, Math.round(n)))
}

function parseSpaceTokens(line: string): ParsedHotword[] {
  const tokens = line.replace(/=/g, ' ').split(/\s+/).filter(Boolean)
  const out: ParsedHotword[] = []
  for (let i = 0; i < tokens.length; i++) {
    const next = tokens[i + 1]
    if (next !== undefined && isWeightToken(next)) {
      out.push({ word: tokens[i], weight: clampWeight(next) })
      i++
    } else {
      out.push({ word: tokens[i], weight: DEFAULT_WEIGHT })
    }
  }
  return out
}

function parseLineEntries(line: string): ParsedHotword[] {
  const clean = line.split('#')[0].trim()
  if (!clean) return []
  if (clean.includes(',')) {
    const parts = clean.split(',').map((p) => p.trim()).filter(Boolean)
    if (parts.length === 2 && isWeightToken(parts[1])) {
      return [{ word: parts[0], weight: clampWeight(parts[1]) }]
    }
    return parts.flatMap((part) => parseSpaceTokens(part))
  }
  return parseSpaceTokens(clean)
}

export function parseHotwordEntries(text: string): ParsedHotword[] {
  const byWord = new Map<string, number>()
  for (const rawLine of (text || '').replace(/\uFEFF/g, '').replace(/[，、]/g, ',').split(/\r?\n/)) {
    for (const entry of parseLineEntries(rawLine)) {
      if (!entry.word) continue
      const prev = byWord.get(entry.word)
      if (prev === undefined || entry.weight > prev) {
        byWord.set(entry.word, entry.weight)
      }
    }
  }
  return Array.from(byWord.entries()).map(([word, weight]) => ({ word, weight }))
}

export function formatHotwordLines(entries: Iterable<ParsedHotword>): string {
  return Array.from(entries, (e) => `${e.word} ${e.weight}`).join('\n')
}

export function dedupeHotwordText(text: string): string {
  const normalized = (text || '').replace(/\uFEFF/g, '').replace(/[，、]/g, ',')
  const maxWeights = new Map(parseHotwordEntries(normalized).map((e) => [e.word, e.weight]))
  const notes = new Map<string, string>()
  for (const rawLine of normalized.split(/\r?\n/)) {
    const s = rawLine.trim()
    if (!s || s.startsWith('#') || !s.includes('#')) continue
    const note = s.split('#')[1].trim()
    for (const entry of parseLineEntries(s)) {
      if (note && !notes.has(entry.word)) notes.set(entry.word, note)
    }
  }
  const emitted = new Set<string>()
  const lines: string[] = []
  for (const rawLine of normalized.split(/\r?\n/)) {
    if (rawLine.trim().startsWith('#')) {
      lines.push(rawLine.trim())
      continue
    }
    for (const entry of parseLineEntries(rawLine)) {
      if (emitted.has(entry.word)) continue
      emitted.add(entry.word)
      const row = `${entry.word} ${maxWeights.get(entry.word) ?? entry.weight}`
      const note = notes.get(entry.word)
      lines.push(note ? `${row}  # ${note}` : row)
    }
  }
  return lines.join('\n').trim()
}

export function mergeHotwordContent(existing: string, imported: string): string {
  return dedupeHotwordText(`${existing || ''}\n${imported || ''}`)
}

function csvEscape(word: string): string {
  return /[",\n]/.test(word) ? `"${word.replace(/"/g, '""')}"` : word
}

export function hotwordCsvText(content: string): string {
  return parseHotwordEntries(content)
    .map((e) => `${csvEscape(e.word)},${e.weight}`)
    .join('\n') + '\n'
}

export function downloadHotwordCsv(filename: string, content: string): void {
  const blob = new Blob(['\uFEFF', hotwordCsvText(content)], { type: 'text/csv;charset=utf-8;' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename.endsWith('.csv') ? filename : `${filename}.csv`
  document.body.appendChild(a)
  a.click()
  document.body.removeChild(a)
  URL.revokeObjectURL(url)
}
