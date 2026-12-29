/** 底部实时转录滚动缓冲：最多显示 40 字，每 2 秒从头部删 5 字。 */

export const LIVE_DRAFT_MAX_CHARS = 40
export const LIVE_DRAFT_TRIM_INTERVAL_MS = 2000
export const LIVE_DRAFT_TRIM_CHARS = 5

export type LiveDraftChunk = { text: string; startAt: number }

export type TranscriptLike = { content?: string | null }

const STRIP_PUNCT_OR_SPACE = /[\s\u3000,.!?;:，。！？；、：""''（）()【】《》…—\-]/

function isPunctOrSpace(ch: string): boolean {
  return STRIP_PUNCT_OR_SPACE.test(ch)
}

function normalizeForMatch(s: string): string {
  let out = ''
  for (const ch of s) {
    if (!isPunctOrSpace(ch)) out += ch
  }
  return out.toLowerCase()
}

/** 从 partial 头部剔除已成卡片的内容，只保留尚未落库部分。 */
export function stripPartialOverlappingCommitted(
  draft: string,
  transcripts: TranscriptLike[],
): string {
  if (!draft) return ''
  if (transcripts.length === 0) return draft

  const normDraft = normalizeForMatch(draft)
  if (!normDraft) return draft

  const recent = transcripts.slice(-30)
  let consumedNorm = 0

  for (const t of recent) {
    const card = String(t.content || '').trim()
    if (!card) continue
    const cardNorm = normalizeForMatch(card)
    if (!cardNorm) continue
    const remaining = normDraft.slice(consumedNorm)
    if (remaining.startsWith(cardNorm)) {
      consumedNorm += cardNorm.length
      continue
    }
    if (remaining.length > 0 && cardNorm.startsWith(remaining)) {
      consumedNorm = normDraft.length
      break
    }
    break
  }

  if (consumedNorm === 0) return draft
  if (consumedNorm >= normDraft.length) return ''

  let rawIdx = 0
  let normIdx = 0
  while (rawIdx < draft.length && normIdx < consumedNorm) {
    if (!isPunctOrSpace(draft[rawIdx])) normIdx++
    rawIdx++
  }
  while (rawIdx < draft.length && isPunctOrSpace(draft[rawIdx])) {
    rawIdx++
  }
  return draft.slice(rawIdx)
}

/** 内部 buffer 全文（strip / 测试用）。 */
export function bufferText(chunks: LiveDraftChunk[]): string {
  return chunks.map((c) => c.text).join('')
}

/** @deprecated 使用 bufferText；保留别名避免遗漏引用。 */
export function chunksToDisplay(chunks: LiveDraftChunk[]): string {
  return bufferText(chunks)
}

/** UI 展示：最多尾部 maxChars 字。 */
export function displayLiveDraft(
  chunks: LiveDraftChunk[],
  maxChars: number = LIVE_DRAFT_MAX_CHARS,
): string {
  const full = bufferText(chunks)
  if (full.length <= maxChars) return full
  return full.slice(-maxChars)
}

/** 每 tick 从头部删掉 trimChars 个字符（按 chunk 顺序）。 */
export function trimChunksFromHead(
  chunks: LiveDraftChunk[],
  trimChars: number = LIVE_DRAFT_TRIM_CHARS,
): LiveDraftChunk[] {
  if (trimChars <= 0 || chunks.length === 0) return chunks

  let remaining = trimChars
  const result = [...chunks]
  while (remaining > 0 && result.length > 0) {
    const head = result[0].text
    if (head.length <= remaining) {
      remaining -= head.length
      result.shift()
    } else {
      result[0] = { ...result[0], text: head.slice(remaining) }
      remaining = 0
    }
  }
  return result
}

/**
 * FunASR partial 多为当前句 cumulative 全文：与上一帧比前缀，只追加 suffix 增量。
 */
export function appendPartialDelta(
  chunks: LiveDraftChunk[],
  prevPartial: string,
  nextPartial: string,
  now: number,
): LiveDraftChunk[] {
  if (!nextPartial) return chunks

  if (!prevPartial) {
    return [...chunks, { text: nextPartial, startAt: now }]
  }

  if (nextPartial === prevPartial) return chunks

  if (nextPartial.startsWith(prevPartial)) {
    const delta = nextPartial.slice(prevPartial.length)
    if (!delta) return chunks
    return [...chunks, { text: delta, startAt: now }]
  }

  return [...chunks, { text: nextPartial, startAt: now }]
}

/** 落卡 / 合并行后：剥掉 buffer 中与上方卡片重叠的前缀。 */
export function stripBufferOverlappingCommitted(
  chunks: LiveDraftChunk[],
  transcripts: TranscriptLike[],
): LiveDraftChunk[] {
  if (chunks.length === 0) return chunks

  const combined = bufferText(chunks)
  if (!combined) return []

  const stripped = stripPartialOverlappingCommitted(combined, transcripts)
  if (!stripped) return []

  const startAt = chunks[0]?.startAt ?? Date.now()
  return [{ text: stripped, startAt }]
}
