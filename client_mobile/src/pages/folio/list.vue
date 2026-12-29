<template>
  <view class="page-root">
    <view class="glow glow-a"></view>
    <view class="glow glow-b"></view>

    <view class="header enter" :style="navBarStyle">
      <view class="header-back" @tap="goBack">
        <text class="header-back-text">‹</text>
      </view>
      <text class="header-title">本地录音</text>
      <view
        class="header-refresh"
        :style="navRightStyle"
        :class="{ 'header-refresh-busy': loading }"
        @tap="refresh"
      >
        <text class="header-refresh-text">刷新</text>
      </view>
    </view>

    <view class="device-banner enter d2" v-if="bleState.connected">
      <view class="device-banner-title">{{ bleState.deviceName || '蓝牙录音卡' }}</view>
      <view class="device-banner-sub">
        <text v-if="totalCount">共 {{ totalCount }} 个录音</text>
        <text v-else>暂无本地录音</text>
        <text v-if="bleState.batteryPercent"> · 电量 {{ bleState.batteryPercent }}%</text>
        <text v-if="freeMemoryText"> · 剩余 {{ freeMemoryText }}</text>
      </view>
    </view>

    <view class="device-banner device-banner-warn enter d2" v-else>
      <view class="device-banner-title">蓝牙录音卡未连接</view>
      <view class="device-banner-sub">请先在“我的 › 蓝牙设备”完成配对，再查看本地录音列表</view>
    </view>

    <view class="device-banner device-banner-warn enter d3" v-if="duplicateNameHint">
      <view class="device-banner-title">发现同名录音</view>
      <view class="device-banner-sub">{{ duplicateNameHint }}</view>
    </view>

    <view class="sync-progress enter d3" v-if="syncingTask">
      <view class="sync-progress-head">
        <text class="sync-progress-title">正在同步：{{ syncingTask.displayName || syncingTask.fileName }}</text>
        <text class="sync-progress-stage">{{ syncingTask.stageText }}</text>
      </view>
      <view class="sync-progress-bar">
        <view class="sync-progress-fill" :style="{ width: syncingTask.percent + '%' }"></view>
      </view>
      <view class="sync-progress-foot">
        <text class="sync-progress-foot-text">{{ formatBytes(syncingTask.received) }} / {{ formatBytes(syncingTask.total) }}</text>
        <text class="sync-progress-cancel" @tap="cancelSyncing">取消</text>
      </view>
    </view>

    <scroll-view scroll-y class="scroll-area" @scrolltolower="noop">
      <view class="content">
        <view v-if="loading && !files.length" class="empty-state enter d3">
          <text class="empty-title">正在读取本地录音列表…</text>
          <text class="empty-sub">请保持手机与蓝牙录音卡距离较近</text>
        </view>

        <view v-else-if="!files.length" class="empty-state enter d3">
          <text class="empty-title">暂无本地录音</text>
          <text class="empty-sub">在蓝牙录音卡上录制后，下拉“刷新”即可查看</text>
        </view>

        <view v-else class="file-list">
          <view class="file-card glass enter d4" v-for="item in files" :key="item.fileKey">
            <view class="file-main">
              <view class="file-icon">
                <view class="file-icon-inner"></view>
              </view>
              <view class="file-meta">
                <text class="file-name">{{ item.displayName }}</text>
                <view class="file-sub">
                  <text class="file-sub-text">{{ formatBytes(item.fileSize) }}</text>
                  <text v-if="item.recordTimeText" class="file-sub-text"> · {{ item.recordTimeText }}</text>
                </view>
                <view class="file-status" :class="statusClass(item)">
                  <text class="file-status-text">{{ statusText(item) }}</text>
                </view>
              </view>
            </view>
            <view class="file-actions">
              <view
                class="file-btn file-btn-danger"
                :class="{ 'file-btn-disabled': !bleState.connected || isSyncing(item) || deletingFileKey }"
                @tap="deleteFile(item)"
              >
                <text class="file-btn-text-danger">{{ deletingFileKey === item.fileKey ? '删除中…' : '删除' }}</text>
              </view>
              <view v-if="isTranscribed(item)" class="file-btn file-btn-ghost" @tap="goDetail(item)">
                <text class="file-btn-text-ghost">查看详情</text>
              </view>
              <view
                v-else-if="isSyncing(item)"
                class="file-btn file-btn-busy file-btn-disabled"
              >
                <text class="file-btn-text-busy">同步中…</text>
              </view>
              <view
                v-else
                class="file-btn file-btn-primary"
                :class="{ 'file-btn-disabled': !bleState.connected || syncingTask }"
                @tap="startSync(item)"
              >
                <text class="file-btn-text-primary">去同步转录</text>
              </view>
            </view>
          </view>
        </view>
      </view>
    </scroll-view>
  </view>
