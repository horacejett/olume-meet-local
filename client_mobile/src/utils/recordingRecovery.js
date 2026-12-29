import { getBaseUrl, isAuthenticated } from '@/utils/request'
import { getStoredUser } from '@/utils/session'
import { mapMeetingCard } from '@/utils/meeting'

// 只存本机文件位置和恢复所需的进度，按盒子、账号、会议隔离。
export function recordingKey(meetingId) {
  const user = getStoredUser()
  if (!isAuthenticated() || !user || !user.id || !meetingId) return ''
  return `folio-recording:${getBaseUrl()}:${user.id}:${meetingId}`
}

export function readRecording(key) {
  if (!key) return null
  try {
    const value = uni.getStorageSync(key)
    return value && value.filePath ? value : null
  } catch {
    return null
  }
}

export function mapRecordingCard(row) {
  const card = mapMeetingCard(row)
  if (row.sourceType !== 'REALTIME' || !readRecording(recordingKey(row.id))) return card
  return { ...card, hasPendingRecording: true, statusKey: 'recording', statusLabel: '待保存' }
}
