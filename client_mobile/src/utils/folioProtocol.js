export const FOLIO_SERVICE_UUID = '0000EBE0-0000-1000-8000-00805F9B34FB'
export const FOLIO_WRITE_CHARACTERISTIC_UUID = '0000EBE1-0000-1000-8000-00805F9B34FB'
export const FOLIO_RESPONSE_CHARACTERISTIC_UUID = '0000EBE2-0000-1000-8000-00805F9B34FB'
export const FOLIO_REALTIME_CHARACTERISTIC_UUID = '0000EBE3-0000-1000-8000-00805F9B34FB'
export const FOLIO_OFFLINE_CHARACTERISTIC_UUID = '0000EBE4-0000-1000-8000-00805F9B34FB'

export const FOLIO_DEFAULT_AUDIO_CONFIG = {
  format: 'pcm_s16le',
  sampleRate: 16000,
  channels: 1,
  bitsPerSample: 16,
  ext: 'wav',
  mimeType: 'audio/wav',
  label: 'PCM 16kHz',
}

export function isPcmAudioConfig(audioConfig = {}) {
  const format = String(audioConfig.format || FOLIO_DEFAULT_AUDIO_CONFIG.format).toLowerCase()
  return format === 'pcm' || format === 'pcm_s16le' || format === 's16le'
}

function cleanHex(value = '') {
  return String(value || '')
    .replace(/0x/gi, '')
    .replace(/[^0-9a-f]/gi, '')
    .toUpperCase()
}

function readUInt32BE(bytes, start) {
  return (
    (bytes[start] << 24) |
    (bytes[start + 1] << 16) |
    (bytes[start + 2] << 8) |
    bytes[start + 3]
  ) >>> 0
}

export function normalizeUuid(value = '') {
  return String(value || '').trim().toUpperCase()
}

function getBleAdvertisedName(device = {}) {
  return String(device.name || device.localName || '').trim()
}

// 协议文档 1.2：广播包厂商信息 0xFF 字段 = 0x414A(ASCII "AJ") + MAC + SN，
// 这是所有 Folio 设备通用的、不随设备名/型号变化的权威标识。
const FOLIO_MANUFACTURER_ID_HEX = '414A'
// 已知 Folio 设备在广播里使用的服务 UUID 关键字：AF30 为 Folio Air 广播服务，EBE0 为控制服务。
const FOLIO_ADVERTISED_SERVICE_KEYWORDS = ['AF30', 'EBE0']

function hasFolioManufacturerData(advertisData) {
  if (!advertisData) return false
  const hex = bufferToHex(advertisData)
  if (!hex) return false
  // 兼容公司 ID 大小端两种排列（414A / 4A41）。
  return hex.includes(FOLIO_MANUFACTURER_ID_HEX) || hex.includes('4A41')
}

function hasFolioServiceUuid(serviceUuids = []) {
  return (serviceUuids || []).some((uuid) => {
    const normalized = normalizeUuid(uuid)
    return FOLIO_ADVERTISED_SERVICE_KEYWORDS.some((keyword) => normalized.includes(keyword))
  })
}

/**
 * 判断扫描到的 BLE 广播是否属于 Folio 录音卡。
 *
 * 识别优先级：
 * 1. 广播厂商数据 0xFF 字段以 0x414A(AJ) 开头（协议文档权威依据，覆盖全部机型 / 改名设备）
 * 2. 广播服务 UUID 命中已知 Folio 服务（AF30 / EBE0）
 * 3. 与上次配对 deviceId 一致
 * 4. 设备名称含 folio（如 "Folio Air"，兜底）
 */
export function isFolioBleDevice(device = {}, options = {}) {
  if (!device || !device.deviceId) return false

  if (hasFolioManufacturerData(device.advertisData)) return true

  if (hasFolioServiceUuid(device.advertisServiceUUIDs)) return true

  const lastDeviceId = String(options.lastDeviceId || '').trim()
  if (lastDeviceId && String(device.deviceId) === lastDeviceId) return true

  const name = getBleAdvertisedName(device)
  if (name && /folio/i.test(name)) return true

  return false
}

export function isFolioDeviceName(name = '') {
  const deviceName = String(name || '').trim()
  if (!deviceName) return false
  return /folio/i.test(deviceName)
}

export function bufferToHex(buffer) {
  if (!buffer) return ''
  const bytes = buffer instanceof Uint8Array ? buffer : new Uint8Array(buffer)
  return Array.from(bytes).map((item) => item.toString(16).padStart(2, '0')).join('').toUpperCase()
}

