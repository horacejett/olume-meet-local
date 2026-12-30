import { describe, expect, it } from 'vitest'
import { dedupeHotwordText, hotwordCsvText, mergeHotwordContent, parseHotwordEntries } from './hotwords'

describe('hotwords csv/space parsing and dedup', () => {
  it('parses comma csv with weights and plain comma/space lists', () => {
    const entries = parseHotwordEntries('掘进头,100\n探放水,锚杆\n瓦斯 90\n顶板=85\n煤尘，90')
    const map = new Map(entries.map((e) => [e.word, e.weight]))
    expect(map.get('掘进头')).toBe(100)
    expect(map.get('探放水')).toBe(100)
    expect(map.get('锚杆')).toBe(100)
    expect(map.get('瓦斯')).toBe(90)
    expect(map.get('顶板')).toBe(85)
    expect(map.get('煤尘')).toBe(90)
    expect(map.size).toBe(6)
  })

  it('deduplicates keeping highest weight and preserves section/inline comments', () => {
    const text = '# 煤矿组\n掘进头 80 # 常错注释\n掘进头 95\n探放水 88\n探放水 70\n'
    const out = dedupeHotwordText(text)
    expect(out).toContain('# 煤矿组')
    expect(out.split('\n').filter((l) => l.startsWith('掘进头'))).toEqual(['掘进头 95  # 常错注释'])
    expect(out.split('\n').filter((l) => l.startsWith('探放水'))).toEqual(['探放水 88'])
  })

  it('merges imported csv with existing content and dedups', () => {
    const merged = mergeHotwordContent('掘进头 100\n锚杆 90', '掘进头,60\n锚杆 92\n支护,85')
    expect(parseHotwordEntries(merged)).toEqual([
      { word: '掘进头', weight: 100 },
      { word: '锚杆', weight: 92 },
      { word: '支护', weight: 85 },
    ])
  })

  it('exports standard comma-separated csv with weights and roundtrips', () => {
    const csv = hotwordCsvText('掘进头 100\n探放水 90\n掘进头 50')
    expect(csv).toBe('掘进头,100\n探放水,90\n')
    expect(parseHotwordEntries(csv)).toEqual([
      { word: '掘进头', weight: 100 },
      { word: '探放水', weight: 90 },
    ])
  })
})
