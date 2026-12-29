import { describe, expect, it } from 'vitest'
import { canRetryFromFile, canSelectCloud, hasFinishedRecording, recognitionDefaults, recognitionPayload, selectRealtime, shouldStream } from './recognition'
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
    expect(recognitionPayload(options, usage, 'volcengine', false, true)).toEqual({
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

describe('cloud live recognition', () => {
  const both: RecognitionOptions = { ...options, defaultEngine: 'volcengine', volcengineRealtimeAvailable: true }
  const liveOnly = { ...both, volcengineAvailable: false, realtimeDefault: false }
  const meeting: Meeting = { id: 'm_2', sourceType: 'REALTIME', title: '讨论', status: 'CREATED', recognitionEngine: 'volcengine' }

  it('treats absent live capability as unavailable and never substitutes a file upload', () => {
    expect(selectRealtime(options, 'recording', 'volcengine', true)).toBe(false)
    expect(recognitionPayload(options, 'recording', 'volcengine', true, true)).toBeNull()
    expect(recognitionPayload({ ...both, realtimeAllowed: false }, 'recording', 'volcengine', true, true)).toBeNull()
    expect(canSelectCloud({ ...liveOnly, realtimeAllowed: false }, 'recording')).toBe(false)
  })

  it('allows live-only credentials without enabling file upload or voiceprint enrollment', () => {
    expect(recognitionDefaults(liveOnly, 'recording')).toEqual({ engine: 'volcengine', realtime: true, consent: false })
    expect(canSelectCloud(liveOnly, 'recording')).toBe(true)
    expect(canSelectCloud(liveOnly, 'file')).toBe(false)
    expect(canSelectCloud(liveOnly, 'voiceprint')).toBe(false)
    expect(recognitionPayload(liveOnly, 'recording', 'volcengine', false, true)).toBeNull()
    expect(recognitionPayload(liveOnly, 'recording', 'local', false, false)?.realtimeTranscription).toBe(false)
  })

  it.each([true, false])('scopes live consent and file fallback to the selected capability (%s)', available => {
    const caps = { ...both, volcengineAvailable: available }
    expect(recognitionPayload(caps, 'recording', 'volcengine', true, false)).toBeNull()
    expect(recognitionPayload(caps, 'recording', 'volcengine', true, true)).toEqual({
      recognitionEngine: 'volcengine', realtimeTranscription: true, cloudConsent: true,
      cloudRealtimeConsent: true, cloudFileFallback: available,
    })
  })

  it('does not include live consent when streaming is off', () => {
    expect(recognitionPayload(both, 'recording', 'volcengine', false, true)).toEqual({
      recognitionEngine: 'volcengine', realtimeTranscription: false, cloudConsent: true,
    })
    expect(recognitionPayload(both, 'file', 'volcengine', true, true)).toEqual({
      recognitionEngine: 'volcengine', realtimeTranscription: false, cloudConsent: true,
    })
  })

  it('opens a cloud socket only when the active meeting explicitly requests live audio', () => {
    expect(shouldStream(meeting)).toBe(false)
    expect(shouldStream({ ...meeting, realtimeTranscription: true })).toBe(true)
    expect(shouldStream({ ...meeting, realtimeTranscription: false, cloudRealtimeConsent: true })).toBe(false)
    expect(shouldStream({ ...meeting, realtimeTranscription: true, status: 'RECORDING' })).toBe(false)
    expect(shouldStream({ ...meeting, realtimeTranscription: true, audioUrl: '/saved' })).toBe(false)
    expect(shouldStream({ ...meeting, recognitionEngine: 'local' })).toBe(true)
  })

  it('does not offer manual cloud file retries after unapproved fallback', () => {
    const failed = { ...meeting, cloudRealtimeConsent: true, realtimeTranscription: false, status: 'FAILED' }
    expect(canRetryFromFile(failed)).toBe(false)
    expect(canRetryFromFile({ ...failed, cloudFileFallback: false })).toBe(false)
    expect(canRetryFromFile({ ...failed, cloudFileFallback: true })).toBe(true)
    expect(canRetryFromFile({ ...meeting, errorCode: 'CLOUD_LIVE_INCOMPLETE' })).toBe(false)
    expect(canRetryFromFile({ ...meeting, realtimeTranscription: false })).toBe(true)
  })
})