export function hexToArrayBuffer(hex) {
  const value = cleanHex(hex)
  const normalized = value.length % 2 === 0 ? value : `0${value}`
  const buffer = new ArrayBuffer(normalized.length / 2)
  const view = new Uint8Array(buffer)
  for (let i = 0; i < normalized.length; i += 2) {
    view[i / 2] = parseInt(normalized.slice(i, i + 2), 16)
  }
  return buffer
}

export function crc16Modbus(hex) {
  const data = cleanHex(hex)
  let crc = 0xFFFF
  for (let i = 0; i < data.length; i += 2) {
    crc ^= parseInt(data.slice(i, i + 2), 16) & 0xFF
    for (let bit = 0; bit < 8; bit += 1) {
      if ((crc & 0x0001) !== 0) {
        crc = (crc >> 1) ^ 0xA001
      } else {
        crc >>= 1
      }
    }
  }
  crc &= 0xFFFF
  return crc.toString(16).padStart(4, '0').toUpperCase()
}

export function buildTimePayload(date = new Date()) {
  const bytes = [
    date.getFullYear() - 1970,
    date.getMonth() + 1,
    date.getDate(),
    date.getHours(),
    date.getMinutes(),
    date.getSeconds(),
  ]
  return bytes.map((item) => item.toString(16).padStart(2, '0')).join('').toUpperCase()
}

export function buildFolioCommand(commandHex, dataHex = '', serialHex = '0000') {
  const command = cleanHex(commandHex).padStart(4, '0').slice(-4)
  const serial = cleanHex(serialHex).padStart(4, '0').slice(-4)
  const payload = cleanHex(dataHex)
  const lengthHex = (payload.length / 2).toString(16).padStart(4, '0').toUpperCase()
  const body = `AA5501${command}${lengthHex}${serial}${payload}`
  return hexToArrayBuffer(`${body}${crc16Modbus(body)}`)
}

export function parseFolioFrame(source) {
  const rawHex = typeof source === 'string' ? cleanHex(source) : bufferToHex(source)
  if (!rawHex || rawHex.length < 22 || !rawHex.startsWith('AA5501')) {
    return null
  }
  const command = rawHex.slice(6, 10)
  const length = parseInt(rawHex.slice(10, 14), 16) || 0
  const serialHex = rawHex.slice(14, 18)
  const dataStart = 18
  const dataEnd = dataStart + length * 2
  return {
    rawHex,
    command,
    length,
    serialHex,
    dataHex: rawHex.slice(dataStart, dataEnd),
    crcHex: rawHex.slice(dataEnd, dataEnd + 4),
  }
}

export function parseStartRecordingAck(dataHex = '') {
  const value = cleanHex(dataHex)
  const success = value.slice(0, 2) === '01'
  const fileNameHex = value.slice(2)
  let fileName = ''
  if (fileNameHex) {
    try {
      fileName = decodeUtf8Hex(fileNameHex)
    } catch (error) {
      fileName = ''
    }
  }
  return { success, fileName }
}

export function parseStopRecordingAck(dataHex = '') {
  const value = cleanHex(dataHex)
  const success = value.slice(0, 2) === '01'
  if (value.length <= 2) {
    return { success, fileSize: 0, fileName: '' }
  }
  const bytes = new Uint8Array(hexToArrayBuffer(value))
  if (bytes.length < 5) {
    return { success, fileSize: 0, fileName: '' }
  }
  const fileSize = readUInt32BE(bytes, 1)
  const fileName = bytes.length > 5 ? decodeUtf8(Array.from(bytes.slice(5)).filter((item) => item !== 0)) : ''
  return { success, fileSize, fileName }
}

export function parseDeviceInfo(dataHex = '') {
  const clean = cleanHex(dataHex)
  if (!clean || clean.length < 86) {
    return {}
  }
  const bytes = new Uint8Array(hexToArrayBuffer(clean))
  const totalMemoryBytes = readUInt32BE(bytes, 0)
  const freeMemoryBytes = readUInt32BE(bytes, 4)
  const chargeStatusMap = {
    0x00: '未充电',
    0x01: '充电中',
    0x02: '已充满',
  }
  const recordStatusMap = {
    0x00: '未录音',
    0x01: '录音中',
    0x02: '暂停中',
  }
  return {
    totalMemoryBytes,
    freeMemoryBytes,
    totalMemoryKB: (totalMemoryBytes / 1024).toFixed(2),
    freeMemoryKB: (freeMemoryBytes / 1024).toFixed(2),
    chargeStatus: chargeStatusMap[bytes[8]] || '未知状态',
    batteryPercent: Number(bytes[9] || 0),
    recordStatus: recordStatusMap[bytes[10]] || '未知状态',
    version: `${bytes[11] || 0}.${bytes[12] || 0}.${bytes[13] || 0}`,
    usbSupport: bytes[14] === 0x01,
    currentMode: bytes[15] === 0x01 ? '普通模式' : '电话模式',
    ledStatus: bytes[16] === 0x01,
    modelName: decodeUtf8(Array.from(bytes.slice(17, 37)).filter((item) => item !== 0)),
    lowPowerShutdownMin: Number(bytes[37] || 0),
    noiseReductionLevel: Number(bytes[38] || 0),
    voiceControlEnabled: bytes[39] === 0x01,
    segmentedRecordingMode: Number(bytes[40] || 0),
    backlightEnabled: bytes[41] === 0x01,
    usbConnected: bytes[42] === 0x01,
  }
}

