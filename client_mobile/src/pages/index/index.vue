<template>
  <scroll-view class="page-root" scroll-y enhanced :show-scrollbar="false">
    <!-- Glow blobs -->
    <view class="glow glow-a"></view>
    <view class="glow glow-b"></view>

    <view class="status-bar" :style="{ height: navBarHeight + 'px' }"></view>

    <view class="main-content">
      <!-- Header -->
      <view class="header enter">
        <view class="header-left">
          <text class="header-title">智能会议助手</text>
        </view>
      </view>

      <!-- Stats -->
      <view class="stats-row enter d2">
        <view class="stat-card glass">
          <text class="stat-value">{{ weekMeetingsText }}</text>
          <text class="stat-label">本周会议</text>
        </view>
        <view class="stat-card glass">
          <text class="stat-value">{{ weekHoursText }}</text>
          <text class="stat-label">本周时长</text>
        </view>
      </view>

      <!-- Action card -->
      <view class="action-card glass enter d3">
        <view class="action-header">
          <view class="action-icon-wrap">
            <view class="action-icon-mic-stick"></view>
            <view class="action-icon-mic-base"></view>
          </view>
          <text class="action-tagline">会议录音、语音转写与纪要整理</text>
        </view>
        <view class="action-buttons">
          <view class="action-btn action-btn-primary" @tap="goMeetingCreate">
            <view class="action-btn-icon-primary">
              <view class="primary-icon-stick"></view>
              <view class="primary-icon-base"></view>
            </view>
            <text class="action-btn-text-primary">实时会议</text>
            <view class="btn-shine"></view>
          </view>
          <view class="action-btn action-btn-secondary" @tap="goMeetingImport">
            <view class="action-btn-icon-secondary">
              <view class="upload-arrow-stem"></view>
              <view class="upload-arrow-head"></view>
              <view class="upload-baseline"></view>
            </view>
            <text class="action-btn-text-secondary">上传文件</text>
          </view>
        </view>
      </view>

      <!-- Recent meetings header -->
      <view class="section-title-row enter d4">
        <text class="section-title">最近会议</text>
        <view class="section-link" @tap="goMeetingList">
          <text class="section-link-text">全部</text>
        </view>
      </view>

      <!-- Recent meeting card -->
      <view v-if="recentMeeting" class="recent-card glass enter d5" @tap="onRecentTap">
        <view class="recent-top">
          <view class="recent-icon">
            <view class="doc-icon-body"></view>
            <view class="doc-icon-fold"></view>
          </view>
          <view class="recent-meta">
            <text class="recent-title">{{ recentMeeting.title }}</text>
            <text class="recent-subtitle">{{ recentMeeting.createdText }} · {{ recentSubtitle }}</text>
          </view>
          <view class="recent-badge" :class="'recent-badge-' + recentMeeting.statusKey">
            <text class="recent-badge-text" :class="'recent-badge-text-' + recentMeeting.statusKey">
              {{ recentMeeting.statusLabel }}
            </text>
          </view>
        </view>
        <text class="recent-desc">{{ recentDescription }}</text>
        <view class="recent-actions">
          <view class="recent-btn recent-btn-primary" @tap.stop="onRecentTap">
            <text class="recent-btn-text-primary">查看纪要</text>
          </view>
          <view class="recent-btn recent-btn-ghost" @tap.stop="onExportTap">
            <text class="recent-btn-text-ghost">导出材料</text>
          </view>
        </view>
      </view>

      <view v-else class="empty-card glass enter d5">
        <text class="empty-text">暂无最近会议，创建第一场实时会议或上传录音试试看</text>
      </view>
    </view>
  </scroll-view>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { onShow } from '@dcloudio/uni-app'
import { getMeetings } from '@/api/meeting'
import { buildMeetingTarget, formatDuration, parseMeetingDate } from '@/utils/meeting'
import { mapRecordingCard } from '@/utils/recordingRecovery'
import { getNavBarMetrics } from '@/utils/navBar'

const navBarHeight = ref(64)
const weekMeetings = ref(0)
const weekDurationSec = ref(0)
const recentMeeting = ref(null)
let latestLoadRequestId = 0

const weekMeetingsText = computed(() => String(weekMeetings.value || 0))
const weekHoursText = computed(() => {
  if (!weekDurationSec.value) return '0h'
  const hours = weekDurationSec.value / 3600
  if (hours >= 10) return `${Math.round(hours)}h`
  if (hours >= 1) return `${hours.toFixed(1)}h`
  const minutes = Math.round(weekDurationSec.value / 60)
  return `${minutes}m`
})

