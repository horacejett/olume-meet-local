/**
 * Folio 本地录音的身份与展示名。
 *
 * 设备在 RTC 未同步时可能把多段录音都命名成 6 位 YYYYMM（如 202609）。
 * 协议下载/删除只能带文件名，因此同名文件在设备侧本身无法区分；
 * 但 App 侧必须用「文件名 + 列表序号 + 大小」作为卡片身份，
 * 否则一点同步，所有同名卡片会共享 SYNCING/FAILED 状态。
 */

export function parseFolioRecordTime(fileName = '') {
  const match = String(fileName || '').match(/(20\d{2})(\d{2})(\d{2})(\d{2})(\d{2})(\d{2})/)
  if (!match) return ''
  const [, y, m, d, h, mi, s] = match
  return `${y}-${m}-${d} ${h}:${mi}:${s}`
}

export function parseFolioRecordTimeShort(fileName = '') {
  const match = String(fileName || '').match(/^(20\d{2})(\d{2})$/)
  if (!match) return ''
  const [, y, m] = match
  return `${y}-${m}`
}

export function isShortFolioFileName(fileName = '') {
  return /^(20\d{2})(\d{2})$/.test(String(fileName || '').trim())
}

export function buildFolioFileKey(item = {}) {
  const fileName = String(item.fileName || '')
  const fileIndex = Number.isFinite(Number(item.fileIndex)) ? Number(item.fileIndex) : 0
  const fileSize = Number(item.fileSize) || 0
  return `${fileName}::${fileIndex}::${fileSize}`
}

export function buildFolioDisplayName(fileName = '') {
  const ts = parseFolioRecordTime(fileName)
  if (ts) return `一会 录音 ${ts}`
  const shortTs = parseFolioRecordTimeShort(fileName)
  if (shortTs) return `一会 录音 ${shortTs}`
  return fileName || '未命名录音'
}

export function collectDuplicateFolioFileNames(items = []) {
  const counts = new Map()
  items.forEach((item) => {
    const name = String(item && item.fileName ? item.fileName : '')
    if (!name) return
    counts.set(name, (counts.get(name) || 0) + 1)
  })
  const duplicates = new Set()
  counts.forEach((count, name) => {
    if (count > 1) duplicates.add(name)
  })
  return duplicates
}

export function findMatchingFolioRecord(records = [], item = {}) {
  const list = Array.isArray(records) ? records.filter((row) => row && row.fileName) : []
  const fileName = String(item.fileName || '')
  if (!fileName) return null
  const fileSize = Number(item.fileSize) || 0
  const fileIndex = Number.isFinite(Number(item.fileIndex)) ? Number(item.fileIndex) : null

  const nameMatches = list.filter((row) => String(row.fileName || '') === fileName)
  if (!nameMatches.length) return null

  const indexed = nameMatches.find((row) => (
    Number(row.fileSize) === fileSize
    && fileIndex != null
    && Number(row.fileIndex) === fileIndex
  ))
  if (indexed) return indexed

  const sized = nameMatches.filter((row) => Number(row.fileSize) === fileSize)
  if (sized.length === 1) return sized[0]
  if (sized.length > 1 && fileIndex != null) {
    return sized.find((row) => Number(row.fileIndex) === fileIndex) || null
  }

  // 同名文件不能只按 fileName 回退，否则一张失败卡片会污染全部同名录音。
  return null
}

export function describeDuplicateFolioFile(fileName = '') {
  const raw = String(fileName || '').trim()
  if (isShortFolioFileName(raw)) {
    return `设备文件名「${raw}」只有年月，通常是录音卡时间未同步。同名录音在设备上无法区分，下载可能失败。`
  }
  return `设备上有多个同名录音「${raw}」，下载时设备无法区分要传哪一个。`
}
