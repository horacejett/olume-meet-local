import { get, post, put, del, patch, uploadFile, getBaseUrl, getToken, isAuthenticated } from '@/utils/request'
import {
  deleteGuestMeeting,
  deleteGuestSpeaker,
  endGuestMeeting,
  generateGuestSummary,
  getGuestChannelConfig,
  getGuestMeeting,
  getGuestMeetingDetail,
  getGuestMeetings,
  getGuestModelHealth,
  getGuestModelStatus,
  getGuestProcessingStatus,
  getGuestSummary,
  getGuestVoiceprintSettings,
  guestMeetingQA,
  listGuestSpeakers,
  pushGuestTodos,
  resumeGuestMeeting,
  saveGuestChannelConfig,
  saveGuestVoiceprintSettings,
  testGuestChannelConfig,
  updateGuestSummary,
  verifyGuestMeetingPassword,
} from '@/utils/guestMock'

function rejectNeedAuth(message = '请先完成手机号授权登录') {
  return Promise.reject(new Error(message))
}

function isGuestMeeting(meetingId) {
  return String(meetingId || '').startsWith('guest-')
}

function shouldUseGuestMeetingApi(meetingId) {
  return isGuestMeeting(meetingId) || !isAuthenticated()
}

export function getMeetings(params) {
  if (!isAuthenticated()) return Promise.resolve(getGuestMeetings(params))
  return get('/api/meetings', params)
}

export function getRecognitionOptions() {
  if (!isAuthenticated()) return rejectNeedAuth()
  return get('/api/meetings/recognition-options')
}

function recordingIdentity(recordingId) {
  return recordingId ? { recordingId } : {}
}

export function startRecording(meetingId, recordingId) {
  if (shouldUseGuestMeetingApi(meetingId)) return rejectNeedAuth()
  return post(`/api/meetings/${meetingId}/start-recording`, recordingIdentity(recordingId))
}

export function recordingHeartbeat(meetingId, recordingId) {
  if (shouldUseGuestMeetingApi(meetingId)) return rejectNeedAuth()
  return post(`/api/meetings/${meetingId}/recording-heartbeat`, recordingIdentity(recordingId))
}

export function createMeeting(data) {
  if (!isAuthenticated()) return rejectNeedAuth('创建会议前请先完成手机号授权')
  return post('/api/meetings', data)
}

export function listSummaryTemplates() {
  if (!isAuthenticated()) return Promise.resolve({ items: [] })
  return get('/api/summary-templates', { enabledOnly: true })
}

export function getMeeting(meetingId) {
  if (shouldUseGuestMeetingApi(meetingId)) return Promise.resolve(getGuestMeeting(meetingId))
  return get(`/api/meetings/${meetingId}`)
}

export function getMeetingDetail(meetingId) {
  if (shouldUseGuestMeetingApi(meetingId)) return Promise.resolve(getGuestMeetingDetail(meetingId))
  return get(`/api/meetings/${meetingId}/detail`)
}

export function updateMeeting(meetingId, data) {
  if (isGuestMeeting(meetingId)) return Promise.reject(new Error('示例会议暂不支持修改'))
  if (!isAuthenticated()) return rejectNeedAuth('游客模式下暂不支持修改会议')
  return put(`/api/meetings/${meetingId}`, data)
}

export function deleteMeeting(meetingId) {
  if (shouldUseGuestMeetingApi(meetingId)) return Promise.resolve(deleteGuestMeeting(meetingId))
  return del(`/api/meetings/${meetingId}`)
}

export function verifyPassword(meetingId, password) {
  if (shouldUseGuestMeetingApi(meetingId)) return Promise.resolve(verifyGuestMeetingPassword(meetingId, password))
  return post(`/api/meetings/${meetingId}/verify-password`, { password })
}

// 微信小程序真机环境下，wx.uploadFile 的 formData 不会对非 ASCII（中文）做 URL 编码，
// 会导致 multipart 请求体溢出/错位，服务端要么收到乱码、要么整体解析失败上传报错。
// 因此对文件名统一 encodeURIComponent，服务端再 unquote 还原。
function encodeFormFileName(fileName) {
  try {
    return encodeURIComponent(String(fileName))
  } catch {
    return String(fileName)
  }
}

