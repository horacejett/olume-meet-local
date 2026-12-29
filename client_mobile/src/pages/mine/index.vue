<template>
  <view class="page-root">
    <view class="glow glow-a"></view>
    <view class="glow glow-b"></view>

    <view class="status-bar" :style="{ height: navBarHeight + 'px' }"></view>

    <view class="header enter">
      <text class="header-title">我的</text>
    </view>

    <scroll-view scroll-y class="scroll-area">
      <view class="content">
        <!-- Profile Card -->
        <view class="profile-card glass enter d2">
          <view class="avatar">
            <text class="avatar-text">{{ avatarText }}</text>
          </view>
          <view class="profile-meta">
            <text class="profile-name">{{ accountTitle }}</text>
            <text class="profile-role">{{ profileRole }}</text>
          </view>
        </view>

        <view class="profile-actions enter d3">
          <view v-if="isGuest" class="pa-btn pa-btn-primary" @tap="handleLogin">
            <text class="pa-btn-text-primary">{{ loginActionText }}</text>
          </view>
          <view v-else class="pa-btn pa-btn-ghost" @tap="handleLogout">
            <text class="pa-btn-text-ghost">退出登录</text>
          </view>
        </view>

        <!-- Bluetooth Device Card -->
        <view class="card glass enter d4">
          <view class="card-header">
            <text class="card-title">蓝牙设备</text>
            <view class="chip">
              <text class="chip-text">仅支持 1 台</text>
            </view>
          </view>
          <view class="device-row" :class="{ 'device-row-empty': !bleState.connected }">
            <view class="device-icon">
              <view class="ble-arrow"></view>
            </view>
            <view class="device-info">
              <text class="device-name">{{ bleDeviceName }}</text>
              <text v-if="deviceMetaText" class="device-meta">{{ deviceMetaText }}</text>
            </view>
            <view class="device-badge" :class="bleState.connected ? 'device-badge-ok' : 'device-badge-idle'">
              <text class="device-badge-text" :class="bleState.connected ? 'device-badge-text-ok' : 'device-badge-text-idle'">
                {{ bleBadgeText }}
              </text>
            </view>
          </view>
          <view class="device-actions">
            <view class="device-btn device-btn-primary" @tap="rePair">
              <text class="device-btn-text-primary">{{ bleState.connected ? '重新配对' : '配对设备' }}</text>
            </view>
            <view
              class="device-btn device-btn-danger"
              :class="{ 'device-btn-disabled': !bleState.connected }"
              @tap="disconnectBle"
            >
              <text class="device-btn-text-danger">断开连接</text>
            </view>
          </view>
          <view v-if="bleState.connected" class="device-actions device-actions-secondary">
            <view class="device-btn device-btn-ghost" @tap="goFolioFileList">
              <text class="device-btn-text-ghost">本地录音</text>
              <text class="device-btn-arrow">›</text>
            </view>
          </view>
        </view>

        <!-- Settings Links -->
        <view class="card glass enter d5 settings-card">
          <view class="settings-card-header">
            <text class="card-title">设置</text>
            <view class="settings-more" @tap="goSettings">
              <text class="settings-more-text">更多</text>
              <text class="settings-more-arrow">›</text>
            </view>
          </view>
          <view class="setting-row" @tap="goSystemStatus">
            <text class="setting-row-text">系统状态</text>
            <text class="setting-row-arrow">›</text>
          </view>
          <view class="setting-row" @tap="openPrivacy">
            <text class="setting-row-text">隐私权政策</text>
            <text class="setting-row-arrow">›</text>
          </view>
          <view class="setting-row" @tap="openService">
            <text class="setting-row-text">平台会员服务协议</text>
            <text class="setting-row-arrow">›</text>
          </view>
        </view>

      </view>
    </scroll-view>

    <PolicyDialog type="privacy" :visible="privacyPolicyVisible" @close="privacyPolicyVisible = false" />
    <PolicyDialog type="service" :visible="serviceAgreementVisible" @close="serviceAgreementVisible = false" />

    <!-- Pairing Bottom Sheet -->
    <view v-if="pairingVisible" class="pairing-mask" @tap="closePairingSheet"></view>
    <view v-if="pairingVisible" class="pairing-sheet" @tap.stop>
      <view class="pairing-handle"></view>
      <view class="pairing-header">
        <text class="pairing-title">配对蓝牙录音卡</text>
        <view class="pairing-close" @tap="closePairingSheet">
          <text class="pairing-close-text">关闭</text>
        </view>
      </view>
      <view class="pairing-status">
        <view v-if="pairingScanning" class="pairing-spinner"></view>
        <text class="pairing-status-text">{{ pairingStatusText }}</text>
        <view v-if="!pairingConnecting" class="pairing-refresh" @tap="refreshPairingScan">
          <text class="pairing-refresh-text">{{ pairingScanning ? '停止' : '重新扫描' }}</text>
        </view>
      </view>
      <view
        v-if="canConnectLastDevice"
        class="pairing-last-device"
        :class="{ 'pairing-last-device-disabled': pairingConnecting }"
        @tap="connectLastDevice"
      >
        <text class="pairing-last-device-title">连接上次设备</text>
        <text class="pairing-last-device-desc">{{ lastDeviceLabel }}</text>
      </view>
      <scroll-view scroll-y class="pairing-list">
        <view v-if="!discoveredDevices.length && !pairingScanning" class="pairing-empty">
          <text class="pairing-empty-title">未发现附近的蓝牙录音卡</text>
          <text class="pairing-empty-desc">请确认设备已开机并靠近手机，然后点击"重新扫描"。</text>
        </view>
        <view
          v-for="item in discoveredDevices"
          :key="item.deviceId"
          class="pairing-item"
          :class="{ 'pairing-item-active': connectingDeviceId === item.deviceId }"
          @tap="selectDevice(item)"
        >
          <view class="pairing-item-icon">
            <view class="ble-arrow"></view>
          </view>
          <view class="pairing-item-meta">
            <text class="pairing-item-name">{{ item.name || '蓝牙录音卡' }}</text>
            <text class="pairing-item-desc">{{ formatDeviceDesc(item) }}</text>
          </view>
          <view v-if="connectingDeviceId === item.deviceId" class="pairing-item-tag">
            <text class="pairing-item-tag-text">连接中…</text>
          </view>
          <view v-else class="pairing-item-action">
            <text class="pairing-item-action-text">连接</text>
          </view>
        </view>
      </scroll-view>
    </view>
  </view>