</template>

<script>
import folioBleManager from '@/utils/folioBleManager'
import {
  FOLIO_DEFAULT_AUDIO_CONFIG,
  detectAudioConfigFromChunk,
  mergeArrayBuffers,
} from '@/utils/folioProtocol'
import {
  buildFolioDisplayName,
  buildFolioFileKey,
  collectDuplicateFolioFileNames,
  describeDuplicateFolioFile,
  findMatchingFolioRecord,
  parseFolioRecordTime,
} from '@/utils/folioFileIdentity'
import folioOfflineStore, { FolioRecordStatus } from '@/utils/folioOfflineStore'
import { confirmCloudRecognition, recognitionDefaults, recognitionPayload } from '@/utils/recognition'
import { getRecognitionOptions, createMeeting, ensureOffline, startProcessing, updateMeeting, uploadAudio } from '@/api/meeting'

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
      navPaddingTopPx: 44,
      navContentHeightPx: 44,
      navRightOffsetPx: 0,
      bleState: folioBleManager.getState(),
      totalCount: 0,
      files: [],
      remoteRecords: [],
      loading: false,
      syncingTask: null,
      deletingFileKey: '',
      bleStateHandler: null,
      cancelRequested: false,
      abortSignal: null,
    }
  },
  computed: {
    navBarStyle() {
      return `padding-top: ${this.navPaddingTopPx}px; min-height: ${this.navContentHeightPx}px;`
    },
    navRightStyle() {
      return this.navRightOffsetPx > 0 ? `margin-right: ${this.navRightOffsetPx}px;` : ''
    },
    freeMemoryText() {
      const free = Number(this.bleState.freeMemoryBytes || 0)
      if (!free) return ''
      return this.formatBytes(free)
    },
    duplicateFileNames() {
      return collectDuplicateFolioFileNames(this.files)
    },
    duplicateNameHint() {
      if (!this.duplicateFileNames.size) return ''
      const sample = this.files.find((item) => this.duplicateFileNames.has(item.fileName))
      return describeDuplicateFolioFile(sample && sample.fileName)
    },
  },
  onLoad() {
    this.setupNavMetrics()
    this.bleStateHandler = (state) => { this.bleState = { ...state } }
    folioBleManager.on('stateChange', this.bleStateHandler)
  },
  onShow() {
    this.refresh()
  },
  onUnload() {
    if (this.bleStateHandler) {
      folioBleManager.off('stateChange', this.bleStateHandler)
      this.bleStateHandler = null
    }
  },
  methods: {
    noop() {},
    goBack() { uni.navigateBack() },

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
    },

    async refresh() {
      if (this.loading || this.syncingTask) return
      this.loading = true
      try {
        if (!this.bleState.connected) {
          this.files = []
          this.totalCount = 0
          uni.showToast({ title: '蓝牙录音卡未连接', icon: 'none' })
          return
        }
        const [remote, ble] = await Promise.all([
          folioOfflineStore.listRecords(this.bleState.deviceId).catch(() => []),
          folioBleManager.fetchFileList().catch((error) => {
            throw new Error(error && error.message ? error.message : '读取本地录音列表失败')
          }),
        ])
        this.remoteRecords = Array.isArray(remote) ? remote : []
        this.totalCount = ble.total || 0
        const sortedItems = (ble.items || []).slice().sort((a, b) => {
          const nameCmp = String(b.fileName || '').localeCompare(String(a.fileName || ''))
          if (nameCmp !== 0) return nameCmp
          return (Number(b.fileIndex) || 0) - (Number(a.fileIndex) || 0)
        })
        this.files = sortedItems.map((item, index) => this.mergeFileWithRecord(item, index))
      } catch (error) {
        uni.showToast({ title: error && error.message ? error.message : '读取失败', icon: 'none' })
      } finally {
        this.loading = false
      }
    },

    findRemoteRecord(item) {
      return findMatchingFolioRecord(this.remoteRecords, item)
    },

    mergeFileWithRecord(bleItem, fallbackIndex = 0) {
      const fileIndex = Number.isFinite(Number(bleItem.fileIndex)) ? Number(bleItem.fileIndex) : fallbackIndex
      const item = {
        fileName: bleItem.fileName,
        fileNameHex: bleItem.fileNameHex || '',
        fileSize: bleItem.fileSize,
        fileIndex,
        fileKey: buildFolioFileKey({
          fileName: bleItem.fileName,
          fileSize: bleItem.fileSize,
          fileIndex,
        }),
        recordTimeText: parseFolioRecordTime(bleItem.fileName),
      }
      const record = this.findRemoteRecord(item)
      return {
        ...item,
        displayName: (record && record.meetingTitle) ? record.meetingTitle : buildFolioDisplayName(bleItem.fileName),
        record,
      }
    },

    updateLocalFile(target, patchRecord) {
      const fileKey = target && target.fileKey
      const idx = fileKey
        ? this.files.findIndex((item) => item.fileKey === fileKey)
        : this.files.findIndex((item) => item.fileName === (target && target.fileName) && Number(item.fileSize) === Number(target && target.fileSize))
      if (idx < 0) return
      const next = { ...this.files[idx] }
      next.record = { ...(next.record || {}), ...patchRecord }
      this.files.splice(idx, 1, next)
      const matched = this.findRemoteRecord(next)
      if (matched && matched.id) {
        const remoteIdx = this.remoteRecords.findIndex((row) => row && row.id === matched.id)
        if (remoteIdx >= 0) {
          this.remoteRecords.splice(remoteIdx, 1, { ...this.remoteRecords[remoteIdx], ...patchRecord })
          return
        }
      }
      if (patchRecord && patchRecord.id) {
        this.remoteRecords.push(patchRecord)
      }
    },

    isTranscribed(item) {
      return item && item.record && item.record.status === FolioRecordStatus.TRANSCRIBED && item.record.meetingId
    },

    isSyncing(item) {
      return !!(this.syncingTask && item && this.syncingTask.fileKey === item.fileKey)
    },

    statusClass(item) {
      if (this.isTranscribed(item)) return 'status-ok'
      if (this.isSyncing(item)) return 'status-busy'
      if (item.record && item.record.status === FolioRecordStatus.FAILED) return 'status-fail'
      return 'status-idle'
    },

    statusText(item) {
      if (this.isTranscribed(item)) return '已转录'
      if (this.isSyncing(item)) return '同步中'
      if (item.record && item.record.status === FolioRecordStatus.FAILED) return `同步失败：${item.record.errorMessage || '未知错误'}`
      return '待同步'
    },

    goDetail(item) {
      const meetingId = item && item.record && item.record.meetingId
      if (!meetingId) {
        uni.showToast({ title: '会议不存在', icon: 'none' })
        return
      }
      uni.navigateTo({ url: `/pages/meeting/detail?id=${meetingId}` })
    },

    deleteFile(item) {
      if (!item || !item.fileName) return
      if (!this.bleState.connected) {
        uni.showToast({ title: '请先连接蓝牙录音卡', icon: 'none' })
        return
      }
      if (this.isSyncing(item)) {
        uni.showToast({ title: '该录音正在同步，请稍候', icon: 'none' })
        return
      }
      if (this.deletingFileKey) {
        uni.showToast({ title: '正在删除其他文件，请稍候', icon: 'none' })
        return
      }
      uni.showModal({
        title: '确认删除',
        content: `确定从蓝牙录音卡删除「${item.displayName}」吗？删除后设备上的该录音将无法恢复。`,
        confirmColor: '#dc2626',
        success: async (res) => {
          if (!res.confirm) return
          this.deletingFileKey = item.fileKey
          try {
            await folioBleManager.deleteFile(item.fileName, { fileNameHex: item.fileNameHex })
            if (item.record && item.record.id) {
              await folioOfflineStore.removeRecord(item.record).catch(() => null)
            }
            const idx = this.files.findIndex((row) => row.fileKey === item.fileKey)
            if (idx >= 0) this.files.splice(idx, 1)
            this.remoteRecords = this.remoteRecords.filter((row) => {
              if (!row) return false
              return !(row.fileName === item.fileName && Number(row.fileSize) === Number(item.fileSize)
                && (row.fileIndex == null || Number(row.fileIndex) === Number(item.fileIndex)))
            })
            this.totalCount = Math.max(0, this.totalCount - 1)
            uni.showToast({ title: '已删除', icon: 'success' })
          } catch (error) {
            uni.showToast({ title: error && error.message ? error.message : '删除失败', icon: 'none' })
          } finally {
            this.deletingFileKey = ''
          }
        },
      })
    },

    cancelSyncing() {
      if (!this.syncingTask) return
      this.cancelRequested = true
      if (this.abortSignal) this.abortSignal.aborted = true
      folioBleManager.stopFileTransfer().catch(() => null)
    },

    formatBytes(bytes) {
      const value = Number(bytes || 0)
      if (!value) return '0 KB'
      if (value < 1024) return `${value} B`
      if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`
      if (value < 1024 * 1024 * 1024) return `${(value / (1024 * 1024)).toFixed(2)} MB`
      return `${(value / (1024 * 1024 * 1024)).toFixed(2)} GB`
    },

    async saveChunksToTempFile(fileName, chunks) {
      const dir = getUserDataPath()
      if (!dir) throw new Error('当前环境不支持本地文件保存')
      const merged = mergeArrayBuffers(chunks)
      const audioConfig = detectAudioConfigFromChunk(merged) || FOLIO_DEFAULT_AUDIO_CONFIG
      const ext = String(audioConfig.ext || 'wav').toLowerCase()
      const safeName = String(fileName || 'folio').replace(/[^0-9a-z_-]/gi, '_')
      const filePath = `${dir}/folio_${safeName}_${Date.now()}.${ext}`
      await callFs('writeFile', {
        filePath,
        data: merged,
        encoding: 'binary',
      })
      return { filePath, audioConfig }
    },

    async chooseRecognition() {
      const options = await getRecognitionOptions().catch(() => ({}))
      const choice = { ...recognitionDefaults(options, false), recognitionEngine: 'local' }
      if (choice.volcengineAvailable) {
        const engine = await new Promise((resolve) => uni.showActionSheet({
          itemList: ['本地转写', '火山引擎转写'],
          success: (res) => resolve(res.tapIndex),
          fail: () => resolve(null),
        }))
        if (engine === null) return null
        if (engine === 1) {
          const agreed = await confirmCloudRecognition()
          if (!agreed) return null
          choice.recognitionEngine = 'volcengine'
          choice.cloudConsent = true
        }
      }
      return recognitionPayload(choice)
    },

    async startSync(item) {
      if (!this.bleState.connected) {
        uni.showToast({ title: '请先连接蓝牙录音卡', icon: 'none' })
        return
      }
      if (this.syncingTask) {
        uni.showToast({ title: '当前已有同步任务，请稍候', icon: 'none' })
        return
      }
      if (this.duplicateFileNames.has(item.fileName)) {
        const confirmed = await new Promise((resolve) => {
          uni.showModal({
            title: '同名录音可能无法下载',
            content: describeDuplicateFolioFile(item.fileName),
            confirmText: '仍要尝试',
            cancelText: '取消',
            success: (res) => resolve(!!(res && res.confirm)),
            fail: () => resolve(false),
          })
        })
        if (!confirmed) return
        if (this.syncingTask) return
      }
      const recognition = await this.chooseRecognition()
      if (!recognition || this.syncingTask || !this.bleState.connected) return
      let uploaded = false
      this.cancelRequested = false
      this.abortSignal = { aborted: false }
      this.syncingTask = {
        fileKey: item.fileKey,
        fileName: item.fileName,
        displayName: item.displayName,
        received: 0,
        total: item.fileSize || 0,
        percent: 0,
        stageText: '准备中',
      }

      let record = null
      try {
        record = await folioOfflineStore.markSyncing(this.bleState.deviceId, {
          fileName: item.fileName,
          fileSize: item.fileSize,
          fileIndex: item.fileIndex,
        })
        if (record) this.updateLocalFile(item, record)

        this.syncingTask.stageText = '从蓝牙录音卡下载文件'
        const { chunks, size } = await folioBleManager.downloadFile(item.fileName, {
          fileNameHex: item.fileNameHex,
          abortSignal: this.abortSignal,
          onProgress: ({ received, total }) => {
            if (this.cancelRequested || !this.syncingTask) return
            const safeTotal = total || item.fileSize || 0
            this.syncingTask = {
              ...this.syncingTask,
              received,
              total: safeTotal,
              percent: safeTotal ? Math.min(99, Math.round((received / safeTotal) * 70)) : 0,
            }
          },
        })
        if (this.cancelRequested) {
          throw new Error('同步已取消')
        }

        this.syncingTask.stageText = '保存本地缓存'
        this.syncingTask.percent = 72
        const { filePath } = await this.saveChunksToTempFile(item.fileName, chunks)

        this.syncingTask.stageText = '创建会议任务'
        this.syncingTask.percent = 78
        // 后台预热离线模型，不阻塞创建/上传：FunASR/总结服务首次启动可能耗时较久。
        if (recognition.recognitionEngine === 'local') ensureOffline().catch(() => null)
        const meetingRes = await createMeeting({
          ...recognition,
          title: buildFolioDisplayName(item.fileName),
          sourceType: 'UPLOAD',
          taskType: 'REALTIME_SUMMARY',
          isEncrypted: false,
        })
        const meetingId = (meetingRes && (meetingRes.data ? meetingRes.data.id : meetingRes.id))
        if (!meetingId) throw new Error('创建会议失败')
        this.syncingTask.meetingId = meetingId

        this.syncingTask.stageText = '上传录音到服务端'
        this.syncingTask.percent = 86
        const uploadName = (item.fileName && String(item.fileName).includes('.'))
          ? item.fileName
          : filePath.split('/').pop()
        await uploadAudio(meetingId, filePath, undefined, uploadName)
        uploaded = true

        this.syncingTask.stageText = '启动会后转写'
        this.syncingTask.percent = 94
        await startProcessing(meetingId)

        this.syncingTask.stageText = '完成'
        this.syncingTask.percent = 100

        const transcribed = await folioOfflineStore.markTranscribed(this.bleState.deviceId, {
          fileName: item.fileName,
          fileSize: size || item.fileSize,
          fileIndex: item.fileIndex,
        }, meetingId)
        if (transcribed) this.updateLocalFile(item, transcribed)

        uni.showToast({ title: '已开始会后转写', icon: 'success' })
      } catch (error) {
        let message = error && error.message ? error.message : '同步失败'
        if (/下载超时|未返回文件数据|未开始传输/.test(message) && this.duplicateFileNames.has(item.fileName)) {
          message = describeDuplicateFolioFile(item.fileName)
        }
        const createdMeetingId = this.syncingTask && this.syncingTask.meetingId
        if (createdMeetingId && !uploaded) {
          try {
            await updateMeeting(createdMeetingId, {
              status: 'FAILED',
              errorCode: 'AUDIO_UPLOAD_INCOMPLETE',
              errorMessage: '音频未完整上传',
            })
          } catch (nested) { /* ignore */ }
        }
        try {
          const failed = await folioOfflineStore.markFailed(this.bleState.deviceId, {
            fileName: item.fileName,
            fileSize: item.fileSize,
            fileIndex: item.fileIndex,
          }, message)
          if (failed) this.updateLocalFile(item, failed)
        } catch (nested) { /* ignore */ }
        uni.showToast({ title: message, icon: 'none' })
      } finally {
        this.syncingTask = null
        this.cancelRequested = false
        this.abortSignal = null
      }
    },
  },
}
</script>

<style scoped>
.page-root {
  min-height: 100vh;
  background: linear-gradient(180deg, #f0f4fb 0%, #e7efff 100%);
  position: relative;
  overflow: hidden;
  padding-bottom: 48rpx;
}
.glow { position: absolute; border-radius: 50%; filter: blur(80rpx); opacity: 0.42; pointer-events: none; }
.glow-a { width: 520rpx; height: 520rpx; background: #9bbaff; top: -120rpx; right: -160rpx; }
.glow-b { width: 440rpx; height: 440rpx; background: #bfd4ff; bottom: -160rpx; left: -140rpx; }

.header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12rpx 32rpx 20rpx;
  box-sizing: border-box;
  position: relative;
  z-index: 1;
}
.header-title { font-size: 36rpx; font-weight: 600; color: #0f172a; }
.header-back {
  width: 64rpx; height: 64rpx; border-radius: 50%;
  background: rgba(255, 255, 255, 0.7);
  display: flex; align-items: center; justify-content: center;
  box-shadow: 0 6rpx 18rpx rgba(11, 80, 218, 0.06);
}
.header-back-text { font-size: 40rpx; color: #0b50da; line-height: 1; }
.header-refresh {
  padding: 10rpx 24rpx; border-radius: 32rpx;
  background: rgba(11, 80, 218, 0.08);
}
.header-refresh-text { font-size: 24rpx; color: #0b50da; }
.header-refresh-busy { opacity: 0.6; }

.device-banner {
  margin: 16rpx 32rpx 0;
  padding: 28rpx 32rpx;
  border-radius: 24rpx;
  background: rgba(255, 255, 255, 0.72);
  backdrop-filter: blur(20rpx);
  box-shadow: 0 12rpx 32rpx rgba(11, 80, 218, 0.08);
  position: relative; z-index: 1;
}
.device-banner-title { font-size: 30rpx; font-weight: 600; color: #0f172a; }
.device-banner-sub { margin-top: 8rpx; font-size: 24rpx; color: #475569; display: flex; flex-wrap: wrap; }
.device-banner-warn { background: rgba(254, 243, 199, 0.8); }
.device-banner-warn .device-banner-title { color: #b45309; }
.device-banner-warn .device-banner-sub { color: #92400e; }

.sync-progress {
  margin: 16rpx 32rpx 0;
  padding: 24rpx 28rpx;
  border-radius: 24rpx;
  background: rgba(255, 255, 255, 0.9);
  box-shadow: 0 12rpx 32rpx rgba(11, 80, 218, 0.08);
  position: relative; z-index: 1;
}
.sync-progress-head { display: flex; justify-content: space-between; align-items: center; }
.sync-progress-title { font-size: 26rpx; color: #0f172a; font-weight: 600; flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.sync-progress-stage { font-size: 22rpx; color: #0b50da; margin-left: 16rpx; }
.sync-progress-bar {
  margin-top: 12rpx; height: 10rpx; border-radius: 8rpx;
  background: rgba(11, 80, 218, 0.08); overflow: hidden;
}
.sync-progress-fill {
  height: 100%; background: linear-gradient(90deg, #3b82f6 0%, #0b50da 100%);
  transition: width 0.3s ease;
}
.sync-progress-foot { display: flex; justify-content: space-between; margin-top: 10rpx; }
.sync-progress-foot-text { font-size: 22rpx; color: #64748b; }
.sync-progress-cancel { font-size: 22rpx; color: #dc2626; }

.scroll-area { flex: 1; }
.content { padding: 16rpx 32rpx 96rpx; position: relative; z-index: 1; }

.empty-state {
  margin-top: 120rpx;
  padding: 48rpx;
  border-radius: 24rpx;
  background: rgba(255, 255, 255, 0.72);
  display: flex; flex-direction: column; align-items: center; justify-content: center;
}
.empty-title { font-size: 30rpx; color: #0f172a; font-weight: 600; }
.empty-sub { margin-top: 8rpx; font-size: 24rpx; color: #64748b; }

.file-list { display: flex; flex-direction: column; gap: 16rpx; }
.file-card {
  padding: 24rpx 28rpx;
  border-radius: 24rpx;
  background: rgba(255, 255, 255, 0.82);
  box-shadow: 0 12rpx 32rpx rgba(11, 80, 218, 0.06);
  display: flex; flex-direction: column; gap: 18rpx;
}
.file-main { display: flex; align-items: flex-start; gap: 18rpx; }
.file-icon {
  width: 72rpx; height: 72rpx; border-radius: 18rpx;
  background: linear-gradient(135deg, #dbeafe 0%, #bfdbfe 100%);
  display: flex; align-items: center; justify-content: center;
  flex-shrink: 0;
}
.file-icon-inner {
  width: 26rpx; height: 40rpx; border-radius: 4rpx;
  background: #0b50da;
}
.file-meta { flex: 1; display: flex; flex-direction: column; gap: 6rpx; min-width: 0; }
.file-name {
  font-size: 28rpx; color: #0f172a; font-weight: 600;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.file-sub { display: flex; flex-wrap: wrap; }
.file-sub-text { font-size: 22rpx; color: #64748b; }
.file-status {
  display: inline-flex; align-self: flex-start;
  padding: 4rpx 16rpx; border-radius: 999rpx; margin-top: 4rpx;
}
.file-status-text { font-size: 22rpx; }
.status-idle { background: rgba(11, 80, 218, 0.08); }
.status-idle .file-status-text { color: #0b50da; }
.status-busy { background: rgba(245, 158, 11, 0.12); }
.status-busy .file-status-text { color: #b45309; }
.status-ok { background: rgba(16, 185, 129, 0.12); }
.status-ok .file-status-text { color: #047857; }
.status-fail { background: rgba(220, 38, 38, 0.1); }
.status-fail .file-status-text { color: #b91c1c; }

.file-actions { display: flex; justify-content: flex-end; gap: 16rpx; }
.file-btn { padding: 14rpx 28rpx; border-radius: 999rpx; }
.file-btn-primary { background: linear-gradient(135deg, #3b82f6 0%, #0b50da 100%); }
.file-btn-text-primary { color: #ffffff; font-size: 26rpx; font-weight: 600; }
.file-btn-ghost { background: rgba(11, 80, 218, 0.08); }
.file-btn-text-ghost { color: #0b50da; font-size: 26rpx; font-weight: 600; }
.file-btn-busy { background: rgba(148, 163, 184, 0.18); }
.file-btn-text-busy { color: #475569; font-size: 26rpx; font-weight: 600; }
.file-btn-danger { background: rgba(220, 38, 38, 0.08); }
.file-btn-text-danger { color: #dc2626; font-size: 26rpx; font-weight: 600; }
.file-btn-disabled { opacity: 0.5; }

.enter {
  opacity: 0;
  transform: translateY(12rpx);
  animation: enter 0.4s ease-out forwards;
}
.d2 { animation-delay: 0.06s; }
.d3 { animation-delay: 0.12s; }
.d4 { animation-delay: 0.18s; }
@keyframes enter {
  to { opacity: 1; transform: translateY(0); }
}
</style>
