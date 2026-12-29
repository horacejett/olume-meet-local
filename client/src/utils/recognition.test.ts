import { describe, expect, it } from 'vitest'
import { hasFinishedRecording, recognitionDefaults, recognitionPayload } from './recognition'
import type { Meeting, RecognitionOptions } from '../services/api'

const options: RecognitionOptions = {
  defaultEngine: 'local',
  realtimeAllowed: true,
  realtimeDefault: true,
  volcengineAvailable: true,
}

describe('recognition options', () => {
  it('keeps the current local ASR default, and allows recording only', () => {
    expect(recognitionDefaults(options, 'recording')).toEqual({ engine: 'local', realtime: true, consent: false })
    expect(recognitionPayload(options, 'recording', 'local', false, true)).toEqual({
      recognitionEngine: 'local', realtimeTranscription: false, cloudConsent: false,
    })
    expect(recognitionPayload(options, 'recording', 'local', true, false)?.realtimeTranscription).toBe(true)
  })

  it('respects the administrator switch even if a previous value was true', () => {
    const disabled = { ...options, realtimeAllowed: false }
    expect(recognitionDefaults(disabled, 'recording').realtime).toBe(false)
    expect(recognitionPayload(disabled, 'recording', 'local', true, false)?.realtimeTranscription).toBe(false)
    expect(recognitionDefaults({ ...options, realtimeDefault: false }, 'recording').realtime).toBe(false)
  })

  it('keeps cloud consent off even if the cloud engine is the default', () => {
    const cloud = { ...options, defaultEngine: 'volcengine' as const }
    expect(recognitionDefaults(cloud, 'recording')).toEqual({ engine: 'volcengine', realtime: false, consent: false })
    expect(recognitionDefaults(cloud, 'voiceprint').engine).toBe('local')
    expect(recognitionDefaults({ ...cloud, volcengineAvailable: false }, 'file').engine).toBe('local')
  })

  it.each(['recording', 'file', 'voiceprint'] as const)('requires explicit cloud consent for %s', usage => {
    expect(recognitionPayload(null, usage, 'volcengine', false, true)).toBeNull()
    expect(recognitionPayload(options, usage, 'volcengine', true, false)).toBeNull()
    expect(recognitionPayload({ ...options, volcengineAvailable: false }, usage, 'volcengine', true, true)).toBeNull()
    expect(recognitionPayload(options, usage, 'volcengine', true, true)).toEqual({
      recognitionEngine: 'volcengine', realtimeTranscription: false, cloudConsent: true,
    })
  })

  it('never streams uploaded files', () => {
    expect(recognitionPayload(options, 'file', 'local', true, false)?.realtimeTranscription).toBe(false)
  })
})

describe('meeting capture routing', () => {
  const meeting: Meeting = { id: 'm_1', title: '会议', status: 'TRANSCRIBING', sourceType: 'REALTIME' }

  it.each(['RECORDING', 'TRANSCRIBING', 'PAUSED', 'FAILED'])('supports unfinished %s recordings', status => {
    expect(hasFinishedRecording({ ...meeting, status })).toBe(false)
  })

  it('never reopens the microphone for stored, imported or completed audio', () => {
    for (const extra of [
      { sourceType: 'UPLOAD' }, { status: 'QUEUED' }, { status: 'COMPLETED' },
      { endedAt: '2026-01-26' }, { audioUrl: 'recording.webm' }, { audioUrl: 'saved.wav', status: 'FAILED' },
    ]) {
      expect(hasFinishedRecording({ ...meeting, ...extra })).toBe(true)
    }
  })
})
