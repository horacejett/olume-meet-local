import {
  FOLIO_FILE_LIST_PAGE_SIZE,
  FOLIO_OFFLINE_CHARACTERISTIC_UUID,
  FOLIO_REALTIME_CHARACTERISTIC_UUID,
  FOLIO_RESPONSE_CHARACTERISTIC_UUID,
  FOLIO_SERVICE_UUID,
  FOLIO_WRITE_CHARACTERISTIC_UUID,
  buildDeleteFilePayload,
  buildFileCountPayload,
  buildFileDownloadPayload,
  buildFileListPayload,
  buildFolioCommand,
  buildStopFileTransferPayload,
  buildTimePayload,
  bufferToHex,
  getFileDownloadSerialHex,
  getFileListSerialHex,
  isFolioBleDevice,
  normalizeUuid,
  parseDeleteFileAck,
  parseDeviceInfo,
  parseFileCountAck,
  parseFileDownloadAck,
  parseFileListItem,
  parseFolioFrame,
} from '@/utils/folioProtocol'

const LAST_DEVICE_STORAGE_KEY = 'folio_last_device_id'

function getBleApi() {
  if (typeof wx !== 'undefined') return wx
  if (typeof uni !== 'undefined') return uni
  throw new Error('当前环境不支持蓝牙能力')
}

function callApi(method, options = {}) {
  const api = getBleApi()
  const fn = api[method]
  if (typeof fn !== 'function') {
    return Promise.reject(new Error(`当前环境不支持 ${method}`))
  }
  return new Promise((resolve, reject) => {
    fn({
      ...options,
      success: resolve,
      fail: reject,
    })
  })
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms))
}

function readableError(err, fallback) {
  const message = err && (err.errMsg || err.message)
  return message ? String(message) : fallback
}

function getAdapterInitErrorMessage(error) {
  const errCode = Number(error && (error.errCode || error.code))
  const message = readableError(error, '').toLowerCase()

  if (errCode === 10001) {
    return '请先打开手机蓝牙'
  }

  // Android and iOS report missing OS-level Bluetooth authorization with
  // different errCodes, but both include a system permission message.
  if (/system permission|permission denied|permission.*denied/.test(message)) {
    return '请允许微信使用蓝牙'
  }

  return readableError(error, '蓝牙适配器初始化失败')
}

class FolioBleManager {
  constructor() {
    this.listeners = {
      stateChange: new Set(),
      deviceFound: new Set(),
      controlFrame: new Set(),
      audioData: new Set(),
      offlineData: new Set(),
      disconnect: new Set(),
      reconnecting: new Set(),
      reconnected: new Set(),
    }
    this.responseWaiters = []
    this.deviceMap = new Map()
    this.deviceFoundHandler = this.handleDeviceFound.bind(this)
    this.bleValueHandler = this.handleBleValueChange.bind(this)
    this.connectionStateHandler = this.handleConnectionStateChange.bind(this)
    this.discoveryBound = false
    this.valueChangeBound = false
    this.connectionStateBound = false
    this.manualDisconnecting = false
    // 断线自动重连：会话期间任意意外掉线都会触发持续重连，直到恢复或重试耗尽
    this.autoReconnectEnabled = false
    this.reconnecting = false
    this.maxReconnectAttempts = 30
    this.commandSerial = 0
    this.commandQueue = Promise.resolve()
    this.state = this.createDefaultState()
  }

  createDefaultState() {
    return {
      adapterReady: false,
      scanning: false,
      connecting: false,
      connected: false,
      deviceId: '',
      deviceName: '',
      serviceId: '',
      writeCharacteristicId: '',
      responseCharacteristicId: '',
      realtimeCharacteristicId: '',
      offlineCharacteristicId: '',
      batteryPercent: 0,
      recordStatus: '未录音',
      chargeStatus: '',
      version: '',
      lastResponseCommand: '',
      modelName: '',
    }
  }

  getState() {
    return { ...this.state }
  }

  getLastDeviceId() {
    try {
      return uni.getStorageSync(LAST_DEVICE_STORAGE_KEY) || ''
    } catch (error) {
      return ''
    }
  }

  clearLastDeviceId() {
    try {
      uni.removeStorageSync(LAST_DEVICE_STORAGE_KEY)
    } catch (error) {
      // ignore
    }
  }

  on(event, callback) {
    if (this.listeners[event] && typeof callback === 'function') {
      this.listeners[event].add(callback)
    }
  }

  off(event, callback) {
    if (this.listeners[event]) {
      this.listeners[event].delete(callback)
    }
  }

