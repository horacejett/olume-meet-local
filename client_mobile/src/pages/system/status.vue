<template>
  <view class="page-bg">
    <view class="status-container">
      <view class="page-header">
        <view class="back-btn" @tap="goBack">
          <text class="back-icon">‹</text>
        </view>
        <text class="page-title">系统状态</text>
        <view class="placeholder"></view>
      </view>

      <view class="overview-card" :class="overviewClass">
        <view class="overview-head">
          <view class="overview-dot"></view>
          <text class="overview-title">{{ overviewTitle }}</text>
        </view>
        <text class="overview-desc">{{ overviewDesc }}</text>
      </view>

      <view class="section-card">
        <view class="section-head">
          <text class="section-title">本地链路</text>
          <text class="section-refresh" @tap="refreshFolio">{{ folioRefreshing ? '刷新中...' : '刷新' }}</text>
        </view>
        <view class="row-list">
          <view class="row-item">
            <text class="row-label">蓝牙设备连接</text>
            <text class="row-value" :class="folioState.connected ? 'value-green' : 'value-gray'">
              {{ folioState.connected ? '正常' : '未连接' }}
            </text>
          </view>
          <view class="row-item">
            <text class="row-label">本地录音链路</text>
            <text class="row-value" :class="localLinkHealthy ? 'value-green' : 'value-warn'">
              {{ localLinkHealthy ? '正常' : '待确认' }}
            </text>
          </view>
          <view class="row-item">
            <text class="row-label">蓝牙录音卡电量</text>
            <text class="row-value value-blue">{{ batteryText }}</text>
          </view>
        </view>
      </view>

      <view class="section-card">
        <view class="section-head">
          <text class="section-title">远程服务连接</text>
          <text class="section-refresh" @tap="loadHealth">{{ loading ? '刷新中...' : '刷新' }}</text>
        </view>
        <view v-if="devices.length === 0" class="empty-row">
          <text class="empty-text">{{ loading ? '正在获取服务状态...' : '暂无服务数据' }}</text>
        </view>
        <view v-else class="row-list">
          <view
            v-for="(device, idx) in devices"
            :key="idx"
            class="row-item"
            :class="{ 'row-warn': !device.connected }"
          >
            <text class="row-label" :class="{ 'label-warn': !device.connected }">{{ device.name }}</text>
            <text class="row-value" :class="device.connected ? 'value-green' : 'value-warn'">
              {{ device.summary }}
            </text>
          </view>
        </view>
      </view>

      <view class="action-grid">
        <view class="action-btn action-primary" @tap="refreshAll">
          <text class="action-text action-text-primary">
            {{ loading || folioRefreshing ? '刷新中...' : '立即刷新' }}
          </text>
        </view>
        <view class="action-btn action-secondary" @tap="runDiagnostic">
          <text class="action-text action-text-secondary">运行诊断</text>
        </view>
      </view>
    </view>
  </view>
</template>

<script>
import { getModelHealth } from '@/api/meeting'
import folioBleManager from '@/utils/folioBleManager'

