import type { Meeting, RecognitionEngine, RecognitionOptions } from '../services/api'

export type RecognitionUse = 'recording' | 'file' | 'voiceprint'

export function recognitionDefaults(options: RecognitionOptions, usage: RecognitionUse) {
  const cloud = usage !== 'voiceprint' && options.volcengineAvailable && options.defaultEngine === 'volcengine'
  return {
    engine: cloud ? 'volcengine' as const : 'local' as const,
    realtime: !cloud && usage === 'recording' && options.realtimeAllowed && options.realtimeDefault,
    consent: false,
  }
}

export function recognitionPayload(
  options: RecognitionOptions | null,
  usage: RecognitionUse,
  engine: RecognitionEngine,
  realtime: boolean,
  consent: boolean,
) {
  if (!options || (engine === 'volcengine' && (!options.volcengineAvailable || !consent))) return null
  return {
    recognitionEngine: engine,
    realtimeTranscription: usage === 'recording' && engine === 'local' && options.realtimeAllowed && realtime,
    cloudConsent: engine === 'volcengine' && consent,
  }
}

export function hasFinishedRecording(meeting: Meeting) {
  return Boolean(meeting.endedAt || meeting.audioUrl || meeting.sourceType !== 'REALTIME' ||
    ['QUEUED', 'COMPLETED', 'UPLOADED'].includes(meeting.status))
}
