const VERIFIED_MEETINGS_KEY = 'verified_meetings'
const CURRENT_USER_KEY = 'current_user'

function readJson(key, fallback) {
  try {
    const raw = uni.getStorageSync(key)
    if (!raw) return fallback
    return typeof raw === 'string' ? JSON.parse(raw) : raw
  } catch {
    return fallback
  }
}

function writeJson(key, value) {
  uni.setStorageSync(key, JSON.stringify(value))
}

export function getVerifiedMeetings() {
  const value = readJson(VERIFIED_MEETINGS_KEY, [])
  return Array.isArray(value) ? value.map((item) => String(item)) : []
}

export function isMeetingVerified(meetingId) {
  return getVerifiedMeetings().includes(String(meetingId))
}

export function markMeetingVerified(meetingId) {
  const next = new Set(getVerifiedMeetings())
  next.add(String(meetingId))
  writeJson(VERIFIED_MEETINGS_KEY, [...next])
}

export function clearVerifiedMeetings() {
  uni.removeStorageSync(VERIFIED_MEETINGS_KEY)
}

export function getStoredUser() {
  return readJson(CURRENT_USER_KEY, null)
}

export function setStoredUser(user) {
  writeJson(CURRENT_USER_KEY, user || null)
}

export function clearStoredUser() {
  uni.removeStorageSync(CURRENT_USER_KEY)
}