export function mergeArrayBuffers(buffers = []) {
  const list = (buffers || []).filter((item) => item && item.byteLength > 0)
  const totalLength = list.reduce((sum, item) => sum + item.byteLength, 0)
  const merged = new Uint8Array(totalLength)
  let offset = 0
  list.forEach((item) => {
    merged.set(new Uint8Array(item), offset)
    offset += item.byteLength
  })
  return merged.buffer
}

export function buildWavHeader(pcmByteLength = 0, options = {}) {
  const sampleRate = Number(options.sampleRate || FOLIO_DEFAULT_AUDIO_CONFIG.sampleRate)
  const channels = Number(options.channels || FOLIO_DEFAULT_AUDIO_CONFIG.channels)
  const bitsPerSample = Number(options.bitsPerSample || FOLIO_DEFAULT_AUDIO_CONFIG.bitsPerSample)
  const bytesPerSample = (bitsPerSample / 8) * channels
  const byteRate = sampleRate * bytesPerSample
  const payloadSize = Math.max(0, Number(pcmByteLength || 0))
  const buffer = new ArrayBuffer(44)
  const view = new DataView(buffer)

  function writeAscii(offset, text) {
    for (let i = 0; i < text.length; i += 1) {
      view.setUint8(offset + i, text.charCodeAt(i))
    }
  }

  writeAscii(0, 'RIFF')
  view.setUint32(4, 36 + payloadSize, true)
  writeAscii(8, 'WAVE')
  writeAscii(12, 'fmt ')
  view.setUint32(16, 16, true)
  view.setUint16(20, 1, true)
  view.setUint16(22, channels, true)
  view.setUint32(24, sampleRate, true)
  view.setUint32(28, byteRate, true)
  view.setUint16(32, bytesPerSample, true)
  view.setUint16(34, bitsPerSample, true)
  writeAscii(36, 'data')
  view.setUint32(40, payloadSize, true)
  return buffer
}

export function wrapPcmAsWav(pcmBuffer, options = {}) {
  const pcmBytes = pcmBuffer instanceof Uint8Array ? pcmBuffer : new Uint8Array(pcmBuffer || new ArrayBuffer(0))
  const header = buildWavHeader(pcmBytes.byteLength, options)
  const buffer = new ArrayBuffer(44 + pcmBytes.byteLength)
  const data = new Uint8Array(buffer)
  data.set(new Uint8Array(header), 0)
  data.set(pcmBytes, 44)
  return buffer
}

export function detectAudioConfigFromChunk(buffer) {
  const bytes = new Uint8Array(buffer || new ArrayBuffer(0))
  if (bytes.length >= 4) {
    const signature = String.fromCharCode(bytes[0], bytes[1], bytes[2], bytes[3])
    if (signature === 'RIFF') {
      return {
        format: 'wav',
        ext: 'wav',
        mimeType: 'audio/wav',
        label: 'WAV',
      }
    }
    if (signature === 'OggS') {
      return {
        format: 'ogg',
        ext: 'ogg',
        mimeType: 'audio/ogg',
        label: 'OGG',
      }
    }
  }
  if (bytes.length >= 2) {
    const head = (bytes[0] << 8) | bytes[1]
    if (head === 0xFFFB || head === 0xFFF3 || head === 0xFFF2) {
      return {
        format: 'mp3',
        ext: 'mp3',
        mimeType: 'audio/mpeg',
        label: 'MP3',
      }
    }
  }
  return { ...FOLIO_DEFAULT_AUDIO_CONFIG }
}

export function buildRecordedAudioBuffer(chunks = [], audioConfig = {}) {
  const merged = mergeArrayBuffers(chunks)
  if (isPcmAudioConfig(audioConfig)) {
    return wrapPcmAsWav(merged, audioConfig)
  }
  return merged
}

