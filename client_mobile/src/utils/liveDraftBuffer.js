/** 底部实时转录滚动缓冲：保持约 3-4 行(60 字)的窗口，仅裁掉超出窗口的部分。 */

export const LIVE_DRAFT_MAX_CHARS = 60
export const LIVE_DRAFT_TRIM_INTERVAL_MS = 2000
export const LIVE_DRAFT_TRIM_CHARS = 5

const STRIP_PUNCT_OR_SPACE = /[\s\u3000,.!?;:，。！？；、：""''（）()【】《》…—\-]/

function isPunctOrSpace(ch) {
  return STRIP_PUNCT_OR_SPACE.test(ch)
}

function normalizeForMatch(s) {
  let out = ''
  for (const ch of String(s || '')) {
    if (!isPunctOrSpace(ch)) out += ch
  }
  return out.toLowerCase()
}

/** 从 partial 头部剔除已成卡片的内容，只保留尚未落库部分。 */
export function stripPartialOverlappingCommitted(draft, transcripts) {
  if (!draft) return ''
  if (!transcripts || transcripts.length === 0) return draft

  const normDraft = normalizeForMatch(draft)
  if (!normDraft) return draft

  const recent = transcripts.slice(-30)
  let consumedNorm = 0

  for (const t of recent) {
    const card = String((t && t.content) || '').trim()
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

export function bufferText(chunks) {
  return (chunks || []).map((c) => c.text).join('')
}

export function chunksToDisplay(chunks) {
  return bufferText(chunks)
}

export function displayLiveDraft(chunks, maxChars = LIVE_DRAFT_MAX_CHARS) {
  const full = bufferText(chunks)
  if (full.length <= maxChars) return full
  return full.slice(-maxChars)
}

export function trimChunksFromHead(chunks, trimChars = LIVE_DRAFT_TRIM_CHARS) {
  if (trimChars <= 0 || !chunks || chunks.length === 0) return chunks || []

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

/** 仅裁掉超过窗口上限的头部内容，让可视区始终保持饱满、停顿时文字不流干。 */
export function trimChunksToWindow(chunks, maxChars = LIVE_DRAFT_MAX_CHARS) {
  const list = chunks || []
  const full = bufferText(list)
  if (full.length <= maxChars) return list
  return trimChunksFromHead(list, full.length - maxChars)
}

export function appendPartialDelta(chunks, prevPartial, nextPartial, now) {
  if (!nextPartial) return chunks || []

  const base = chunks || []
  if (!prevPartial) {
    return [...base, { text: nextPartial, startAt: now }]
  }

  if (nextPartial === prevPartial) return base

  if (nextPartial.startsWith(prevPartial)) {
    const delta = nextPartial.slice(prevPartial.length)
    if (!delta) return base
    return [...base, { text: delta, startAt: now }]
  }

  return [...base, { text: nextPartial, startAt: now }]
}

export function stripBufferOverlappingCommitted(chunks, transcripts) {
  const list = chunks || []
  if (list.length === 0) return list

  const combined = bufferText(list)
  if (!combined) return []

  const stripped = stripPartialOverlappingCommitted(combined, transcripts)
  if (!stripped) return []

  const startAt = list[0]?.startAt ?? Date.now()
  return [{ text: stripped, startAt }]
}
