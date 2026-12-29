/**
 * Folio 离线录音同步状态存储
 *
 * 数据源：
 *  - 服务端（权威）：`/api/meetings/folio/records`（SQLite）
 *  - 本地缓存：`uni.getStorageSync(LOCAL_CACHE_KEY)`，用于弱网/离线时的即时渲染
 *
 * 记录字段：
 *  - fileName         Folio 设备文件名
 *  - fileSize         字节
 *  - fileIndex        设备文件列表序号（同名录音的区分键之一）
 *  - status           PENDING | SYNCING | TRANSCRIBED | FAILED
 *  - meetingId        转录成功后关联的会议 ID（形如 m_123）
 *  - errorMessage     同步失败时的错误原因
 *  - deviceId         所属 Folio 设备 ID
 *  - syncedAt         同步成功时间
 *  - updatedAt        最近一次变更时间（服务端字段）
 */
import {
  deleteFolioRecord,
  listFolioRecords,
  updateFolioRecord,
  upsertFolioRecord,
} from '@/api/meeting'

const LOCAL_CACHE_KEY = 'folio_offline_records_cache_v1'

export const FolioRecordStatus = Object.freeze({
  PENDING: 'PENDING',
  SYNCING: 'SYNCING',
  TRANSCRIBED: 'TRANSCRIBED',
  FAILED: 'FAILED',
})

function safeGetCache() {
  try {
    const raw = uni.getStorageSync(LOCAL_CACHE_KEY)
    if (!raw) return {}
    if (typeof raw === 'string') {
      return JSON.parse(raw) || {}
    }
    return raw
  } catch (error) {
    return {}
  }
}

function safeSetCache(data) {
  try {
    uni.setStorageSync(LOCAL_CACHE_KEY, data || {})
  } catch (error) {
    /* ignore */
  }
}

function buildCacheKey(deviceId, record = {}) {
  const fileName = record.fileName || ''
  const fileIndex = Number.isFinite(Number(record.fileIndex)) ? Number(record.fileIndex) : 0
  const fileSize = Number(record.fileSize) || 0
  return `${deviceId || ''}::${fileName}::${fileIndex}::${fileSize}`
}

function mergeRecords(deviceId, records = []) {
  const all = safeGetCache()
  const scopeKeys = Object.keys(all).filter((key) => key.startsWith(`${deviceId}::`))
  scopeKeys.forEach((key) => delete all[key])
  records.forEach((record) => {
    if (!record || !record.fileName) return
    all[buildCacheKey(deviceId, record)] = record
  })
  safeSetCache(all)
}

function upsertCache(deviceId, record) {
  if (!record || !record.fileName) return
  const all = safeGetCache()
  all[buildCacheKey(deviceId, record)] = record
  safeSetCache(all)
}

function removeFromCache(deviceId, record) {
  const all = safeGetCache()
  delete all[buildCacheKey(deviceId, record)]
  safeSetCache(all)
}

function extractData(response) {
  if (!response) return null
  if (Object.prototype.hasOwnProperty.call(response, 'data')) return response.data
  return response
}

/** 列表：返回指定设备下的所有记录（优先走服务端，失败回退本地缓存） */
export async function listRecords(deviceId) {
  if (!deviceId) return []
  try {
    const response = await listFolioRecords(deviceId)
    const list = extractData(response) || []
    mergeRecords(deviceId, list)
    return list
  } catch (error) {
    const all = safeGetCache()
    return Object.keys(all)
      .filter((key) => key.startsWith(`${deviceId}::`))
      .map((key) => all[key])
  }
}

/** 根据本地缓存取出某条记录（用于不发起请求的快速查找） */
export function getCachedRecord(deviceId, fileName, extra = {}) {
  if (!deviceId || !fileName) return null
  const all = safeGetCache()
  return all[buildCacheKey(deviceId, { fileName, ...extra })] || null
}

function buildLocalRecord(deviceId, payload) {
  const cached = getCachedRecord(deviceId, payload.fileName, payload) || {}
  return {
    id: cached.id || `local_${Date.now()}`,
    deviceId,
    fileName: payload.fileName,
    fileSize: payload.fileSize != null ? payload.fileSize : (cached.fileSize || 0),
    fileIndex: payload.fileIndex != null ? payload.fileIndex : (cached.fileIndex || 0),
    meetingId: payload.meetingId !== undefined ? payload.meetingId : (cached.meetingId || null),
    status: payload.status || FolioRecordStatus.PENDING,
    errorMessage: payload.errorMessage !== undefined ? payload.errorMessage : null,
    syncedAt: payload.status === FolioRecordStatus.TRANSCRIBED
      ? (new Date().toISOString())
      : (cached.syncedAt || null),
    updatedAt: new Date().toISOString(),
    _localOnly: true,
  }
}

/** 写入或更新一条记录（通过 fileName/deviceId 唯一键 upsert） */
export async function upsertRecord(deviceId, payload) {
  if (!deviceId || !payload || !payload.fileName) {
    throw new Error('deviceId 与 fileName 不能为空')
  }
  try {
    const response = await upsertFolioRecord({
      deviceId,
      fileName: payload.fileName,
      fileSize: payload.fileSize,
      fileIndex: payload.fileIndex,
      meetingId: payload.meetingId,
      status: payload.status || FolioRecordStatus.PENDING,
      errorMessage: payload.errorMessage,
    })
    const record = extractData(response)
    if (record) upsertCache(deviceId, record)
    return record
  } catch (error) {
    // 旧盒子未部署 Folio records 接口时会 404；同步主流程（下载/上传/转录）不应被阻断。
    // 鉴权失效仍向上抛出，避免在未登录时继续上传。
    const statusCode = error && error.statusCode
    const code = error && error.payload && error.payload.code
    if (statusCode === 401 || code === 'BOX_URL_MISSING') throw error
    const local = buildLocalRecord(deviceId, payload)
    upsertCache(deviceId, local)
    return local
  }
}

/** 通过 record.id 更新记录 */
export async function patchRecord(record, patch) {
  if (!record || !record.id) throw new Error('缺少 recordId')
  const response = await updateFolioRecord(record.id, patch || {})
  const next = extractData(response)
  if (next && record.deviceId) upsertCache(record.deviceId, next)
  return next
}

/** 标记为同步中 */
export async function markSyncing(deviceId, payload) {
  return upsertRecord(deviceId, {
    ...payload,
    status: FolioRecordStatus.SYNCING,
    errorMessage: null,
  })
}

/** 标记为已转录（绑定会议 ID） */
export async function markTranscribed(deviceId, payload, meetingId) {
  return upsertRecord(deviceId, {
    ...payload,
    status: FolioRecordStatus.TRANSCRIBED,
    meetingId,
    errorMessage: null,
  })
}

/** 标记为失败 */
export async function markFailed(deviceId, payload, errorMessage = '') {
  return upsertRecord(deviceId, {
    ...payload,
    status: FolioRecordStatus.FAILED,
    errorMessage: String(errorMessage || '').slice(0, 500),
  })
}

/** 删除一条记录（同时清理缓存） */
export async function removeRecord(record) {
  if (!record || !record.id) return
  await deleteFolioRecord(record.id)
  if (record.deviceId) removeFromCache(record.deviceId, record)
}

export default {
  listRecords,
  getCachedRecord,
  upsertRecord,
  patchRecord,
  markSyncing,
  markTranscribed,
  markFailed,
  removeRecord,
  FolioRecordStatus,
}