export default {
  data() {
    return {
      connectedCount: 0,
      discoverableCount: 0,
      devices: [],
      loading: false,
      overallStatus: '--',
      refreshTimer: null,
      folioState: folioBleManager.getState(),
      folioRefreshing: false,
      folioStateHandler: null,
    }
  },
  computed: {
    batteryText() {
      const battery = Number(this.folioState.batteryPercent || 0)
      if (!this.folioState.connected) return '设备未连接'
      if (!battery) return '获取中'
      return `${battery}% 可用`
    },
    localLinkHealthy() {
      return this.folioState.connected && this.folioState.adapterReady !== false
    },
    overviewTitle() {
      if (this.loading && !this.devices.length) return '正在获取系统状态'
      if (this.discoverableCount === 0) return '服务状态未知'
      if (this.connectedCount === this.discoverableCount && this.folioState.adapterReady !== false) {
        return '系统整体运行正常'
      }
      if (this.connectedCount === 0) return '核心服务离线，请检查网络'
      return '部分服务降级'
    },
    overviewDesc() {
      const pieces = []
      pieces.push(this.folioState.connected ? '蓝牙录音卡已连接' : '蓝牙录音卡未连接')
      if (this.discoverableCount > 0) {
        pieces.push(`远程服务 ${this.connectedCount}/${this.discoverableCount} 在线`)
      } else {
        pieces.push('远程服务暂未获取')
      }
      return pieces.join('，')
    },
    overviewClass() {
      if (this.loading && !this.devices.length) return 'overview-idle'
      if (this.discoverableCount > 0 && this.connectedCount === this.discoverableCount) {
        return 'overview-ok'
      }
      if (this.connectedCount === 0 && this.discoverableCount > 0) return 'overview-down'
      return 'overview-warn'
    },
  },
  onLoad() {
    this.loadHealth()
    this.refreshTimer = setInterval(() => this.loadHealth(), 15000)
    this.bindFolioState()
  },
  onUnload() {
    if (this.refreshTimer) clearInterval(this.refreshTimer)
    this.unbindFolioState()
  },
  methods: {
    goBack() {
      uni.navigateBack({ fail: () => uni.switchTab({ url: '/pages/index/index' }) })
    },
    async loadHealth() {
      this.loading = true
      try {
        const health = await getModelHealth()
        this.overallStatus = health.overall || '--'
        const items = health.items || []
        this.devices = items.map((item) => ({
          name: item.name || '未知服务',
          summary: item.ok
            ? `在线 · ${item.latency_ms || 0}ms`
            : `离线 · ${item.detail || '请检查后端'}`,
          connected: Boolean(item.ok),
        }))
        this.connectedCount = items.filter((i) => i.ok).length
        this.discoverableCount = items.length
      } catch (e) {
        this.devices = [
          {
            name: '服务状态',
            summary: '无法获取：' + (e.message || '网络错误'),
            connected: false,
          },
        ]
        this.connectedCount = 0
        this.discoverableCount = 0
      } finally {
        this.loading = false
      }
    },
    bindFolioState() {
      if (this.folioStateHandler) return
      this.folioStateHandler = (state) => {
        this.folioState = { ...state }
      }
      folioBleManager.on('stateChange', this.folioStateHandler)
      this.folioState = folioBleManager.getState()
    },
    unbindFolioState() {
      if (!this.folioStateHandler) return
      folioBleManager.off('stateChange', this.folioStateHandler)
      this.folioStateHandler = null
    },
    async refreshFolio() {
      this.folioRefreshing = true
      try {
        if (folioBleManager.getState().connected) {
          await folioBleManager.getDeviceInfo().catch(() => null)
        }
        this.folioState = folioBleManager.getState()
      } finally {
        this.folioRefreshing = false
      }
    },
    async refreshAll() {
      if (this.loading || this.folioRefreshing) return
      await Promise.all([this.loadHealth(), this.refreshFolio()])
      uni.showToast({ title: '已刷新', icon: 'success' })
    },
    runDiagnostic() {
      const content = [
        `${this.overviewTitle}`,
        `蓝牙录音卡连接：${this.folioState.connected ? '正常' : '未连接'}`,
        `远程服务：${this.connectedCount}/${this.discoverableCount} 在线`,
        `整体状态：${this.overallStatus || '--'}`,
      ].join('\n')
      uni.showModal({
        title: '运行诊断',
        content,
        showCancel: false,
        confirmText: '知道了',
      })
    },
  },
}
</script>

