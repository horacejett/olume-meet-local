import { describe, expect, it } from 'vitest'
import {
  appendPartialDelta,
  bufferText,
  chunksToDisplay,
  displayLiveDraft,
  stripBufferOverlappingCommitted,
  stripPartialOverlappingCommitted,
  trimChunksFromHead,
  type LiveDraftChunk,
} from './liveDraftBuffer'

describe('appendPartialDelta', () => {
  it('appends only suffix when partial is cumulative', () => {
    const base: LiveDraftChunk[] = [{ text: '你好', startAt: 1000 }]
    const next = appendPartialDelta(base, '你好', '你好世界', 2000)
    expect(chunksToDisplay(next)).toBe('你好世界')
    expect(next).toHaveLength(2)
    expect(next[1]).toEqual({ text: '世界', startAt: 2000 })
  })

  it('skips duplicate partial', () => {
    const base: LiveDraftChunk[] = [{ text: '测试', startAt: 1000 }]
    const next = appendPartialDelta(base, '测试', '测试', 2000)
    expect(next).toBe(base)
  })

  it('starts new chunk when partial resets to shorter text', () => {
    const base: LiveDraftChunk[] = [{ text: '上一句很长', startAt: 1000 }]
    const next = appendPartialDelta(base, '上一句很长', '新句', 2000)
    expect(chunksToDisplay(next)).toBe('上一句很长新句')
    expect(next[1]).toEqual({ text: '新句', startAt: 2000 })
  })

  it('does not push empty partial', () => {
    const base: LiveDraftChunk[] = [{ text: '保留', startAt: 1000 }]
    expect(appendPartialDelta(base, '保留', '', 2000)).toBe(base)
  })
})

describe('displayLiveDraft', () => {
  it('shows tail when buffer exceeds max chars', () => {
    const text = '一二三四五六七八九零'.repeat(6)
    const chunks: LiveDraftChunk[] = [{ text, startAt: 1000 }]
    expect(bufferText(chunks).length).toBe(60)
    expect(displayLiveDraft(chunks, 40)).toBe(text.slice(-40))
  })

  it('shows full text when under max chars', () => {
    const chunks: LiveDraftChunk[] = [{ text: '短文本', startAt: 1000 }]
    expect(displayLiveDraft(chunks, 40)).toBe('短文本')
  })
})

describe('trimChunksFromHead', () => {
  it('removes chars from first chunk when enough text', () => {
    const chunks: LiveDraftChunk[] = [
      { text: '一二三四五六', startAt: 1000 },
      { text: '七八九十', startAt: 2000 },
    ]
    const trimmed = trimChunksFromHead(chunks, 5)
    expect(bufferText(trimmed)).toBe('六七八九十')
  })

  it('removes across multiple chunks', () => {
    const chunks: LiveDraftChunk[] = [
      { text: 'AB', startAt: 1000 },
      { text: 'CDE', startAt: 2000 },
    ]
    const trimmed = trimChunksFromHead(chunks, 5)
    expect(bufferText(trimmed)).toBe('')
  })
})

describe('stripBufferOverlappingCommitted', () => {
  it('strips committed prefix but keeps tail in buffer', () => {
    const chunks: LiveDraftChunk[] = [
      { text: '已落卡内容', startAt: 1000 },
      { text: '还在说', startAt: 2000 },
    ]
    const transcripts = [{ content: '已落卡内容' }]
    const next = stripBufferOverlappingCommitted(chunks, transcripts)
    expect(chunksToDisplay(next)).toBe('还在说')
  })
})

describe('stripPartialOverlappingCommitted', () => {
  it('returns empty when fully committed', () => {
    const out = stripPartialOverlappingCommitted('你好世界', [{ content: '你好世界' }])
    expect(out).toBe('')
  })
})
