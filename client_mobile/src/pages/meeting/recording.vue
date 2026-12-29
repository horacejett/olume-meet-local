<template>
  <view class="realtime-page">
    <view class="bg-orb orb-violet"></view>
    <view class="bg-orb orb-cyan"></view>

    <!-- 导航栏 -->
    <view class="nav-glass" :style="navBarStyle">
      <view class="nav-left">
        <view class="nav-back-btn" @tap="handleBack">
          <text class="nav-back-arrow">‹</text>
        </view>
        <view class="nav-brand-wrap">
          <view class="nav-logo">
            <view class="svg-icon nav-logo-svg"></view>
          </view>
          <text class="nav-brand">智能会议助手</text>
        </view>
      </view>
      <view class="nav-right" :style="navRightStyle">
        <view v-if="isRecording && !meetingEnded" class="rec-status glass-card">
          <view class="rec-ping-wrap">
            <view class="rec-ping"></view>
            <view class="rec-dot-emerald"></view>
          </view>
          <text class="rec-status-text">正在录音</text>
        </view>
        <view class="nav-settings-btn glass-card" @tap="goSettings">
          <view class="svg-icon icon-settings"></view>
        </view>
      </view>
    </view>

    <scroll-view scroll-y class="main-area" :show-scrollbar="false">
      <!-- 置顶控制条：标题左 + 按钮右（对齐视觉稿） -->
      <view class="control-bar">
        <view class="control-bar-left">
          <text class="meeting-title">{{ meetingTitle }}</text>
          <text class="secondary-text">{{ engineStatusText }}</text>
        </view>
        <view v-if="sessionReady && !meetingEnded && !savePending" class="control-bar-actions">
          <button
            class="ctrl-btn"
            :class="focusActive ? 'btn-danger' : 'btn-primary'"
            :disabled="!meetingControlsEnabled || isLeaving || focusPending"
            @tap="toggleFocus"
          >
            <view class="svg-icon ctrl-btn-svg" :class="focusActive ? 'icon-radio' : 'icon-flag'"></view>
            <text class="ctrl-btn-text">{{ focusActive ? '结束重点' : '开始重点' }}</text>
          </button>
          <button
            class="ctrl-btn btn-authority"
            :disabled="!sessionClockStarted || isLeaving || startRecordingPending"
            @tap="handleEndMeeting"
          >
            <view class="svg-icon ctrl-btn-svg icon-stop"></view>
            <text class="ctrl-btn-text">结束会议</text>
          </button>
        </view>
      </view>

      <view v-if="errorMsg" class="error-bar">
        <text class="error-text">{{ errorMsg }}</text>
      </view>

      <view v-if="!sessionReady" class="quick-action">
        <button v-if="errorMsg" class="quick-btn quick-btn-connect" @tap="initSession">
          <text class="quick-btn-text-primary">重新加载会议</text>
        </button>
        <text v-else class="quick-tip">正在读取会议设置…</text>
      </view>
      <view v-else-if="savePending" class="quick-action">
        <button class="quick-btn quick-btn-connect" :disabled="isLeaving" @tap="retrySave">
          <text class="quick-btn-text-primary">{{ isLeaving ? '正在保存…' : (audioUploaded ? '重试结束会议' : '重试保存录音') }}</text>
        </button>
        <text v-if="!isLeaving" class="quick-tip">{{ audioUploaded ? '录音已上传，重试不会重复上传。' : '请保留本机数据，保存成功前会议不会自动结束。' }}</text>
      </view>
      <view v-else-if="!bleState.connected && !meetingEnded" class="quick-action">
        <button class="quick-btn quick-btn-connect" @tap="goConnectBluetooth">
          <text class="quick-btn-text-primary">{{ sessionClockStarted ? '重新连接录音卡' : '去连接蓝牙录音卡' }}</text>
        </button>
      </view>
      <view v-else-if="bleState.connected && !isRecording && !meetingEnded && !incompleteAudio" class="quick-action">
        <button
          class="quick-btn quick-btn-start"
          :disabled="startRecordingPending || !folioReady"
          :class="{ 'quick-btn-disabled': startRecordingPending || !folioReady }"
          @tap="handleStartRecording"
        >
          <text class="quick-btn-text-primary">
            {{ startRecordingPending ? '正在启动录音...' : (folioReady ? '开始录音' : '设备初始化中...') }}
          </text>
        </button>
        <text class="quick-tip">{{ audioStatusText }}</text>
      </view>

      <!-- 转录工作区：flex 双栏（1.55 / 0.45） -->
      <view v-if="sessionReady && recordOnly" class="record-only-panel">
        <text class="record-only-title">{{ downgraded ? '实时通道中断，已切换到仅录音' : '实时转写已关闭' }}</text>
        <text v-if="cloudRealtime && !cloudFileFallback">本场未授权会后补转。录音和已有转写将保留在本地，可在详情页回听。</text>
        <text v-else>{{ cloudRecognition ? '录音保存后，音频经临时中转发送至火山引擎转写并区分说话人。' : '录音保存后，由本地引擎转写并识别说话人。' }}</text>
        <view v-for="(segment, i) in focusSegments" :key="segment.id || i" class="record-focus">
          <text>重点 {{ i + 1 }}</text>
          <text>{{ formatHms(segment.startOffsetMs) }} – {{ segment.endOffsetMs == null ? '标记中' : formatHms(segment.endOffsetMs) }}</text>
        </view>
      </view>
      <view v-else-if="sessionReady && !savePending" class="workspace">
        <view class="glass-panel offline-panel">
          <view class="stream-wrap offline-stream-wrap">
            <scroll-view
              scroll-y
              class="offline-stream"
              :scroll-into-view="offlineScrollToId"
              :scroll-with-animation="true"
              :show-scrollbar="false"
            >
            <view
              v-for="(t, i) in transcripts"
              :key="t.id || ('t_' + i)"
              :id="'off_' + i"
              class="transcript-item"
              :class="{ 'focus-segment-row': isInFocus(t, i) }"
            >
              <view class="transcript-row">
                <view class="transcript-speaker-meta">
                  <view class="speaker-avatar" :class="resolveSpeaker(t, i).avatarClass">
                    <text class="speaker-avatar-text" :class="resolveSpeaker(t, i).textClass">
                      {{ resolveSpeaker(t, i).avatarName }}
                    </text>
                  </view>
                  <text
                    class="transcript-time"
                    :class="{ 'transcript-time-focus': isInFocus(t, i) }"
                  >{{ transcriptTime(t) }}</text>
                </view>
                <view class="transcript-body">
                  <view class="transcript-bubble transcript-bubble-reveal">
                    <text class="transcript-text transcript-text-reveal">{{ sanitizeDisplayText(t.content) }}</text>
                  </view>
                </view>
              </view>
            </view>
            <view v-if="transcripts.length === 0" class="offline-empty">
              <text v-if="speakerPendingCount > 0" class="offline-empty-text offline-empty-pending">
                说话人识别中，转写卡片稍后显示…
              </text>
              <text v-else class="offline-empty-text">说话人识别完成后，转写卡片将显示在这里</text>
            </view>
            </scroll-view>
          </view>
        </view>

        <view
          class="glass-panel realtime-panel"
          :class="{ 'focus-active-outline': focusActive }"
        >
          <view class="realtime-header">
            <text class="realtime-title">实时转录</text>
            <view class="latency-badge">
              <view class="latency-dot"></view>
              <text class="latency-text">{{ cloudRealtime ? '火山引擎' : '低延迟识别' }}</text>
            </view>
          </view>
          <view class="stream-wrap realtime-stream-wrap">
            <scroll-view
              scroll-y
              class="realtime-stream"
              :scroll-top="realtimeScrollTop"
              :scroll-with-animation="true"
              :show-scrollbar="false"
            >
            <view
              v-for="boundary in focusBoundaryCards"
              :key="boundary.id"
              class="focus-boundary"
            >
              <view class="focus-boundary-badge">
                <view class="svg-icon focus-boundary-svg" :class="boundary.type === 'start' ? 'icon-flag-red' : 'icon-radio-red'"></view>
                <text class="focus-boundary-label">{{ boundary.type === 'start' ? '重点开始' : '重点结束' }}</text>
              </view>
              <view class="focus-boundary-body">
                <text class="focus-boundary-detail">{{ boundary.text }}</text>
                <text class="focus-boundary-note">{{ boundary.note }}</text>
              </view>
              <text class="focus-boundary-time">{{ boundary.time }}</text>
            </view>

            <view class="transcript-item transcript-live realtime-flow-item" :class="{ 'focus-segment-row': focusActive }">
              <view class="transcribing-indicator">
                <text v-if="realtimeStreamText" class="transcribing-live-text realtime-flow-text">{{ realtimeStreamText }}</text>
                <view class="transcribing-wave-row">
                  <text v-if="!realtimeStreamText" class="transcribing-label">{{ !isRecording ? '等待开始录音' : (cloudRealtime && !cloudReady ? '正在连接实时字幕' : '实时转写中') }}</text>
                  <view class="transcribing-wave">
                    <view
                      v-for="(delay, wi) in waveIndicatorDelays"
                      :key="'wi-' + wi"
                      class="transcribing-wave-bar"
                      :style="{ animationDelay: delay + 's' }"
                    ></view>
                  </view>
                </view>
              </view>
            </view>
            </scroll-view>
          </view>
        </view>
      </view>

      <!-- 会议信息（屏幕底部：紧凑两列，可内部下滑，时钟常显） -->
      <scroll-view
        scroll-y
        v-if="sessionReady"
        class="meeting-info-panel glass-panel"
        :class="{ 'recording-info': recordOnly }"
        :show-scrollbar="false"
      >
        <view class="meeting-info-head">
          <view class="svg-icon meeting-info-svg"></view>
          <text class="meeting-info-label">会议信息</text>
        </view>
        <text class="session-duration">{{ sessionText }}</text>
        <view class="wave-container" :class="{ 'wave-active': isRecording }">
          <view
            v-for="(delay, idx) in waveDelays"
            :key="'wave-' + idx"
            class="wave-bar"
            :style="{ animationDelay: delay + 's' }"
          ></view>
        </view>
        <view class="info-cards-grid">
          <view class="glass-card info-card">
            <text class="info-card-label">会议开始时间</text>
            <text class="info-card-value info-card-value-primary">{{ meetingStartedAtText }}</text>
          </view>
          <view class="glass-card info-card">
            <text class="info-card-label">参会人员</text>
            <view v-if="participantSpeakers.length > 0" class="participants-list">
              <view v-for="sp in participantSpeakers" :key="sp.displayName" class="participant-item">
                <view class="speaker-avatar speaker-avatar-sm" :class="sp.avatarClass">
                  <text class="speaker-avatar-text" :class="sp.textClass">{{ sp.avatarName }}</text>
                </view>
                <text class="participant-name">{{ sp.displayName }}</text>
              </view>
            </view>
            <text v-else class="info-card-value info-card-muted">{{ recordOnly ? (cloudRealtime && !cloudFileFallback ? '暂无结果' : '会后识别') : '识别中…' }}</text>
          </view>
          <view class="glass-card info-card">
            <text class="info-card-label">文件信息</text>
            <view class="file-info-row">
              <view class="svg-icon file-info-svg"></view>
              <text class="info-card-value info-card-mono">{{ audioFileName }}</text>
            </view>
          </view>
          <view class="glass-card info-card">
            <text class="info-card-label">转写引擎</text>
            <view class="security-row">
              <view class="security-dot"></view>
              <text class="info-card-value">{{ engineLabel }}</text>
            </view>
          </view>
        </view>
      </scroll-view>

      <scroll-view
        v-if="keywords.length > 0"
        scroll-y
        class="keywords-section glass-panel"
        :show-scrollbar="false"
      >
        <text class="keywords-label">关键词</text>
        <view class="keywords-wrap">
          <view v-for="kw in keywords" :key="kw.keyword" class="keyword-chip">
            <text class="keyword-text"># {{ kw.keyword }}</text>
          </view>
        </view>
      </scroll-view>
    </scroll-view>
  </view>
</template>

<script>
import {
  getMeetingDetail,
  startRecording,
  recordingHeartbeat,
  getTranscripts,
  getFocusSegments,
  getKeywords,
  createFocusSegment,
  endFocusSegment,
  endMeeting,
  resumeMeeting,
  uploadRealtimeAudio,
  ensureRealtime,
  getProcessingStatus,
} from '@/api/meeting'
import { buildRealtimeWsUrl } from '@/utils/request'
import { confirmCloudRecognition, isCloudLiveMeeting, recordsWithoutStreaming } from '@/utils/recognition'
import { readRecording, recordingKey } from '@/utils/recordingRecovery'
import folioBleManager from '@/utils/folioBleManager'
import backgroundKeepAlive from '@/utils/backgroundKeepAlive'
import {
  FOLIO_DEFAULT_AUDIO_CONFIG,
  buildWavHeader,
  detectAudioConfigFromChunk,
  isPcmAudioConfig,
  mergeArrayBuffers,
  parseStartRecordingAck,
} from '@/utils/folioProtocol'
import { parseMeetingDate } from '@/utils/meeting'
import {
  appendPartialDelta,
  displayLiveDraft,
  LIVE_DRAFT_TRIM_INTERVAL_MS,
  stripBufferOverlappingCommitted,
  stripPartialOverlappingCommitted,
  trimChunksToWindow,
} from '@/utils/liveDraftBuffer'

const INTERRUPT_ACTION_KEY = 'meeting_interrupt_action'
const STREAM_TIMEOUT_MS = 12000
const MAX_STARTUP_AUDIO_BYTES = 2 * 1024 * 1024

const SPEAKER_PALETTE = [
  { avatarClass: 'avatar-indigo', textClass: 'text-indigo', fallbackName: '张总', fallbackAvatar: '张' },
  { avatarClass: 'avatar-amber', textClass: 'text-amber', fallbackName: '李工', fallbackAvatar: '李' },
  { avatarClass: 'avatar-emerald', textClass: 'text-emerald', fallbackName: '王经理', fallbackAvatar: '王' },
  { avatarClass: 'avatar-rose', textClass: 'text-rose', fallbackName: '赵总', fallbackAvatar: '赵' },
]
const UNKNOWN_SPEAKER_NAMES = '甲乙丙丁戊己庚辛壬癸'.split('')
const WAVE_DELAYS = [0.1, 0.3, 0.5, 0.2, 0.4, 0.6, 0.3, 0.5, 0.2, 0.1]
const WAVE_INDICATOR_DELAYS = [0, 0.15, 0.3, 0.45]

function speakerSeed(text) {
  return Array.from(text || '发言人').reduce((sum, char) => sum + char.charCodeAt(0), 0)
}