  emit(event, payload) {
    if (!this.listeners[event]) return
    this.listeners[event].forEach((callback) => {
      try {
        callback(payload)
      } catch (error) {
        console.error(`[folioBle] listener error for ${event}`, error)
      }
    })
  }

  emitState() {
    this.emit('stateChange', this.getState())
  }

  nextCommandSerialHex() {
    this.commandSerial = (this.commandSerial + 1) & 0xFFFF
    if (this.commandSerial === 0) {
      this.commandSerial = 1
    }
    return this.commandSerial.toString(16).padStart(4, '0').toUpperCase()
  }

  enqueueCommand(task) {
    const run = async () => task()
    const pending = this.commandQueue.catch(() => null).then(run)
    this.commandQueue = pending.catch(() => null)
    return pending
  }

  rejectAllWaiters(error) {
    if (!this.responseWaiters.length) return
    const waiters = this.responseWaiters.slice()
    this.responseWaiters = []
    waiters.forEach((waiter) => waiter.reject(error))
  }

  async ensureReady() {
    await this.ensurePermissions()
    try {
      await callApi('openBluetoothAdapter')
    } catch (error) {
      throw new Error(getAdapterInitErrorMessage(error))
    }
    this.state.adapterReady = true
    this.bindListeners()
    this.emitState()
    return this.getState()
  }

  async ensurePermissions() {
    const api = getBleApi()
    if (typeof api.getSetting !== 'function') return

    const setting = await callApi('getSetting').catch(() => ({ authSetting: {} }))
    const authSetting = (setting && setting.authSetting) || {}
    const tasks = []

    if (authSetting['scope.userLocation'] !== true && typeof api.authorize === 'function') {
      tasks.push(
        callApi('authorize', { scope: 'scope.userLocation' }).catch(() => {
          throw new Error('需要位置权限才能扫描附近的 Folio 设备')
        })
      )
    }

    if (authSetting['scope.bluetooth'] !== true && typeof api.authorize === 'function') {
      tasks.push(callApi('authorize', { scope: 'scope.bluetooth' }).catch(() => null))
    }

    if (tasks.length) {
      await Promise.all(tasks)
    }
  }

  bindListeners() {
    const api = getBleApi()
    if (!this.discoveryBound && typeof api.onBluetoothDeviceFound === 'function') {
      api.onBluetoothDeviceFound(this.deviceFoundHandler)
      this.discoveryBound = true
    }
    if (!this.valueChangeBound && typeof api.onBLECharacteristicValueChange === 'function') {
      api.onBLECharacteristicValueChange(this.bleValueHandler)
      this.valueChangeBound = true
    }
    if (!this.connectionStateBound && typeof api.onBLEConnectionStateChange === 'function') {
      api.onBLEConnectionStateChange(this.connectionStateHandler)
      this.connectionStateBound = true
    }
  }

  async startDiscovery() {
    await this.ensureReady()
    if (this.state.scanning) return this.listDevices()
    this.deviceMap.clear()
    try {
      await callApi('startBluetoothDevicesDiscovery', {
        allowDuplicatesKey: false,
      })
      this.state.scanning = true
      this.emitState()
      return this.listDevices()
    } catch (error) {
      throw new Error(readableError(error, '蓝牙扫描启动失败'))
    }
  }

  async stopDiscovery() {
    if (!this.state.scanning) return
    try {
      await callApi('stopBluetoothDevicesDiscovery')
    } catch (error) {
      // ignore
    }
    this.state.scanning = false
    this.emitState()
  }

  listDevices() {
    return Array.from(this.deviceMap.values())
  }

  handleDeviceFound(res) {
    const devices = (res && res.devices) || []
    const lastDeviceId = this.getLastDeviceId()
    devices.forEach((item) => {
      console.log('[folioBle] rawDeviceFound', {
        deviceId: item.deviceId,
        name: item.name,
        localName: item.localName,
        advertisServiceUUIDs: item.advertisServiceUUIDs,
        advertisDataHex: bufferToHex(item.advertisData),
        RSSI: item.RSSI,
        isFolio: isFolioBleDevice(item, { lastDeviceId }),
      })
    })
    devices.forEach((item) => {
      if (!isFolioBleDevice(item, { lastDeviceId })) return
      const name = item.name || item.localName || ''
      const device = {
        deviceId: item.deviceId,
        name,
        RSSI: item.RSSI,
        advertisData: item.advertisData,
        advertisServiceUUIDs: item.advertisServiceUUIDs,
      }
      this.deviceMap.set(device.deviceId, device)
      this.emit('deviceFound', device)
    })
  }

