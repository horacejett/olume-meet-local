const STATUS_MAP = {
  INTERRUPTED: { key: 'failed', label: '已中断' },
  CREATED: { key: 'processing', label: '处理中' },
  UPLOADED: { key: 'processing', label: '处理中' },
  QUEUED: { key: 'processing', label: '排队中' },
  RECORDING: { key: 'recording', label: '仅录音' },
  PAUSED: { key: 'recording', label: '已暂停' },
  PROCESSING: { key: 'processing', label: '处理中' },
  TRANSCRIBING: { key: 'recording', label: '转写中' },
  COMPLETED: { key: 'done', label: '已完成' },
  FAILED: { key: 'failed', label: '失败' },
}

/** 会议列表 Tab 与后端 status 的归类映射 */
export const MEETING_TAB_STATUS_GROUPS = Object.freeze({
  progress: ['CREATED', 'UPLOADED', 'QUEUED', 'RECORDING', 'TRANSCRIBING', 'PAUSED', 'PROCESSING'],
  done: ['COMPLETED'],
  failed: ['FAILED', 'INTERRUPTED'],
})

export function buildMeetingListStatusParam(tabKey) {
  if (!tabKey || tabKey === 'all') return undefined
  const statuses = MEETING_TAB_STATUS_GROUPS[tabKey]
  if (!statuses || !statuses.length) return undefined
  return statuses.join(',')
}

export function meetingMatchesTab(row, tabKey) {
  if (!tabKey || tabKey === 'all') return true
  const statuses = MEETING_TAB_STATUS_GROUPS[tabKey]
  if (!statuses || !statuses.length) return true
  return statuses.includes(String((row && row.status) || '').toUpperCase())
}

function toNumber(value) {
  const num = Number(value || 0)
  return Number.isFinite(num) ? num : 0
}

export function parseMeetingDate(value) {
  if (value instanceof Date) return new Date(value.getTime())
  if (typeof value === 'number') return new Date(value)

  const raw = String(value || '').trim()
  if (!raw) return new Date(NaN)

  // iOS does not parse "YYYY-MM-DD HH:mm:ss" reliably, while ISO timestamps stay valid as-is.
  const normalized = /^\d{4}-\d{1,2}-\d{1,2}(?:\s|$)/.test(raw)
    ? raw.replace(/-/g, '/')
    : raw
  return new Date(normalized)
}

export function relativeTime(dateStr) {
  if (!dateStr) return '--'
  const now = Date.now()
  const ts = parseMeetingDate(dateStr).getTime()
  if (Number.isNaN(ts)) return String(dateStr).slice(0, 10) || '--'
  const diffMs = now - ts
  const diffMin = Math.floor(diffMs / 60000)
  const diffHr = Math.floor(diffMs / 3600000)
  const diffDay = Math.floor(diffMs / 86400000)
  if (diffMin < 1) return '刚刚'
  if (diffMin < 60) return `${diffMin}分钟前`
  if (diffHr < 24) return `${diffHr}小时前`
  if (diffDay === 1) return '昨天'
  if (diffDay < 30) return `${diffDay}天前`
  return String(dateStr).slice(0, 10) || '--'
}

export function computeDurationSec(row) {
  const audioDurationSec = toNumber(row && row.audioDurationSec)
  if (audioDurationSec > 0) return audioDurationSec
  if (row && row.startedAt && row.endedAt) {
    const diff = parseMeetingDate(row.endedAt).getTime() - parseMeetingDate(row.startedAt).getTime()
    if (diff > 0) return Math.floor(diff / 1000)
  }
  return 0
}

export function formatDuration(durationSec) {
  const sec = toNumber(durationSec)
  if (sec <= 0) return '--'
  const hours = Math.floor(sec / 3600)
  const minutes = Math.floor((sec % 3600) / 60)
  const seconds = sec % 60
  if (hours > 0) return `${hours}小时${minutes > 0 ? `${minutes}分` : ''}`
  if (minutes > 0) return `${minutes}分钟`
  return `${seconds}秒`
}

// 新建会议时的默认标题：会议 + 本地时间戳（YYYYMMDDHHmmss），与 PC 端保持一致。
export function buildDefaultMeetingTitle(prefix = '会议') {
  const now = new Date()
  const pad = (value) => String(value).padStart(2, '0')
  const stamp = [
    now.getFullYear(),
    pad(now.getMonth() + 1),
    pad(now.getDate()),
    pad(now.getHours()),
    pad(now.getMinutes()),
    pad(now.getSeconds()),
  ].join('')
  return `${prefix}${stamp}`
}