function buildSpeakerView(name, index = 0) {
  const safeIndex = Number.isFinite(index) ? Math.abs(Math.floor(index)) : 0
  const rawName = (name || '').trim()
  const explicitUnknown = rawName.match(/^发言人\s*([甲乙丙丁戊己庚辛壬癸])$/)
  const unknownName = UNKNOWN_SPEAKER_NAMES[safeIndex % UNKNOWN_SPEAKER_NAMES.length]
  const isUnknownSpeaker = !rawName || /^发言人\s*[A-Za-z甲乙丙丁戊己庚辛壬癸]?$/.test(rawName)
  const displayName = explicitUnknown?.[1] || (isUnknownSpeaker ? unknownName : rawName)
  const palette = SPEAKER_PALETTE[speakerSeed(displayName) % SPEAKER_PALETTE.length]
  const avatarName = displayName.charAt(0) || palette.fallbackAvatar
  return {
    displayName,
    avatarName,
    avatarClass: palette.avatarClass,
    textClass: palette.textClass,
  }
}

function formatDateTime(value) {
  if (!value) return '-'
  const date = parseMeetingDate(value)
  if (Number.isNaN(date.getTime())) return '-'
  const yyyy = date.getFullYear()
  const mm = String(date.getMonth() + 1).padStart(2, '0')
  const dd = String(date.getDate()).padStart(2, '0')
  const hh = String(date.getHours()).padStart(2, '0')
  const mi = String(date.getMinutes()).padStart(2, '0')
  const ss = String(date.getSeconds()).padStart(2, '0')
  return `${yyyy}-${mm}-${dd} ${hh}:${mi}:${ss}`
}

function cloneBuffer(buffer) {
  if (!buffer) return new ArrayBuffer(0)
  if (typeof buffer.slice === 'function') return buffer.slice(0)
  return mergeArrayBuffers([buffer])
}

function getFileSystemManager() {
  if (typeof wx !== 'undefined' && typeof wx.getFileSystemManager === 'function') {
    return wx.getFileSystemManager()
  }
  if (typeof uni !== 'undefined' && typeof uni.getFileSystemManager === 'function') {
    return uni.getFileSystemManager()
  }
  return null
}

function getUserDataPath() {
  if (typeof wx !== 'undefined' && wx.env && wx.env.USER_DATA_PATH) {
    return wx.env.USER_DATA_PATH
  }
  return ''
}

function callFs(method, options = {}) {
  const fs = getFileSystemManager()
  if (!fs || typeof fs[method] !== 'function') {
    return Promise.reject(new Error(`当前环境不支持文件能力: ${method}`))
  }
  return new Promise((resolve, reject) => {
    fs[method]({
      ...options,
      success: resolve,
      fail: reject,
    })
  })
}