  async refreshDeviceNameFromBle(deviceId) {
    if (!deviceId) return ''
    const cached = this.deviceMap.get(deviceId)
    let name = (cached && cached.name) || this.state.deviceName || ''
    try {
      const res = await callApi('getBluetoothDevices')
      const devices = (res && res.devices) || []
      const matched = devices.find((item) => item.deviceId === deviceId)
      if (matched) {
        name = matched.name || matched.localName || name
        if (name) {
          this.deviceMap.set(deviceId, {
            ...(cached || { deviceId }),
            name,
            RSSI: matched.RSSI,
            advertisData: matched.advertisData,
            advertisServiceUUIDs: matched.advertisServiceUUIDs,
          })
        }
      }
    } catch (error) {
      // ignore：部分环境连接后无法立即 getBluetoothDevices
    }
    return name
  }

  async connect(deviceId) {
    if (!deviceId) {
      throw new Error('请选择要连接的 Folio 设备')
    }
    await this.ensureReady()
    if (this.state.connected && this.state.deviceId === deviceId) {
      return this.getState()
    }
    if (this.state.connected && this.state.deviceId && this.state.deviceId !== deviceId) {
      await this.disconnect()
    }
    await this.stopDiscovery()

    // 用户主动发起的连接：开启断线自动重连开关，清除主动断开标记
    this.manualDisconnecting = false
    this.autoReconnectEnabled = true
    this.state.connecting = true
    this.emitState()

    let connectionCreated = false
    try {
      await this.establishConnection(deviceId, () => { connectionCreated = true })
      return this.getState()
    } catch (error) {
      this.rejectAllWaiters(new Error('Folio 设备连接已断开'))
      if (connectionCreated) {
        try {
          await callApi('closeBLEConnection', { deviceId })
        } catch (closeError) {
          // ignore close error
        }
      }
      this.state = {
        ...this.createDefaultState(),
        adapterReady: this.state.adapterReady,
      }
      this.emitState()
      throw new Error(readableError(error, 'Folio 设备连接失败'))
    }
  }

  /**
   * 建立 BLE 连接并完成服务发现、特征订阅与状态写入。
   *
   * 抽取自 connect()，供首次连接与断线自动重连 startAutoReconnect() 复用，
   * 保证两条路径的连接建立逻辑完全一致（DRY）。
   *
   * @param {string} deviceId
   * @param {() => void} [onConnectionCreated] createBLEConnection 成功后的回调，
   *   供调用方在失败时判断是否需要 closeBLEConnection。
   */
  /**
   * 建立底层 BLE 连接，带失败重试。
   *
   * `createBLEConnection:fail connect time out` 在微信 / iOS 上是常见的首次连接偶发超时：
   * 设备虽在广播，但第一次 GATT 连接握手常会超时，重试即可成功。
   * 每次失败后先 closeBLEConnection 清理可能残留的半连接，再退避重试。
   */
  async createBleConnectionWithRetry(deviceId, { attempts = 3, timeout = 12000, backoff = 400 } = {}) {
    let lastError
    for (let attempt = 1; attempt <= attempts; attempt += 1) {
      try {
        await callApi('createBLEConnection', { deviceId, timeout })
        return
      } catch (error) {
        lastError = error
        console.warn(`[folioBle] createBLEConnection 第 ${attempt}/${attempts} 次失败`, error && (error.errMsg || error.message))
        try {
          await callApi('closeBLEConnection', { deviceId })
        } catch (closeError) {
          // ignore：可能本来就没有连接
        }
        if (attempt < attempts) await sleep(backoff * attempt)
      }
    }
    throw lastError
  }