<style scoped>
.page-bg {
  min-height: 100vh;
  background: linear-gradient(135deg, #E8EDFF 0%, #DFF1FF 50%, #E2FAF2 100%);
}
.status-container {
  max-width: 750rpx;
  margin: 0 auto;
  padding: 0 32rpx;
  padding-top: calc(env(safe-area-inset-top) + 96rpx);
  padding-bottom: 60rpx;
}
.page-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 24rpx;
}
.back-btn {
  width: 80rpx;
  height: 80rpx;
  border-radius: 50%;
  background: rgba(255, 255, 255, 0.85);
  display: flex;
  align-items: center;
  justify-content: center;
  box-shadow: 0 4rpx 12rpx rgba(0, 0, 0, 0.05);
}
.back-icon {
  font-size: 44rpx;
  color: #334155;
  font-weight: 300;
}
.page-title {
  font-size: 40rpx;
  font-weight: 800;
  color: #0f172a;
}
.placeholder {
  width: 80rpx;
}

.overview-card {
  border-radius: 36rpx;
  padding: 28rpx;
  margin-bottom: 24rpx;
  border: 2rpx solid #D9E6FF;
  background: #EEF4FF;
}
.overview-ok {
  background: #EEF4FF;
  border-color: #D9E6FF;
}
.overview-warn {
  background: #FFFBEB;
  border-color: #FDE68A;
}
.overview-down {
  background: #FEF2F2;
  border-color: #FECACA;
}
.overview-idle {
  background: #F8FAFC;
  border-color: #E2E8F0;
}
.overview-head {
  display: flex;
  align-items: center;
  gap: 16rpx;
  margin-bottom: 12rpx;
}
.overview-dot {
  width: 16rpx;
  height: 16rpx;
  border-radius: 50%;
  background: #22C55E;
}
.overview-warn .overview-dot { background: #F59E0B; }
.overview-down .overview-dot { background: #EF4444; }
.overview-idle .overview-dot { background: #94A3B8; }
.overview-title {
  font-size: 28rpx;
  font-weight: 800;
  color: #0f172a;
}
.overview-desc {
  font-size: 22rpx;
  line-height: 1.5;
  color: #475569;
  font-weight: 600;
}

.section-card {
  background: rgba(255, 255, 255, 0.82);
  border: 2rpx solid rgba(255, 255, 255, 0.95);
  border-radius: 36rpx;
  padding: 28rpx;
  margin-bottom: 24rpx;
  box-shadow: 0 8rpx 22rpx rgba(15, 23, 42, 0.05);
}
.section-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 20rpx;
}
.section-title {
  font-size: 28rpx;
  font-weight: 800;
  color: #0f172a;
}
.section-refresh {
  font-size: 22rpx;
  color: #0b50da;
  font-weight: 700;
}
.row-list {
  display: flex;
  flex-direction: column;
  gap: 16rpx;
}
.row-item {
  height: 72rpx;
  border-radius: 20rpx;
  background: #F8FAFC;
  padding: 0 20rpx;
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.row-warn {
  background: #FFFBEB;
  border: 2rpx solid #FDE68A;
}
.row-label {
  font-size: 24rpx;
  font-weight: 700;
  color: #334155;
}
.label-warn {
  color: #92400E;
}
.row-value {
  font-size: 22rpx;
  font-weight: 800;
}
.value-green { color: #047857; }
.value-blue { color: #1D4ED8; }
.value-warn { color: #B45309; }
.value-gray { color: #94A3B8; }

.empty-row {
  padding: 32rpx 0;
  text-align: center;
}
.empty-text {
  font-size: 24rpx;
  color: #94A3B8;
}

.action-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 16rpx;
  margin-top: 8rpx;
}
.action-btn {
  height: 88rpx;
  border-radius: 24rpx;
  display: flex;
  align-items: center;
  justify-content: center;
}
.action-primary {
  background: #0b50da;
  box-shadow: 0 10rpx 24rpx rgba(11, 80, 218, 0.22);
}
.action-secondary {
  background: #EFF6FF;
  border: 2rpx solid #BFDBFE;
}
.action-text {
  font-size: 26rpx;
  font-weight: 800;
}
.action-text-primary {
  color: #ffffff;
}
.action-text-secondary {
  color: #1D4ED8;
}
</style>