export default {
  data() {
    return {
      meetingId: '',
      meetingTitle: '实时会议',
      meetingStartedAt: null,
      debugMockMode: false,
      meetingStatus: 'TRANSCRIBING',
      sessionText: '00:00:00',
      focusActive: false,
      focusPending: false,
      focusSegmentId: '',
      activeFocusStartMs: 0,
      focusSegments: [],
      meetingEnded: false,
      sessionReady: false,
      recordOnly: false,
      downgraded: false,
      cloudRecognition: false,
      cloudRealtime: false,
      cloudFileFallback: false,
      cloudReady: false,
      cloudFrames: [],
      cloudFrameBytes: 0,
      cloudEndSent: false,
      cloudStreamFinished: false,
      cloudCloseDone: null,
      capturedMs: 0,
      heartbeatTimer: null,
      recordingRegistered: false,
      captureConflict: false,
      registrationTask: null,
      savePending: false,
      audioUploaded: false,
      recordingStorageKey: '',
      recordingId: '',
      recoverySaved: false,
      checkpointAt: 0,
      pendingDurationSec: 0,
      pendingElapsedMs: 0,
      incompleteAudio: false,
      restoreFile: false,
      scrollToId: '',
      offlineScrollToId: '',
      realtimeScrollTop: 0,
      errorMsg: '',
      partialText: '',
      liveDraftChunks: [],
      prevPartial: '',
      liveDraftTrimTimer: null,
      _partialTimer: null,
      _pendingPartial: '',
      realtimeBubbles: [],
      wsConnected: false,
      transcripts: [],
      speakerPendingCount: 0,
      keywords: [],
      transcriptIdSet: new Set(),
      sessionStartTime: 0,
      sessionClockStarted: false,
      sessionBaseOffsetMs: 0,
      socketTask: null,
      socketVersion: 0,
      sessionTimer: null,
      statusTimer: null,
      pingTimer: null,
      wsOpenTimer: null,
      bleReconnecting: false,
      recordedFilePath: '',
      audioConfig: null,
      audioConfigSent: false,
      audioFileFd: '',
      audioFilePath: '',
      audioFileFinalized: false,
      audioPayloadBytes: 0,
      audioWritePosition: 0,
      audioWriteTask: null,
      audioDebug: {
        chunkCount: 0,
        chunkBytes: 0,
        chunkMs: 0,
        format: '',
        sampleRate: 0,
        channels: 0,
        bitsPerSample: 0,
        pcmFastPath: false,
        lastLogAt: 0,
      },
      isRecording: false,
      isLeaving: false,
      registeredSpeakers: [],
      focusStartTranscriptIdx: -1,
      focusEndTranscriptIdx: -1,
      interruptedNavigating: false,
      bleState: folioBleManager.getState(),
      startRecordingPending: false,
      stopRecordingPending: false,
      folioReady: folioBleManager.getState().connected,
      folioBound: false,
      folioHandlers: null,
      debugAudioChunkCount: 0,
      navPaddingTopPx: 44,
      navContentHeightPx: 44,
      navRightOffsetPx: 0,
      navTotalHeightPx: 88,
      waveDelays: WAVE_DELAYS,
      waveIndicatorDelays: WAVE_INDICATOR_DELAYS,
    }
  },
  computed: {
    liveDraftDisplay() {
      if (this.debugMockMode && this.partialText) {
        return this.sanitizeDisplayText(this.partialText)
      }
      return this.sanitizeDisplayText(displayLiveDraft(this.liveDraftChunks))
    },
    realtimeStreamText() {
      // 最多显示 40 字；每 2 秒从头部删 5 字，落卡时只剥重叠不整段清空。
      return this.liveDraftDisplay
    },
    engineLabel() {
      return this.cloudRecognition ? '火山引擎' : '本地引擎'
    },
    engineStatusText() {
      if (!this.sessionReady) return '正在确认录音设置'
      if (this.cloudCloseDone) return '正在确认最后一句…'
      if (this.savePending) return this.audioUploaded ? '录音已上传' : (this.isLeaving ? '正在保存录音' : '录音待保存')
      if (this.recordOnly) return this.isRecording ? '仅录音 · 可标记重点' : this.audioStatusText
      if (this.cloudRealtime && this.isRecording) return this.cloudReady ? '录音中 · 火山实时转写' : '录音中 · 正在连接实时字幕'
      if (this.isRecording) return '正在录音并实时转写'
      return this.audioStatusText
    },
    meetingStartedAtText() {
      return formatDateTime(this.meetingStartedAt)
    },
    audioFileName() {
      if (!this.meetingId) return '-'
      if (this.audioFilePath) return this.audioFilePath.split('/').pop()
      const id = String(this.meetingId).replace(/^m_/, '')
      return `live_${id}.wav`
    },
    participantSpeakers() {
      return Object.values(this.speakerViewsMap)
        .filter((speaker, index, arr) => arr.findIndex(item => item.displayName === speaker.displayName) === index)
        .slice(0, 6)
    },
    speakerViewsMap() {
      const map = {}
      let unknownIndex = 0
      this.transcripts.forEach((item, idx) => {
        const key = String(item.speakerId || item.speaker || item.id || idx)
        if (map[key]) return
        const rawName = (item.speaker || '').trim()
        const isUnknown = !rawName || /^发言人\s*[A-Za-z甲乙丙丁戊己庚辛壬癸]?$/.test(rawName)
        map[key] = buildSpeakerView(item.speaker, isUnknown ? unknownIndex++ : speakerSeed(key))
      })
      ;(this.registeredSpeakers || []).forEach((name) => {
        const view = buildSpeakerView(name)
        if (!Object.values(map).some(v => v.displayName === view.displayName)) {
          map[`reg_${view.displayName}`] = view
        }
      })
      return map
    },
    quickActionVisible() {
      if (this.meetingEnded) return false
      if (!this.bleState.connected) return true
      return this.bleState.connected && !this.isRecording
    },
    focusBoundaryCards() {
      const cards = []
      ;(this.focusSegments || []).forEach((seg, idx) => {
        const endMs = seg.endOffsetMs == null ? null : Number(seg.endOffsetMs)
        // 重点段已结束后不再常驻显示开始/结束卡片，仅展示进行中的重点段
        if (endMs != null) return
        const startMs = Number(seg.startOffsetMs || 0)
        const segmentNo = String(idx + 1).padStart(2, '0')
        cards.push({
          id: `start-${seg.segmentId || seg.id || idx}`,
          type: 'start',
          text: `从 ${seg.startClockHm || this.formatHms(startMs)} 开始标记重点（段 #${segmentNo}）`,
          note: '该时间点之后的内容将被纳入重点总结范围',
          time: seg.startClockHm || this.getClockHm(),
          offsetMs: startMs,
        })
      })
      return cards.sort((a, b) => a.offsetMs - b.offsetMs)
    },
    navBarStyle() {
      return `padding-top: ${this.navPaddingTopPx}px; min-height: ${this.navContentHeightPx}px;`
    },
    navRightStyle() {
      return this.navRightOffsetPx > 0 ? `margin-right: ${this.navRightOffsetPx}px;` : ''
    },
    audioStatusText() {
      if (this.debugMockMode) {
        if (this.bleState.connected && this.folioReady && this.isRecording) return '本地调试模式 · 蓝牙录音卡已连接并正在采集'
        if (this.bleState.connected && this.folioReady) return '本地调试模式 · 蓝牙录音卡已连接，等待开始采集'
        if (this.bleState.connected) return '本地调试模式 · 设备已连接，正在同步状态'
        if (this.bleState.scanning) return '本地调试模式 · 正在扫描蓝牙录音卡...'
        return '本地调试模式 · 等待连接蓝牙录音卡...'
      }
      if (this.cloudRealtime && !this.recordOnly && this.bleState.connected && this.folioReady) {
        if (!this.sessionClockStarted) return '录音开始后连接火山实时转写'
        return this.cloudReady ? '火山实时转写已就绪' : '实时字幕连接中'
      }
      if (this.recordOnly && this.bleState.connected && this.folioReady) return '蓝牙录音卡已连接 · 仅录音'
      if (this.bleState.connected && this.wsConnected && this.folioReady && this.isRecording) {
        const dbg = this.audioDebug || {}
        if (dbg.chunkCount > 0) {
          return `蓝牙录音卡已连接 · ${dbg.format || 'audio'} ${dbg.sampleRate || 0}Hz · chunk≈${Math.round(dbg.chunkMs || 0)}ms · ${dbg.pcmFastPath ? 'PCM直传' : '需转码'}`
        }
        return '蓝牙录音卡已连接 · 正在采集并实时转录'
      }
      if (this.bleState.connected && this.wsConnected && this.folioReady) return '蓝牙录音卡已连接 · 等待开始采集'
      if (this.bleState.connected && !this.folioReady) return '蓝牙录音卡已连接 · 正在同步设备状态'
      if (this.bleState.connected) return '蓝牙录音卡已连接 · 等待实时通道'
      if (this.wsConnected) return '实时通道已连接 · 等待蓝牙录音卡'
      if (this.bleState.scanning) return '正在扫描蓝牙录音卡...'
      return '等待连接蓝牙录音卡...'
    },
    transportReady() {
      return (this.recordOnly || this.wsConnected) && this.bleState.connected && this.folioReady
    },
    meetingControlsEnabled() {
      return this.isRecording && !this.savePending && this.bleState.connected && this.folioReady && !this.meetingEnded
    },
    transportStatusText() {
      if (this.debugMockMode) {
        if (this.isRecording) return '蓝牙录音卡采集中（本地调试）'
        if (this.bleState.connected && this.folioReady) return '本地蓝牙链路已就绪'
        if (this.bleState.connected && !this.folioReady) return '设备已连接，正在初始化'
        if (this.bleState.connecting) return '正在连接蓝牙录音卡...'
        if (this.bleState.scanning) return '正在搜索蓝牙录音卡...'
        return '本地调试模式已启用，等待设备连接'
      }
      if (this.bleReconnecting) return '蓝牙断开，正在自动重连…'
      if (this.isRecording) return '蓝牙录音卡采集中'
      if (this.transportReady) return '设备与实时通道已就绪'
      if (this.bleState.connected && !this.folioReady) return '设备已连接，正在初始化'
      if (this.bleState.connecting) return '正在连接蓝牙录音卡...'
      if (this.bleState.scanning) return '正在搜索蓝牙录音卡...'
      if (this.wsConnected) return '实时通道已连接，等待设备'
      return '正在连接...'
    },
  },
  onLoad(options) {
    if (options.id) {
      this.meetingId = options.id
    }
    if (options.title) {
      this.meetingTitle = decodeURIComponent(options.title)
    }
    this.debugMockMode = String(options.debugMock || '') === '1'
    this.setupNavMetrics()
    this.initSession()
  },
  onShow() {
    this.refreshBleState()
    this.consumeInterruptAction()
    this.resyncConnectionsOnShow()
  },
  onBackPress() {
    this.handleBack()
    return true
  },
  onUnload() {
    this.cleanup()
  },
  methods: {
    setupNavMetrics() {
      let statusBar = 20
      try {
        const sys = uni.getSystemInfoSync ? uni.getSystemInfoSync() : null
        if (sys && sys.statusBarHeight) statusBar = sys.statusBarHeight
      } catch (e) { /* ignore */ }
      let paddingTop = statusBar
      let contentHeight = 44
      let rightOffset = 0
      // #ifdef MP-WEIXIN || MP-BAIDU || MP-TOUTIAO || MP-QQ
      try {
        if (typeof uni.getMenuButtonBoundingClientRect === 'function') {
          const rect = uni.getMenuButtonBoundingClientRect() || {}
          if (rect.top && rect.height) {
            contentHeight = rect.height
            paddingTop = Math.max(statusBar, rect.top - statusBar) + statusBar
            const sys = uni.getSystemInfoSync ? uni.getSystemInfoSync() : {}
            const screenWidth = Number(sys && sys.screenWidth) || (rect.right + rect.left)
            rightOffset = Math.max(0, screenWidth - rect.left + 8)
          }
        }
      } catch (e) { /* ignore */ }
      // #endif
      this.navPaddingTopPx = paddingTop
      this.navContentHeightPx = contentHeight
      this.navRightOffsetPx = rightOffset
      this.navTotalHeightPx = paddingTop + contentHeight + 8
    },

    pushRealtimeBubble(row, idx) {
      const content = this.sanitizeDisplayText(row && row.content)
      if (!content) return
      const id = row && row.id
      if (id && this.realtimeBubbles.some(b => b.id === id)) return
      this.realtimeBubbles.push({
        id: id || `rb_${Date.now()}_${idx || 0}`,
        content,
        inFocus: this.isInFocus(row, typeof idx === 'number' ? idx : this.transcripts.length),
      })
      if (this.realtimeBubbles.length > 40) {
        this.realtimeBubbles.splice(0, this.realtimeBubbles.length - 40)
      }
    },

    scrollRealtimeToBottom() {
      this.$nextTick(() => {
        this.realtimeScrollTop = this.realtimeScrollTop >= 100000 ? 100001 : 100000
      })
    },

    async initSession() {
      if (!this.meetingId) {
        uni.navigateBack()
        return
      }
      this.errorMsg = ''
      if (!this.debugMockMode) {
        try {
          if (!this.recordingStorageKey) this.recordingStorageKey = recordingKey(this.meetingId)
          this.assertRecordingAccount()
          const detail = await getMeetingDetail(this.meetingId)
          if (this.isLeaving) return
          this.assertRecordingAccount()
          if (detail.isOwner === false || (detail.sourceType && detail.sourceType !== 'REALTIME')) {
            uni.redirectTo({ url: `/pages/meeting/detail?id=${encodeURIComponent(this.meetingId)}` })
            return
          }
          this.recordingId = detail.recordingId || ''
          this.recordingStorageKey = recordingKey(this.meetingId, this.recordingId)
          this.meetingTitle = detail.title || this.meetingTitle
          this.meetingStartedAt = detail.startedAt || detail.createdAt || null
          this.applyRecordingMode(detail)
          const pending = readRecording(this.recordingStorageKey, true)
          if (pending) {
            this.loadPendingRecording(pending)
            this.sessionReady = true
            return
          }
          if (detail.cloudStreamFinalized || detail.endedAt || detail.audioUrl || detail.audioFiles?.length || ['COMPLETED', 'QUEUED', 'UPLOADED', 'PROCESSING'].includes(detail.status)) {
            uni.redirectTo({ url: `/pages/meeting/detail?id=${encodeURIComponent(this.meetingId)}` })
            return
          }
          // 新开页面没有待保存文件时，先检查原直播通道是否仍由另一端占用。
          if (['PAUSED', 'INTERRUPTED', 'TRANSCRIBING', 'RECORDING'].includes(detail.status)) {
            const { meeting } = await resumeMeeting(this.meetingId, this.recordingId, 0)
            if (this.isLeaving) return
            this.assertRecordingAccount()
            if (!meeting || meeting.isOwner === false || meeting.cloudStreamFinalized ||
                (this.recordingId && meeting.recordingId !== this.recordingId)) {
              throw new Error('会议已变化，请返回会议列表重新打开')
            }
            this.applyRecordingMode(meeting)
            // /resume 会关闭上一段未结束的重点。
            detail.focusSegments = meeting.focusSegments || []
          }
          if (this.recordOnly) {
            this.focusSegments = detail.focusSegments || []
            const active = this.focusSegments.find((segment) => segment.endOffsetMs == null)
            if (active) {
              this.focusActive = true
              this.focusSegmentId = active.segmentId || active.id
              this.activeFocusStartMs = active.startOffsetMs || 0
            }
          } else {
            await this.refreshRealtimeData()
            this.assertRecordingAccount()
          }
        } catch (e) {
          this.errorMsg = e.message || '加载会议失败'
          return
        }
      }
      if (this.isLeaving) return
      this.bindFolioEvents()
      await this.prepareFolioAdapter()
      if (this.isLeaving) return
      if (!this.debugMockMode) {
        try {
          this.assertRecordingAccount()
        } catch (e) {
          this.unbindFolioEvents()
          this.errorMsg = e.message
          return
        }
      }
      this.sessionReady = true
      this.startSessionTimer()
      if (this.debugMockMode) {
        this.enterDebugSession()
        return
      }
      if (this.recordOnly) return
      this.startLiveDraftTrimTimer()
      this.startStatusPolling()
      // 火山实时会话只可建立一次，用户取消或蓝牙拒绝开录时不要占用。
      if (this.cloudRealtime) return
      this.connectWebSocket()
      const version = this.socketVersion
      if (!this.recordOnly && !this.cloudRecognition) ensureRealtime().catch(() => {
        if (version === this.socketVersion) this.fallbackToRecording()
      })
    },

    applyRecordingMode(meeting) {
      this.meetingStatus = meeting.status
      this.recordOnly = recordsWithoutStreaming(meeting)
      this.cloudRecognition = meeting.recognitionEngine === 'volcengine'
      this.cloudRealtime = isCloudLiveMeeting(meeting)
      this.cloudFileFallback = this.cloudRealtime && meeting.cloudFileFallback === true
      this.cloudStreamFinished = meeting.cloudStreamFinalized === true
    },

    assertRecordingAccount() {
      if (!this.recordingStorageKey || recordingKey(this.meetingId, this.recordingId) !== this.recordingStorageKey) {
        throw new Error('请使用创建会议的账号和设备重新登录后重试')
      }
    },

    async registerRecording() {
      this.assertRecordingAccount()
      if (this.registrationTask) return this.registrationTask
      this.registrationTask = startRecording(this.meetingId, this.recordingId).then(() => {
        this.recordingRegistered = true
        this.meetingStatus = 'RECORDING'
      }).finally(() => { this.registrationTask = null })
      return this.registrationTask
    },

    startHeartbeat() {
      if (!this.recordOnly || this.heartbeatTimer || this.savePending || this.isLeaving || this.captureConflict) return
      const renew = async () => {
        if (!this.recordOnly || this.isLeaving || this.savePending) return
        try {
          this.assertRecordingAccount()
          if (this.recordingRegistered) await recordingHeartbeat(this.meetingId, this.recordingId)
          else await this.registerRecording()
        } catch {
          // 网络异常不停止蓝牙采集，下一次心跳补登记。
          this.recordingRegistered = false
        }
      }
      if (!this.recordingRegistered) renew()
      this.heartbeatTimer = setInterval(renew, 45000)
    },

    stopHeartbeat() {
      if (this.heartbeatTimer) clearInterval(this.heartbeatTimer)
      this.heartbeatTimer = null
    },

    fallbackToRecording() {
      if (this.recordOnly || this.debugMockMode || this.meetingEnded || this.cloudStreamFinished) return
      if ((this.isLeaving || this.savePending) && !this.cloudRealtime) return
      this.recordOnly = true
      this.downgraded = true
      this.errorMsg = ''
      this.closeSocket()
      this.stopLiveDraftTrimTimer()
      this.clearPendingPartial()
      if (this.statusTimer) clearInterval(this.statusTimer)
      if (this.sessionClockStarted) this.startHeartbeat()
    },

    enterDebugSession() {
      this.meetingTitle = this.meetingTitle || '蓝牙录音卡调试模式'
      this.meetingStatus = 'TRANSCRIBING'
      this.wsConnected = true
      this.partialText = '开发调试模式已启用：已跳过登录、建会、WebSocket 与后端接口，可直接测试蓝牙录音卡连接和音频解析。'
      this.errorMsg = ''
    },

    async refreshRealtimeData() {
      if (this.debugMockMode) return
      try {
        const [trs, segs, kws] = await Promise.all([
          getTranscripts(this.meetingId),
          getFocusSegments(this.meetingId),
          getKeywords(this.meetingId),
        ])
        const seen = new Set()
        this.transcripts = (trs || []).filter(t => {
          if (!t.id || seen.has(t.id)) return false
          seen.add(t.id)
          return true
        })
        this.transcriptIdSet = seen
        this.realtimeBubbles = this.transcripts.map((t, idx) => ({
          id: t.id || `rb_${idx}`,
          content: this.sanitizeDisplayText(t.content),
          inFocus: this.isInFocus(t, idx),
        }))
        this.focusSegments = segs || []
        this.keywords = kws || []
        const active = this.focusSegments.find(s => s.endOffsetMs == null)
        if (active) {
          this.focusActive = true
          this.focusSegmentId = active.segmentId || active.id
          this.activeFocusStartMs = active.startOffsetMs || 0
        }
      } catch (e) { /* ignore */ }
    },

    bindFolioEvents() {
      if (this.folioBound) return
      this.folioHandlers = {
        stateChange: (state) => {
          const previousConnected = this.bleState.connected
          this.bleState = { ...state }
          if (!state.connected && previousConnected && !this.isLeaving && !this.interruptedNavigating) {
            this.folioReady = false
            this.pauseCaptureForInterrupt()
          } else if (state.connected && !previousConnected) {
            this.folioReady = true
          }
        },
        audioData: (buffer) => {
          this.handleFolioAudioChunk(buffer)
        },
        reconnecting: () => {
          if (this.isLeaving || this.interruptedNavigating) return
          // 自动重连中：仅提示，不跳转中断页；本地已采集音频保持不变
          this.bleReconnecting = true
          this.folioReady = false
          this.errorMsg = '蓝牙连接中断，正在自动重连，请保持设备在身边…'
        },
        reconnected: (state) => {
          if (this.isLeaving || this.interruptedNavigating) return
          this.bleState = { ...state }
          this.bleReconnecting = false
          this.folioReady = true
          this.errorMsg = ''
          this.resumeFolioRecordingAfterReconnect()
        },
        disconnect: (payload) => {
          if (this.isLeaving || this.interruptedNavigating) return
          this.bleReconnecting = false
          this.pauseCaptureForInterrupt()
          this.handleUnexpectedDisconnect((payload && payload.message) || '蓝牙录音卡连接已断开')
        },
      }

      folioBleManager.on('stateChange', this.folioHandlers.stateChange)
      folioBleManager.on('audioData', this.folioHandlers.audioData)
      folioBleManager.on('reconnecting', this.folioHandlers.reconnecting)
      folioBleManager.on('reconnected', this.folioHandlers.reconnected)
      folioBleManager.on('disconnect', this.folioHandlers.disconnect)
      this.bleState = folioBleManager.getState()
      this.folioReady = Boolean(this.bleState.connected)
      this.folioBound = true
    },

    unbindFolioEvents() {
      if (!this.folioBound || !this.folioHandlers) return
      folioBleManager.off('stateChange', this.folioHandlers.stateChange)
      folioBleManager.off('audioData', this.folioHandlers.audioData)
      folioBleManager.off('reconnecting', this.folioHandlers.reconnecting)
      folioBleManager.off('reconnected', this.folioHandlers.reconnected)
      folioBleManager.off('disconnect', this.folioHandlers.disconnect)
      this.folioHandlers = null
      this.folioBound = false
    },

    refreshBleState() {
      try {
        this.bleState = folioBleManager.getState()
        if (this.bleState.connected) {
          this.folioReady = true
        }
      } catch (e) {
        /* ignore */
      }
    },

    async prepareFolioAdapter() {
      try {
        await folioBleManager.ensureReady()
        this.refreshBleState()
        if (this.bleState.connected) {
          await folioBleManager.ensureIdleRecordingState().catch(() => null)
          this.refreshBleState()
        }
      } catch (e) {
        this.errorMsg = e.message || '蓝牙初始化失败，请检查蓝牙和权限'
      }
    },

    /**
     * 从后台返回前台时补一次连接校验。
     *
     * 小程序在后台会被挂起，BLE/WS 可能在此期间掉线且重连循环被冻结，
     * 回到前台后主动触发蓝牙重连与实时通道重连，尽快恢复采集与转写。
     */
    resyncConnectionsOnShow() {
      if (!this.sessionReady || this.isLeaving || this.savePending || this.meetingEnded || this.debugMockMode || !this.meetingId) return
      if (!this.sessionClockStarted) return
      const state = folioBleManager.getState()
      if (!state.connected) {
        folioBleManager.reconnect()
      }
      if (!this.recordOnly && !this.socketTask && !this.wsConnected) {
        this.connectWebSocket()
      }
    },

    goConnectBluetooth() {
      if (this.sessionClockStarted) {
        folioBleManager.reconnect()
        return
      }
      uni.switchTab({
        url: '/pages/mine/index',
        fail: () => {
          uni.navigateTo({ url: '/pages/mine/index' })
        },
      })
    },

    connectWebSocket() {
      if (!this.sessionReady || this.recordOnly || this.isLeaving || this.savePending || this.meetingEnded) return
      if (this.debugMockMode) {
        this.wsConnected = true
        return
      }
      if (this.socketTask) return
      try {
        this.assertRecordingAccount()
      } catch (e) {
        this.fallbackToRecording()
        this.errorMsg = e.message
        return
      }
      const url = buildRealtimeWsUrl(this.meetingId, this.recordingId)
      let socketTask
      try {
        socketTask = uni.connectSocket({ url, success() {} })
      } catch {
        this.fallbackToRecording()
        return
      }
      // 旧连接的延迟事件不能结束重试后建立的新连接。
      const version = this.socketVersion
      const interrupted = () => { if (version === this.socketVersion) this.fallbackToRecording() }
      this.wsOpenTimer = setTimeout(interrupted, STREAM_TIMEOUT_MS)
      this.socketTask = socketTask

      socketTask.onOpen(() => {
        if (version !== this.socketVersion || this.recordOnly || this.meetingEnded || !this.socketTask) return
        if (!this.cloudRealtime) {
          if (this.isLeaving || this.savePending) return
          clearTimeout(this.wsOpenTimer)
          this.wsOpenTimer = null
        }
        this.wsConnected = true
        this.errorMsg = ''
        this.sendStreamData(JSON.stringify({ type: 'start', meetingId: this.meetingId, source: 'folio_ble' }))
        if (this.wsConnected) this.startPing()
        this.sendAudioConfig()
      })

      socketTask.onMessage((res) => {
        if (version !== this.socketVersion || typeof res.data !== 'string') return
        try {
          const payload = JSON.parse(res.data)
          this.handleWsMessage(payload)
        } catch (e) { /* ignore parse error */ }
      })

      socketTask.onError(interrupted)
      socketTask.onClose(interrupted)
    },

    sendStreamData(data) {
      if (!this.socketTask || !this.wsConnected || this.recordOnly || this.cloudStreamFinished) return
      try {
        const version = this.socketVersion
        this.socketTask.send({ data, fail: () => {
          if (version === this.socketVersion) this.fallbackToRecording()
        } })
      } catch {
        this.fallbackToRecording()
      }
    },

    // Folio 在开始命令回执前即可发包。先写本机，等服务端 ready 后再按原顺序送出。
    bufferCloudFrame(frame) {
      this.cloudFrameBytes += frame.byteLength
      if (this.cloudFrameBytes > MAX_STARTUP_AUDIO_BYTES) {
        this.fallbackToRecording()
        return
      }
      this.cloudFrames.push(frame)
    },

    onCloudReady() {
      if (this.cloudReady) return
      clearTimeout(this.wsOpenTimer)
      this.wsOpenTimer = null
      this.cloudReady = true
      this.sendAudioConfig()
      for (const frame of this.cloudFrames) {
        if (this.recordOnly) break
        this.sendStreamData(frame)
      }
      this.cloudFrames = []
      this.cloudFrameBytes = 0
      this.sendCloudEndIfReady()
    },

    sendCloudEndIfReady() {
      if (!this.cloudCloseDone || !this.cloudReady || this.cloudEndSent || this.recordOnly) return
      this.cloudEndSent = true
      if (this.pingTimer) clearInterval(this.pingTimer)
      this.pingTimer = null
      this.sendStreamData(JSON.stringify({ type: 'end' }))
    },

    // 沿用在线版 RealtimePage 的 end / session_closed 收尾，复用小程序现有 SocketTask 回调。
    async finishCloudStream() {
      if (!this.cloudRealtime || this.recordOnly || this.cloudStreamFinished) return
      if (!this.socketTask) {
        this.fallbackToRecording()
        return
      }
      await new Promise((resolve) => {
        const timer = setTimeout(() => this.fallbackToRecording(), STREAM_TIMEOUT_MS)
        this.cloudCloseDone = () => {
          clearTimeout(timer)
          this.cloudCloseDone = null
          resolve()
        }
        this.sendCloudEndIfReady()
      })
    },

    handleWsMessage(payload) {
      if (this.recordOnly || this.meetingEnded || (this.savePending && !this.cloudRealtime)) return
      if (payload.type === 'session_closed' && this.cloudRealtime) {
        if (!this.cloudEndSent || payload.error) {
          this.fallbackToRecording()
          return
        }
        this.cloudStreamFinished = true
        this.closeSocket()
        return
      }
      if (payload.type === 'ready') {
        if (this.cloudRealtime) this.onCloudReady()
        this.meetingStatus = payload.status || 'TRANSCRIBING'
        if (typeof payload.sessionBaseOffsetMs === 'number') {
          this.sessionBaseOffsetMs = payload.sessionBaseOffsetMs
        }
        if (Array.isArray(payload.registeredSpeakers)) {
          this.registeredSpeakers = payload.registeredSpeakers
        }
        return
      }
      if (payload.type === 'speaker_pending') {
        this.speakerPendingCount = Math.max(0, Number(payload.pendingCount) || 0)
        return
      }
      if (payload.type === 'partial_transcript') {
        // partial 高频推送，节流到 ~180ms 刷新一次，减少 setData 抖动
        this._pendingPartial = payload.text || ''
        if (this._partialTimer) return
        this._partialTimer = setTimeout(() => {
          this._partialTimer = null
          const prev = this.prevPartial
          const stripped = stripPartialOverlappingCommitted(
            this._pendingPartial || '',
            this.transcripts,
          )
          this.prevPartial = stripped
          this.liveDraftChunks = appendPartialDelta(
            this.liveDraftChunks,
            prev,
            stripped,
            Date.now(),
          )
          this.scrollRealtimeToBottom()
        }, 180)
        return
      }
      if (payload.type === 'final_transcript' && payload.data) {
        const row = payload.data
        if (!row.id || this.transcriptIdSet.has(row.id)) return
        this.transcriptIdSet.add(row.id)
        const idx = this.transcripts.length
        this.transcripts.push(row)
        this.pushRealtimeBubble(row, idx)
        this.liveDraftChunks = stripBufferOverlappingCommitted(
          this.liveDraftChunks,
          this.transcripts,
        )
        this.prevPartial = ''
        this.$nextTick(() => {
          this.offlineScrollToId = 'off_' + idx
          this.scrollRealtimeToBottom()
        })
        return
      }
      if (payload.type === 'transcript_update' && payload.data) {
        const row = payload.data
        const replaceContent =
          payload.replaceContent === true ||
          payload.updateSource === 'qwen_final' ||
          payload.updateSource === 'funasr_append' ||
          payload.updateSource === 'funasr_recommit' ||
          payload.updateSource === 'batch_optimize'
        const idx = this.transcripts.findIndex(t => t.id === row.id)
        if (idx >= 0) {
          this.transcripts.splice(idx, 1, row)
          if (replaceContent) {
            this.liveDraftChunks = stripBufferOverlappingCommitted(
              this.liveDraftChunks,
              this.transcripts,
            )
            this.prevPartial = ''
          }
          const bubbleIdx = this.realtimeBubbles.findIndex(b => b.id === row.id)
          const content = this.sanitizeDisplayText(row.content)
          if (bubbleIdx >= 0) {
            this.realtimeBubbles.splice(bubbleIdx, 1, {
              id: row.id,
              content,
              inFocus: this.isInFocus(row, idx),
            })
          } else if (content) {
            this.pushRealtimeBubble(row, idx)
          }
          this.$nextTick(() => {
            this.offlineScrollToId = 'off_' + idx
          })
        }
        return
      }
      if (payload.type === 'focus_ack') {
        const serverMs = payload.offsetMs
        const code = payload.segmentCode || ''
        if (payload.action === 'started') {
          this.activeFocusStartMs = serverMs
        }
        for (let i = this.focusSegments.length - 1; i >= 0; i--) {
          const seg = this.focusSegments[i]
          const match = code
            ? (seg.segmentId === code || seg.segmentCode === code)
            : (payload.action === 'started' ? seg.endOffsetMs == null : seg.endOffsetMs != null)
          if (match) {
            if (payload.action === 'started') {
              this.focusSegments.splice(i, 1, { ...seg, startOffsetMs: serverMs })
            } else {
              this.focusSegments.splice(i, 1, { ...seg, endOffsetMs: serverMs })
            }
            break
          }
        }
        return
      }
      if (payload.type === 'keyword_update' && payload.data) {
        this.keywords = payload.data
        return
      }
      if (payload.type === 'audio_config_ack') {
        this.audioDebug = {
          ...this.audioDebug,
          format: payload.format || this.audioDebug.format,
          sampleRate: Number(payload.sampleRate || this.audioDebug.sampleRate || 0),
          channels: Number(payload.channels || this.audioDebug.channels || 0),
          bitsPerSample: Number(payload.bitsPerSample || this.audioDebug.bitsPerSample || 0),
          pcmFastPath: Boolean(payload.pcmFastPath),
        }
        this.logAudioDebug('audio_config_ack', 0)
        return
      }
      if (payload.type === 'error') {
        if (['MEETING_IN_PROGRESS', 'CAPTURE_ACTIVE', 'RECORDING_MISMATCH'].includes(payload.code) ||
            /未授权|会议不存在|ID非法/.test(payload.message || '')) {
          // 拒绝接入时不能调用 start-recording，否则会把原客户端的直播降级。
          if (!this.sessionClockStarted && !this.startRecordingPending) {
            this.sessionReady = false
            this.closeSocket()
            this.stopLiveDraftTrimTimer()
            if (this.statusTimer) clearInterval(this.statusTimer)
            if (this.sessionTimer) clearInterval(this.sessionTimer)
            this.unbindFolioEvents()
          } else {
            this.captureConflict = true
            this.fallbackToRecording()
            this.saveCheckpoint()
          }
          this.errorMsg = payload.message || '会议暂时不可用'
          return
        }
        this.fallbackToRecording()
      }
    },

    startLiveDraftTrimTimer() {
      if (this.liveDraftTrimTimer) return
      this.liveDraftTrimTimer = setInterval(() => {
        this.liveDraftChunks = trimChunksToWindow(this.liveDraftChunks)
      }, LIVE_DRAFT_TRIM_INTERVAL_MS)
    },

    stopLiveDraftTrimTimer() {
      if (!this.liveDraftTrimTimer) return
      clearInterval(this.liveDraftTrimTimer)
      this.liveDraftTrimTimer = null
    },

    clearPendingPartial() {
      if (this._partialTimer) {
        clearTimeout(this._partialTimer)
        this._partialTimer = null
      }
      this._pendingPartial = ''
      this.partialText = ''
      this.liveDraftChunks = []
      this.prevPartial = ''
    },

    async maybeStartFolioRecording() {
      if (
        !this.sessionReady || this.isLeaving || this.savePending ||
        (!this.recordOnly && !this.cloudRealtime && !this.wsConnected) ||
        !this.bleState.connected ||
        !this.folioReady ||
        this.isRecording ||
        this.startRecordingPending ||
        this.meetingEnded
      ) {
        return false
      }
      this.startRecordingPending = true
      try {
        this.assertRecordingAccount()
        if (this.recordOnly && !this.sessionClockStarted) await this.registerRecording()
        if (this.isLeaving || !this.bleState.connected || this.savePending) return false
        this.assertRecordingAccount()
        const frame = await folioBleManager.startRealtimeRecording()
        if (this.isLeaving || !this.bleState.connected || this.savePending || this.incompleteAudio) return false
        const isDirectAck = frame && frame.command === '0106'
        const ack = isDirectAck ? parseStartRecordingAck(frame && frame.dataHex) : { success: true }
        if (isDirectAck && ack.success === false) {
          throw new Error('蓝牙录音卡拒绝开始录音')
        }
        this.isRecording = true
        this.errorMsg = ''
        this.markSessionStarted()
        if (this.cloudRealtime && !this.recordOnly && !this.socketTask) this.connectWebSocket()
        return true
      } catch (e) {
        this.errorMsg = e.message || '启动蓝牙录音失败'
        return false
      } finally {
        this.startRecordingPending = false
      }
    },

    async handleStartRecording() {
      if (!this.sessionReady || this.startRecordingPending || this.isRecording || this.meetingEnded || this.savePending || this.isLeaving) return
      if (this.incompleteAudio) return
      if (!this.bleState.connected) {
        this.goConnectBluetooth()
        return
      }
      if (!this.folioReady) {
        uni.showToast({ title: '设备仍在初始化，请稍候', icon: 'none' })
        return
      }
      if (this.debugMockMode) {
        this.isRecording = true
        this.errorMsg = ''
        this.markSessionStarted()
        return
      }
      if (!this.recordOnly && !this.cloudRealtime && !this.wsConnected) {
        uni.showToast({ title: '正在等待实时通道就绪，请稍候', icon: 'none' })
        if (!this.socketTask) {
          this.connectWebSocket()
        }
        return
      }
      await this.maybeStartFolioRecording()
    },

    handleBack() {
      if (this.isLeaving || this.startRecordingPending) return
      if (this.savePending) {
        uni.showModal({
          title: '录音尚未保存完成',
          content: this.recoverySaved ? '本机已保留录音，可在会议列表重新打开并继续保存。' : '本机无法记录恢复进度，离开后可能无法找回录音。',
          confirmText: '仍要离开',
          cancelText: '继续保存',
          success: (res) => { if (res.confirm && !this.isLeaving) this.navigateHome() },
        })
        return
      }
      if (this.meetingEnded) {
        this.navigateHome()
        return
      }
      if (this.sessionClockStarted) {
        uni.showModal({
          title: '确认结束会议',
          content: '返回将停止录音并保存会议，确定继续吗？',
          confirmText: '结束会议',
          cancelText: '再想想',
          success: async (res) => {
            if (!res.confirm) return
            await this.finalizeMeetingAndLeave()
          },
        })
        return
      }
      this.isLeaving = true
      this.navigateHome()
    },

    navigateHome() {
      uni.switchTab({
        url: '/pages/index/index',
        fail: () => {
          uni.navigateBack({
            fail: () => {
              uni.redirectTo({ url: '/pages/index/index' })
            },
          })
        },
      })
    },

    goSettings() {
      uni.navigateTo({ url: '/pages/settings/index' })
    },

    handleFolioAudioChunk(buffer) {
      if (!this.isRecording && !this.startRecordingPending) return
      if (!buffer || !buffer.byteLength || this.incompleteAudio || this.audioFileFinalized || this.meetingEnded) return
      if (!this.audioConfig) {
        this.audioConfig = detectAudioConfigFromChunk(buffer)
      }
      this.updateAudioDebug(buffer)
      if (this.debugMockMode) {
        this.updateDebugAudioHint(buffer)
      }
      const persistedBuffer = cloneBuffer(buffer)
      this.sendAudioConfig()
      // 每个 BLE 包即时转发（Folio 实时音频是 Ogg 流式容器，必须保持字节连续，
      // 不能在前端聚合/缓冲，否则会在 ogg 流中制造 gap 导致后端解码重复/丢段/说话人错乱）。
      if (!this.recordOnly) {
        if (this.cloudRealtime && !this.cloudReady) this.bufferCloudFrame(persistedBuffer)
        else this.sendStreamData(buffer)
      }
      this.enqueueAudioWrite(async () => {
        const audioConfig = this.audioConfig || FOLIO_DEFAULT_AUDIO_CONFIG
        await this.ensureAudioFile(audioConfig)
        if (this.incompleteAudio) return
        await this.writeAudioChunk(persistedBuffer)
        if (!this.checkpointAt || Date.now() - this.checkpointAt >= 30000) this.saveCheckpoint()
      }).catch((error) => {
        this.incompleteAudio = true
        this.errorMsg = '录音写入中断，请检查可用空间。' + (error.message || '')
        this.saveCheckpoint()
        this.pauseCaptureForInterrupt()
      })
    },

    sendAudioConfig() {
      if (this.cloudRealtime && !this.cloudReady) return
      if (this.recordOnly || !this.socketTask || !this.wsConnected || !this.audioConfig || this.audioConfigSent) return
      const payload = {
        type: 'audio_config',
        format: this.audioConfig.format,
        sampleRate: this.audioConfig.sampleRate,
        channels: this.audioConfig.channels,
        bitsPerSample: this.audioConfig.bitsPerSample,
      }
      this.sendStreamData(JSON.stringify(payload))
      this.audioConfigSent = !this.recordOnly
      this.logAudioDebug('audio_config', 0)
    },

    updateAudioDebug(buffer) {
      const audioConfig = this.audioConfig || FOLIO_DEFAULT_AUDIO_CONFIG
      const sampleRate = Number(audioConfig.sampleRate || 16000)
      const channels = Number(audioConfig.channels || 1)
      const bitsPerSample = Number(audioConfig.bitsPerSample || 16)
      const bytesPerMs = sampleRate * channels * (bitsPerSample / 8) / 1000
      const chunkBytes = Number(buffer && buffer.byteLength) || 0
      const chunkMs = bytesPerMs > 0 ? chunkBytes / bytesPerMs : 0
      this._audioChunkTotal = (this._audioChunkTotal || 0) + 1
      // 每个 BLE 微包都同步 audioDebug 会触发 audioStatusText 高频重算 setData 导致闪烁，
      // 这里节流到约 800ms 才同步一次状态到视图层。
      const now = Date.now()
      if (this._audioDebugSyncAt && now - this._audioDebugSyncAt < 800) return
      this._audioDebugSyncAt = now
      this.audioDebug = {
        ...this.audioDebug,
        chunkCount: this._audioChunkTotal,
        chunkBytes,
        chunkMs,
        format: audioConfig.format || '',
        sampleRate,
        channels,
        bitsPerSample,
        pcmFastPath: isPcmAudioConfig(audioConfig),
      }
      this.logAudioDebug('audio_chunk', chunkBytes)
    },

    logAudioDebug(event, chunkBytes) {
      const dbg = this.audioDebug || {}
      const now = Date.now()
      if (event === 'audio_chunk' && now - Number(dbg.lastLogAt || 0) < 10000 && Number(dbg.chunkCount || 0) % 20 !== 0) {
        return
      }
      this.audioDebug = { ...dbg, lastLogAt: now }
      try {
        console.info('[FolioAudio]', {
          event,
          meetingId: this.meetingId,
          format: dbg.format,
          sampleRate: dbg.sampleRate,
          channels: dbg.channels,
          bitsPerSample: dbg.bitsPerSample,
          chunkBytes: chunkBytes || dbg.chunkBytes,
          chunkMs: Math.round(Number(dbg.chunkMs || 0)),
          chunkCount: dbg.chunkCount,
          pcmFastPath: dbg.pcmFastPath,
        })
      } catch (e) { /* ignore console error */ }
    },

    async pauseCaptureForInterrupt() {
      if (this.stopRecordingPending || !this.isRecording) {
        this.isRecording = false
        return
      }
      this.stopRecordingPending = true
      this.pauseSessionClock()
      try {
        if (this.bleState.connected) {
          await folioBleManager.stopRealtimeRecording().catch(() => null)
        }
      } finally {
        this.isRecording = false
        this.stopRecordingPending = false
      }
    },

    /**
     * 蓝牙自动重连成功后无缝恢复采集。
     *
     * 设备掉线期间会停止录音，重连后需重新下发开始录音指令，音频继续写入
     * 同一个本地文件句柄（写入位置已保留），仅丢失掉线窗口内的极少数据。
     */
    async resumeFolioRecordingAfterReconnect() {
      if (this.isLeaving || this.savePending || this.meetingEnded || this.debugMockMode) return
      // 会议尚未真正开始录音则无需恢复
      if (!this.sessionClockStarted || this.incompleteAudio) return
      if (!this.recordOnly && !this.wsConnected && !this.cloudRealtime) this.fallbackToRecording()
      await this.maybeStartFolioRecording()
    },

    enqueueAudioWrite(task) {
      const previous = this.audioWriteTask || Promise.resolve()
      const next = previous.catch(() => null).then(task)
      this.audioWriteTask = next
      return next
    },

    async flushAudioWrites() {
      if (!this.audioWriteTask) return
      await this.audioWriteTask
    },

    buildAudioFilePath(audioConfig = this.audioConfig || FOLIO_DEFAULT_AUDIO_CONFIG) {
      const dir = getUserDataPath()
      if (!dir) {
        throw new Error('当前环境不支持本地音频文件保存')
      }
      const ext = String(isPcmAudioConfig(audioConfig) ? 'wav' : (audioConfig.ext || 'wav')).toLowerCase()
      const suffix = this.meetingId ? String(this.meetingId).replace(/[^0-9a-z_-]/gi, '') : 'meeting'
      return `${dir}/folio_${suffix}_${Date.now()}.${ext}`
    },

    async ensureAudioFile(audioConfig = this.audioConfig || FOLIO_DEFAULT_AUDIO_CONFIG) {
      if (this.audioFileFd && this.audioFilePath) {
        return this.audioFilePath
      }
      const filePath = this.buildAudioFilePath(audioConfig)
      const openRes = await callFs('open', {
        filePath,
        flag: 'w+',
      })
      const fd = openRes && openRes.fd
      if (!fd) {
        throw new Error('录音文件创建失败')
      }

      this.audioFileFd = fd
      this.audioFilePath = filePath
      this.recordedFilePath = ''
      this.audioFileFinalized = false
      this.audioPayloadBytes = 0
      this.audioWritePosition = 0

      if (isPcmAudioConfig(audioConfig)) {
        const header = buildWavHeader(0, audioConfig)
        try {
          await callFs('write', {
            fd,
            data: header,
            offset: 0,
            length: header.byteLength,
            position: 0,
          })
        } catch (error) {
          await callFs('close', { fd }).catch(() => null)
          await callFs('unlink', { filePath }).catch(() => null)
          this.audioFileFd = ''
          this.audioFilePath = ''
          throw error
        }
        this.audioWritePosition = header.byteLength
      }

      return filePath
    },

    async writeAudioChunk(buffer) {
      if (!this.audioFileFd) {
        throw new Error('录音文件未初始化')
      }
      const size = buffer ? buffer.byteLength : 0
      if (!size) return
      const res = await callFs('write', {
        fd: this.audioFileFd,
        data: buffer,
        offset: 0,
        length: size,
        position: this.audioWritePosition,
      })
      const bytesWritten = Number(res?.bytesWritten ?? size)
      if (bytesWritten !== size) throw new Error('录音文件写入不完整')
      this.audioWritePosition += bytesWritten
      this.audioPayloadBytes += bytesWritten
    },

    async closeAudioFileHandle() {
      if (!this.audioFileFd) return
      const fd = this.audioFileFd
      this.audioFileFd = ''
      await callFs('close', { fd }).catch(() => null)
    },

    async saveRecordedAudioFile() {
      if (!this.audioFilePath) return this.recordedFilePath
      try {
        await this.flushAudioWrites()
        if (this.audioFileFinalized) {
          return this.recordedFilePath || this.audioFilePath
        }

        const audioConfig = this.audioConfig || FOLIO_DEFAULT_AUDIO_CONFIG
        if (!this.audioPayloadBytes) throw new Error('没有可保存的音频，请检查录音卡')
        if (isPcmAudioConfig(audioConfig)) {
          if (!this.audioFileFd) this.audioFileFd = (await callFs('open', { filePath: this.audioFilePath, flag: 'r+' })).fd
          const header = buildWavHeader(this.audioPayloadBytes, audioConfig)
          const result = await callFs('write', {
            fd: this.audioFileFd,
            data: header,
            offset: 0,
            length: header.byteLength,
            position: 0,
          })
          if ((result?.bytesWritten ?? header.byteLength) !== header.byteLength) throw new Error('录音文件头写入失败')
        }

        this.audioFileFinalized = true
        this.recordedFilePath = this.audioFilePath
        return this.recordedFilePath
      } finally {
        await this.closeAudioFileHandle()
      }
    },

    async stopRecording() {
      if (this.stopRecordingPending) throw new Error('录音正在停止，请稍后重试')
      if (!this.isRecording && this.recordedFilePath) {
        return this.recordedFilePath
      }
      this.stopRecordingPending = true
      try {
        if (this.bleState.connected && this.isRecording) {
          await folioBleManager.stopRealtimeRecording().catch(() => null)
          await new Promise((resolve) => setTimeout(resolve, 240))
        }
        this.pauseSessionClock()
        this.isRecording = false
        await this.flushAudioWrites().catch((error) => {
          // 只有用户确认后才允许提交中断前成功写入的音频。
          if (!this.incompleteAudio || !this.audioPayloadBytes) throw error
          this.audioWriteTask = null
        })
        if (!this.audioFilePath) {
          return this.recordedFilePath
        }
        return await this.saveRecordedAudioFile()
      } finally {
        this.stopRecordingPending = false
      }
    },

    startPing() {
      if (this.pingTimer) {
        clearInterval(this.pingTimer)
      }
      this.pingTimer = setInterval(() => {
        if (!this.recordOnly && this.socketTask && this.wsConnected) {
          this.sendStreamData(JSON.stringify({ type: 'ping' }))
        }
      }, 15000)
    },

    startSessionTimer() {
      this.sessionTimer = setInterval(() => {
        this.sessionText = this.formatHms(this.getMeetingOffsetMs())
      }, 500)
    },

    startStatusPolling() {
      if (this.debugMockMode) return
      this.statusTimer = setInterval(async () => {
        if (!this.meetingId) return
        try {
          const status = await getProcessingStatus(this.meetingId)
          this.meetingStatus = status.status
        } catch (e) { /* ignore */ }
      }, 3000)
    },

    getMeetingOffsetMs() {
      if (!this.sessionClockStarted) return 0
      const localElapsedMs = this.sessionStartTime ? Math.max(0, Date.now() - this.sessionStartTime) : 0
      if (this.recordOnly || this.debugMockMode) return this.capturedMs + localElapsedMs
      let transcriptOffsetMs = 0
      for (let i = this.transcripts.length - 1; i >= 0; i--) {
        const end = Number(this.transcripts[i].endMs ?? this.transcripts[i].startMs ?? 0)
        if (end > 0) {
          transcriptOffsetMs = end
          break
        }
      }
      return Math.max(transcriptOffsetMs, Number(this.sessionBaseOffsetMs || 0), this.capturedMs + localElapsedMs)
    },

    // 重点边界专用：锚定在「音频/转录时间轴」上，而非墙钟。
    // 高亮匹配用的是 transcript 的 startMs/endMs（按已处理音频位置计时），
    // 设备缓冲/上传延迟会让音频明显滞后墙钟。若重点用墙钟（getMeetingOffsetMs
    // 取 max 含 localElapsedMs），结束重点时 marker 会跑到转录时间轴前面，
    // 导致刚说完的最后一句框不进来。这里只取音频时间轴，仅在尚无音频时回退墙钟。
    getFocusOffsetMs() {
      if (!this.sessionClockStarted) return 0
      if (this.recordOnly || this.debugMockMode) {
        if (this.audioPayloadBytes && this.audioConfig && isPcmAudioConfig(this.audioConfig)) {
          const { sampleRate, channels, bitsPerSample } = this.audioConfig
          return Math.round(this.audioPayloadBytes * 8000 / (sampleRate * channels * bitsPerSample))
        }
        return this.getMeetingOffsetMs()
      }
      let transcriptOffsetMs = 0
      for (let i = this.transcripts.length - 1; i >= 0; i--) {
        const end = Number(this.transcripts[i].endMs ?? this.transcripts[i].startMs ?? 0)
        if (end > 0) {
          transcriptOffsetMs = end
          break
        }
      }
      const audioTimelineMs = Math.max(transcriptOffsetMs, Number(this.sessionBaseOffsetMs || 0))
      if (audioTimelineMs > 0) return audioTimelineMs
      return this.getMeetingOffsetMs()
    },

    getClockHm() {
      return new Date().toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' })
    },

    _sendFocusWs(type, segmentCode) {
      if (!this.recordOnly && this.socketTask && this.wsConnected && (!this.cloudRealtime || this.cloudReady)) {
        try {
          const msg = { type }
          if (segmentCode) msg.segmentCode = segmentCode
          this.socketTask.send({ data: JSON.stringify(msg) })
        } catch (e) { /* ignore */ }
      }
    },

    async toggleFocus() {
      if (this.isLeaving || this.focusPending) return
      this.focusPending = true
      try {
        if (!this.debugMockMode) this.assertRecordingAccount()
        await this.updateFocus()
      } catch (e) {
        this.errorMsg = e.message || '无法标记重点'
      } finally {
        this.focusPending = false
      }
    },

    async updateFocus() {
      if (!this.meetingControlsEnabled) {
        uni.showToast({ title: '请先连接蓝牙录音卡', icon: 'none' })
        return
      }
      if (this.debugMockMode) {
        if (!this.focusActive) {
          const offsetMs = this.getFocusOffsetMs()
          this.focusActive = true
          this.focusEndTranscriptIdx = -1
          this.focusStartTranscriptIdx = this.transcripts.length
          this.focusSegmentId = `debug-focus-${Date.now()}`
          this.activeFocusStartMs = offsetMs
          this.focusSegments.push({
            id: this.focusSegmentId,
            segmentId: this.focusSegmentId,
            startOffsetMs: offsetMs,
            endOffsetMs: null,
            startClockHm: this.getClockHm(),
            createdBy: '开发调试',
          })
        } else {
          const endingSegCode = this.focusSegmentId
          const offsetMs = this.getFocusOffsetMs()
          this.focusActive = false
          this.focusEndTranscriptIdx = this.transcripts.length
          const idx = this.focusSegments.findIndex(s => (s.segmentId || s.id) === endingSegCode)
          if (idx >= 0) {
            this.focusSegments.splice(idx, 1, {
              ...this.focusSegments[idx],
              endOffsetMs: offsetMs,
              endReason: 'manual',
            })
          }
          this.focusSegmentId = ''
          this.activeFocusStartMs = 0
        }
        return
      }
      if (!this.focusActive) {
        this.focusActive = true
        this.focusEndTranscriptIdx = -1
        this.focusStartTranscriptIdx = this.transcripts.length
        if (this.meetingId) {
          try {
            const offsetMs = this.getFocusOffsetMs()
            const res = await createFocusSegment(this.meetingId, {
              startOffsetMs: offsetMs,
              startClockHm: this.getClockHm(),
              createdBy: '管理员',
            })
            this.focusSegmentId = res.segmentId || res.segmentCode || res.id
            this.activeFocusStartMs = offsetMs
            this.focusSegments.push(res)
            this._sendFocusWs('start_focus', this.focusSegmentId)
          } catch (e) {
            this.errorMsg = e.message || '开始重点失败'
            this.focusActive = false
            this.focusStartTranscriptIdx = -1
          }
        }
      } else {
        this.focusActive = false
        this.focusEndTranscriptIdx = this.transcripts.length
        if (this.meetingId && this.focusSegmentId) {
          const endingSegCode = this.focusSegmentId
          const localEndOffsetMs = this.getFocusOffsetMs()
          // 乐观地本地封闭区间，避免服务端响应前 endOffsetMs 仍为 null 导致后续转录被误标红
          const localIdx = this.focusSegments.findIndex(s => (s.segmentId || s.id) === endingSegCode)
          if (localIdx >= 0) {
            this.focusSegments.splice(localIdx, 1, {
              ...this.focusSegments[localIdx],
              endOffsetMs: localEndOffsetMs,
            })
          }
          this._sendFocusWs('end_focus', endingSegCode)
          try {
            const updated = await endFocusSegment(this.meetingId, endingSegCode, {
              endOffsetMs: localEndOffsetMs,
              endReason: 'manual',
            })
            const idx = this.focusSegments.findIndex(s => (s.segmentId || s.id) === endingSegCode)
            if (idx >= 0) {
              const existing = this.focusSegments[idx]
              const serverEndOffsetMs = updated && updated.endOffsetMs != null ? updated.endOffsetMs : existing.endOffsetMs
              const merged = {
                ...updated,
                startOffsetMs: existing.startOffsetMs != null ? existing.startOffsetMs : updated.startOffsetMs,
                endOffsetMs: serverEndOffsetMs,
              }
              this.focusSegments.splice(idx, 1, merged)
            }
          } catch (e) {
            this.errorMsg = e.message || '结束重点失败'
            if (this.recordOnly) {
              this.focusActive = true
              if (localIdx >= 0) this.focusSegments[localIdx].endOffsetMs = null
              return
            }
          }
          this.focusSegmentId = ''
          this.activeFocusStartMs = 0
        }
      }
    },

    isInFocus(item, idx) {
      if (this.isTranscriptWithinLocalFocus(idx)) {
        return true
      }
      const startMs = item.startMs ?? item.offsetMs ?? 0
      return this.focusSegments.some(seg => {
        const segStart = seg.startOffsetMs || 0
        // 未封闭段仅在本地仍处于重点状态时生效，避免 focus 结束后服务端响应延迟导致误命中
        if (seg.endOffsetMs == null) {
          if (!this.focusActive) return false
          return startMs >= segStart
        }
        return startMs >= segStart && startMs < seg.endOffsetMs
      })
    },

    isTranscriptWithinLocalFocus(idx) {
      const i = Number(idx)
      if (!Number.isFinite(i)) return false
      if (this.focusStartTranscriptIdx < 0) return false
      if (this.focusActive) {
        return i >= this.focusStartTranscriptIdx
      }
      if (this.focusEndTranscriptIdx < 0) return false
      return i >= this.focusStartTranscriptIdx && i < this.focusEndTranscriptIdx
    },

    resolveSpeaker(item, index = 0) {
      const key = String(item.speakerId || item.speaker || item.id || index)
      return this.speakerViewsMap[key] || buildSpeakerView(item.speaker, index)
    },

    transcriptTime(item) {
      if (item.timestamp) return item.timestamp
      const ms = Number(item.startMs ?? item.offsetMs ?? 0)
      return this.formatHms(ms)
    },

    sanitizeDisplayText(value) {
      return String(value || '')
        .replace(/<\/?text[^>]*>/gi, '')
        .replace(/<\/?view[^>]*>/gi, '')
        .replace(/<\/?[^>]+>/g, '')
        .trim()
    },

    async handleEndMeeting() {
      if (this.isLeaving || !this.sessionClockStarted || this.startRecordingPending || this.savePending) return
      uni.showModal({
        title: '确认结束',
        content: '确定要结束当前会议吗？录音将停止并保存。',
        success: async (res) => {
          if (!res.confirm) return
          await this.finalizeMeetingAndLeave()
        },
      })
    },

    async handleUnexpectedDisconnect(message) {
      if (!this.sessionClockStarted || this.isLeaving || this.savePending || this.meetingEnded || this.interruptedNavigating || !this.meetingId) return
      if (this.debugMockMode) {
        this.errorMsg = message || '蓝牙录音卡连接已断开'
        return
      }
      this.interruptedNavigating = true
      this.errorMsg = message || '实时通道已断开'
      uni.navigateTo({
        url: `/pages/meeting/interrupted?id=${encodeURIComponent(this.meetingId)}&title=${encodeURIComponent(this.meetingTitle)}`,
      })
    },

    consumeInterruptAction() {
      let action = null
      try {
        const raw = uni.getStorageSync(INTERRUPT_ACTION_KEY)
        action = raw ? JSON.parse(raw) : null
      } catch (e) {
        action = null
      }
      if (!this.interruptedNavigating || !action || String(action.meetingId) !== String(this.meetingId)) return
      uni.removeStorageSync(INTERRUPT_ACTION_KEY)
      if (action.type === 'resume') {
        this.resumeAfterInterrupt()
      }
      if (action.type === 'end') {
        this.interruptedNavigating = false
        this.handleEndMeeting()
      }
    },

    async resumeAfterInterrupt() {
      this.interruptedNavigating = false
      this.errorMsg = ''
      try {
        // 本页只有蓝牙断开，原 WS 和本地文件仍在，勿重复申请直播会话。
        this.assertRecordingAccount()
        if (!this.bleState.connected) {
          this.errorMsg = '设备未连接，请重新连接录音卡'
        } else if (!this.isRecording) {
          await this.resumeFolioRecordingAfterReconnect()
        }
      } catch (e) {
        this.errorMsg = e.message || '恢复会议失败'
      }
    },

    saveCheckpoint() {
      if (!this.audioFilePath || !this.audioPayloadBytes || !this.recordingStorageKey || this.meetingEnded) return
      this.checkpointAt = Date.now()
      this.pendingElapsedMs = this.getFocusOffsetMs() || this.pendingElapsedMs
      try {
        uni.setStorageSync(this.recordingStorageKey, {
          filePath: this.audioFilePath,
          durationSec: this.pendingDurationSec || this.estimateDurationSec(),
          elapsedMs: this.pendingElapsedMs,
          config: this.audioConfig,
          finalized: this.audioFileFinalized,
          uploaded: this.audioUploaded,
          incomplete: this.incompleteAudio,
          recordOnly: this.recordOnly,
          downgraded: this.downgraded,
          captureConflict: this.captureConflict,
          cloudStreamFinished: this.cloudStreamFinished,
        })
        this.recoverySaved = true
      } catch {
        this.recoverySaved = false
        this.errorMsg = '本机存储空间不足，请勿退出录音页。'
      }
    },

    loadPendingRecording(pending) {
      const suffix = String(this.meetingId).replace(/[^0-9a-z_-]/gi, '')
      const prefix = `${getUserDataPath()}/folio_${suffix}_`
      if (!pending.filePath.startsWith(prefix) || !/^\d+\.(wav|mp3|ogg)$/.test(pending.filePath.slice(prefix.length))) {
        throw new Error('本机录音路径无效，请检查录音卡中的原件')
      }
      this.audioFilePath = pending.filePath
      this.audioFileFinalized = !!pending.finalized
      this.audioUploaded = !!pending.uploaded
      this.audioConfig = pending.config || FOLIO_DEFAULT_AUDIO_CONFIG
      this.incompleteAudio = !!pending.incomplete
      this.cloudStreamFinished = this.cloudStreamFinished || pending.cloudStreamFinished === true
      this.captureConflict = !!pending.captureConflict
      this.downgraded = !!pending.downgraded && !this.recordOnly
      this.recordOnly = this.recordOnly || !!pending.recordOnly
      this.pendingDurationSec = pending.durationSec || 1
      this.pendingElapsedMs = pending.elapsedMs || this.pendingDurationSec * 1000
      this.sessionText = this.formatHms(this.pendingElapsedMs)
      this.savePending = true
      this.recoverySaved = true
      this.restoreFile = !this.audioUploaded
      this.errorMsg = this.audioUploaded ? '录音已上传，请确认结束会议。' : '本机有未提交的录音，请确认后继续保存。'
    },

    async recoverLocalFile() {
      const { stats } = await callFs('stat', { path: this.audioFilePath })
      const pcm = isPcmAudioConfig(this.audioConfig)
      const headerSize = pcm ? buildWavHeader(0, this.audioConfig).byteLength : 0
      this.audioPayloadBytes = stats.size - headerSize
      if (!(this.audioPayloadBytes > 0)) throw new Error('本机录音为空，请检查录音卡中的原件')
      if (pcm) this.pendingDurationSec = this.estimateDurationSec()
      if (this.audioFileFinalized) this.recordedFilePath = this.audioFilePath
      this.restoreFile = false
    },

    async retrySave() {
      if (this.isLeaving || !this.savePending) return
      // 仅补调 end 不会发送音频。任何重新上传（包括本机恢复）都需再次确认。
      const maySendFile = this.cloudRecognition && (!this.cloudRealtime || this.cloudFileFallback)
      if (maySendFile && !this.audioUploaded) {
        const agreed = await confirmCloudRecognition(true)
        if (!agreed) return
      }
      if (this.incompleteAudio) {
        const confirmed = await new Promise((resolve) => uni.showModal({
          title: '仅保存已录部分？',
          content: '录音写入中断，只能提交成功保存的部分。请保留录音卡上的原件。',
          confirmText: '保存部分',
          success: (res) => resolve(res.confirm),
          fail: () => resolve(false),
        }))
        if (!confirmed) return
        this.incompleteAudio = false
      }
      await this.finalizeMeetingAndLeave()
    },

    async finalizeMeetingAndLeave() {
      if (this.isLeaving || this.meetingEnded || this.startRecordingPending) return
      if (this.focusPending) {
        uni.showToast({ title: '正在保存重点，请稍后结束会议', icon: 'none' })
        return
      }
      this.isLeaving = true
      this.savePending = true
      this.errorMsg = ''
      this.stopHeartbeat()
      if (this.statusTimer) clearInterval(this.statusTimer)
      try {
        if (this.restoreFile) await this.recoverLocalFile()
        if (!this.audioUploaded) {
          const filePath = await this.stopRecording()
          if (this.debugMockMode) {
            this.meetingEnded = true
            this.navigateHome()
            return
          }
          if (!filePath || !this.audioPayloadBytes || !this.audioFileFinalized) {
            throw new Error('尚未收到可保存的音频，请重新开始录音')
          }
          this.pendingDurationSec = this.pendingDurationSec || this.estimateDurationSec()
          this.saveCheckpoint()
          if (this.incompleteAudio) throw new Error('录音写入中断，重试可选择保存已录部分')
          this.assertRecordingAccount()
          if (this.cloudRealtime) {
            await this.finishCloudStream()
            this.saveCheckpoint()
          }
          if (this.captureConflict) {
            // 开录后才收到冲突时只写本机，上传前确认原会话已释放。
            await resumeMeeting(this.meetingId, this.recordingId, this.pendingElapsedMs || this.pendingDurationSec * 1000)
            this.assertRecordingAccount()
            this.captureConflict = false
            this.saveCheckpoint()
          }
          // 本地降级需登记整段转写。云端可能已完成且仅丢失了回执，由服务端对比音频摘要。
          if (!this.cloudRealtime && this.downgraded && !this.recordingRegistered) await this.registerRecording()
          if (this.focusActive && this.focusSegmentId) {
            await endFocusSegment(this.meetingId, this.focusSegmentId, {
              endOffsetMs: this.getFocusOffsetMs(),
              endReason: 'meetingEnded',
            }).catch(() => null)
            this.focusActive = false
          }
          this.assertRecordingAccount()
          await uploadRealtimeAudio(this.meetingId, filePath, this.pendingDurationSec, filePath.split('/').pop(), this.recordingId)
          this.audioUploaded = true
          this.saveCheckpoint()
        }
        this.assertRecordingAccount()
        if (!this.cloudRealtime && !this.recordOnly && this.socketTask && this.wsConnected) {
          try { this.socketTask.send({ data: JSON.stringify({ type: 'end' }) }) } catch { /* HTTP 结束兜底 */ }
        }
        await endMeeting(this.meetingId, this.recordingId)
        this.meetingEnded = true
        try { uni.removeStorageSync(this.recordingStorageKey) } catch { /* 已成功保存 */ }
        await callFs('unlink', { filePath: this.audioFilePath }).catch(() => null)
        uni.redirectTo({ url: `/pages/meeting/detail?id=${encodeURIComponent(this.meetingId)}` })
      } catch (e) {
        this.errorMsg = e.message || e.errMsg || '会议保存失败，请保留录音并重试'
        if (!this.audioUploaded && !this.restoreFile && !this.audioPayloadBytes && !this.stopRecordingPending) {
          await this.closeAudioFileHandle()
          if (this.audioFilePath) await callFs('unlink', { filePath: this.audioFilePath }).catch(() => null)
          this.audioFilePath = ''
          this.audioConfig = null
          this.sessionClockStarted = false
          this.capturedMs = 0
          this.savePending = false
          this.audioWriteTask = null
          this.incompleteAudio = false
          this.recordOnly = true
        }
      } finally {
        this.closeSocket()
        this.stopLiveDraftTrimTimer()
        this.clearPendingPartial()
        this.setKeepScreenOn(false)
        backgroundKeepAlive.stop()
        if (this.savePending && this.folioBound) {
          this.unbindFolioEvents()
          await folioBleManager.disconnect().catch(() => null)
        }
        this.isLeaving = false
      }
    },

    closeSocket() {
      this.socketVersion++
      if (this.wsOpenTimer) clearTimeout(this.wsOpenTimer)
      this.wsOpenTimer = null
      if (this.pingTimer) {
        clearInterval(this.pingTimer)
        this.pingTimer = null
      }
      if (this.socketTask) {
        const task = this.socketTask
        this.socketTask = null
        try { task.close() } catch (e) { /* ignore */ }
      }
      if (this.cloudCloseDone) this.cloudCloseDone()
      this.cloudReady = false
      this.cloudFrames = []
      this.cloudFrameBytes = 0
      this.wsConnected = false
      this.audioConfigSent = false
    },

    estimateDurationSec() {
      const audioConfig = this.audioConfig || FOLIO_DEFAULT_AUDIO_CONFIG
      if (this.audioPayloadBytes > 0 && isPcmAudioConfig(audioConfig)) {
        const bytesPerSecond = Number(audioConfig.sampleRate || 16000) *
          Number(audioConfig.channels || 1) *
          (Number(audioConfig.bitsPerSample || 16) / 8)
        if (bytesPerSecond > 0) {
          return Math.max(1, Math.floor(this.audioPayloadBytes / bytesPerSecond))
        }
      }
      const offsetSec = Math.floor(this.getMeetingOffsetMs() / 1000)
      if (offsetSec > 0) return offsetSec
      if (!this.sessionClockStarted || !this.sessionStartTime) return 1
      return Math.max(1, Math.floor((Date.now() - this.sessionStartTime) / 1000))
    },

    pauseSessionClock() {
      if (this.sessionStartTime) this.capturedMs += Math.max(0, Date.now() - this.sessionStartTime)
      this.sessionStartTime = 0
    },

    markSessionStarted() {
      if (!this.sessionStartTime) this.sessionStartTime = Date.now()
      this.startHeartbeat()
      if (this.sessionClockStarted) return
      this.sessionClockStarted = true
      if (!this.meetingStartedAt) {
        this.meetingStartedAt = new Date().toISOString()
      }
      // 录音期间保持屏幕常亮，避免系统自动息屏休眠导致蓝牙断连
      this.setKeepScreenOn(true)
      // 开启后台音频保活，确保切到后台时小程序不被挂起、蓝牙采集持续进行
      backgroundKeepAlive.start()
    },

    setKeepScreenOn(keepScreenOn) {
      try {
        if (typeof uni !== 'undefined' && typeof uni.setKeepScreenOn === 'function') {
          uni.setKeepScreenOn({ keepScreenOn: Boolean(keepScreenOn) })
        }
      } catch (e) {
        /* ignore：部分环境不支持时忽略 */
      }
    },

    cleanup() {
      this.isLeaving = true
      if (this.sessionTimer) clearInterval(this.sessionTimer)
      if (this.statusTimer) clearInterval(this.statusTimer)
      if (this.pingTimer) clearInterval(this.pingTimer)
      this.stopHeartbeat()
      this.stopLiveDraftTrimTimer()
      this.clearPendingPartial()
      // 离开录音页：恢复系统息屏策略，停止后台音频保活
      this.setKeepScreenOn(false)
      backgroundKeepAlive.stop()
      const ownsDevice = this.folioBound
      this.unbindFolioEvents()
      this.closeSocket()
      if (this.isRecording || (this.audioFileFd && !this.audioFileFinalized)) {
        this.stopRecording().then(() => this.saveCheckpoint()).catch(() => {
          this.saveCheckpoint()
          this.closeAudioFileHandle().catch(() => null)
        }).finally(() => {
          if (ownsDevice) folioBleManager.disconnect().catch(() => null)
        })
      } else if (ownsDevice) {
        folioBleManager.disconnect().catch(() => null)
      }
    },

    formatHms(ms) {
      const sec = Math.max(0, Math.floor(ms / 1000))
      const h = String(Math.floor(sec / 3600)).padStart(2, '0')
      const m = String(Math.floor((sec % 3600) / 60)).padStart(2, '0')
      const s = String(sec % 60).padStart(2, '0')
      return `${h}:${m}:${s}`
    },

    updateDebugAudioHint(buffer) {
      this.debugAudioChunkCount += 1
      const audioConfig = this.audioConfig || FOLIO_DEFAULT_AUDIO_CONFIG
      const byteLength = Number((buffer && buffer.byteLength) || 0)
      this.partialText =
        `调试模式：已接收 ${this.debugAudioChunkCount} 个音频包，` +
        `${audioConfig.format}/${audioConfig.sampleRate}Hz/${audioConfig.channels}ch/${audioConfig.bitsPerSample}bit，` +
        `当前包 ${byteLength} 字节`
      this.scrollRealtimeToBottom()
    },
  },
}
</script>