  async establishConnection(deviceId, onConnectionCreated) {
    await this.createBleConnectionWithRetry(deviceId)
    if (typeof onConnectionCreated === 'function') onConnectionCreated()
    await sleep(150)
    const servicesRes = await callApi('getBLEDeviceServices', { deviceId })
    const services = servicesRes.services || []
    const service = services.find((item) => normalizeUuid(item.uuid) === FOLIO_SERVICE_UUID) ||
      services.find((item) => normalizeUuid(item.uuid).includes('EBE0'))
    if (!service) {
      throw new Error('未找到 Folio 控制服务')
    }

    const charsRes = await callApi('getBLEDeviceCharacteristics', {
      deviceId,
      serviceId: service.uuid,
    })
    const characteristics = charsRes.characteristics || []
    const writeCharacteristic = characteristics.find((item) => normalizeUuid(item.uuid) === FOLIO_WRITE_CHARACTERISTIC_UUID)
    const responseCharacteristic = characteristics.find((item) => normalizeUuid(item.uuid) === FOLIO_RESPONSE_CHARACTERISTIC_UUID)
    const realtimeCharacteristic = characteristics.find((item) => normalizeUuid(item.uuid) === FOLIO_REALTIME_CHARACTERISTIC_UUID)
    const offlineCharacteristic = characteristics.find((item) => normalizeUuid(item.uuid) === FOLIO_OFFLINE_CHARACTERISTIC_UUID)

    if (!writeCharacteristic || !responseCharacteristic || !realtimeCharacteristic) {
      throw new Error('Folio 特征值不完整，请重新连接')
    }

    await this.enableNotify(deviceId, service.uuid, responseCharacteristic.uuid)
    await this.enableNotify(deviceId, service.uuid, realtimeCharacteristic.uuid)
    if (offlineCharacteristic) {
      await this.enableNotify(deviceId, service.uuid, offlineCharacteristic.uuid)
    }

    const cached = this.deviceMap.get(deviceId) || {}
    const deviceName = await this.refreshDeviceNameFromBle(deviceId) || cached.name || this.state.deviceName
    this.state = {
      ...this.state,
      connecting: false,
      connected: true,
      deviceId,
      deviceName,
      serviceId: service.uuid,
      writeCharacteristicId: writeCharacteristic.uuid,
      responseCharacteristicId: responseCharacteristic.uuid,
      realtimeCharacteristicId: realtimeCharacteristic.uuid,
      offlineCharacteristicId: offlineCharacteristic ? offlineCharacteristic.uuid : '',
    }
    try {
      uni.setStorageSync(LAST_DEVICE_STORAGE_KEY, deviceId)
    } catch (error) {
      // ignore
    }
    this.emitState()
    return this.getState()
  }

  async enableNotify(deviceId, serviceId, characteristicId) {
    await callApi('notifyBLECharacteristicValueChange', {
      deviceId,
      serviceId,
      characteristicId,
      state: true,
      type: 'notification',
    })
  }

  async initializeDevice() {
    await this.syncTime()
    return this.getDeviceInfo()
  }

  /**
   * 同步手机时间到设备（CMD=0x8104）。
   *
   * 设备依据自身 RTC 生成录音文件名（YYYYMM…），若时间未同步或同步失败，
   * 设备会沿用出厂/旧时间，导致文件名出现未来日期（如 202612）。
   * 因此 syncTime 在连接/重连后必须尽力成功，失败时自动重试。
   *
   * @param {object} [options]
   * @param {number} [options.retries=2] 失败重试次数
   * @param {boolean} [options.silent=true] 为 true 时失败仅告警不抛出，适合重连后尽力同步
   */
  async syncTime({ retries = 2, silent = false } = {}) {
    let lastError = null
    for (let attempt = 0; attempt <= retries; attempt += 1) {
      try {
        await this.sendCommand('8104', buildTimePayload(), {
          expectedCommands: ['0104'],
          timeoutMs: 3000,
        })
        return
      } catch (error) {
        lastError = error
        if (attempt < retries) {
          await sleep(300 * (attempt + 1))
        }
      }
    }
    if (silent) {
      console.warn('[folioBle] syncTime 失败（已静默忽略）', lastError && (lastError.message || lastError))
      return
    }
    throw lastError || new Error('syncTime 失败')
  }

  async getDeviceInfo() {
    const frame = await this.sendCommand('8105', '', {
      expectedCommands: ['0105'],
      timeoutMs: 3000,
    })
    return parseDeviceInfo(frame && frame.dataHex)
  }

  /**
   * 开录前确保设备不在录音/暂停态。
   *
   * 小程序异常退出时往往来不及下发 0x8107，Folio 卡片会残留上一场录音；
   * 此时再发 0x8106 会被设备以 data[0]=0x00 拒绝。进入新会议或重新开始采集前，
   * 先拉取 0x8105 设备信息，必要时先停录再开录。
   */
  async ensureIdleRecordingState() {
    if (!this.state.connected || !this.state.deviceId) return

    let recordStatus = this.state.recordStatus || '未录音'
    try {
      const info = await this.getDeviceInfo()
      if (info && info.recordStatus) {
        recordStatus = info.recordStatus
        this.state = {
          ...this.state,
          recordStatus: info.recordStatus,
          batteryPercent: info.batteryPercent ?? this.state.batteryPercent,
          chargeStatus: info.chargeStatus || this.state.chargeStatus,
          version: info.version || this.state.version,
        }
        this.emitState()
      }
    } catch (error) {
      // 拉取失败时退回到内存态，尽量不阻断后续开录
    }

    if (recordStatus !== '录音中' && recordStatus !== '暂停中') return

    await this.stopRealtimeRecording().catch(() => null)
    await sleep(240)
  }

