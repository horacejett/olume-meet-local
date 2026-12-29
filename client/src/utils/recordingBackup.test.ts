import { afterEach, describe, expect, it, vi } from 'vitest'
import type { Meeting } from '../services/api'
import { needsRecovery, shouldStream } from './recognition'
import { recordingKey, restoreParts } from './recordingBackup'

function chunk(segment: number | undefined, index: number, value: string, elapsedMs: number) {
  return { audio: new Blob([value], { type: 'audio/webm' }), index, elapsedMs, segment }
}

afterEach(() => vi.unstubAllGlobals())

describe('recording recovery', () => {
  it('preserves legacy keys while separating reused SQLite IDs and users', () => {
    vi.stubGlobal('localStorage', { getItem: () => '{"id":1}' })
    expect(recordingKey('m_1')).toBe('recording:1:m_1')
    const first = recordingKey('m_1', 'first')
    expect(first).not.toBe(recordingKey('m_1', 'second'))
    expect(first).not.toBe(recordingKey('m_1'))
    vi.stubGlobal('localStorage', { getItem: () => '{"id":2}' })
    expect(recordingKey('m_1', 'first')).not.toBe(first)
    vi.stubGlobal('localStorage', { getItem: () => null })
    expect(recordingKey('m_1', 'first')).toBe('')
  })

  it('recovers ordered files with independent container headers across multiple interruptions', async () => {
    const backup = restoreParts([
      chunk(2, 0, 'third', 4900),
      chunk(undefined, 1, '-tail', 1800),
      chunk(1, 1, '-tail', 3600),
      chunk(1, 0, 'second', 2900),
      chunk(undefined, 0, 'first', 900),
    ])!
    expect(await Promise.all(backup.recordings.map(file => file.text()))).toEqual(['first-tail', 'second-tail', 'third'])
    expect(backup.elapsedMs).toBe(4900)
    expect(backup.nextSegment).toBe(3)
    expect(backup.incomplete).toBe(false)
  })

  it('keeps the playable prefix of a damaged recording and the next complete recording', async () => {
    const backup = restoreParts([
      chunk(0, 0, 'header', 1000),
      chunk(0, 2, 'orphan', 3000),
      chunk(1, 2, 'no-header', 4000),
      chunk(2, 0, 'valid', 5000),
    ])!
    expect(await Promise.all(backup.recordings.map(file => file.text()))).toEqual(['header', 'valid'])
    expect(backup.incomplete).toBe(true)
    expect(backup.nextSegment).toBe(3)
    expect(backup.elapsedMs).toBe(5000)
  })

  it('distinguishes a missing backup from unreadable audio', () => {
    expect(restoreParts([])).toBeNull()
    expect(() => restoreParts([chunk(0, 3, 'orphan', 3000)])).toThrow()
  })

  it('requires explicit recovery for started meetings even without a cached file', () => {
    const fresh: Meeting = { id: 'm_1', title: '开会', sourceType: 'REALTIME', status: 'CREATED', startedAt: '2026-12-29' }
    expect(needsRecovery(fresh)).toBe(false)
    for (const status of ['RECORDING', 'TRANSCRIBING', 'PAUSED', 'INTERRUPTED', 'FAILED']) {
      expect(needsRecovery({ ...fresh, status })).toBe(true)
    }
    expect(needsRecovery({ ...fresh, transcriptCount: 1 })).toBe(true)
    expect(needsRecovery({ ...fresh, cloudStreamFinalized: true })).toBe(true)
    expect(shouldStream({ ...fresh, cloudStreamFinalized: true, realtimeTranscription: true })).toBe(false)
    expect(shouldStream({ ...fresh, isOwner: false, realtimeTranscription: true })).toBe(false)
  })
})
