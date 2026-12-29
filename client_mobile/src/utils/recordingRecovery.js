import { getBaseUrl, isAuthenticated } from '@/utils/request'
import { getStoredUser } from '@/utils/session'
import { mapMeetingCard } from '@/utils/meeting'

// 会议删除后数字 ID 可复用，带 UUID 的会议绝不读取旧场次或旧版缓存。
export function recordingKey(meetingId, recordingId) {
  const user = getStoredUser()
  if (!isAuthenticated() || !user || !user.id || !meetingId) return ''
  return `folio-recording:${getBaseUrl()}:${user.id}:${meetingId}${recordingId ? ':' + recordingId : ''}`
}

export function readRecording(key, strict = false) {
  if (!key) return null
  try {
    const value = uni.getStorageSync(key)
    return value && value.filePath ? value : null
  } catch {
    if (strict) throw new Error('无法读取本机录音，请检查存储空间后重试')
    return null
  }
}

export function mapRecordingCard(row) {
  const card = mapMeetingCard(row)
  if (row.isOwner === false || row.sourceType !== 'REALTIME' || !readRecording(recordingKey(row.id, row.recordingId))) return card
  return { ...card, hasPendingRecording: true, statusKey: 'recording', statusLabel: '待保存' }
}