  async startRealtimeRecording() {
    await this.ensureIdleRecordingState()
    const frame = await this.sendCommand('8106', '01', {
      expectedCommands: ['0106'],
      fallbackCommands: ['4106'],
      timeoutMs: 5000,
    })
    this.state.recordStatus = '录音中'
    this.emitState()
    return frame
  }

  async stopRealtimeRecording() {
    try {
      const frame = await this.sendCommand('8107', '', {
        expectedCommands: ['0107'],
        fallbackCommands: ['4101'],
        timeoutMs: 5000,
      })
      this.state.recordStatus = '未录音'
      this.emitState()
      return frame
    } catch (error) {
      this.state.recordStatus = '未录音'
      this.emitState()
      throw error
    }
  }

  // ── 离线文件管理 ───────────────────────────────────────────────

  async getFileCount() {
    const frame = await this.sendCommand('811A', buildFileCountPayload(), {
      expectedCommands: ['011A'],
      serialHex: getFileListSerialHex(),
      timeoutMs: 5000,
    })
    return parseFileCountAck(frame && frame.dataHex)
  }

  /**
   * 拉取 Folio 本地文件列表
   * @param {object} options
   * @param {(item: object) => void} [options.onItem] 每获取到一条文件时的回调
   * @param {number} [options.pageSize] 单次分页请求的文件数量
   */
  async fetchFileList(options = {}) {
    const pageSize = Math.max(1, Number(options.pageSize || FOLIO_FILE_LIST_PAGE_SIZE))
    const onItem = typeof options.onItem === 'function' ? options.onItem : null
    const { total } = await this.getFileCount()
    if (!total || total <= 0) return { total: 0, items: [] }
    const items = []
    let cursor = 0
    while (cursor < total) {
      const endIdx = Math.min(total - 1, cursor + pageSize - 1)
      const pageItems = await this.fetchFileListPage(cursor, endIdx)
      pageItems.forEach((item, offset) => {
        const next = {
          ...item,
          fileIndex: cursor + offset,
        }
        items.push(next)
        if (onItem) {
          try { onItem(next) } catch (error) { /* ignore callback error */ }
        }
      })
      cursor = endIdx + 1
      if (!pageItems.length) break
    }
    return { total, items }
  }

  fetchFileListPage(startIdx, endIdx) {
    return this.enqueueCommand(() => new Promise((resolve, reject) => {
      if (!this.state.connected || !this.state.deviceId) {
        reject(new Error('Folio 设备未连接'))
        return
      }
      const serialHex = getFileListSerialHex()
      const collected = []
      let finished = false

      const cleanup = () => {
        finished = true
        clearTimeout(timeoutHandle)
        this.off('controlFrame', handler)
      }

      const handler = (frame) => {
        if (!frame || frame.command !== '0109') return
        const item = parseFileListItem(frame.dataHex)
        if (!item) return
        if (item.fileName) collected.push(item)
        if (item.isEnd) {
          cleanup()
          resolve(collected)
        }
      }

      const timeoutHandle = setTimeout(() => {
        if (finished) return
        cleanup()
        reject(new Error('获取 Folio 文件列表超时'))
      }, 15000)

      this.on('controlFrame', handler)

      callApi('writeBLECharacteristicValue', {
        deviceId: this.state.deviceId,
        serviceId: this.state.serviceId,
        characteristicId: this.state.writeCharacteristicId,
        value: buildFolioCommand('8109', buildFileListPayload(startIdx, endIdx), serialHex),
      }).catch((error) => {
        if (finished) return
        cleanup()
        reject(new Error(readableError(error, 'Folio 指令发送失败')))
      })
    }))
  }

