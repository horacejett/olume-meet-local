import { post, get } from '@/utils/request'
import { setToken, isAuthenticated, resetAuthState, setRuntimeBaseUrlToFallback } from '@/utils/request'
import { getGuestUser } from '@/utils/guestMock'
import { setStoredUser } from '@/utils/session'

const H5_DEV_CREDENTIALS_KEY = 'h5_dev_debug_credentials'

function applyLoginResult(res) {
  if (res && res.access_token) {
    setToken(res.access_token)
  }
  if (res && res.user) {
    setStoredUser(res.user)
  }
  return res
}

export function login(data) {
  return post('/api/auth/login', data).then(applyLoginResult)
}

/**
 * 微信小程序 + 盒子签名登录。
 *
 * @param {{ boxUuid: string, phone: string, timestamp: number, signature: string }} payload
 */
export function loginWithBoxCredential(payload) {
  return post('/api/auth/miniapp-box-login', payload).then(applyLoginResult)
}

export function register(data) {
  return post('/api/auth/register', data)
}

function readH5DevCredentials() {
  try {
    const raw = uni.getStorageSync(H5_DEV_CREDENTIALS_KEY)
    if (!raw) return null
    const value = typeof raw === 'string' ? JSON.parse(raw) : raw
    if (!value || !value.username || !value.password) return null
    return {
      username: String(value.username),
      password: String(value.password),
      displayName: String(value.displayName || 'H5 调试账号'),
    }
  } catch {
    return null
  }
}

function writeH5DevCredentials(credentials) {
  uni.setStorageSync(H5_DEV_CREDENTIALS_KEY, JSON.stringify(credentials))
}

function createH5DevCredentials() {
  const seed = `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 8)}`
  const safeSeed = seed.replace(/[^a-z0-9]/gi, '').toLowerCase()
  return {
    username: `h5_debug_${safeSeed}`.slice(0, 32),
    password: `Dbg${safeSeed}${Math.random().toString(36).slice(2, 6)}`,
    displayName: 'H5 调试账号',
  }
}

async function createAndLoginH5DevCredentials(credentials) {
  // H5 DEV 登录不经过第三方授权，无真实 boxUrl。
  // 先把 runtime boxUrl 绑到编译时 fallback，维持"token 必须伴随 boxUrl"的全局不变量，
  // 避免后续请求被一致性拦截误杀。
  setRuntimeBaseUrlToFallback()
  await register({
    username: credentials.username,
    password: credentials.password,
    displayName: credentials.displayName,
    role: 'USER',
  })
  writeH5DevCredentials(credentials)
  return login({
    username: credentials.username,
    password: credentials.password,
  })
}

export async function loginWithH5DebugAccount() {
  const cached = readH5DevCredentials()
  if (cached) {
    try {
      setRuntimeBaseUrlToFallback()
      return await login({
        username: cached.username,
        password: cached.password,
      })
    } catch (error) {
      // 数据库被重置或本地缓存失效时，生成一组新的调试账号重新登录。
    }
  }

  let lastError = null
  for (let i = 0; i < 3; i += 1) {
    const nextCredentials = createH5DevCredentials()
    try {
      return await createAndLoginH5DevCredentials(nextCredentials)
    } catch (error) {
      lastError = error
      if (!(error?.message || '').includes('用户名已存在')) {
        break
      }
    }
  }
  throw lastError || new Error('创建 H5 调试账号失败')
}

export function getCurrentUser() {
  if (!isAuthenticated()) {
    const guest = getGuestUser()
    setStoredUser(guest)
    return Promise.resolve(guest)
  }
  return get('/api/auth/me').then((res) => {
    setStoredUser(res)
    return res
  })
}

export function logout() {
  if (!isAuthenticated()) {
    resetAuthState()
    return Promise.resolve({ message: '已退出游客模式' })
  }
  return post('/api/auth/logout').finally(() => {
    resetAuthState()
  })
}