const recentSubtitle = computed(() => {
  const m = recentMeeting.value
  if (!m) return ''
  const kind = m.sourceType === 'REALTIME' ? '实时会议' : '录音会议'
  if (m.statusKey === 'done') return `${kind} · 已完成`
  if (m.statusKey === 'recording') return `${kind} · ${m.statusLabel}`
  if (m.statusKey === 'failed') return `${kind} · 已中断`
  return kind
})

const recentDescription = computed(() => {
  const m = recentMeeting.value
  if (!m) return ''
  if (m.hasPendingRecording) return '本机有待保存的录音，点按继续上传。'
  if (m.status === 'RECORDING') return '实时转写已关闭，结束录音后开始转写。'
  if (m.status === 'PAUSED') return '录音已暂停，请检查设备连接。'
  if (m.status === 'COMPLETED' && m.taskType === 'TRANSCRIPT_ONLY') return '转写已完成，点按查看全文。'
  if (m.summaryText) return m.summaryText
  if (m.statusKey === 'done') return '已整理完整会议纪要，可直接查看结论、决策与行动项。'
  if (m.statusKey === 'recording') return '正在转写，稍后可查看全文。'
  if (m.statusKey === 'failed') return '会议中断，支持从中断点继续录音或重新上传音频。'
  return '打开查看会议详情、转写与纪要。'
})

onMounted(() => {
  const metrics = getNavBarMetrics()
  navBarHeight.value = metrics.navBarHeight
})

onShow(() => {
  loadMeetings()
})

async function loadMeetings() {
  const requestId = ++latestLoadRequestId
  try {
    const res = await getMeetings({ page: 1, pageSize: 20 })
    if (requestId !== latestLoadRequestId) return
    const items = Array.isArray(res.items) ? res.items : []
    const mapped = items.map(mapRecordingCard)

    // Stats: within last 7 days
    const weekAgo = Date.now() - 7 * 24 * 3600 * 1000
    let cnt = 0
    let durSec = 0
    mapped.forEach((m) => {
      const ts = parseMeetingDate(m.createdAt || 0).getTime()
      if (Number.isFinite(ts) && ts >= weekAgo) {
        cnt += 1
        durSec += Number(m.durationSec || 0)
      }
    })
    weekMeetings.value = cnt
    weekDurationSec.value = durSec
    recentMeeting.value = mapped.length > 0 ? mapped[0] : null
  } catch (e) {
    /* ignore fetch errors to keep page usable */
  }
}

function goMeetingList() {
  uni.switchTab({ url: '/pages/meetings/list' })
}

function goMeetingCreate() {
  uni.navigateTo({ url: '/pages/meeting/create' })
}

function goMeetingImport() {
  uni.navigateTo({ url: '/pages/meeting/import' })
}

function onRecentTap() {
  const m = recentMeeting.value
  if (!m) return
  uni.navigateTo({ url: buildMeetingTarget(m) })
}

function onExportTap() {
  const m = recentMeeting.value
  if (!m) return
  uni.navigateTo({ url: buildMeetingTarget(m) + '&panel=export' })
}

// Suppress unused import warning while keeping util available
void formatDuration
</script>