  /**
   * 下载 Folio 指定文件
   * @param {string} fileName
   * @param {object} [options]
   * @param {number} [options.offset] 起始偏移
   * @param {string} [options.fileNameHex] 列表页带回的 14 字节文件名 hex，优先于 fileName 重编码
   * @param {(progress: { received: number, total: number }) => void} [options.onProgress]
   * @param {number} [options.idleTimeoutMs] 数据空闲超时（ms）
   * @param {{ aborted: boolean }} [options.abortSignal] 外部可置 aborted=true 以强制中止
   * @returns {Promise<{ fileName: string, size: number, chunks: ArrayBuffer[] }>}
   */
  downloadFile(fileName, options = {}) {
    const offset = Math.max(0, Number(options.offset || 0))
    const onProgress = typeof options.onProgress === 'function' ? options.onProgress : null
    const idleTimeoutMs = Math.max(5000, Number(options.idleTimeoutMs || 15000))
    const abortSignal = options.abortSignal || { aborted: false }
    const fileNameHex = options.fileNameHex || ''

    return this.enqueueCommand(() => new Promise((resolve, reject) => {
      if (!this.state.connected || !this.state.deviceId) {
        reject(new Error('Folio 设备未连接'))
        return
      }
      if (!fileName && !fileNameHex) {
        reject(new Error('下载文件名为空'))
        return
      }
      // 设备示例与协议约定下载流水号固定 0x0000；自增流水号会导致 0x010E 对不上、设备不吐数据。
      const serialHex = getFileDownloadSerialHex()
      const chunks = []
      let receivedBytes = 0
      let expectedSize = 0
      let finished = false
      let idleTimer = null
      let downloadAcked = false

      const resetIdleTimer = () => {
        if (idleTimer) clearTimeout(idleTimer)
        idleTimer = setTimeout(() => {
          if (finished) return
          if (abortSignal && abortSignal.aborted) {
            cleanup()
            reject(new Error('Folio 文件下载已取消'))
            return
          }
          cleanup()
          reject(new Error('Folio 文件下载超时：设备长时间无数据返回'))
        }, idleTimeoutMs)
      }

      const cleanup = () => {
        finished = true
        if (idleTimer) clearTimeout(idleTimer)
        this.off('offlineData', offlineHandler)
        this.off('controlFrame', controlHandler)
      }

      const offlineHandler = (value) => {
        if (!value || finished) return
        if (abortSignal && abortSignal.aborted) {
          cleanup()
          reject(new Error('Folio 文件下载已取消'))
          return
        }
        chunks.push(value)
        receivedBytes += value.byteLength || 0
        resetIdleTimer()
        if (onProgress) {
          try { onProgress({ received: receivedBytes, total: expectedSize }) } catch (e) { /* ignore */ }
        }
      }

      const controlHandler = (frame) => {
        if (!frame || finished) return
        if (frame.command === '010E') {
          const ack = parseFileDownloadAck(frame.dataHex)
          if (!ack.success) {
            cleanup()
            reject(new Error('Folio 文件下载被设备拒绝'))
            return
          }
          downloadAcked = true
          expectedSize = ack.fileSize || 0
          resetIdleTimer()
          return
        }
        if (frame.command === '4105') {
          cleanup()
          if (receivedBytes <= 0) {
            reject(new Error(downloadAcked
              ? 'Folio 文件下载失败：设备未返回文件数据'
              : 'Folio 文件下载失败：设备未开始传输'))
            return
          }
          resolve({ fileName, size: receivedBytes, chunks })
        }
      }

      this.on('offlineData', offlineHandler)
      this.on('controlFrame', controlHandler)
      resetIdleTimer()

      callApi('writeBLECharacteristicValue', {
        deviceId: this.state.deviceId,
        serviceId: this.state.serviceId,
        characteristicId: this.state.writeCharacteristicId,
        value: buildFolioCommand('810E', buildFileDownloadPayload(fileName, offset, fileNameHex), serialHex),
      }).catch((error) => {
        if (finished) return
        cleanup()
        reject(new Error(readableError(error, 'Folio 指令发送失败')))
      })
    }))
  }

  /** 主动中止设备文件传输（对应 0x8114 / data=0x01）
   *
   * 注意：此处不经过 commandQueue，直接写入特征值，确保在长任务
   * （如文件下载阻塞队列）执行期间也能立即下发中止指令。
   */
  async stopFileTransfer() {
    if (!this.state.connected || !this.state.deviceId) return null
    try {
      const serialHex = this.nextCommandSerialHex()
      await callApi('writeBLECharacteristicValue', {
        deviceId: this.state.deviceId,
        serviceId: this.state.serviceId,
        characteristicId: this.state.writeCharacteristicId,
        value: buildFolioCommand('8114', buildStopFileTransferPayload(), serialHex),
      })
      return { ok: true }
    } catch (error) {
      return null
    }
  }

  /**
   * 删除 Folio 设备上的单个录音文件（对应 CMD 0x810A）
   * @param {string} fileName 设备文件名
   * @returns {Promise<{ success: boolean }>}
   */
  async deleteFile(fileName, options = {}) {
    if (!fileName && !options.fileNameHex) {
      throw new Error('删除文件名为空')
    }
    const frame = await this.sendCommand('810A', buildDeleteFilePayload(fileName, options.fileNameHex), {
      expectedCommands: ['010A'],
      timeoutMs: 8000,
    })
    const ack = parseDeleteFileAck(frame && frame.dataHex)
    if (!ack.success) {
      throw new Error('Folio 设备拒绝删除该文件')
    }
    return ack
  }