</template>

<script>
import { getCurrentUser, logout } from '@/api/auth'
import { getModelHealth } from '@/api/meeting'
import { isH5DevLoginEnabled, openPhoneLogin } from '@/utils/authFlow'
import { getNavBarMetrics } from '@/utils/navBar'
import { isAuthenticated } from '@/utils/request'
import { getStoredUser } from '@/utils/session'
import folioBleManager from '@/utils/folioBleManager'
import PolicyDialog from '@/components/PolicyDialog.vue'

function normalizeUser(user = {}) {
  return {
    displayName: user.displayName || user.username || '',
    phoneNumber: user.phoneNumber || user.phone_number || '',
    phoneNumberMasked: user.phoneNumberMasked || user.phone_number_masked || '',
  }
}

export default {
  components: { PolicyDialog },
  data() {
    return {
      authenticated: false,
      navBarHeight: 64,
      userInfo: normalizeUser(),
      health: { overall: '--', items: [] },
      bleState: {
        connected: false,
        connecting: false,
        deviceName: '',
        recordStatus: '',
        batteryPercent: 0,
        chargeStatus: '',
        version: '',
      },
      pairingVisible: false,
      pairingScanning: false,
      pairingConnecting: false,
      connectingDeviceId: '',
      discoveredDevices: [],
      privacyPolicyVisible: false,
      serviceAgreementVisible: false,
    }
  },
  computed: {
    isGuest() {
      return !this.authenticated
    },
    avatarText() {
      const value = this.userInfo.displayName || this.userInfo.phoneNumberMasked || (this.isGuest ? '游' : '我')
      return String(value).slice(0, 1)
    },
    accountTitle() {
      if (this.isGuest) return '游客访问'
      if (this.userInfo.displayName) return this.userInfo.displayName
      if (this.userInfo.phoneNumberMasked) return this.userInfo.phoneNumberMasked
      return isH5DevLoginEnabled() ? '开发登录账号' : '已授权账号'
    },
    profileRole() {
      if (this.isGuest) return '可浏览全部页面，需授权后开通创建'
      if (this.userInfo.phoneNumberMasked) return this.userInfo.phoneNumberMasked
      return '已授权账号'
    },
    loginActionText() {
      return isH5DevLoginEnabled() ? 'H5 调试登录' : '手机号授权登录'
    },
    bleDeviceName() {
      return this.bleState.deviceName || '蓝牙录音卡（未连接）'
    },
    bleBadgeText() {
      if (this.bleState.connected) return '已连接'
      if (this.bleState.connecting) return '连接中…'
      return '未配对'
    },
    deviceMetaText() {
      if (!this.bleState.connected) return ''
      const parts = []
      if (this.bleState.batteryPercent) parts.push(`电量 ${this.bleState.batteryPercent}%`)
      if (this.bleState.chargeStatus) parts.push(this.bleState.chargeStatus)
      if (this.bleState.version) parts.push(`固件 ${this.bleState.version}`)
      return parts.join(' · ')
    },
    pairingStatusText() {
      if (this.pairingConnecting) return '正在连接设备…'
      if (this.pairingScanning) return '正在搜索附近的蓝牙录音卡…'
      if (this.discoveredDevices.length) return `已发现 ${this.discoveredDevices.length} 台设备`
      return '点击"重新扫描"开始搜索'
    },
    lastDeviceId() {
      try {
        return folioBleManager.getLastDeviceId() || ''
      } catch (e) {
        return ''
      }
    },
    canConnectLastDevice() {
      return Boolean(
        this.lastDeviceId &&
        !this.bleState.connected &&
        !this.bleState.connecting
      )
    },
    lastDeviceLabel() {
      if (this.bleState.deviceName) return this.bleState.deviceName
      const suffix = String(this.lastDeviceId).slice(0, 12)
      return suffix ? `设备 ${suffix}` : '上次配对的蓝牙录音卡'
    },
  },
  onLoad() {
    this.applyNavBarMetrics()
    this.loadPage()
    this.refreshBleState()
    this.bleStateHandler = (state) => this.applyBleState(state)
    this.bleDeviceFoundHandler = (device) => this.handleDeviceFound(device)
    this.bleDisconnectHandler = () => {
      this.refreshBleState()
      uni.showToast({ title: '蓝牙录音卡已断开', icon: 'none' })
    }
    folioBleManager.on('stateChange', this.bleStateHandler)
    folioBleManager.on('deviceFound', this.bleDeviceFoundHandler)
    folioBleManager.on('disconnect', this.bleDisconnectHandler)
  },
  mounted() {
    this.applyNavBarMetrics()
  },
  onShow() {
    this.loadPage()
    this.refreshBleState()
    this.tryReconnectBle()
  },
  onUnload() {
    if (this.bleStateHandler) folioBleManager.off('stateChange', this.bleStateHandler)
    if (this.bleDeviceFoundHandler) folioBleManager.off('deviceFound', this.bleDeviceFoundHandler)
    if (this.bleDisconnectHandler) folioBleManager.off('disconnect', this.bleDisconnectHandler)
    this.stopPairingDiscovery()
  },
  methods: {
    applyNavBarMetrics() {
      const metrics = getNavBarMetrics()
      if (metrics && metrics.navBarHeight) this.navBarHeight = metrics.navBarHeight
    },
    applyBleState(state) {
      this.bleState = {
        connected: Boolean(state && state.connected),
        connecting: Boolean(state && state.connecting),
        deviceName: state && state.deviceName ? state.deviceName : '',
        recordStatus: state && state.recordStatus ? state.recordStatus : '',
        batteryPercent: state && state.batteryPercent ? state.batteryPercent : 0,
        chargeStatus: state && state.chargeStatus ? state.chargeStatus : '',
        version: state && state.version ? state.version : '',
      }
    },
    refreshBleState() {
      try {
        const state = folioBleManager.getState()
        this.applyBleState(state)
      } catch (e) {
        /* ignore */
      }
    },
    tryReconnectBle() {
      try {
        const state = folioBleManager.getState()
        if (state.connected || state.connecting) return
        if (!folioBleManager.getLastDeviceId()) return
        folioBleManager.reconnect()
      } catch (e) {
        /* ignore */
      }
    },
    handleDeviceFound(device) {
      if (!device || !device.deviceId) return
      const exists = this.discoveredDevices.find((item) => item.deviceId === device.deviceId)
      if (exists) {
        exists.RSSI = device.RSSI
        exists.name = device.name || exists.name
      } else {
        this.discoveredDevices.push({ ...device })
      }
    },
    formatDeviceDesc(device) {
      const parts = []
      if (typeof device.RSSI === 'number') parts.push(`信号 ${device.RSSI} dBm`)
      if (device.deviceId) parts.push(String(device.deviceId).slice(0, 12))
      return parts.join(' · ')
    },
    async loadPage() {
      this.authenticated = isAuthenticated()
      await Promise.allSettled([this.loadUser(), this.loadModelHealth()])
    },
    async loadUser() {
      this.authenticated = isAuthenticated()
      const cached = getStoredUser()
      if (cached) this.userInfo = normalizeUser(cached)
      try {
        const user = await getCurrentUser()
        this.userInfo = normalizeUser(user)
      } catch (e) {
        if (!cached) this.userInfo = normalizeUser()
      }
    },
    async loadModelHealth() {
      try {
        const h = await getModelHealth()
        this.health = {
          overall: (h && h.overall) || '--',
          items: Array.isArray(h && h.items) ? h.items : [],
        }
      } catch (e) {
        this.health = { overall: 'unhealthy', items: [] }
      }
    },
    handleLogin() {
      openPhoneLogin()
    },
    handleLogout() {
      uni.showModal({
        title: '退出登录',
        content: '退出后会切换回游客模式，但仍可继续浏览页面。',
        confirmText: '退出',
        success: async (res) => {
          if (!res.confirm) return
          try {
            await logout()
            this.authenticated = false
            await this.loadPage()
            uni.showToast({ title: '已切换为游客模式', icon: 'none' })
          } catch (e) {
            uni.showToast({ title: (e && e.message) || '退出失败', icon: 'none' })
          }
        },
      })
    },
    goSettings() {
      uni.navigateTo({ url: '/pages/settings/index' })
    },
    goSystemStatus() {
      uni.navigateTo({ url: '/pages/system/status' })
    },
    goFolioFileList() {
      if (!this.bleState.connected) {
        uni.showToast({ title: '请先连接蓝牙录音卡', icon: 'none' })
        return
      }
      uni.navigateTo({ url: '/pages/folio/list' })
    },
    openPrivacy() {
      this.privacyPolicyVisible = true
    },
    openService() {
      this.serviceAgreementVisible = true
    },
    async rePair() {
      await this.openPairingSheet()
    },
    async openPairingSheet() {
      this.discoveredDevices = []
      this.connectingDeviceId = ''
      this.pairingConnecting = false
      this.pairingVisible = true
      try {
        await folioBleManager.ensureReady()
        await this.startPairingDiscovery()
      } catch (e) {
        this.pairingScanning = false
        uni.showToast({ title: (e && e.message) || '蓝牙初始化失败', icon: 'none' })
      }
    },
    async closePairingSheet() {
      this.pairingVisible = false
      await this.stopPairingDiscovery()
    },
    async startPairingDiscovery() {
      try {
        this.pairingScanning = true
        await folioBleManager.startDiscovery()
        const cached = folioBleManager.listDevices ? folioBleManager.listDevices() : []
        cached.forEach((d) => this.handleDeviceFound(d))
      } catch (e) {
        this.pairingScanning = false
        throw e
      }
    },
    async stopPairingDiscovery() {
      if (!this.pairingScanning) return
      this.pairingScanning = false
      try {
        await folioBleManager.stopDiscovery()
      } catch (e) {
        /* ignore */
      }
    },
    async refreshPairingScan() {
      if (this.pairingConnecting) return
      if (this.pairingScanning) {
        await this.stopPairingDiscovery()
        return
      }
      this.discoveredDevices = []
      try {
        await this.startPairingDiscovery()
      } catch (e) {
        uni.showToast({ title: (e && e.message) || '扫描失败', icon: 'none' })
      }
    },
    async connectLastDevice() {
      if (!this.canConnectLastDevice || this.pairingConnecting) return
      await this.selectDevice({
        deviceId: this.lastDeviceId,
        name: this.lastDeviceLabel,
      })
    },
    async selectDevice(device) {
      if (!device || !device.deviceId) return
      if (this.pairingConnecting) return
      this.pairingConnecting = true
      this.connectingDeviceId = device.deviceId
      uni.showLoading({ title: '连接中…', mask: true })
      try {
        await this.stopPairingDiscovery()
        await folioBleManager.connect(device.deviceId)
        let timeSyncFailed = false
        try {
          await folioBleManager.initializeDevice()
        } catch (initError) {
          console.warn('[mine] folio initialize warn', initError)
          // initializeDevice 包含 syncTime + getDeviceInfo，任一失败都提示
          timeSyncFailed = true
        }
        uni.hideLoading()
        if (timeSyncFailed) {
          uni.showToast({ title: '已连接，但时间同步失败，录音文件名可能异常', icon: 'none', duration: 4000 })
        } else {
          uni.showToast({ title: '配对成功', icon: 'success' })
        }
        this.pairingVisible = false
      } catch (e) {
        uni.hideLoading()
        uni.showToast({ title: (e && e.message) || '连接失败', icon: 'none' })
      } finally {
        this.pairingConnecting = false
        this.connectingDeviceId = ''
      }
    },
    disconnectBle() {
      if (!this.bleState.connected) return
      uni.showModal({
        title: '断开蓝牙录音卡',
        content: '断开后需要重新配对才能继续录音，确定断开吗？',
        confirmText: '断开',
        confirmColor: '#b91c1c',
        success: async (res) => {
          if (!res.confirm) return
          try {
            await folioBleManager.disconnect()
            folioBleManager.clearLastDeviceId()
            uni.showToast({ title: '已断开连接', icon: 'success' })
          } catch (e) {
            uni.showToast({ title: (e && e.message) || '断开失败', icon: 'none' })
          }
        },
      })
    },
  },
}
</script>