export function uploadAudio(meetingId, filePath, durationSec, fileName) {
  if (!isAuthenticated()) return rejectNeedAuth('上传文件前请先完成手机号授权')
  const formData = {}
  if (durationSec != null) formData.durationSec = String(durationSec)
  if (fileName) formData.fileName = encodeFormFileName(fileName)
  return uploadFile(`/api/meetings/${meetingId}/upload-audio`, filePath, 'file', formData)
}

export function uploadRealtimeAudio(meetingId, filePath, durationSec, fileName, recordingId) {
  if (!isAuthenticated()) return rejectNeedAuth('实时录音上传前请先完成手机号授权')
  const formData = recordingIdentity(recordingId)
  if (durationSec != null) formData.durationSec = String(durationSec)
  if (fileName) formData.fileName = encodeFormFileName(fileName)
  return uploadFile(`/api/meetings/${meetingId}/upload-realtime-audio`, filePath, 'file', formData)
}

export function getAudioFiles(meetingId) {
  if (!isAuthenticated()) return Promise.resolve([])
  return get(`/api/meetings/${meetingId}/audio-files`)
}

export function startProcessing(meetingId) {
  if (!isAuthenticated()) return rejectNeedAuth('开始解析前请先完成手机号授权')
  return post(`/api/meetings/${meetingId}/start-processing`)
}

export function resumeMeeting(meetingId, recordingId, elapsedMs = 0) {
  if (shouldUseGuestMeetingApi(meetingId)) return Promise.resolve(resumeGuestMeeting(meetingId))
  return post(`/api/meetings/${meetingId}/resume`, { ...recordingIdentity(recordingId), elapsedMs })
}

export function endMeeting(meetingId, recordingId) {
  if (shouldUseGuestMeetingApi(meetingId)) return Promise.resolve(endGuestMeeting(meetingId))
  return post(`/api/meetings/${meetingId}/end`, recordingIdentity(recordingId))
}

export function generateSummary(meetingId) {
  if (shouldUseGuestMeetingApi(meetingId)) return Promise.resolve(generateGuestSummary(meetingId))
  return post(`/api/meetings/${meetingId}/generate-summary`)
}

export function getProcessingStatus(meetingId) {
  if (shouldUseGuestMeetingApi(meetingId)) return Promise.resolve(getGuestProcessingStatus(meetingId))
  return get(`/api/meetings/${meetingId}/processing-status`)
}

export function getTranscripts(meetingId) {
  return get(`/api/meetings/${meetingId}/transcripts`)
}

export function addTranscript(meetingId, data) {
  return post(`/api/meetings/${meetingId}/transcripts`, data)
}

export function updateTranscript(meetingId, transcriptId, data) {
  return patch(`/api/meetings/${meetingId}/transcripts/${transcriptId}`, data)
}

export function getFocusSegments(meetingId) {
  return get(`/api/meetings/${meetingId}/focus-segments`)
}

export function createFocusSegment(meetingId, data) {
  return post(`/api/meetings/${meetingId}/focus-segments`, data)
}

export function endFocusSegment(meetingId, segmentId, data) {
  return patch(`/api/meetings/${meetingId}/focus-segments/${segmentId}`, data)
}

export function getKeywords(meetingId) {
  return get(`/api/meetings/${meetingId}/keywords`)
}

export function getSummary(meetingId, mode = 'all') {
  if (shouldUseGuestMeetingApi(meetingId)) return Promise.resolve(getGuestSummary(meetingId, mode))
  return get(`/api/meetings/${meetingId}/summary`, { mode })
}

export function updateSummary(meetingId, data) {
  if (shouldUseGuestMeetingApi(meetingId)) return Promise.resolve(updateGuestSummary(meetingId, data))
  return put(`/api/meetings/${meetingId}/summary`, data)
}

export function exportSummaryWord(meetingId) {
  if (isGuestMeeting(meetingId)) return Promise.reject(new Error('示例会议不支持导出 Word'))
  if (!isAuthenticated()) return rejectNeedAuth('导出 Word 前请先完成手机号授权')
  return new Promise((resolve, reject) => {
    uni.request({
      url: `${getBaseUrl()}/api/meetings/${meetingId}/summary/export-template-word?force_generate=true`,
      method: 'POST',
      data: { mode: 'all' },
      responseType: 'arraybuffer',
      timeout: 120000,
      header: {
        Authorization: `Bearer ${getToken()}`,
        'Content-Type': 'application/json',
      },
      success(res) {
        if (res.statusCode >= 200 && res.statusCode < 300) {
          resolve(res.data)
          return
        }
        const error = new Error(`Word 导出失败 (HTTP ${res.statusCode})`)
        error.statusCode = res.statusCode
        reject(error)
      },
      fail(err) {
        reject(new Error((err && err.errMsg) || 'Word 下载失败，请检查网络和下载域名配置'))
      },
    })
  })
}