  async sendCommand(commandHex, dataHex = '', options = {}) {
    return this.enqueueCommand(async () => {
      if (!this.state.connected || !this.state.deviceId) {
        throw new Error('Folio 设备未连接')
      }
      const expectedCommands = Array.isArray(options.expectedCommands)
        ? options.expectedCommands.map((item) => String(item || '').toUpperCase())
        : []
      const fallbackCommands = Array.isArray(options.fallbackCommands)
        ? options.fallbackCommands.map((item) => String(item || '').toUpperCase())
        : []
      const serialHex = String(options.serialHex || this.nextCommandSerialHex()).toUpperCase()
      const waiter = (expectedCommands.length || fallbackCommands.length)
        ? this.waitForResponse({
          expectedCommands,
          fallbackCommands,
          timeoutMs: Number(options.timeoutMs || 4000),
          serialHex,
        })
        : null

      try {
        await callApi('writeBLECharacteristicValue', {
          deviceId: this.state.deviceId,
          serviceId: this.state.serviceId,
          characteristicId: this.state.writeCharacteristicId,
          value: buildFolioCommand(commandHex, dataHex, serialHex),
        })
      } catch (error) {
        if (waiter) {
          waiter.cancel(new Error(readableError(error, 'Folio 指令发送失败')))
        }
        throw new Error(readableError(error, 'Folio 指令发送失败'))
      }

      return waiter ? waiter.promise : null
    })
  }

  waitForResponse({ expectedCommands = [], fallbackCommands = [], timeoutMs, serialHex = '' }) {
    let waiter = null
    const promise = new Promise((resolve, reject) => {
      const timeout = setTimeout(() => {
        this.responseWaiters = this.responseWaiters.filter((item) => item !== waiter)
        reject(new Error(`等待设备响应超时: ${expectedCommands.concat(fallbackCommands).join(', ')}`))
      }, timeoutMs)

      waiter = {
        expectedCommands,
        fallbackCommands,
        serialHex: String(serialHex || '').toUpperCase(),
        resolve: (frame) => {
          clearTimeout(timeout)
          resolve(frame)
        },
        reject: (error) => {
          clearTimeout(timeout)
          reject(error)
        },
      }

      this.responseWaiters.push(waiter)
    })

    return {
      promise,
      cancel: (error) => {
        if (!waiter) return
        this.responseWaiters = this.responseWaiters.filter((item) => item !== waiter)
        waiter.reject(error)
      },
    }
  }

  resolveWaiters(frame) {
    if (!frame || !frame.command) return
    const matched = []
    const remained = []
    this.responseWaiters.forEach((waiter) => {
      const serialMatched = !waiter.serialHex || waiter.serialHex === String(frame.serialHex || '').toUpperCase()
      const directMatched = waiter.expectedCommands.includes(frame.command) && serialMatched
      const fallbackMatched = waiter.fallbackCommands.includes(frame.command)
      if (directMatched || fallbackMatched) {
        matched.push(waiter)
      } else {
        remained.push(waiter)
      }
    })
    this.responseWaiters = remained
    matched.forEach((waiter) => waiter.resolve(frame))
  }

  handleBleValueChange(res) {
    const characteristicId = normalizeUuid(res && res.characteristicId)
    if (characteristicId === FOLIO_REALTIME_CHARACTERISTIC_UUID) {
      this.emit('audioData', res.value)
      return
    }
    if (characteristicId === FOLIO_OFFLINE_CHARACTERISTIC_UUID) {
      this.emit('offlineData', res.value)
      return
    }
    const frame = parseFolioFrame(res.value)
    if (!frame) return
    this.state.lastResponseCommand = frame.command
    if (frame.command === '0105' || frame.command === '4102') {
      this.state = {
        ...this.state,
        ...parseDeviceInfo(frame.dataHex),
      }
    } else if (frame.command === '0106' || frame.command === '4106') {
      this.state.recordStatus = '录音中'
    } else if (frame.command === '0107' || frame.command === '4101') {
      this.state.recordStatus = '未录音'
    }
    this.emitState()
    this.emit('controlFrame', frame)
    this.resolveWaiters(frame)
  }

