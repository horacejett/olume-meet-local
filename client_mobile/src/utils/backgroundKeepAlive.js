/**
 * 微信小程序后台保活。
 *
 * 录音期间循环播放一段「静音音频」，配合 manifest.json 中
 * ``mp-weixin.requiredBackgroundModes: ["audio"]``，让小程序切到后台
 * （切换到其它 App）时仍保持运行，从而维持蓝牙音频采集不中断、会议数据不丢。
 *
 * 设计要点：
 * 1. 静音音频在运行时生成（PCM 静音 WAV 写入 USER_DATA_PATH），不在仓库放二进制资源；
 * 2. 仅微信端有后台音频机制，其它平台安全降级为 no-op；
 * 3. 复用 folioProtocol 的 buildWavHeader，避免重复实现 WAV 头逻辑；
 * 4. 播放结束自动续播，保证持续保活；start()/stop() 幂等。
 */
import { buildWavHeader } from '@/utils/folioProtocol'

const SILENCE_CONFIG = { sampleRate: 8000, channels: 1, bitsPerSample: 16 }
const SILENCE_DURATION_SEC = 10
const SILENCE_FILE_NAME = 'keepalive_silence.wav'

function getWx() {
  return typeof wx !== 'undefined' ? wx : null
}

function buildSilentWavBuffer() {
  const bytesPerSec = SILENCE_CONFIG.sampleRate * SILENCE_CONFIG.channels * (SILENCE_CONFIG.bitsPerSample / 8)
  const pcmBytes = bytesPerSec * SILENCE_DURATION_SEC
  const header = buildWavHeader(pcmBytes, SILENCE_CONFIG)
  // 头 + 全零 PCM 静音数据（Uint8Array 默认即为 0，无需逐字节写入）
  const total = new Uint8Array(header.byteLength + pcmBytes)
  total.set(new Uint8Array(header), 0)
  return total.buffer
}

class BackgroundKeepAlive {
  constructor() {
    this.manager = null
    this.filePath = ''
    this.active = false
    this.onEndedHandler = null
  }

  ensureSilentFile() {
    if (this.filePath) return Promise.resolve(this.filePath)
    const wxApi = getWx()
    if (!wxApi || !wxApi.env || !wxApi.env.USER_DATA_PATH || typeof wxApi.getFileSystemManager !== 'function') {
      return Promise.reject(new Error('当前环境不支持后台保活音频'))
    }
    const fs = wxApi.getFileSystemManager()
    const filePath = `${wxApi.env.USER_DATA_PATH}/${SILENCE_FILE_NAME}`
    const data = buildSilentWavBuffer()
    return new Promise((resolve, reject) => {
      fs.writeFile({
        filePath,
        data,
        success: () => {
          this.filePath = filePath
          resolve(filePath)
        },
        fail: reject,
      })
    })
  }

  async start() {
    if (this.active) return
    const wxApi = getWx()
    if (!wxApi || typeof wxApi.getBackgroundAudioManager !== 'function') return
    try {
      await this.ensureSilentFile()
    } catch (e) {
      // 生成静音文件失败时降级：不抛出，避免影响录音主流程
      return
    }

    const manager = wxApi.getBackgroundAudioManager()
    this.manager = manager
    // title 等元信息需在设置 src 之前赋值（设置 src 即触发播放）
    manager.title = '会议录音保持中'
    manager.epname = '智能会议助手'
    manager.singer = '录音保活'

    this.onEndedHandler = () => {
      if (!this.active || !this.manager) return
      // 续播以维持后台运行
      try {
        this.manager.src = this.filePath
      } catch (e) {
        /* ignore */
      }
    }
    if (typeof manager.onEnded === 'function') {
      manager.onEnded(this.onEndedHandler)
    }

    this.active = true
    try {
      manager.src = this.filePath
    } catch (e) {
      /* ignore：部分机型不支持时忽略 */
    }
  }

  stop() {
    this.active = false
    if (this.manager) {
      try {
        this.manager.stop()
      } catch (e) {
        /* ignore */
      }
    }
    this.manager = null
  }
}

const backgroundKeepAlive = new BackgroundKeepAlive()

export default backgroundKeepAlive
