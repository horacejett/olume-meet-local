import { isAuthenticated } from '@/utils/request'

const PENDING_AUTH_ACTION_KEY = 'pending_auth_action'
const AUTH_COMPLETED_AT_KEY = 'auth_completed_at'

export const AUTH_ACTIONS = {
  REALTIME_CREATE: 'realtime_create',
  UPLOAD_CREATE: 'upload_create',
}

export function isH5DevLoginEnabled() {
  // #ifdef H5
  return Boolean(import.meta.env.DEV)
  // #endif
  return false
}

export function openPhoneLogin(options = {}) {
  const query = []
  if (options.returnMode) query.push(`returnMode=${encodeURIComponent(options.returnMode)}`)
  if (options.reason) query.push(`reason=${encodeURIComponent(options.reason)}`)
  if (options.title) query.push(`title=${encodeURIComponent(options.title)}`)
  const suffix = query.length ? `?${query.join('&')}` : ''
  uni.navigateTo({ url: `/pages/login/index${suffix}` })
}

export function promptPhoneLoginForAction(options = {}) {
  const action = options.action || ''
  const devLoginEnabled = isH5DevLoginEnabled()
  const title = devLoginEnabled
    ? (options.devTitle || '需要登录后继续')
    : (options.title || '需要手机号授权')
  const content = devLoginEnabled
    ? (options.devContent || '当前是 H5 开发调试环境，请先登录开发调试账号，以便继续调试真实接口和会议数据。')
    : (options.content || '继续之前需要使用微信手机号授权登录，以便保存你的会议数据。')
  const confirmText = devLoginEnabled
    ? (options.devConfirmText || '前往登录')
    : '立即授权'

  uni.showModal({
    title,
    content,
    confirmText,
    cancelText: '稍后再说',
    success(res) {
      if (!res.confirm) return
      if (action) {
        uni.setStorageSync(PENDING_AUTH_ACTION_KEY, action)
      }
      openPhoneLogin({
        returnMode: 'back',
        reason: action,
        title,
      })
    },
  })
}

export function markPhoneAuthCompleted() {
  uni.setStorageSync(AUTH_COMPLETED_AT_KEY, Date.now())
}

export function clearPendingAuthorizedAction() {
  uni.removeStorageSync(PENDING_AUTH_ACTION_KEY)
  uni.removeStorageSync(AUTH_COMPLETED_AT_KEY)
}

export function consumePendingAuthorizedAction(action) {
  if (!action || !isAuthenticated()) return false
  const pending = uni.getStorageSync(PENDING_AUTH_ACTION_KEY) || ''
  const completedAt = Number(uni.getStorageSync(AUTH_COMPLETED_AT_KEY) || 0)
  if (pending !== action || !completedAt) return false
  uni.removeStorageSync(PENDING_AUTH_ACTION_KEY)
  uni.removeStorageSync(AUTH_COMPLETED_AT_KEY)
  return true
}