export function estimateAudioLevel(buffer, audioConfig = {}) {
  const bytes = new Uint8Array(buffer || new ArrayBuffer(0))
  if (!bytes.length) return 0
  const format = String(audioConfig.format || '').toLowerCase()

  let pcmStart = 0
  let pcmBytes = bytes
  if (format === 'wav' && bytes.length > 44 && String.fromCharCode(bytes[0], bytes[1], bytes[2], bytes[3]) === 'RIFF') {
    pcmStart = 44
    pcmBytes = bytes.slice(pcmStart)
  }

  if (format === 'pcm_s16le' || format === 'pcm' || format === 's16le' || format === 'wav') {
    if (pcmBytes.length < 2) return 0
    let sampleCount = 0
    let sum = 0
    for (let i = 0; i + 1 < pcmBytes.length; i += 2) {
      const value = (pcmBytes[i + 1] << 8) | pcmBytes[i]
      const sample = value > 0x7FFF ? value - 0x10000 : value
      sum += Math.abs(sample) / 32768
      sampleCount += 1
    }
    return sampleCount ? Math.min(1, sum / sampleCount) : 0
  }

  let energy = 0
  for (let i = 0; i < bytes.length; i += 1) {
    energy += Math.abs(bytes[i] - 128) / 128
  }
  return Math.min(1, energy / bytes.length)
}

// ─── 离线文件管理（对应 CMD 0x8109 / 0x811A / 0x810E / 0x8114）──────────────

export const FOLIO_FILE_NAME_BYTE_LENGTH = 14
export const FOLIO_FILE_LIST_PAGE_SIZE = 20
const FILE_LIST_SERIAL_HEX = '0001'
const FILE_DOWNLOAD_SERIAL_HEX = '0000'

function bytesToHex(bytes = []) {
  return bytes.map((item) => Number(item).toString(16).padStart(2, '0')).join('').toUpperCase()
}

function padFileNameBytes(nameBytes = []) {
  const sliced = nameBytes.slice(0, FOLIO_FILE_NAME_BYTE_LENGTH)
  const padded = new Array(FOLIO_FILE_NAME_BYTE_LENGTH).fill(0)
  for (let i = 0; i < sliced.length; i += 1) padded[i] = sliced[i]
  return padded
}

export function encodeFolioFileNameHex(fileName = '') {
  return bytesToHex(padFileNameBytes(encodeUtf8ToBytes(fileName)))
}

export function resolveFolioFileNameHex(fileName = '', fileNameHex = '') {
  const raw = cleanHex(fileNameHex)
  if (raw) {
    return raw.padEnd(FOLIO_FILE_NAME_BYTE_LENGTH * 2, '0').slice(0, FOLIO_FILE_NAME_BYTE_LENGTH * 2)
  }
  return encodeFolioFileNameHex(fileName)
}

function decodeFileNameBytes(rawBytes = []) {
  const list = Array.isArray(rawBytes) ? rawBytes : []
  const nullIndex = list.findIndex((item) => item === 0)
  const nameBytes = nullIndex === -1 ? list : list.slice(0, nullIndex)
  return nameBytes.length ? decodeUtf8(nameBytes) : ''
}

function encodeUtf8ToBytes(text = '') {
  const encoded = encodeURIComponent(String(text || ''))
  const out = []
  for (let i = 0; i < encoded.length; i += 1) {
    const ch = encoded.charAt(i)
    if (ch === '%') {
      out.push(parseInt(encoded.slice(i + 1, i + 3), 16))
      i += 2
    } else {
      out.push(ch.charCodeAt(0))
    }
  }
  return out
}

function uint32ToHexBE(value = 0) {
  const num = Math.max(0, Math.floor(Number(value) || 0)) & 0xFFFFFFFF
  return num.toString(16).padStart(8, '0').toUpperCase()
}

/** 获取文件数量 payload (4 字节占位) */
export function buildFileCountPayload() {
  return '00000000'
}

/** 解析 0x011A 响应数据 */
export function parseFileCountAck(dataHex = '') {
  const clean = cleanHex(dataHex)
  if (clean.length < 8) return { total: 0 }
  const bytes = new Uint8Array(hexToArrayBuffer(clean))
  return { total: readUInt32BE(bytes, 0) }
}

/**
 * 构造 0x8109 获取文件列表分页请求 payload
 * @param {number} startIndex 起始索引（含）
 * @param {number} endIndex 结束索引（含）
 */
export function buildFileListPayload(startIndex = 0, endIndex = FOLIO_FILE_LIST_PAGE_SIZE - 1) {
  const safeStart = Math.max(0, Math.floor(Number(startIndex) || 0))
  const safeEnd = Math.max(safeStart, Math.floor(Number(endIndex) || 0))
  return `${uint32ToHexBE(safeStart)}${uint32ToHexBE(safeEnd)}`
}

