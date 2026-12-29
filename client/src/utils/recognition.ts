import type { Meeting, RecognitionEngine, RecognitionOptions } from '../services/api'

export type RecognitionUse = 'recording' | 'file' | 'voiceprint'

export function canStreamCloud(options: RecognitionOptions) {
  return options.realtimeAllowed && options.volcengineRealtimeAvailable === true
}

export function canSelectCloud(options: RecognitionOptions, usage: RecognitionUse) {
  return options.volcengineAvailable || (usage === 'recording' && canStreamCloud(options))
}

export function selectRealtime(
  options: RecognitionOptions,
  usage: RecognitionUse,
  engine: RecognitionEngine,
  preferred: boolean,
) {
  if (usage !== 'recording' || !options.realtimeAllowed) return false
  if (engine === 'local') return preferred
  return canStreamCloud(options) && (preferred || !options.volcengineAvailable)
}

export function recognitionDefaults(options: RecognitionOptions, usage: RecognitionUse) {
  const cloud = usage !== 'voiceprint' && options.defaultEngine === 'volcengine' && canSelectCloud(options, usage)
  const engine: RecognitionEngine = cloud ? 'volcengine' : 'local'
  return {
    engine,
    realtime: selectRealtime(options, usage, engine, options.realtimeDefault),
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
  if (!options) return null
  const cloud = engine === 'volcengine'
  const live = usage === 'recording' && realtime
  if (cloud && (!consent || !(live ? canStreamCloud(options) : options.volcengineAvailable))) return null
  return {
    recognitionEngine: engine,
    realtimeTranscription: live && options.realtimeAllowed,
    cloudConsent: cloud && consent,
    ...(cloud && live ? {
      cloudRealtimeConsent: true,
      cloudFileFallback: options.volcengineAvailable === true,
    } : {}),
  }
}

export function isCloudLiveMeeting(meeting: Meeting) {
  return meeting.recognitionEngine === 'volcengine' &&
    (meeting.realtimeTranscription === true || meeting.cloudRealtimeConsent === true)
}

export function canRetryFromFile(meeting: Meeting) {
  return meeting.errorCode !== 'CLOUD_LIVE_INCOMPLETE' &&
    (!isCloudLiveMeeting(meeting) || meeting.cloudFileFallback === true)
}

export function needsRecovery(meeting: Meeting) {
  // createdAt and startedAt can both be populated by POST /meetings before capture starts.
  return meeting.status !== 'CREATED' || Boolean(meeting.cloudStreamFinalized ||
    meeting.transcriptCount || meeting.focusSegmentCount || meeting.audioDurationSec || meeting.resumeOffsetMs)
}

export function shouldStream(meeting: Meeting) {
  if (meeting.isOwner === false || hasFinishedRecording(meeting) || meeting.cloudStreamFinalized || meeting.status === 'RECORDING') return false
  // Older local meetings predate the switch. Cloud capture always requires an explicit server flag.
  return meeting.recognitionEngine === 'volcengine'
    ? meeting.realtimeTranscription === true
    : meeting.realtimeTranscription !== false
}

export function hasFinishedRecording(meeting: Meeting) {
  return Boolean(meeting.endedAt || meeting.audioUrl || meeting.sourceType !== 'REALTIME' ||
    ['QUEUED', 'COMPLETED', 'UPLOADED'].includes(meeting.status))
}
