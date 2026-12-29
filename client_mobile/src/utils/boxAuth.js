/**
 * 微信手机号 + 盒子签名第三方授权客户端。
 *
 * 对应后端文档：docs/WECHAT_BOX_AUTH_API.md
 *   POST <VITE_WX_AUTH_BASE>/api/app/wx/phone
 *
 * 设计要点：
 * 1. 走独立 baseURL，不经项目内 request.js，避免 token / BASE_URL 干扰；
 * 2. 仅封装真实授权接口，不引入 Mock（按产品方案不做 mock）；
 * 3. 把第三方统一响应壳 { code, message, data } 在此层解构，上层只关心业务数据。
 */

const WX_AUTH_BASE_URL = (() => {
  const compileTime = (typeof __APP_WX_AUTH_BASE__ !== 'undefined' && __APP_WX_AUTH_BASE__) || ''
  const value = compileTime || 'https://yihui.yihengshuzhi.com'
  return value.replace(/\/$/, '')
})()

const SUCCESS_CODE = 1000
const ERROR_CODE_WX_AUTH_FAILED = 'WX_AUTH_FAILED'
const ERROR_CODE_WX_AUTH_INVALID_PAYLOAD = 'WX_AUTH_INVALID_PAYLOAD'
const ERROR_CODE_WX_AUTH_NETWORK = 'WX_AUTH_NETWORK'
const ERROR_CODE_WX_AUTH_MISSING_PARAMS = 'WX_AUTH_MISSING_PARAMS'

function buildAuthError(code, message, extra) {
  const error = new Error(message || '第三方授权失败')
  error.payload = { code, message: error.message, ...(extra || {}) }
  return error
}

/**
 * 调用第三方授权接口换取盒子签名凭证。
 *
 * @param {{ code: string, encryptedData: string, iv: string }} payload
 *   - code:          uni.login 返回的 js_code
 *   - encryptedData: getPhoneNumber 返回的 encryptedData
 *   - iv:            getPhoneNumber 返回的 iv
 * @returns {Promise<{ boxUrl: string, boxUuid: string, phone: string, timestamp: number, signature: string }>}
 *
 * 失败时 reject 的 Error 会附带 ``error.payload.code``，供上层分支展示 toast：
 *   - WX_AUTH_MISSING_PARAMS: 入参不完整
 *   - WX_AUTH_FAILED:        第三方返回业务失败（携带 ``wxCode`` 原始 code，如 1001）
 *   - WX_AUTH_INVALID_PAYLOAD: 第三方返回格式异常或字段缺失
 *   - WX_AUTH_NETWORK:       网络层异常（或 HTTP 4xx/5xx）
 */
export function fetchBoxCredential(payload) {
  const code = (payload && payload.code) || ''
  const encryptedData = (payload && payload.encryptedData) || ''
  const iv = (payload && payload.iv) || ''

  if (!code || !encryptedData || !iv) {
    return Promise.reject(buildAuthError(
      ERROR_CODE_WX_AUTH_MISSING_PARAMS,
      '缺少微信授权参数 (code/encryptedData/iv)',
    ))
  }

  return new Promise((resolve, reject) => {
    uni.request({
      url: `${WX_AUTH_BASE_URL}/api/app/wx/phone`,
      method: 'POST',
      header: { 'Content-Type': 'application/json' },
      data: { code, encryptedData, iv },
      success(res) {
        const body = (res && res.data) || {}
        if (res.statusCode < 200 || res.statusCode >= 300) {
          // 优先使用响应体里的业务 message（例如 "该手机号未注册，请先由管理员添加"）
          reject(buildAuthError(
            ERROR_CODE_WX_AUTH_NETWORK,
            body.message || `第三方授权接口返回异常 (HTTP ${res.statusCode})`,
            { httpStatus: res.statusCode, wxCode: body.code },
          ))
          return
        }
        if (body.code !== SUCCESS_CODE) {
          reject(buildAuthError(
            ERROR_CODE_WX_AUTH_FAILED,
            body.message || '第三方授权失败',
            { wxCode: body.code },
          ))
          return
        }
        const data = body.data || {}
        if (!data.boxUrl || !data.boxUuid || !data.phone || !data.timestamp || !data.signature) {
          reject(buildAuthError(
            ERROR_CODE_WX_AUTH_INVALID_PAYLOAD,
            '第三方授权返回字段不完整',
          ))
          return
        }
        resolve(data)
      },
      fail(err) {
        reject(buildAuthError(
          ERROR_CODE_WX_AUTH_NETWORK,
          (err && err.errMsg) || '无法连接第三方授权服务',
        ))
      },
    })
  })
}