export function meetingQA(meetingId, question) {
  if (shouldUseGuestMeetingApi(meetingId)) return Promise.resolve(guestMeetingQA(meetingId, question))
  return post(`/api/meetings/${meetingId}/qa`, { question })
}

export function getModelHealth() {
  if (!isAuthenticated()) return Promise.resolve(getGuestModelHealth())
  return get('/api/meetings/model-health')
}

export function getConnectionStatus(meetingId) {
  return get(`/api/meetings/${meetingId}/connection-status`)
}

export function pushTodos(meetingId, data) {
  if (shouldUseGuestMeetingApi(meetingId)) return Promise.resolve(pushGuestTodos(meetingId, data))
  return post(`/api/meetings/${meetingId}/todos/push`, data)
}

export function ensureRealtime() {
  if (!isAuthenticated()) return rejectNeedAuth('开始实时会议前请先完成手机号授权')
  return post('/api/models/realtime/ensure')
}

export function ensureOffline() {
  if (!isAuthenticated()) return rejectNeedAuth('离线解析前请先完成手机号授权')
  return post('/api/models/offline/ensure')
}

export function ensureSummary() {
  if (!isAuthenticated()) return rejectNeedAuth('使用 AI 总结前请先完成手机号授权')
  return post('/api/models/summary/ensure')
}

export function getModelStatus() {
  if (!isAuthenticated()) return Promise.resolve(getGuestModelStatus())
  return get('/api/models/status')
}

export function getVoiceprintSettings() {
  if (!isAuthenticated()) return Promise.resolve(getGuestVoiceprintSettings())
  return get('/api/meetings/voiceprint/settings')
}

export function saveVoiceprintSettings(data) {
  if (!isAuthenticated()) return Promise.resolve(saveGuestVoiceprintSettings(data))
  return put('/api/meetings/voiceprint/settings', data)
}

export function listSpeakers() {
  if (!isAuthenticated()) return Promise.resolve(listGuestSpeakers())
  return get('/api/meetings/speakers')
}

export function registerSpeaker(data) {
  return post('/api/meetings/speakers/register', data)
}

export function deleteSpeaker(speakerId) {
  if (!isAuthenticated()) return Promise.resolve(deleteGuestSpeaker(speakerId))
  return del(`/api/meetings/speakers/${speakerId}`)
}

export function getChannelConfig(channel) {
  if (!isAuthenticated()) return Promise.resolve(getGuestChannelConfig(channel))
  return get(`/api/meetings/channel-config/${channel}`)
}

export function saveChannelConfig(channel, data) {
  if (!isAuthenticated()) return Promise.resolve(saveGuestChannelConfig(channel, data))
  return put(`/api/meetings/channel-config/${channel}`, data)
}

export function testChannelConfig(channel) {
  if (!isAuthenticated()) return Promise.resolve(testGuestChannelConfig(channel))
  return post(`/api/meetings/channel-config/${channel}/test`)
}

// ─── Folio 离线同步记录 ─────────────────────────────────────

export function listFolioRecords(deviceId) {
  if (!isAuthenticated()) return rejectNeedAuth('查看本地录音同步记录前请先完成手机号授权')
  return get('/api/meetings/folio/records', deviceId ? { deviceId } : {})
}

export function upsertFolioRecord(data) {
  if (!isAuthenticated()) return rejectNeedAuth('同步本地录音前请先完成手机号授权')
  return post('/api/meetings/folio/records', data)
}

export function updateFolioRecord(recordId, data) {
  if (!isAuthenticated()) return rejectNeedAuth('更新本地录音同步记录前请先完成手机号授权')
  return patch(`/api/meetings/folio/records/${recordId}`, data)
}

export function deleteFolioRecord(recordId) {
  if (!isAuthenticated()) return rejectNeedAuth('删除本地录音同步记录前请先完成手机号授权')
  return del(`/api/meetings/folio/records/${recordId}`)
}