<style scoped>
page {
  background: linear-gradient(210deg, #f6faff 0%, #eaf3ff 48%, #e7f8f2 100%);
  min-height: 100vh;
}

.page-root {
  position: relative;
  width: 100%;
  max-width: 100%;
  min-height: 100vh;
  overflow-x: hidden;
  background: linear-gradient(210deg, #f6faff 0%, #eaf3ff 48%, #e7f8f2 100%);
}

.status-bar {
  width: 100%;
}

/* ── Glow blobs ── */
.glow {
  position: absolute;
  border-radius: 999rpx;
  opacity: 0.6;
  z-index: 0;
  pointer-events: none;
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
  bottom: 200rpx;
  left: -140rpx;
  background: rgba(14, 165, 233, 0.16);
  filter: blur(40px);
}

/* ── Main ── */
.main-content {
  position: relative;
  z-index: 10;
  padding: 0 32rpx 60rpx;
  padding-top: 0;
}

/* ── Glass surface ── */
.glass {
  background: rgba(255, 255, 255, 0.82);
  border: 2rpx solid rgba(255, 255, 255, 0.95);
  box-shadow: 0 24rpx 60rpx rgba(30, 58, 138, 0.1);
}

/* ── Enter animation ── */
.enter {
  opacity: 0;
  transform: translateY(36rpx);
  animation: enterUp 0.55s ease-out forwards;
}
.d2 { animation-delay: 0.06s; }
.d3 { animation-delay: 0.12s; }
.d4 { animation-delay: 0.18s; }
.d5 { animation-delay: 0.22s; }

/* ── Header ── */
.header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  padding: 8rpx 0 0;
}
.header-left {
  display: flex;
  flex-direction: column;
}
.header-title {
  font-size: 48rpx;
  font-weight: 800;
  color: #0f172a;
  line-height: 1;
}

/* ── Stats ── */
.stats-row {
  margin-top: 68rpx;
  display: flex;
  gap: 20rpx;
}
.stat-card {
  flex: 1;
  height: 168rpx;
  border-radius: 36rpx;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  box-shadow: 0 16rpx 40rpx rgba(30, 58, 138, 0.08);
}
.stat-value {
  font-size: 56rpx;
  font-weight: 800;
  color: #0f172a;
  line-height: 1;
}
.stat-label {
  margin-top: 14rpx;
  font-size: 22rpx;
  font-weight: 600;
  color: #64748b;
}

/* ── Action card ── */
.action-card {
  margin-top: 32rpx;
  border-radius: 48rpx;
  padding: 30rpx;
  box-shadow: 0 28rpx 72rpx rgba(30, 64, 175, 0.12);
}
.action-header {
  display: flex;
  align-items: center;
  gap: 24rpx;
}
.action-icon-wrap {
  position: relative;
  width: 100rpx;
  height: 100rpx;
  border-radius: 32rpx;
  background: linear-gradient(135deg, #1d4ed8 0%, #0ea5e9 100%);
  box-shadow: 0 12rpx 28rpx rgba(29, 78, 216, 0.25);
}
.action-icon-mic-stick {
  position: absolute;
  top: 24rpx;
  left: 50%;
  transform: translateX(-50%);
  width: 24rpx;
  height: 34rpx;
  border-radius: 12rpx;
  background: #ffffff;
}
.action-icon-mic-base {
  position: absolute;
  bottom: 24rpx;
  left: 50%;
  transform: translateX(-50%);
  width: 40rpx;
  height: 12rpx;
  border-radius: 6rpx;
  background: #ffffff;
}
.action-tagline {
  flex: 1;
  font-size: 24rpx;
  line-height: 1.5;
  color: #475569;
  font-weight: 500;
}

.action-buttons {
  margin-top: 28rpx;
  display: flex;
  gap: 20rpx;
}
.action-btn {
  position: relative;
  flex: 1;
  height: 104rpx;
  border-radius: 32rpx;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 14rpx;
  overflow: hidden;
}
.action-btn-primary {
  background: linear-gradient(120deg, #0b50da 0%, #1496e8 100%);
  box-shadow: 0 16rpx 40rpx rgba(11, 80, 218, 0.3);
}
.action-btn-secondary {
  background: #eff6ff;
  border: 2rpx solid #bfdbfe;
}
.action-btn-text-primary {
  color: #ffffff;
  font-size: 30rpx;
  font-weight: 800;
}
.action-btn-text-secondary {
  color: #1d4ed8;
  font-size: 30rpx;
  font-weight: 800;
}

.action-btn-icon-primary,
.action-btn-icon-secondary {
  position: relative;
  width: 34rpx;
  height: 34rpx;
}
.primary-icon-stick {
  position: absolute;
  top: 4rpx;
  left: 50%;
  transform: translateX(-50%);
  width: 10rpx;
  height: 20rpx;
  border-radius: 6rpx;
  background: #ffffff;
}
.primary-icon-base {
  position: absolute;
  bottom: 4rpx;
  left: 50%;
  transform: translateX(-50%);
  width: 16rpx;
  height: 6rpx;
  border-radius: 3rpx;
  background: #ffffff;
}
.upload-arrow-stem {
  position: absolute;
  left: 50%;
  transform: translateX(-50%);
  top: 6rpx;
  width: 4rpx;
  height: 20rpx;
  background: #1d4ed8;
}
.upload-arrow-head {
  position: absolute;
  top: 2rpx;
  left: 50%;
  transform: translateX(-50%) rotate(45deg);
  width: 14rpx;
  height: 14rpx;
  border-left: 3rpx solid #1d4ed8;
  border-top: 3rpx solid #1d4ed8;
}
.upload-baseline {
  position: absolute;
  bottom: 4rpx;
  left: 0;
  right: 0;
  height: 4rpx;
  background: #1d4ed8;
  border-radius: 2rpx;
}

.btn-shine {
  position: absolute;
  top: 0;
  left: -130%;
  width: 60%;
  height: 100%;
  background: linear-gradient(
    90deg,
    transparent,
    rgba(255, 255, 255, 0.32),
    transparent
  );
  animation: shine 3.6s ease-in-out infinite;
}

/* ── Section title ── */
.section-title-row {
  margin-top: 44rpx;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 8rpx;
}
.section-title {
  font-size: 36rpx;
  font-weight: 800;
  color: #0f172a;
}
.section-link {
  padding: 8rpx 6rpx;
}
.section-link-text {
  font-size: 24rpx;
  font-weight: 700;
  color: #2563eb;
}

/* ── Recent meeting card ── */
.recent-card {
  margin-top: 20rpx;
  border-radius: 44rpx;
  padding: 32rpx;
  box-shadow: 0 24rpx 60rpx rgba(15, 23, 42, 0.08);
}
.recent-top {
  display: flex;
  gap: 20rpx;
  align-items: flex-start;
}
.recent-icon {
  position: relative;
  width: 72rpx;
  height: 72rpx;
  border-radius: 24rpx;
  background: #dbeafe;
  flex-shrink: 0;
}
.doc-icon-body {
  position: absolute;
  top: 16rpx;
  left: 50%;
  transform: translateX(-50%);
  width: 30rpx;
  height: 40rpx;
  border: 3rpx solid #1d4ed8;
  border-radius: 4rpx;
}
.doc-icon-fold {
  position: absolute;
  top: 16rpx;
  right: 20rpx;
  width: 10rpx;
  height: 10rpx;
  border-bottom: 3rpx solid #1d4ed8;
  border-left: 3rpx solid #1d4ed8;
}
.recent-meta {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 8rpx;
}
.recent-title {
  font-size: 30rpx;
  font-weight: 800;
  color: #0f172a;
  line-height: 1.35;
}
.recent-subtitle {
  font-size: 22rpx;
  font-weight: 600;
  color: #64748b;
}
.recent-badge {
  flex-shrink: 0;
  padding: 10rpx 16rpx;
  border-radius: 999rpx;
  height: fit-content;
}
.recent-badge-done { background: #ecfdf5; }
.recent-badge-recording { background: #e0f2fe; }
.recent-badge-processing { background: #fff7ed; }
.recent-badge-failed { background: #fef2f2; }
.recent-badge-text {
  font-size: 20rpx;
  font-weight: 800;
}
.recent-badge-text-done { color: #047857; }
.recent-badge-text-recording { color: #0369a1; }
.recent-badge-text-processing { color: #c2410c; }
.recent-badge-text-failed { color: #b91c1c; }

.recent-desc {
  display: block;
  margin-top: 20rpx;
  font-size: 24rpx;
  line-height: 1.6;
  color: #475569;
  font-weight: 500;
}

.recent-actions {
  margin-top: 24rpx;
  display: flex;
  gap: 16rpx;
}
.recent-btn {
  flex: 1;
  height: 72rpx;
  border-radius: 24rpx;
  display: flex;
  align-items: center;
  justify-content: center;
}
.recent-btn-primary {
  background: #eff6ff;
}
.recent-btn-ghost {
  background: #f8fafc;
  border: 2rpx solid #e2e8f0;
}
.recent-btn-text-primary {
  font-size: 24rpx;
  font-weight: 800;
  color: #1d4ed8;
}
.recent-btn-text-ghost {
  font-size: 24rpx;
  font-weight: 800;
  color: #334155;
}

.empty-card {
  margin-top: 20rpx;
  border-radius: 44rpx;
  padding: 48rpx 32rpx;
  display: flex;
  align-items: center;
  justify-content: center;
  box-shadow: 0 24rpx 60rpx rgba(15, 23, 42, 0.06);
}
.empty-text {
  font-size: 26rpx;
  font-weight: 500;
  color: #64748b;
}

/* ── Keyframes ── */
@keyframes enterUp {
  from {
    opacity: 0;
    transform: translateY(36rpx);
  }
  to {
    opacity: 1;
    transform: translateY(0);
  }
}
@keyframes shine {
  0% { left: -130%; }
  45% { left: 145%; }
  100% { left: 145%; }
}
</style>