<style scoped>
.realtime-page {
  min-height: 100vh;
  height: 100vh;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  background: linear-gradient(135deg, #E8EDFF 0%, #DFF1FF 50%, #E2FAF2 100%);
  color: #475569;
  position: relative;
}

.bg-orb {
  position: fixed;
  border-radius: 50%;
  filter: blur(60px);
  z-index: 0;
  pointer-events: none;
}
.orb-violet {
  width: 480rpx;
  height: 480rpx;
  background: #c4b5fd;
  top: -120rpx;
  right: -120rpx;
  opacity: 0.55;
}
.orb-cyan {
  width: 560rpx;
  height: 560rpx;
  background: #a5f3fc;
  bottom: -150rpx;
  left: -150rpx;
  opacity: 0.5;
}

.main-area {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 12rpx;
  padding: 12rpx 24rpx;
  padding-bottom: calc(12rpx + env(safe-area-inset-bottom));
  position: relative;
  z-index: 1;
  box-sizing: border-box;
}

.record-only-panel {
  margin: 18rpx 0;
  padding: 26rpx;
  border-radius: 24rpx;
  background: #fff;
  color: #475569;
  font-size: 26rpx;
  line-height: 1.55;
}
.record-only-title { display: block; font-size: 30rpx; font-weight: 600; color: #1e293b; margin-bottom: 6rpx; }
.record-focus { display: flex; justify-content: space-between; padding-top: 16rpx; color: #4338ca; }
.meeting-info-panel.recording-info { max-height: none; background: #fff; }
.recording-info .session-duration { font-size: 60rpx; letter-spacing: 0; }
@media (prefers-reduced-motion: reduce) {
  .realtime-page .wave-active .wave-bar, .realtime-page .rec-ping { animation: none; }
}

.workspace {
  display: flex;
  flex-direction: column;
  gap: 12rpx;
}

/* ── 导航 ── */
.nav-glass {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 8rpx 24rpx 16rpx;
  background: rgba(255, 255, 255, 0.55);
  backdrop-filter: blur(24px);
  -webkit-backdrop-filter: blur(24px);
  border-bottom: 1px solid rgba(255, 255, 255, 0.25);
  position: relative;
  z-index: 2;
  box-sizing: border-box;
}
.nav-left {
  display: flex;
  align-items: center;
  gap: 12rpx;
  min-width: 0;
  flex: 1;
}
.nav-brand-wrap {
  display: flex;
  align-items: center;
  gap: 12rpx;
  min-width: 0;
}
.nav-back-btn {
  width: 64rpx;
  height: 64rpx;
  border-radius: 50%;
  background: rgba(255, 255, 255, 0.82);
  border: 1px solid rgba(255, 255, 255, 0.95);
  box-shadow: 0 8rpx 20rpx rgba(15, 23, 42, 0.06);
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}
.nav-back-arrow {
  font-size: 40rpx;
  font-weight: 700;
  color: #334155;
  line-height: 1;
  margin-top: -4rpx;
}
.nav-logo {
  width: 56rpx;
  height: 56rpx;
  border-radius: 16rpx;
  background: #4F46E5;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}
.nav-logo-icon {
  font-size: 28rpx;
  color: #fff;
}
.nav-brand {
  font-size: 30rpx;
  font-weight: 700;
  color: #0f172a;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.nav-right {
  display: flex;
  align-items: center;
  gap: 12rpx;
  flex-shrink: 0;
}
.nav-settings-btn {
  width: 64rpx;
  height: 64rpx;
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}
.nav-settings-btn .icon-settings {
  width: 36rpx;
  height: 36rpx;
}
.rec-status {
  display: flex;
  align-items: center;
  gap: 12rpx;
  padding: 10rpx 18rpx;
  border-radius: 16rpx;
}
.rec-status-idle {
  max-width: 280rpx;
}
.rec-ping-wrap {
  position: relative;
  width: 16rpx;
  height: 16rpx;
  flex-shrink: 0;
}
.rec-ping {
  position: absolute;
  inset: 0;
  border-radius: 50%;
  background: #34d399;
  opacity: 0.75;
  animation: ping-pulse 1.5s cubic-bezier(0, 0, 0.2, 1) infinite;
}
.rec-dot-emerald,
.rec-dot-amber {
  position: relative;
  width: 16rpx;
  height: 16rpx;
  border-radius: 50%;
  flex-shrink: 0;
}
.rec-dot-emerald { background: #10b981; }
.rec-dot-amber { background: #f59e0b; }
.rec-status-text {
  font-size: 20rpx;
  font-weight: 700;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: #059669;
  white-space: nowrap;
}
.rec-status-text-amber {
  color: #d97706;
  text-transform: none;
  letter-spacing: 0;
  font-size: 18rpx;
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 220rpx;
}
@keyframes ping-pulse {
  75%, 100% { transform: scale(2); opacity: 0; }
}

/* ── 玻璃面板 ── */
.glass-panel {
  background: rgba(255, 255, 255, 0.4);
  backdrop-filter: blur(30px);
  -webkit-backdrop-filter: blur(30px);
  border: 1px solid rgba(255, 255, 255, 0.4);
  box-shadow: 0 8px 32px rgba(31, 38, 135, 0.07);
  border-radius: 24rpx;
}
.glass-card {
  background: rgba(255, 255, 255, 0.3);
  backdrop-filter: blur(12px);
  -webkit-backdrop-filter: blur(12px);
  border: 1px solid rgba(255, 255, 255, 0.3);
  border-radius: 16rpx;
}

/* ── 矢量图标（内联 SVG，data-uri）── */
.svg-icon {
  display: inline-block;
  background-repeat: no-repeat;
  background-position: center;
  background-size: contain;
  flex-shrink: 0;
}
.icon-flag {
  background-image: url("data:image/svg+xml;base64,PHN2ZyB4bWxucz0naHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmcnIHZpZXdCb3g9JzAgMCAyNCAyNCcgZmlsbD0nI2ZmZmZmZic+PHBhdGggZD0nTTE0LjQgNkwxNCA0SDV2MTdoMnYtN2g1LjZsLjQgMmg3VjZ6Jy8+PC9zdmc+");
}
.icon-radio {
  background-image: url("data:image/svg+xml;base64,PHN2ZyB4bWxucz0naHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmcnIHZpZXdCb3g9JzAgMCAyNCAyNCcgZmlsbD0nI2ZmZmZmZicgZmlsbC1ydWxlPSdldmVub2RkJz48cGF0aCBkPSdNMTIgMmExMCAxMCAwIDEgMCAwIDIwIDEwIDEwIDAgMCAwIDAtMjB6bTAgMThhOCA4IDAgMSAxIDAtMTYgOCA4IDAgMCAxIDAgMTZ6Jy8+PGNpcmNsZSBjeD0nMTInIGN5PScxMicgcj0nNScvPjwvc3ZnPg==");
}
.icon-stop {
  background-image: url("data:image/svg+xml;base64,PHN2ZyB4bWxucz0naHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmcnIHZpZXdCb3g9JzAgMCAyNCAyNCcgZmlsbD0nI2ZmZmZmZicgZmlsbC1ydWxlPSdldmVub2RkJz48cGF0aCBkPSdNMTIgMmExMCAxMCAwIDEgMCAwIDIwIDEwIDEwIDAgMCAwIDAtMjB6TTkgOWg2djZIOXonLz48L3N2Zz4=");
}
.icon-flag-red {
  background-image: url("data:image/svg+xml;base64,PHN2ZyB4bWxucz0naHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmcnIHZpZXdCb3g9JzAgMCAyNCAyNCcgZmlsbD0nIzk5MWIxYic+PHBhdGggZD0nTTE0LjQgNkwxNCA0SDV2MTdoMnYtN2g1LjZsLjQgMmg3VjZ6Jy8+PC9zdmc+");
}
.icon-radio-red {
  background-image: url("data:image/svg+xml;base64,PHN2ZyB4bWxucz0naHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmcnIHZpZXdCb3g9JzAgMCAyNCAyNCcgZmlsbD0nIzk5MWIxYicgZmlsbC1ydWxlPSdldmVub2RkJz48cGF0aCBkPSdNMTIgMmExMCAxMCAwIDEgMCAwIDIwIDEwIDEwIDAgMCAwIDAtMjB6bTAgMThhOCA4IDAgMSAxIDAtMTYgOCA4IDAgMCAxIDAgMTZ6Jy8+PGNpcmNsZSBjeD0nMTInIGN5PScxMicgcj0nNScvPjwvc3ZnPg==");
}
.icon-settings {
  background-image: url("data:image/svg+xml;base64,PHN2ZyB4bWxucz0naHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmcnIHZpZXdCb3g9JzAgMCAyNCAyNCcgZmlsbD0nIzMzNDE1NScgZmlsbC1ydWxlPSdldmVub2RkJz48cGF0aCBkPSdNMTkuNCAxM2E3LjggNy44IDAgMCAwIDAtMmwyLTEuNi0yLTMuNC0yLjQgMWE3LjYgNy42IDAgMCAwLTEuNy0xbC0uNC0yLjZoLTMuOGwtLjQgMi42YTcuNiA3LjYgMCAwIDAtMS43IDFsLTIuNC0xLTIgMy40IDIgMS42YTcuOCA3LjggMCAwIDAgMCAybC0yIDEuNiAyIDMuNCAyLjQtMWE3LjYgNy42IDAgMCAwIDEuNyAxbC40IDIuNmgzLjhsLjQtMi42YTcuNiA3LjYgMCAwIDAgMS43LTFsMi40IDEgMi0zLjR6TTEyIDE1YTMgMyAwIDEgMSAwLTYgMyAzIDAgMCAxIDAgNnonLz48L3N2Zz4=");
}
.meeting-info-svg {
  width: 26rpx;
  height: 26rpx;
  background-image: url("data:image/svg+xml;base64,PHN2ZyB4bWxucz0naHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmcnIHZpZXdCb3g9JzAgMCAyNCAyNCcgZmlsbD0nIzk0YTNiOCc+PHBhdGggZD0nTTEyIDJhMTAgMTAgMCAxIDAgMCAyMCAxMCAxMCAwIDAgMCAwLTIwem0xIDE1aC0ydi02aDJ6bTAtOGgtMlY3aDJ6Jy8+PC9zdmc+");
}
.file-info-svg {
  width: 24rpx;
  height: 24rpx;
  background-image: url("data:image/svg+xml;base64,PHN2ZyB4bWxucz0naHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmcnIHZpZXdCb3g9JzAgMCAyNCAyNCcgZmlsbD0nIzk0YTNiOCcgZmlsbC1ydWxlPSdldmVub2RkJz48cGF0aCBkPSdNNiAyaDhsNCA0djE2SDZWMnptNyAxLjVWN2gzLjVMMTMgMy41ek04IDEyaDh2MS41SDh6bTAgM2g4djEuNUg4em0wIDNoNXYxLjVIOHonLz48L3N2Zz4=");
}
.nav-logo-svg {
  width: 34rpx;
  height: 34rpx;
  background-image: url("data:image/svg+xml;base64,PHN2ZyB4bWxucz0naHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmcnIHZpZXdCb3g9JzAgMCAyNCAyNCcgZmlsbD0nI2ZmZmZmZic+PHJlY3QgeD0nMycgeT0nOScgd2lkdGg9JzIuNicgaGVpZ2h0PSc2JyByeD0nMS4zJy8+PHJlY3QgeD0nOCcgeT0nNScgd2lkdGg9JzIuNicgaGVpZ2h0PScxNCcgcng9JzEuMycvPjxyZWN0IHg9JzEzLjQnIHk9JzcnIHdpZHRoPScyLjYnIGhlaWdodD0nMTAnIHJ4PScxLjMnLz48cmVjdCB4PScxOC40JyB5PScxMCcgd2lkdGg9JzIuNicgaGVpZ2h0PSc0JyByeD0nMS4zJy8+PC9zdmc+");
}

/* ── 控制条 ── */
.control-bar {
  display: flex;
  flex-direction: column;
  gap: 16rpx;
  padding: 20rpx 24rpx;
  border-radius: 24rpx;
  border: 1px solid rgba(255, 255, 255, 0.45);
  background: rgba(255, 255, 255, 0.55);
  backdrop-filter: blur(24px);
  -webkit-backdrop-filter: blur(24px);
  flex-shrink: 0;
}
.control-bar-left { min-width: 0; }
.meeting-title {
  font-size: 34rpx;
  font-weight: 700;
  color: #0f172a;
  display: block;
  line-height: 1.25;
}
.secondary-text {
  display: block;
  margin-top: 6rpx;
  font-size: 24rpx;
  color: #64748b;
}
.control-bar-actions {
  display: flex;
  flex-direction: row;
  gap: 12rpx;
}
.ctrl-btn {
  flex: 1;
  height: 72rpx;
  border-radius: 16rpx;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8rpx;
  border: none;
  padding: 0 12rpx;
  line-height: 1;
}
.ctrl-btn::after { display: none; }
.ctrl-btn-svg { width: 28rpx; height: 28rpx; }
.ctrl-btn-text { font-size: 24rpx; font-weight: 700; color: inherit; }
.btn-primary {
  background: #4F46E5;
  color: #fff;
  box-shadow: 0 8rpx 24rpx rgba(79, 70, 229, 0.2);
}
.btn-danger {
  background: linear-gradient(135deg, #EF4444 0%, #DC2626 100%);
  color: #fff;
}
.btn-authority {
  background: #EF4444;
  color: #fff;
  background-image: linear-gradient(135deg, rgba(255,255,255,0.15) 0%, rgba(255,255,255,0) 100%);
}
.ctrl-btn[disabled] {
  opacity: 0.55;
}

.error-bar {
  background: rgba(254, 242, 242, 0.9);
  border-radius: 16rpx;
  padding: 14rpx 20rpx;
  border: 1px solid rgba(239, 68, 68, 0.15);
}
.error-text { font-size: 24rpx; color: #ef4444; }

/* ── 快捷操作 ── */
.quick-action {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 12rpx;
}
.quick-btn {
  width: 100%;
  height: 88rpx;
  border-radius: 20rpx;
  display: flex;
  align-items: center;
  justify-content: center;
  border: none;
  padding: 0;
  line-height: 1;
}
.quick-btn::after { display: none; }
.quick-btn-connect {
  background: linear-gradient(120deg, #4F46E5 0%, #6366F1 100%);
  box-shadow: 0 12rpx 32rpx rgba(79, 70, 229, 0.25);
}
.quick-btn-start {
  background: linear-gradient(120deg, #059669 0%, #0ea5e9 100%);
  box-shadow: 0 12rpx 32rpx rgba(16, 185, 129, 0.25);
}
.quick-btn-disabled { opacity: 0.55; }
.quick-btn-text-primary {
  font-size: 28rpx;
  font-weight: 700;
  color: #ffffff;
}
.quick-tip {
  font-size: 22rpx;
  color: #64748b;
}

/* ── 会议信息 ── */
.meeting-info-panel {
  padding: 14rpx 20rpx;
  flex-shrink: 0;
  max-height: 28vh;
  box-sizing: border-box;
}
.meeting-info-head {
  display: flex;
  align-items: center;
  gap: 8rpx;
  margin-bottom: 8rpx;
}
.meeting-info-icon {
  font-size: 24rpx;
  color: #94a3b8;
}
.meeting-info-label {
  font-size: 22rpx;
  font-weight: 700;
  letter-spacing: 0.12em;
  text-transform: uppercase;
  color: #94a3b8;
}
.session-duration {
  display: block;
  text-align: center;
  font-size: 40rpx;
  font-weight: 500;
  font-family: monospace;
  letter-spacing: -2rpx;
  color: #4F46E5;
  line-height: 1;
}
.wave-container {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 6rpx;
  height: 32rpx;
  margin-top: 6rpx;
}
.wave-bar {
  width: 4rpx;
  border-radius: 8rpx;
  background: #4F46E5;
  height: 16rpx;
  opacity: 0.5;
}
.wave-active .wave-bar {
  animation: pulse-height 1.5s ease-in-out infinite;
}
@keyframes pulse-height {
  0%, 100% { height: 16rpx; opacity: 0.5; }
  50% { height: 32rpx; opacity: 1; }
}
.info-cards-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12rpx;
  margin-top: 12rpx;
  padding-top: 12rpx;
  border-top: 1px solid rgba(255, 255, 255, 0.2);
}
.info-card {
  display: flex;
  flex-direction: column;
  padding: 14rpx 16rpx;
  min-height: 0;
}
.file-info-row {
  display: flex;
  align-items: center;
  gap: 10rpx;
  margin-top: 4rpx;
}
.file-info-row .info-card-value { margin: 0; }
.info-card-label {
  font-size: 20rpx;
  font-weight: 600;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: #64748b;
  margin-bottom: 8rpx;
}
.info-card-value {
  font-size: 24rpx;
  font-weight: 700;
  color: #334155;
  line-height: 1.35;
}
.info-card-value-primary {
  color: #4F46E5;
  font-size: 22rpx;
}
.info-card-muted {
  color: #94a3b8;
  font-weight: 500;
  font-size: 22rpx;
}
.info-card-mono {
  font-family: monospace;
  font-size: 20rpx;
  font-weight: 500;
  color: #64748b;
  word-break: break-all;
}
.participants-list {
  display: flex;
  flex-direction: column;
  gap: 10rpx;
}
.participant-item {
  display: flex;
  align-items: center;
  gap: 10rpx;
}
.speaker-avatar-sm {
  width: 48rpx;
  height: 48rpx;
  border-radius: 12rpx;
}
.participant-name {
  font-size: 22rpx;
  font-weight: 500;
  color: #334155;
}
.security-row {
  display: flex;
  align-items: center;
  gap: 8rpx;
  margin-top: 2rpx;
}
.security-dot {
  width: 12rpx;
  height: 12rpx;
  border-radius: 50%;
  background: #10b981;
}

/* ── 转录区：卡片区 50vh 重点显示 + 实时流 20vh ── */
.offline-panel {
  height: 40vh;
  flex-shrink: 0;
  min-height: 0;
  padding: 12rpx;
  display: flex;
  flex-direction: column;
  box-sizing: border-box;
  overflow: hidden;
}
.realtime-panel {
  height: 20vh;
  flex-shrink: 0;
  min-height: 0;
  padding: 12rpx;
  display: flex;
  flex-direction: column;
  box-sizing: border-box;
  overflow: hidden;
}
.realtime-flow-text {
  line-height: 1.6;
  word-break: break-word;
  white-space: normal;
}
.focus-active-outline {
  box-shadow: 0 0 0 2px rgba(239, 68, 68, 0.16) inset;
}
.stream-wrap {
  flex: 1;
  min-height: 0;
  height: 0;
  overflow: hidden;
}
.offline-stream-wrap {
  min-height: 200rpx;
}
.realtime-stream-wrap {
  min-height: 160rpx;
}
.offline-stream,
.realtime-stream {
  width: 100%;
  height: 100%;
  box-sizing: border-box;
}
.realtime-stream {
  background: rgba(191, 219, 254, 0.32);
  border-radius: 16rpx;
  padding: 20rpx 28rpx 24rpx;
}
.realtime-bubble-item .transcript-bubble {
  margin-right: 24rpx;
}
.transcript-live {
  margin-bottom: 0;
}
.realtime-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 4rpx 8rpx;
  flex-shrink: 0;
}
.realtime-title {
  font-size: 28rpx;
  font-weight: 700;
  color: #334155;
}
.latency-badge {
  display: flex;
  align-items: center;
  gap: 8rpx;
}
.latency-dot {
  width: 12rpx;
  height: 12rpx;
  border-radius: 50%;
  background: #10b981;
}
.latency-text {
  font-size: 22rpx;
  font-weight: 600;
  color: #059669;
}

/* ── 转录条目 ── */
.transcript-item {
  flex-shrink: 0;
  margin-bottom: 16rpx;
}
.transcript-row {
  display: flex;
  gap: 16rpx;
  align-items: flex-start;
}
.transcript-speaker-meta {
  display: flex;
  align-items: center;
  gap: 8rpx;
  flex-shrink: 0;
  padding-top: 4rpx;
  white-space: nowrap;
}
.speaker-avatar {
  width: 56rpx;
  height: 56rpx;
  border-radius: 16rpx;
  display: flex;
  align-items: center;
  justify-content: center;
  backdrop-filter: blur(16px);
  -webkit-backdrop-filter: blur(16px);
  border: 1px solid rgba(255, 255, 255, 0.45);
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.06);
}
.speaker-avatar-text {
  font-size: 22rpx;
  font-weight: 700;
}
.avatar-indigo { background: rgba(238, 237, 254, 0.65); }
.avatar-amber { background: rgba(250, 238, 218, 0.65); }
.avatar-emerald { background: rgba(225, 243, 238, 0.65); }
.avatar-rose { background: rgba(251, 234, 240, 0.65); }
.text-indigo { color: #6366f1; }
.text-amber { color: #d97706; }
.text-emerald { color: #059669; }
.text-rose { color: #f43f5e; }
.transcript-time {
  font-size: 22rpx;
  font-family: monospace;
  font-weight: 700;
  color: #94a3b8;
}
.transcript-time-focus { color: #4F46E5; }
.transcript-body { flex: 1; min-width: 0; }
.transcript-bubble {
  padding: 22rpx 28rpx;
  border-radius: 32rpx;
  background: rgba(255, 255, 255, 0.16);
  border: 1px solid rgba(255, 255, 255, 0.3);
  box-shadow: 0 8px 18px rgba(15, 23, 42, 0.035);
}
.transcript-text {
  font-size: 28rpx;
  line-height: 1.65;
  color: #334155;
}
.transcript-bubble-reveal {
  animation: bubble-soft-reveal 0.72s cubic-bezier(0.16, 1, 0.3, 1) both;
}
.transcript-text-reveal {
  animation: text-fade-in 0.9s ease-out 0.18s both;
}
@keyframes text-fade-in {
  from { opacity: 0; transform: translateY(8px); }
  to { opacity: 1; transform: translateY(0); }
}
@keyframes bubble-soft-reveal {
  from {
    opacity: 0;
    transform: translateY(10px) scale(0.985);
  }
  to {
    opacity: 1;
    transform: translateY(0) scale(1);
  }
}
.focus-segment-row .transcript-bubble,
.focus-segment-row .transcribing-indicator {
  border-color: rgba(239, 68, 68, 0.32) !important;
  background: rgba(239, 68, 68, 0.06) !important;
}
.offline-empty {
  padding: 32rpx 16rpx;
  text-align: center;
}
.offline-empty-text {
  font-size: 24rpx;
  color: #94a3b8;
}

.transcribing-indicator {
  display: flex;
  flex-direction: row;
  flex-wrap: nowrap;
  align-items: flex-end;
  align-self: stretch;
  gap: 12rpx;
  width: 100%;
  max-width: 100%;
  min-height: 68rpx;
  padding: 14rpx 24rpx;
  border-radius: 24rpx;
  background: rgba(99, 102, 241, 0.08);
  border: 1px solid rgba(99, 102, 241, 0.14);
  box-shadow: 0 8px 22px rgba(79, 70, 229, 0.08);
  box-sizing: border-box;
}
.transcribing-live-text {
  flex: 1;
  min-width: 0;
  color: #334155;
  font-size: 28rpx;
  line-height: 1.6;
  word-break: break-word;
  white-space: normal;
}
.transcribing-wave-row {
  display: flex;
  align-items: center;
  gap: 12rpx;
  flex-shrink: 0;
  padding-bottom: 6rpx;
}
.transcribing-label {
  font-size: 24rpx;
  font-weight: 700;
  color: #6366f1;
  letter-spacing: 0.02em;
}
.transcribing-wave {
  display: flex;
  align-items: center;
  gap: 4rpx;
  flex-shrink: 0;
}
.transcribing-wave-bar {
  width: 6rpx;
  height: 12rpx;
  border-radius: 999px;
  background: #6366f1;
  animation: transcribing-wave-anim 1.2s ease-in-out infinite;
}
@keyframes transcribing-wave-anim {
  0%, 100% { height: 12rpx; opacity: 0.4; }
  50% { height: 28rpx; opacity: 1; }
}

/* ── 重点边界 ── */
.focus-boundary {
  display: flex;
  align-items: center;
  gap: 16rpx;
  padding: 16rpx 20rpx;
  margin-bottom: 16rpx;
  border-radius: 24rpx;
  border: 1px solid rgba(239, 68, 68, 0.22);
  background: rgba(255, 255, 255, 0.45);
  backdrop-filter: blur(14px);
  -webkit-backdrop-filter: blur(14px);
}
.focus-boundary-badge {
  display: inline-flex;
  align-items: center;
  gap: 6rpx;
  padding: 8rpx 14rpx;
  border-radius: 12rpx;
  background: rgba(239, 68, 68, 0.12);
  border: 1px solid rgba(239, 68, 68, 0.18);
  flex-shrink: 0;
}
.focus-boundary-svg { width: 24rpx; height: 24rpx; }
.focus-boundary-label {
  font-size: 18rpx;
  font-weight: 800;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: #991b1b;
}
.focus-boundary-body {
  flex: 1;
  min-width: 0;
}
.focus-boundary-detail {
  display: block;
  font-size: 24rpx;
  font-weight: 600;
  color: #334155;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.focus-boundary-note {
  display: block;
  font-size: 22rpx;
  color: #94a3b8;
  margin-top: 4rpx;
}
.focus-boundary-time {
  font-size: 22rpx;
  font-family: monospace;
  color: #94a3b8;
  flex-shrink: 0;
}

/* ── 关键词 ── */
.keywords-section {
  padding: 16rpx 20rpx;
  flex-shrink: 0;
  max-height: 160rpx;
  box-sizing: border-box;
}
.keywords-label {
  font-size: 22rpx;
  color: #94a3b8;
  font-weight: 600;
  display: block;
  margin-bottom: 12rpx;
}
.keywords-wrap { display: flex; flex-wrap: wrap; gap: 12rpx; }
.keyword-chip {
  background: rgba(99, 102, 241, 0.08);
  border-radius: 999rpx;
  padding: 8rpx 20rpx;
}
.keyword-text { font-size: 22rpx; color: #6366f1; font-weight: 600; }
</style>