<style scoped>
page {
  background: linear-gradient(210deg, #f7fbff 0%, #eaf3ff 50%, #e7f8f2 100%);
  min-height: 100vh;
}

.page-root {
  position: relative;
  width: 100%;
  max-width: 100%;
  min-height: 100vh;
  overflow-x: hidden;
  background: linear-gradient(210deg, #f7fbff 0%, #eaf3ff 50%, #e7f8f2 100%);
  display: flex;
  flex-direction: column;
}

.status-bar {
  width: 100%;
}

.glow {
  position: absolute;
  border-radius: 999rpx;
  z-index: 0;
  pointer-events: none;
  opacity: 0.55;
}
.glow-a {
  width: 360rpx;
  height: 360rpx;
  top: -120rpx;
  right: -140rpx;
  background: rgba(29, 78, 216, 0.18);
  filter: blur(40px);
}
.glow-b {
  width: 340rpx;
  height: 340rpx;
  bottom: 300rpx;
  left: -140rpx;
  background: rgba(14, 165, 233, 0.14);
  filter: blur(40px);
}

.glass {
  background: rgba(255, 255, 255, 0.82);
  border: 2rpx solid rgba(255, 255, 255, 0.95);
}

.enter {
  opacity: 0;
  transform: translateY(26rpx);
  animation: enterUp 0.5s ease-out forwards;
}
.d2 { animation-delay: 0.06s; }
.d3 { animation-delay: 0.1s; }
.d4 { animation-delay: 0.14s; }
.d5 { animation-delay: 0.2s; }
.d6 { animation-delay: 0.26s; }

.header {
  position: relative;
  z-index: 10;
  padding: 24rpx 32rpx 16rpx;
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.header-title {
  font-size: 48rpx;
  font-weight: 800;
  color: #0f172a;
  line-height: 1;
}
.scroll-area {
  flex: 1;
  position: relative;
  z-index: 5;
}

.content {
  padding: 20rpx 32rpx 80rpx;
  display: flex;
  flex-direction: column;
  gap: 24rpx;
}

/* ── Profile ── */
.profile-card {
  border-radius: 36rpx;
  padding: 28rpx;
  display: flex;
  align-items: center;
  gap: 24rpx;
  box-shadow: 0 20rpx 48rpx rgba(30, 58, 138, 0.08);
}
.avatar {
  width: 112rpx;
  height: 112rpx;
  border-radius: 32rpx;
  background: linear-gradient(140deg, #1d4ed8 0%, #0ea5e9 100%);
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  box-shadow: 0 16rpx 36rpx rgba(29, 78, 216, 0.3);
}
.avatar-text {
  font-size: 48rpx;
  font-weight: 800;
  color: #ffffff;
}
.profile-meta {
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 8rpx;
  min-width: 0;
}
.profile-name {
  font-size: 32rpx;
  font-weight: 800;
  color: #0f172a;
  line-height: 1.1;
}
.profile-role {
  font-size: 22rpx;
  font-weight: 600;
  color: #64748b;
}
.profile-actions {
  display: flex;
  gap: 16rpx;
}
.pa-btn {
  flex: 1;
  height: 96rpx;
  border-radius: 28rpx;
  display: flex;
  align-items: center;
  justify-content: center;
}
.pa-btn-primary {
  background: linear-gradient(120deg, #0b50da 0%, #1496e8 100%);
  box-shadow: 0 16rpx 40rpx rgba(11, 80, 218, 0.3);
}
.pa-btn-ghost {
  background: rgba(255, 255, 255, 0.82);
  border: 2rpx solid #e2e8f0;
}
.pa-btn-text-primary {
  font-size: 28rpx;
  font-weight: 800;
  color: #ffffff;
}
.pa-btn-text-ghost {
  font-size: 28rpx;
  font-weight: 700;
  color: #475569;
}

/* ── Generic card ── */
.card {
  border-radius: 36rpx;
  padding: 28rpx;
  display: flex;
  flex-direction: column;
  gap: 20rpx;
  box-shadow: 0 16rpx 40rpx rgba(15, 23, 42, 0.06);
}
.card-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.card-title {
  font-size: 28rpx;
  font-weight: 800;
  color: #0f172a;
}
.chip {
  padding: 6rpx 16rpx;
  border-radius: 999rpx;
  background: #eff6ff;
}
.chip-text {
  font-size: 20rpx;
  font-weight: 800;
  color: #1d4ed8;
}

/* ── Device row ── */
.device-row {
  display: flex;
  align-items: center;
  gap: 16rpx;
  padding: 20rpx;
  border-radius: 24rpx;
  background: #f8fafc;
  border: 2rpx solid #e2e8f0;
}
.device-row-empty {
  opacity: 0.85;
}
.device-icon {
  width: 48rpx;
  height: 48rpx;
  border-radius: 16rpx;
  background: #dbeafe;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}
.ble-arrow {
  width: 20rpx;
  height: 20rpx;
  border-top: 3rpx solid #1d4ed8;
  border-right: 3rpx solid #1d4ed8;
  transform: translate(-2rpx, 2rpx) rotate(45deg);
  transform-origin: center center;
  box-sizing: border-box;
}
.device-info {
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 4rpx;
  min-width: 0;
}
.device-name {
  font-size: 26rpx;
  font-weight: 700;
  color: #0f172a;
}
.device-meta {
  font-size: 20rpx;
  font-weight: 600;
  color: #64748b;
}
.device-badge {
  padding: 6rpx 16rpx;
  border-radius: 999rpx;
}
.device-badge-ok { background: #ecfdf5; }
.device-badge-idle { background: #f1f5f9; }
.device-badge-text {
  font-size: 20rpx;
  font-weight: 800;
}
.device-badge-text-ok { color: #047857; }
.device-badge-text-idle { color: #475569; }

.device-actions {
  display: flex;
  gap: 16rpx;
}
.device-btn {
  flex: 1;
  height: 72rpx;
  border-radius: 24rpx;
  display: flex;
  align-items: center;
  justify-content: center;
}
.device-btn-primary {
  background: #eff6ff;
  border: 2rpx solid #bfdbfe;
}
.device-btn-danger {
  background: #fef2f2;
  border: 2rpx solid #fecaca;
}
.device-btn-disabled { opacity: 0.5; }
.device-btn-text-primary {
  font-size: 24rpx;
  font-weight: 800;
  color: #1d4ed8;
}
.device-btn-text-danger {
  font-size: 24rpx;
  font-weight: 800;
  color: #b91c1c;
}
.device-actions-secondary { margin-top: 16rpx; }
.device-btn-ghost {
  flex: 1;
  background: rgba(11, 80, 218, 0.06);
  border: 2rpx solid rgba(11, 80, 218, 0.12);
  justify-content: space-between;
  padding: 0 28rpx;
}
.device-btn-text-ghost {
  font-size: 24rpx;
  font-weight: 800;
  color: #0b50da;
}
.device-btn-arrow {
  font-size: 30rpx;
  color: #0b50da;
  line-height: 1;
}

/* ── Setting rows ── */
.setting-row {
  height: 88rpx;
  background: rgba(248, 250, 252, 0.82);
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 28rpx;
}
.setting-row + .setting-row {
  margin-top: 0;
  border-top: 2rpx solid rgba(226, 232, 240, 0.8);
}
.settings-card {
  padding: 28rpx 0;
  gap: 12rpx;
}
.settings-card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 4rpx;
  padding: 0 28rpx;
}
.settings-more {
  display: flex;
  align-items: center;
  gap: 4rpx;
  padding: 8rpx 0;
}
.settings-more-text {
  font-size: 24rpx;
  font-weight: 700;
  color: #64748b;
}
.settings-more-arrow {
  font-size: 28rpx;
  line-height: 1;
  color: #94a3b8;
}
.setting-row-text {
  font-size: 26rpx;
  font-weight: 700;
  color: #334155;
}
.setting-row-arrow {
  font-size: 32rpx;
  color: #94a3b8;
}
/* ── Pairing Sheet ── */
.pairing-mask {
  position: fixed;
  left: 0;
  right: 0;
  top: 0;
  bottom: 0;
  background: rgba(15, 23, 42, 0.45);
  z-index: 90;
}
.pairing-sheet {
  position: fixed;
  left: 0;
  right: 0;
  bottom: 0;
  z-index: 100;
  background: #ffffff;
  border-top-left-radius: 36rpx;
  border-top-right-radius: 36rpx;
  padding: 16rpx 32rpx 48rpx;
  max-height: 80vh;
  display: flex;
  flex-direction: column;
  box-shadow: 0 -20rpx 60rpx rgba(15, 23, 42, 0.18);
}
.pairing-handle {
  width: 72rpx;
  height: 8rpx;
  border-radius: 4rpx;
  background: #e2e8f0;
  margin: 4rpx auto 20rpx;
}
.pairing-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 4rpx 16rpx;
}
.pairing-title {
  font-size: 32rpx;
  font-weight: 800;
  color: #0f172a;
}
.pairing-close {
  padding: 8rpx 20rpx;
  border-radius: 999rpx;
  background: #f1f5f9;
}
.pairing-close-text {
  font-size: 22rpx;
  font-weight: 700;
  color: #475569;
}
.pairing-status {
  display: flex;
  align-items: center;
  gap: 16rpx;
  padding: 16rpx 20rpx;
  border-radius: 20rpx;
  background: #f8fafc;
  border: 2rpx solid #e2e8f0;
  margin-bottom: 16rpx;
}
.pairing-spinner {
  width: 24rpx;
  height: 24rpx;
  border-radius: 50%;
  border: 3rpx solid #bfdbfe;
  border-top-color: #1d4ed8;
  animation: spin 0.8s linear infinite;
  flex-shrink: 0;
}
.pairing-status-text {
  flex: 1;
  font-size: 24rpx;
  font-weight: 600;
  color: #334155;
}
.pairing-refresh {
  padding: 8rpx 20rpx;
  border-radius: 999rpx;
  background: #eff6ff;
  border: 2rpx solid #bfdbfe;
}
.pairing-refresh-text {
  font-size: 22rpx;
  font-weight: 800;
  color: #1d4ed8;
}
.pairing-last-device {
  display: flex;
  flex-direction: column;
  gap: 6rpx;
  padding: 20rpx 24rpx;
  border-radius: 20rpx;
  background: #eff6ff;
  border: 2rpx solid #bfdbfe;
  margin-bottom: 16rpx;
}
.pairing-last-device-disabled {
  opacity: 0.6;
}
.pairing-last-device-title {
  font-size: 26rpx;
  font-weight: 700;
  color: #1d4ed8;
}
.pairing-last-device-desc {
  font-size: 22rpx;
  color: #475569;
}
.pairing-list {
  flex: 1;
  max-height: 52vh;
}
.pairing-empty {
  padding: 48rpx 24rpx;
  text-align: center;
  display: flex;
  flex-direction: column;
  gap: 8rpx;
}
.pairing-empty-title {
  font-size: 26rpx;
  font-weight: 800;
  color: #0f172a;
}
.pairing-empty-desc {
  font-size: 22rpx;
  font-weight: 600;
  color: #64748b;
  line-height: 1.5;
}
.pairing-item {
  display: flex;
  align-items: center;
  gap: 16rpx;
  padding: 20rpx;
  border-radius: 24rpx;
  background: #f8fafc;
  border: 2rpx solid #e2e8f0;
  margin-bottom: 12rpx;
}
.pairing-item-active {
  border-color: #1d4ed8;
  background: #eff6ff;
}
.pairing-item-icon {
  width: 56rpx;
  height: 56rpx;
  border-radius: 18rpx;
  background: #dbeafe;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}
.pairing-item-meta {
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 4rpx;
  min-width: 0;
}
.pairing-item-name {
  font-size: 26rpx;
  font-weight: 800;
  color: #0f172a;
}
.pairing-item-desc {
  font-size: 20rpx;
  font-weight: 600;
  color: #64748b;
}
.pairing-item-action {
  padding: 10rpx 24rpx;
  border-radius: 999rpx;
  background: linear-gradient(120deg, #0b50da 0%, #1496e8 100%);
  box-shadow: 0 10rpx 24rpx rgba(11, 80, 218, 0.25);
}
.pairing-item-action-text {
  font-size: 22rpx;
  font-weight: 800;
  color: #ffffff;
}
.pairing-item-tag {
  padding: 10rpx 24rpx;
  border-radius: 999rpx;
  background: #ecfdf5;
  border: 2rpx solid #a7f3d0;
}
.pairing-item-tag-text {
  font-size: 22rpx;
  font-weight: 800;
  color: #047857;
}

@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}

@keyframes enterUp {
  from {
    opacity: 0;
    transform: translateY(26rpx);
  }
  to {
    opacity: 1;
    transform: translateY(0);
  }
}
</style>