/**
 * 解析 0x0109 单条文件响应
 * data[0]=status(0x00 空/0x01 有更多/0x02 结束), data[1-4]=fileSize, data[5..]=fileName
 *
 * 文件名按 C 字符串解析（遇第一个 0x00 截断），并保留 14 字节 fileNameHex，
 * 下载时原样回传，避免短文件名重编码与设备侧不一致。
 */
export function parseFileListItem(dataHex = '') {
  const clean = cleanHex(dataHex)
  if (clean.length < 2) return null
  const bytes = new Uint8Array(hexToArrayBuffer(clean))
  const status = bytes[0]
  if (bytes.length < 5) {
    return {
      status,
      isEmpty: status === 0x00,
      isEnd: status === 0x02 || status === 0x00,
      fileSize: 0,
      fileName: '',
      fileNameHex: encodeFolioFileNameHex(''),
    }
  }
  const fileSize = readUInt32BE(bytes, 1)
  const rawNameBytes = bytes.length > 5 ? Array.from(bytes.slice(5)) : []
  const fileName = decodeFileNameBytes(rawNameBytes)
  return {
    status,
    isEmpty: status === 0x00 && !fileName,
    isEnd: status === 0x02 || status === 0x00,
    hasMore: status === 0x01,
    fileSize,
    fileName,
    fileNameHex: bytesToHex(padFileNameBytes(rawNameBytes)),
  }
}

/** 构造 0x810E 下载文件 payload：文件名(14B) + 偏移(4B BE) */
export function buildFileDownloadPayload(fileName = '', offset = 0, fileNameHex = '') {
  return `${resolveFolioFileNameHex(fileName, fileNameHex)}${uint32ToHexBE(offset)}`
}

/** 解析 0x010E 下载确认：data[0]=status, data[1-4]=fileSize */
export function parseFileDownloadAck(dataHex = '') {
  const clean = cleanHex(dataHex)
  if (clean.length < 2) return { success: false, fileSize: 0 }
  const bytes = new Uint8Array(hexToArrayBuffer(clean))
  const success = bytes[0] === 0x01
  const fileSize = bytes.length >= 5 ? readUInt32BE(bytes, 1) : 0
  return { success, fileSize }
}

/** 解析 0x4105 文件传输结束：data 为 14B 文件名 */
export function parseFileTransferEnd(dataHex = '') {
  const clean = cleanHex(dataHex)
  if (!clean) return { fileName: '' }
  const bytes = new Uint8Array(hexToArrayBuffer(clean))
  const nameBytes = Array.from(bytes).filter((item) => item !== 0)
  return { fileName: nameBytes.length ? decodeUtf8(nameBytes) : '' }
}

/** 文件列表/文件数量固定使用 0x0001 作为流水号 */
export function getFileListSerialHex() {
  return FILE_LIST_SERIAL_HEX
}

/** 文件下载固定使用 0x0000，与设备示例命令一致 */
export function getFileDownloadSerialHex() {
  return FILE_DOWNLOAD_SERIAL_HEX
}

/** 构造 0x8114 停止文件传输 payload */
export function buildStopFileTransferPayload() {
  return '01'
}

/**
 * 构造 0x810A 删除文件 payload（单文件删除）
 * 格式：标志(1B) + 文件名(14B)
 * - 标志 0x01 表示这是最后一批（单文件即最后一批）
 * - 文件名固定 14 字节，UTF-8 编码，不足补 0x00，超出截断
 */
export function buildDeleteFilePayload(fileName = '', fileNameHex = '') {
  return `01${resolveFolioFileNameHex(fileName, fileNameHex)}`
}

/** 解析 0x010A 删除确认：data[0]=0x01 表示设备已接收删除列表 */
export function parseDeleteFileAck(dataHex = '') {
  const clean = cleanHex(dataHex)
  if (clean.length < 2) return { success: false }
  const bytes = new Uint8Array(hexToArrayBuffer(clean))
  return { success: bytes[0] === 0x01 }
}

export function decodeUtf8Hex(hex) {
  const bytes = new Uint8Array(hexToArrayBuffer(hex))
  return decodeUtf8(Array.from(bytes).filter((item) => item !== 0))
}

export function decodeUtf8(bytes = []) {
  if (!bytes.length) return ''
  let encoded = ''
  bytes.forEach((item) => {
    encoded += `%${item.toString(16).padStart(2, '0')}`
  })
  try {
    return decodeURIComponent(encoded)
  } catch (error) {
    return ''
  }
}
