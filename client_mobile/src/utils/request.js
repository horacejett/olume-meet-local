import { clearStoredUser, clearVerifiedMeetings } from '@/utils/session'

const TOKEN_KEY = 'access_token'
const RUNTIME_BASE_URL_KEY = 'miniapp_box_base_url'
const LOCAL_API_BASE = 'http://127.0.0.1:9527'

function trimSlash(s) {
  return (s || '').replace(/\/$/, '')
}

function ensureHttpProtocol(url) {
  const value = (url || '').trim()
  if (!value) return ''
  if (/^https?:\/\//i.test(value)) return value
  if (value.startsWith('//')) return `https:${value}`
  return `https://${value}`
}

function httpBaseToWs(httpBase) {
  const b = trimSlash(httpBase) || LOCAL_API_BASE
  if (b.startsWith('https://')) return 'wss://' + b.slice(8)
  if (b.startsWith('http://')) return 'ws://' + b.slice(7)
  return b
}

const COMPILE_TIME_BASE_URL = trimSlash((__APP_API_BASE__ || '').trim()) || LOCAL_API_BASE
const COMPILE_TIME_WS_BASE = trimSlash((__APP_WS_BASE__ || '').trim())

function readRuntimeBaseUrl() {
  try {
    const cached = uni.getStorageSync(RUNTIME_BASE_URL_KEY) || ''
    return trimSlash(cached)
  } catch {
    return ''
  }
}

export function getBaseUrl() {
  return readRuntimeBaseUrl() || COMPILE_TIME_BASE_URL
}

export function getWsBaseUrl() {
  const runtime = readRuntimeBaseUrl()
  if (runtime) return trimSlash(httpBaseToWs(runtime))
  return trimSlash(COMPILE_TIME_WS_BASE || httpBaseToWs(COMPILE_TIME_BASE_URL))
}

export function setRuntimeBaseUrl(url) {
  const normalized = trimSlash(ensureHttpProtocol(url))
  if (!normalized) return ''
  uni.setStorageSync(RUNTIME_BASE_URL_KEY, normalized)
  return normalized
}

export function clearRuntimeBaseUrl() {
  uni.removeStorageSync(RUNTIME_BASE_URL_KEY)
}

/**
 * 把运行时 boxUrl 绑定到编译时 fallback。
 *
 * 主要用于 H5 DEV 调试账号等不经过第三方授权的登录路径：
 * 登录成功后没有真实 boxUrl，但为了维持"token 必须有 boxUrl"的全局不变量，
 * 需要显式把运行时 boxUrl 绑到编译时 fallback（与 token 一同清理）。
 */
export function setRuntimeBaseUrlToFallback() {
  if (!COMPILE_TIME_BASE_URL) return ''
  uni.setStorageSync(RUNTIME_BASE_URL_KEY, COMPILE_TIME_BASE_URL)
  return COMPILE_TIME_BASE_URL
}

export function getToken() {
  return uni.getStorageSync(TOKEN_KEY) || ''
}

export function isAuthenticated() {
  return Boolean(getToken())
}

export function setToken(token) {
  uni.setStorageSync(TOKEN_KEY, token)
}

export function removeToken() {
  uni.removeStorageSync(TOKEN_KEY)
}

/**
 * 统一的鉴权状态清理入口。
 *
 * token 与运行时 boxUrl 必须共存亡，任何一方失效都应通过本函数一并清理，
 * 避免出现"有 token 无 boxUrl"或反之的半损坏状态。
 */
export function resetAuthState() {
  removeToken()
  clearStoredUser()
  clearVerifiedMeetings()
  clearRuntimeBaseUrl()
}

/**
 * 校验 token 与 runtime boxUrl 的共存不变量。
 *
 * @returns {'ok' | 'guest' | 'cleaned_orphan_token' | 'cleaned_orphan_base'}
 *   - ok: 两者都存在或都不存在（正常）
 *   - guest: 两者都不存在（纯游客）
 *   - cleaned_orphan_token: 清掉了无 boxUrl 支撑的 token，回到游客态
 *   - cleaned_orphan_base: 清掉了无 token 支撑的孤立 boxUrl
 */
export function reconcileAuthState() {
  const hasToken = Boolean(getToken())
  const hasBase = Boolean(readRuntimeBaseUrl())
  if (hasToken && hasBase) return 'ok'
  if (!hasToken && !hasBase) return 'guest'
  if (hasToken && !hasBase) {
    resetAuthState()
    return 'cleaned_orphan_token'
  }
  clearRuntimeBaseUrl()
  return 'cleaned_orphan_base'
}

function extractErrorMessage(payload, statusCode) {
  if (payload && typeof payload === 'object') {
    const msg = payload.error || payload.message || payload.msg
    if (msg) return String(msg)
  }
  if (typeof payload === 'string') {
    // 网关/旧后端常返回 HTML 404 页面，body 没有 error 字段
    if (statusCode === 404 || /not\s*found/i.test(payload)) {
      return '接口不存在或服务端版本过旧，请升级/重启后端'
    }
  }
  if (statusCode === 404) return '接口不存在或服务端版本过旧，请升级/重启后端'
  if (statusCode) return `请求失败 (HTTP ${statusCode})`
  return '请求失败'
}

function unauthorizedError(token, runtimeBase, payload) {
  // 旧请求的 401 可能晚于另一台盒子或新账号的登录成功响应。
  if (token === getToken() && runtimeBase === readRuntimeBaseUrl()) resetAuthState()
  const error = new Error('登录状态已失效，请重新授权')
  error.statusCode = 401
  error.payload = payload
  return error
}

export function request(options) {
  const { url, method = 'GET', data, header = {}, showLoading = false } = options

  if (showLoading) {
    uni.showLoading({ title: '加载中...', mask: true })
  }

  const token = getToken()
  const runtimeBase = readRuntimeBaseUrl()
  if (token && !runtimeBase) {
    if (showLoading) uni.hideLoading()
    resetAuthState()
    const error = new Error('登录状态异常，请重新授权')
    error.statusCode = 0
    error.payload = { code: 'BOX_URL_MISSING' }
    return Promise.reject(error)
  }

  const headers = {
    'Content-Type': 'application/json',
    ...header,
  }
  if (token) {
    headers['Authorization'] = `Bearer ${token}`
  }

  return new Promise((resolve, reject) => {
    uni.request({
      url: `${getBaseUrl()}${url}`,
      method,
      data,
      header: headers,
      success(res) {
        if (showLoading) uni.hideLoading()
        if (res.statusCode === 401) {
          reject(unauthorizedError(token, runtimeBase, res.data))
          return
        }
        if (res.statusCode >= 200 && res.statusCode < 300) {
          resolve(res.data)
        } else {
          const payload = res.data
          const msg = extractErrorMessage(payload, res.statusCode)
          const error = new Error(msg)
          error.statusCode = res.statusCode
          error.payload = payload
          reject(error)
        }
      },
      fail(err) {
        if (showLoading) uni.hideLoading()
        reject(err)
      },
    })
  })
}

export function get(url, data, options = {}) {
  return request({ url, method: 'GET', data, ...options })
}

export function post(url, data, options = {}) {
  return request({ url, method: 'POST', data, ...options })
}

export function put(url, data, options = {}) {
  return request({ url, method: 'PUT', data, ...options })
}

export function del(url, data, options = {}) {
  return request({ url, method: 'DELETE', data, ...options })
}

export function patch(url, data, options = {}) {
  return request({ url, method: 'PATCH', data, ...options })
}

function isBrowserFileLike(value) {
  return Boolean(
    value &&
    typeof value === 'object' &&
    typeof value.name === 'string' &&
    typeof value.size === 'number' &&
    typeof value.slice === 'function'
  )
}

function normalizeUploadSource(fileSource) {
  if (typeof fileSource === 'string') {
    return { filePath: fileSource }
  }
  if (fileSource && typeof fileSource === 'object') {
    if (fileSource.file && isBrowserFileLike(fileSource.file)) {
      return { file: fileSource.file }
    }
    if (isBrowserFileLike(fileSource)) {
      return { file: fileSource }
    }
    if (typeof fileSource.path === 'string' && fileSource.path) {
      return { filePath: fileSource.path }
    }
  }
  throw new Error('无效的上传文件')
}

function parseUploadResponse(data) {
  if (typeof data !== 'string') return data
  try {
    return JSON.parse(data)
  } catch {
    return data
  }
}

export function uploadFile(url, fileSource, name = 'file', formData = {}) {
  const token = getToken()
  const runtimeBase = readRuntimeBaseUrl()
  if (token && !runtimeBase) {
    resetAuthState()
    const error = new Error('登录状态异常，请重新授权')
    error.statusCode = 0
    error.payload = { code: 'BOX_URL_MISSING' }
    return Promise.reject(error)
  }
  const uploadSource = normalizeUploadSource(fileSource)
  const fullUrl = `${getBaseUrl()}${url}`
  return new Promise((resolve, reject) => {
    uni.uploadFile({
      url: fullUrl,
      ...uploadSource,
      name,
      formData,
      timeout: 120000,
      header: token ? { Authorization: `Bearer ${token}` } : {},
      success(res) {
        if (res.statusCode >= 200 && res.statusCode < 300) {
          resolve(parseUploadResponse(res.data))
        } else if (res.statusCode === 401) {
          reject(unauthorizedError(token, runtimeBase, parseUploadResponse(res.data)))
        } else {
          // 暴露真实的 HTTP 状态码与响应体，便于定位 413（文件过大）/
          // 400（不支持的格式 / 文件名为空，多见于盒子后端旧版）等问题。
          const payload = parseUploadResponse(res.data)
          console.error('[uploadFile] non-2xx', { url: fullUrl, statusCode: res.statusCode, data: res.data })
          const baseMsg = (payload && payload.error) || `上传失败 (HTTP ${res.statusCode})`
          const error = new Error(baseMsg)
          error.statusCode = res.statusCode
          error.payload = payload
          reject(error)
        }
      },
      fail(err) {
        // 微信小程序常见：uploadFile 合法域名未配置 → errMsg 含 "url not in domain list"；
        // 或网络超时。直接把 errMsg 透传，避免被笼统的「上传失败」掩盖真因。
        console.error('[uploadFile] fail', { url: fullUrl, errMsg: err && err.errMsg })
        const error = new Error((err && err.errMsg) || '上传失败：网络异常或域名未配置')
        error.statusCode = 0
        error.payload = err
        reject(error)
      },
    })
  })
}

export function resolveApiUrl(path) {
  const value = (path || '').trim()
  if (!value) return ''
  if (/^https?:\/\//i.test(value)) return value
  const base = getBaseUrl()
  if (value.startsWith('//')) {
    return `${base.startsWith('https://') ? 'https:' : 'http:'}${value}`
  }
  if (value.startsWith('/')) return `${base}${value}`
  return `${base}/${value}`
}

export function buildRealtimeWsUrl(meetingId, recordingId) {
  const token = getToken()
  const capture = recordingId ? `&recordingId=${encodeURIComponent(recordingId)}` : ''
  return `${getWsBaseUrl()}/ws/meetings/${encodeURIComponent(meetingId)}/realtime?token=${encodeURIComponent(token)}${capture}`
}

export function connectRealtimeSocket(meetingId) {
  const url = buildRealtimeWsUrl(meetingId)
  const socketTask = uni.connectSocket({ url, success() {} })
  return socketTask
}