  handleConnectionStateChange(res) {
    if (!res || res.deviceId !== this.state.deviceId) return
    if (res.connected) return
    const deviceId = this.state.deviceId
    this.rejectAllWaiters(new Error('Folio 设备连接已断开'))

    // 用户主动断开：直接彻底清理，不触发自动重连
    if (this.manualDisconnecting) {
      this.state = {
        ...this.createDefaultState(),
        adapterReady: this.state.adapterReady,
      }
      this.emitState()
      this.manualDisconnecting = false
      return
    }

    // 意外断开（黑屏/切后台/瞬时干扰）：保留设备信息，先广播掉线状态，再启动自动重连
    this.state.connected = false
    this.state.connecting = false
    this.emitState()

    if (this.autoReconnectEnabled) {
      this.startAutoReconnect(deviceId)
    } else {
      this.finalizeReconnectFailure()
    }
  }

  /**
   * 断线自动重连主循环。
   *
   * 黑屏、切后台、蓝牙瞬时干扰等导致的掉线都在此自动恢复，恢复成功后广播
   * ``reconnected`` 供页面无缝继续录音；仅当连续重试达到上限仍失败，才升级为
   * 致命断开（``disconnect``），交由页面引导用户处理。
   *
   * @param {string} deviceId 目标设备；缺省时回退到最近一次连接的设备
   */
  async startAutoReconnect(deviceId) {
    if (this.reconnecting) return
    const targetDeviceId = deviceId || this.state.deviceId || this.getLastDeviceId()
    if (!targetDeviceId) {
      this.finalizeReconnectFailure()
      return
    }

    this.reconnecting = true
    this.state.connecting = true
    this.emitState()
    this.emit('reconnecting', { deviceId: targetDeviceId })

    let attempt = 0
    while (this.autoReconnectEnabled && !this.manualDisconnecting) {
      attempt += 1
      try {
        await this.ensureReady()
        // 重连前先关掉可能残留的旧句柄，避免 createBLEConnection 报 already connected
        try {
          await callApi('closeBLEConnection', { deviceId: targetDeviceId })
        } catch (closeError) {
          // ignore：可能本就没有残留连接
        }
        await this.establishConnection(targetDeviceId)
        // 重连成功后立即同步时间：设备掉线期间 RTC 可能漂移或回退到出厂时间，
        // 不同步会导致后续录音文件名出现未来日期（如 202612）。
        // 采用静默重试模式，syncTime 失败不阻断重连流程。
        await this.syncTime({ silent: true })
        this.reconnecting = false
        this.emit('reconnected', this.getState())
        return
      } catch (error) {
        if (!this.autoReconnectEnabled || this.manualDisconnecting) break
        if (attempt >= this.maxReconnectAttempts) break
        // 退避重试，封顶 5s，兼顾恢复速度与功耗
        await sleep(Math.min(5000, 600 * attempt))
      }
    }

    this.reconnecting = false
    // 重连期间用户主动断开（autoReconnectEnabled 被关闭）→ 清理交给 disconnect()
    if (this.manualDisconnecting || !this.autoReconnectEnabled) return
    this.finalizeReconnectFailure()
  }

  /** 重连彻底失败：清空状态并广播致命断开，由页面引导用户恢复/结束。 */
  finalizeReconnectFailure() {
    this.reconnecting = false
    this.state = {
      ...this.createDefaultState(),
      adapterReady: this.state.adapterReady,
    }
    this.emitState()
    this.emit('disconnect', { message: 'Folio 设备连接已断开' })
  }

  /**
   * 供页面在从后台返回（onShow）等时机主动补一次重连。
   * 已连接或正在重连时为幂等空操作。
   */
  reconnect() {
    if (this.state.connected || this.reconnecting) return
    const deviceId = this.state.deviceId || this.getLastDeviceId()
    if (!deviceId) return
    this.autoReconnectEnabled = true
    this.manualDisconnecting = false
    this.startAutoReconnect(deviceId)
  }

  async disconnect() {
    // 主动断开：关闭自动重连开关，确保正在进行的重连循环立即退出
    this.autoReconnectEnabled = false
    if (!this.state.deviceId) {
      this.rejectAllWaiters(new Error('Folio 设备连接已断开'))
      this.state.connected = false
      this.state.connecting = false
      this.reconnecting = false
      this.emitState()
      return
    }
    this.manualDisconnecting = true
    this.rejectAllWaiters(new Error('Folio 设备连接已断开'))
    try {
      await callApi('closeBLEConnection', { deviceId: this.state.deviceId })
    } catch (error) {
      // ignore close error
    }
    this.state = {
      ...this.createDefaultState(),
      adapterReady: this.state.adapterReady,
    }
    this.emitState()
    this.manualDisconnecting = false
  }
}

const folioBleManager = new FolioBleManager()

export default folioBleManager