export function formatOffsetMmSs(offsetMs) {
  const totalSec = Math.max(0, Math.floor(toNumber(offsetMs) / 1000))
  const mm = String(Math.floor(totalSec / 60)).padStart(2, '0')
  const ss = String(totalSec % 60).padStart(2, '0')
  return `${mm}:${ss}`
}

// 参考实时会议：未命中预录声纹的发言人显示为 甲乙丙丁戊己庚辛壬癸，而非「发言人A/B/C」。
export const UNKNOWN_SPEAKER_NAMES = '甲乙丙丁戊己庚辛壬癸'.split('')

const UNKNOWN_SPEAKER_RE = /^发言人\s*[A-Za-z甲乙丙丁戊己庚辛壬癸]?$/
const EXPLICIT_UNKNOWN_RE = /^发言人\s*([甲乙丙丁戊己庚辛壬癸])$/

export function isUnknownSpeakerName(name) {
  const raw = String(name || '').trim()
  return !raw || UNKNOWN_SPEAKER_RE.test(raw)
}

function speakerKey(item, fallbackIdx) {
  if (!item) return `idx_${fallbackIdx}`
  return String(item.speakerId || item.speaker || item.id || `idx_${fallbackIdx}`)
}

// 按转录出现顺序，给每个未命中声纹的发言人依次分配 甲乙丙丁…，命中真名的保持原样。
// 同一发言人（同 speakerId/speaker）在整场会议中保持同一代号。
export function buildSpeakerDisplayMap(transcripts) {
  const map = {}
  let unknownIndex = 0
  ;(transcripts || []).forEach((item, idx) => {
    const key = speakerKey(item, idx)
    if (Object.prototype.hasOwnProperty.call(map, key)) return
    const raw = String((item && item.speaker) || '').trim()
    const explicit = raw.match(EXPLICIT_UNKNOWN_RE)
    if (explicit) {
      map[key] = explicit[1]
    } else if (isUnknownSpeakerName(raw)) {
      map[key] = UNKNOWN_SPEAKER_NAMES[unknownIndex % UNKNOWN_SPEAKER_NAMES.length]
      unknownIndex += 1
    } else {
      map[key] = raw
    }
  })
  return map
}

// 取单条转录的展示发言人名：优先用预构建的映射，兜底处理空值与「发言人甲」形式。
export function speakerDisplayName(item, map) {
  const key = speakerKey(item, 0)
  if (map && Object.prototype.hasOwnProperty.call(map, key)) return map[key]
  const raw = String((item && item.speaker) || '').trim()
  if (!raw) return '发言人'
  const explicit = raw.match(EXPLICIT_UNKNOWN_RE)
  return explicit ? explicit[1] : raw
}

export function meetingNeedsPassword(row) {
  return Boolean(row && row.isEncrypted && row.hasPassword)
}

export function buildMeetingTarget(row) {
  const meetingId = encodeURIComponent(String(row.id))
  if (row.isOwner === false || (row.cloudStreamFinalized && !row.hasPendingRecording)) {
    return `/pages/meeting/detail?id=${meetingId}`
  }
  const active = ['CREATED', 'RECORDING', 'PAUSED', 'TRANSCRIBING'].includes(row.status)
  const capturing = active && !row.audioUrl && !row.endedAt && !row.audioFiles?.length
  if (row.sourceType === 'REALTIME' && (row.hasPendingRecording || capturing)) {
    return `/pages/meeting/recording?id=${meetingId}`
  }
  if (row.status === 'INTERRUPTED') {
    return `/pages/meeting/interrupted?id=${meetingId}`
  }
  return `/pages/meeting/detail?id=${meetingId}`
}

export function mapMeetingCard(row) {
  const mappedStatus = STATUS_MAP[row.status] || { key: 'processing', label: row.status || '处理中' }
  const durationSec = computeDurationSec(row)
  const speakerNames = Array.isArray(row.speakerNames) ? row.speakerNames : []
  const speakerCount = toNumber(row.speakerCount) || speakerNames.length

  return {
    ...row,
    statusKey: mappedStatus.key,
    statusLabel: mappedStatus.label,
    durationSec,
    durationText: formatDuration(durationSec),
    createdText: relativeTime(row.createdAt),
    speakerNames,
    speakerCount,
    locked: meetingNeedsPassword(row),
  }
}
