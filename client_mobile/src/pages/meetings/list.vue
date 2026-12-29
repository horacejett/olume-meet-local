<template>
  <view class="page-root">
    <view class="glow glow-a"></view>
    <view class="glow glow-b"></view>

    <view class="status-bar" :style="{ height: navBarHeight + 'px' }"></view>

    <view class="header enter">
      <view class="header-row">
        <text class="header-title">会议列表</text>
        <view class="filter-btn glass" @tap="openFilterSheet">
          <view class="filter-icon">
            <view class="filter-line filter-line-1"></view>
            <view class="filter-line filter-line-2"></view>
            <view class="filter-line filter-line-3"></view>
          </view>
          <view v-if="hasAdvancedFilters" class="filter-dot"></view>
        </view>
      </view>

      <view class="search-bar glass enter d2">
        <view class="search-icon">
          <view class="search-icon-ring"></view>
          <view class="search-icon-handle"></view>
        </view>
        <input
          class="search-input"
          type="text"
          placeholder="搜索会议主题 / 发言人 / 日期"
          placeholder-class="search-placeholder"
          v-model="keyword"
          @input="onSearchInput"
        />
      </view>

      <view class="tabs-bar glass enter d3">
        <view
          v-for="tab in tabs"
          :key="tab.key"
          class="tab-item"
          :class="{ 'tab-item-active': currentTab === tab.key }"
          @tap="changeTab(tab.key)"
        >
          <text
            class="tab-item-text"
            :class="{ 'tab-item-text-active': currentTab === tab.key }"
          >{{ tab.label }}</text>
        </view>
      </view>
    </view>

    <scroll-view scroll-y class="list-area" @scrolltolower="loadMore">
      <view class="list-inner">
        <view v-if="loading && meetings.length === 0" class="status-text">
          <text class="status-text-copy">加载中...</text>
        </view>
        <view v-if="!loading && meetings.length === 0" class="status-text">
          <text class="status-text-copy">{{ keyword || hasAdvancedFilters ? '没有找到匹配的会议' : '暂无会议记录' }}</text>
        </view>

        <view
          v-for="item in meetings"
          :key="item.id"
          class="meeting-card glass"
          @tap="onCardTap(item)"
          @longpress="onCardLongPress(item)"
        >
          <view class="card-top">
            <view class="card-title-wrap">
              <text class="card-title">{{ item.title }}</text>
              <view v-if="item.locked" class="lock-chip">
                <text class="lock-chip-text">加密</text>
              </view>
            </view>
            <view class="badge" :class="'badge-' + item.statusKey">
              <text class="badge-text" :class="'badge-text-' + item.statusKey">{{ item.statusLabel }}</text>
            </view>
          </view>
          <text class="card-sub">{{ item.createdText }} · {{ sourceLabel(item) }} · {{ item.durationText }}</text>
          <text class="card-desc">{{ describeCard(item) }}</text>
          <view class="card-footer">
            <view v-if="item.speakerNames && item.speakerNames.length" class="name-tag-row">
              <view v-for="(name, idx) in item.speakerNames.slice(0, 4)" :key="idx" class="name-tag">
                <text class="name-tag-text">{{ name }}</text>
              </view>
              <view v-if="item.speakerNames.length > 4" class="name-tag">
                <text class="name-tag-text">+{{ item.speakerNames.length - 4 }}</text>
              </view>
            </view>
            <view v-else class="card-footer-spacer"></view>
            <view v-if="item.isOwner !== false" class="card-delete-btn" @tap.stop="confirmDeleteMeeting(item)">
              <text class="card-delete-text">删除</text>
            </view>
          </view>
        </view>

        <view v-if="loading && meetings.length > 0" class="status-text">
          <text class="status-text-copy">加载更多...</text>
        </view>
        <view v-if="!loading && noMore && meetings.length > 0" class="status-text">
          <text class="status-text-copy">— 没有更多了 —</text>
        </view>
      </view>
    </scroll-view>

    <!-- Filter Sheet -->
    <view v-if="filterSheetVisible" class="sheet-mask" @tap="closeFilterSheet"></view>
    <view v-if="filterSheetVisible" class="filter-sheet">
      <view class="sheet-header">
        <text class="sheet-title">筛选</text>
        <view class="sheet-close" @tap="closeFilterSheet">
          <text class="sheet-close-text">×</text>
        </view>
      </view>
      <view class="filter-group">
        <text class="filter-label">来源类型</text>
        <view class="filter-options">
          <view
            v-for="(opt, idx) in sourceOptions"
            :key="opt.key"
            class="filter-option"
            :class="{ 'filter-option-active': sourceIndex === idx }"
            @tap="sourceIndex = idx"
          >
            <text class="filter-option-text" :class="{ 'filter-option-text-active': sourceIndex === idx }">{{ opt.label }}</text>
          </view>
        </view>
      </view>
      <view class="filter-group">
        <text class="filter-label">创建日期</text>
        <picker mode="date" :value="dateDraft" @change="(e) => (dateDraft = e.detail.value || '')">
          <view class="filter-date-display">
            <text class="filter-date-text">{{ dateDraft || '选择日期' }}</text>
            <text class="filter-date-arrow">›</text>
          </view>
        </picker>
        <view v-if="dateDraft" class="filter-clear" @tap="dateDraft = ''">
          <text class="filter-clear-text">清除日期</text>
        </view>
      </view>
      <view class="sheet-footer">
        <view class="sheet-btn sheet-btn-ghost" @tap="resetFiltersDraft">
          <text class="sheet-btn-text-ghost">重置</text>
        </view>
        <view class="sheet-btn sheet-btn-primary" @tap="applyFilters">
          <text class="sheet-btn-text-primary">应用</text>
        </view>
      </view>
    </view>

    <!-- Password Modal -->
    <view v-if="passwordModal" class="password-mask" @tap="closePasswordModal"></view>
    <view v-if="passwordModal" class="password-modal">
      <view class="password-card">
        <text class="password-title">输入会议访问密码</text>
        <text class="password-subtitle">{{ passwordModal.title }}</text>
        <input
          class="password-input"
          type="number"
          :password="true"
          maxlength="12"
          v-model="passwordInput"
          placeholder="请输入密码"
          placeholder-class="password-placeholder"
        />
        <text v-if="passwordError" class="password-error">{{ passwordError }}</text>
        <view class="password-actions">
          <view class="password-btn password-btn-secondary" @tap="closePasswordModal">
            <text class="password-btn-text password-btn-text-secondary">取消</text>
          </view>
          <view class="password-btn password-btn-primary" @tap="submitPassword">
            <text class="password-btn-text">{{ passwordChecking ? '验证中...' : '进入会议' }}</text>
          </view>
        </view>
      </view>
    </view>
  </view>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { onShow } from '@dcloudio/uni-app'
import { deleteMeeting, getMeetings, verifyPassword } from '@/api/meeting'
import { buildMeetingListStatusParam, buildMeetingTarget } from '@/utils/meeting'
import { mapRecordingCard } from '@/utils/recordingRecovery'
import { isMeetingVerified, markMeetingVerified } from '@/utils/session'
import { getNavBarMetrics } from '@/utils/navBar'
import { isAuthenticated } from '@/utils/request'

const navBarHeight = ref(64)
const keyword = ref('')
const sourceOptions = [
  { key: 'all', label: '全部来源' },
  { key: 'REALTIME', label: '实时会议' },
  { key: 'UPLOAD', label: '录音会议' },
]
const sourceIndex = ref(0)
const date = ref('')

const tabs = [
  { key: 'all', label: '全部' },
  { key: 'progress', label: '进行中' },
  { key: 'done', label: '已完成' },
  { key: 'failed', label: '异常' },
]
const currentTab = ref('all')

const meetings = ref([])
const loading = ref(false)
const page = ref(1)
const pageSize = 12
const total = ref(0)
const noMore = ref(false)

const filterSheetVisible = ref(false)
const sourceIndexDraft = ref(0)
const dateDraft = ref('')

const passwordModal = ref(null)
const passwordInput = ref('')
const passwordError = ref('')
const passwordChecking = ref(false)
let searchTimer = null
let loadedAuthState = null
let latestLoadRequestId = 0

const hasAdvancedFilters = computed(() => Boolean(date.value || sourceIndex.value !== 0))

onMounted(() => {
  const metrics = getNavBarMetrics()
  navBarHeight.value = metrics.navBarHeight
})

onShow(() => {
  const authenticated = isAuthenticated()
  const authChanged = loadedAuthState !== null && loadedAuthState !== authenticated
  loadedAuthState = authenticated
  if (authChanged) {
    meetings.value = []
    total.value = 0
    noMore.value = false
  }
  loadMeetings(true, true)
})

function onSearchInput() {
  if (searchTimer) clearTimeout(searchTimer)
  searchTimer = setTimeout(() => {
    loadMeetings(true)
  }, 350)
}

function changeTab(tab) {
  if (currentTab.value === tab) return
  currentTab.value = tab
  loadMeetings(true)
}

function openFilterSheet() {
  sourceIndexDraft.value = sourceIndex.value
  dateDraft.value = date.value
  filterSheetVisible.value = true
}

function closeFilterSheet() {
  filterSheetVisible.value = false
}

function resetFiltersDraft() {
  sourceIndexDraft.value = 0
  dateDraft.value = ''
}

function applyFilters() {
  sourceIndex.value = sourceIndexDraft.value
  date.value = dateDraft.value
  filterSheetVisible.value = false
  loadMeetings(true)
}

function buildParams() {
  const params = { page: page.value, pageSize }
  if (keyword.value) params.keyword = keyword.value.trim()
  if (date.value) params.date = date.value
  const src = sourceOptions[sourceIndex.value]
  if (src && src.key !== 'all') params.sourceType = src.key
  const statusParam = buildMeetingListStatusParam(currentTab.value)
  if (statusParam) params.status = statusParam
  return params
}

async function loadMeetings(reset = false, force = false) {
  if (loading.value && !force) return
  const requestId = ++latestLoadRequestId
  if (reset) {
    page.value = 1
    noMore.value = false
  }
  loading.value = true
  try {
    const res = await getMeetings(buildParams())
    if (requestId !== latestLoadRequestId) return
    const items = (res.items || []).map(mapRecordingCard)
    total.value = res.total || 0
    meetings.value = reset ? items : [...meetings.value, ...items]
    noMore.value = meetings.value.length >= total.value
  } catch (e) {
    if (requestId === latestLoadRequestId) {
      uni.showToast({ title: e.message || '加载失败', icon: 'none' })
    }
  } finally {
    if (requestId === latestLoadRequestId) {
      loading.value = false
    }
  }
}

function loadMore() {
  if (noMore.value || loading.value) return
  page.value += 1
  loadMeetings(false)
}

function sourceLabel(item) {
  return item.sourceType === 'REALTIME' ? '实时会议' : '录音会议'
}

function describeCard(item) {
  if (item.hasPendingRecording) return '本机有待保存的录音，点按继续上传。'
  if (item.status === 'RECORDING') return '实时转写已关闭，结束录音后开始转写。'
  if (item.status === 'PAUSED') return '录音已暂停，请检查设备连接。'
  if (item.status === 'CREATED' && item.sourceType === 'REALTIME') return '等待开始录音。'
  if (item.status === 'COMPLETED' && item.taskType === 'TRANSCRIPT_ONLY') return '转写已完成，点按查看全文。'
  if (item.summaryText) return item.summaryText
  if (item.errorMessage) return item.errorMessage
  if (item.statusKey === 'done') return '已生成完整纪要，可进入复核、导出与分享。'
  if (item.status === 'QUEUED') return '录音已排队，稍后自动开始处理。'
  if (item.statusKey === 'recording') return '正在转写，稍后可查看全文。'
  if (item.statusKey === 'failed') return '检测到音频或处理异常，建议重新上传或从中断点继续。'
  if (item.statusKey === 'processing') return '音频上传完成，正在排队处理。'
  return '点击查看会议详情。'
}

function navigateToMeeting(item) {
  uni.navigateTo({ url: buildMeetingTarget(item) })
}

function onCardTap(item) {
  if (item.locked && !isMeetingVerified(item.id)) {
    passwordModal.value = { id: item.id, title: item.title }
    passwordInput.value = ''
    passwordError.value = ''
    return
  }
  navigateToMeeting(item)
}

function closePasswordModal() {
  passwordModal.value = null
  passwordInput.value = ''
  passwordError.value = ''
}

async function submitPassword() {
  if (!passwordModal.value) return
  if (!passwordInput.value.trim()) {
    passwordError.value = '请输入密码'
    return
  }
  passwordChecking.value = true
  passwordError.value = ''
  try {
    const result = await verifyPassword(passwordModal.value.id, passwordInput.value.trim())
    if (!result.ok) {
      passwordError.value = result.message || '密码错误'
      return
    }
    markMeetingVerified(passwordModal.value.id)
    const current = meetings.value.find((m) => m.id === passwordModal.value.id)
    const target = current || { id: passwordModal.value.id, status: 'COMPLETED', sourceType: 'UPLOAD' }
    closePasswordModal()
    navigateToMeeting(target)
  } catch (e) {
    passwordError.value = e.message || '验证失败，请重试'
  } finally {
    passwordChecking.value = false
  }
}

function confirmDeleteMeeting(item) {
  uni.showModal({
    title: '确认删除',
    content: `确定删除「${item.title}」吗？`,
    confirmColor: '#dc2626',
    success: async (modalRes) => {
      if (!modalRes.confirm) return
      try {
        await deleteMeeting(item.id)
        meetings.value = meetings.value.filter((m) => m.id !== item.id)
        total.value = Math.max(0, total.value - 1)
        uni.showToast({ title: '已删除', icon: 'success' })
      } catch (e) {
        uni.showToast({ title: e.message || '删除失败', icon: 'none' })
      }
    },
  })
}

function onCardLongPress(item) {
  if (item.isOwner === false) return
  uni.showActionSheet({
    itemList: ['删除会议'],
    success: (res) => {
      if (res.tapIndex !== 0) return
      confirmDeleteMeeting(item)
    },
  })
}
</script>

<style scoped>
page {
  background: linear-gradient(210deg, #f7fbff 0%, #eaf3ff 50%, #e7f8f2 100%);
  height: 100vh;
  overflow: hidden;
}

.page-root {
  position: relative;
  width: 100%;
  max-width: 100%;
  height: 100vh;
  overflow: hidden;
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
.d2 { animation-delay: 0.08s; }
.d3 { animation-delay: 0.14s; }

.header {
  position: relative;
  z-index: 10;
  padding: 24rpx 32rpx 20rpx;
}

.header-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.header-title {
  font-size: 48rpx;
  font-weight: 800;
  color: #0f172a;
  line-height: 1;
}

.filter-btn {
  position: relative;
  width: 88rpx;
  height: 88rpx;
  border-radius: 44rpx;
  display: flex;
  align-items: center;
  justify-content: center;
  box-shadow: 0 16rpx 40rpx rgba(30, 58, 138, 0.1);
}
.filter-icon {
  width: 36rpx;
  height: 28rpx;
  display: flex;
  flex-direction: column;
  gap: 6rpx;
  align-items: center;
}
.filter-line {
  height: 4rpx;
  border-radius: 2rpx;
  background: #2563eb;
}
.filter-line-1 { width: 100%; }
.filter-line-2 { width: 70%; }
.filter-line-3 { width: 40%; }
.filter-dot {
  position: absolute;
  top: 18rpx;
  right: 18rpx;
  width: 14rpx;
  height: 14rpx;
  border-radius: 50%;
  background: #ef4444;
  border: 3rpx solid #ffffff;
}

.search-bar {
  margin-top: 28rpx;
  height: 88rpx;
  border-radius: 28rpx;
  padding: 0 24rpx;
  display: flex;
  align-items: center;
  gap: 16rpx;
}
.search-icon {
  position: relative;
  width: 32rpx;
  height: 32rpx;
}
.search-icon-ring {
  position: absolute;
  top: 2rpx;
  left: 2rpx;
  width: 22rpx;
  height: 22rpx;
  border-radius: 11rpx;
  border: 3rpx solid #94a3b8;
  box-sizing: border-box;
}
.search-icon-handle {
  position: absolute;
  right: 2rpx;
  bottom: 2rpx;
  width: 12rpx;
  height: 3rpx;
  background: #94a3b8;
  border-radius: 2rpx;
  transform: rotate(45deg);
  transform-origin: right center;
}
.search-input {
  flex: 1;
  font-size: 26rpx;
  color: #0f172a;
  background: transparent;
}
.search-placeholder {
  color: #94a3b8;
  font-size: 26rpx;
  font-weight: 600;
}

.tabs-bar {
  margin-top: 20rpx;
  height: 76rpx;
  border-radius: 38rpx;
  padding: 6rpx;
  display: flex;
  gap: 8rpx;
}
.tab-item {
  flex: 1;
  border-radius: 32rpx;
  display: flex;
  align-items: center;
  justify-content: center;
  background: transparent;
}
.tab-item-active {
  background: #0b50da;
  box-shadow: 0 10rpx 24rpx rgba(11, 80, 218, 0.24);
}
.tab-item-text {
  font-size: 24rpx;
  font-weight: 700;
  color: #64748b;
}
.tab-item-text-active {
  color: #ffffff;
  font-weight: 800;
}

.list-area {
  flex: 1;
  min-height: 0;
  position: relative;
  z-index: 5;
  overflow: hidden;
}

.list-inner {
  padding: 24rpx 32rpx 60rpx;
  display: flex;
  flex-direction: column;
  gap: 20rpx;
}

.meeting-card {
  border-radius: 36rpx;
  padding: 28rpx;
  box-shadow: 0 16rpx 40rpx rgba(15, 23, 42, 0.06);
  display: flex;
  flex-direction: column;
  gap: 16rpx;
}

.card-top {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 16rpx;
}
.card-title-wrap {
  flex: 1;
  display: flex;
  align-items: center;
  gap: 12rpx;
  flex-wrap: wrap;
  min-width: 0;
}
.card-title {
  font-size: 30rpx;
  font-weight: 800;
  color: #0f172a;
  line-height: 1.35;
}
.lock-chip {
  padding: 4rpx 14rpx;
  border-radius: 999rpx;
  background: rgba(245, 158, 11, 0.14);
}
.lock-chip-text {
  font-size: 20rpx;
  font-weight: 700;
  color: #b45309;
}

.badge {
  flex-shrink: 0;
  padding: 8rpx 16rpx;
  border-radius: 999rpx;
  height: fit-content;
}
.badge-text {
  font-size: 20rpx;
  font-weight: 800;
  color: #0f172a;
}

.card-sub {
  font-size: 22rpx;
  font-weight: 600;
  color: #64748b;
}
.card-desc {
  font-size: 24rpx;
  font-weight: 500;
  color: #334155;
  line-height: 1.5;
}
.name-tag-row {
  flex: 1;
  display: flex;
  gap: 12rpx;
  flex-wrap: wrap;
  min-width: 0;
}
.name-tag {
  padding: 6rpx 16rpx;
  border-radius: 999rpx;
  background: #f1f5f9;
  border: 2rpx solid #e2e8f0;
}
.name-tag-text {
  font-size: 20rpx;
  font-weight: 600;
  color: #475569;
}

.card-footer {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 16rpx;
  margin-top: 4rpx;
}
.card-footer-spacer {
  flex: 1;
}
.card-delete-btn {
  flex-shrink: 0;
  padding: 10rpx 28rpx;
  border-radius: 999rpx;
  background: rgba(220, 38, 38, 0.08);
}
.card-delete-text {
  font-size: 22rpx;
  font-weight: 700;
  color: #dc2626;
}

.status-text {
  padding: 40rpx 0;
  text-align: center;
}
.status-text-copy {
  font-size: 24rpx;
  color: #94a3b8;
}

/* ── Filter Sheet ── */
.sheet-mask {
  position: fixed;
  inset: 0;
  background: rgba(15, 23, 42, 0.4);
  z-index: 80;
}
.filter-sheet {
  position: fixed;
  left: 0;
  right: 0;
  bottom: 0;
  z-index: 81;
  background: #ffffff;
  border-top-left-radius: 40rpx;
  border-top-right-radius: 40rpx;
  padding: 24rpx 32rpx calc(32rpx + env(safe-area-inset-bottom));
  box-shadow: 0 -24rpx 72rpx rgba(15, 23, 42, 0.18);
  animation: sheetUp 0.3s ease-out;
}
@keyframes sheetUp {
  from { transform: translateY(100%); }
  to { transform: translateY(0); }
}
.sheet-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 16rpx 0 24rpx;
}
.sheet-title {
  font-size: 32rpx;
  font-weight: 800;
  color: #0f172a;
}
.sheet-close {
  width: 56rpx;
  height: 56rpx;
  border-radius: 50%;
  background: #f1f5f9;
  display: flex;
  align-items: center;
  justify-content: center;
}
.sheet-close-text {
  font-size: 32rpx;
  color: #64748b;
  line-height: 1;
}
.filter-group {
  padding: 16rpx 0;
}
.filter-label {
  display: block;
  font-size: 26rpx;
  font-weight: 700;
  color: #334155;
  margin-bottom: 16rpx;
}
.filter-options {
  display: flex;
  gap: 16rpx;
  flex-wrap: wrap;
}
.filter-option {
  padding: 14rpx 26rpx;
  border-radius: 999rpx;
  background: #f8fafc;
  border: 2rpx solid #e2e8f0;
}
.filter-option-active {
  background: #eff6ff;
  border-color: #0b50da;
}
.filter-option-text {
  font-size: 24rpx;
  font-weight: 700;
  color: #475569;
}
.filter-option-text-active {
  color: #0b50da;
}
.filter-date-display {
  height: 84rpx;
  border-radius: 24rpx;
  background: #f8fafc;
  border: 2rpx solid #e2e8f0;
  padding: 0 24rpx;
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.filter-date-text {
  font-size: 26rpx;
  color: #0f172a;
}
.filter-date-arrow {
  font-size: 26rpx;
  color: #94a3b8;
}
.filter-clear {
  margin-top: 12rpx;
  padding: 12rpx 0;
}
.filter-clear-text {
  font-size: 24rpx;
  color: #0b50da;
  font-weight: 600;
}
.sheet-footer {
  margin-top: 20rpx;
  display: flex;
  gap: 16rpx;
}
.sheet-btn {
  flex: 1;
  height: 96rpx;
  border-radius: 28rpx;
  display: flex;
  align-items: center;
  justify-content: center;
}
.sheet-btn-ghost {
  background: #f1f5f9;
}
.sheet-btn-primary {
  background: #0b50da;
  box-shadow: 0 16rpx 36rpx rgba(11, 80, 218, 0.3);
}
.sheet-btn-text-ghost {
  font-size: 28rpx;
  font-weight: 700;
  color: #334155;
}
.sheet-btn-text-primary {
  font-size: 28rpx;
  font-weight: 800;
  color: #ffffff;
}

/* ── Password Modal ── */
.password-mask {
  position: fixed;
  inset: 0;
  background: rgba(15, 23, 42, 0.4);
  z-index: 90;
}
.password-modal {
  position: fixed;
  inset: 0;
  z-index: 91;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 32rpx;
}
.password-card {
  width: 100%;
  background: #ffffff;
  border-radius: 36rpx;
  padding: 40rpx 32rpx 32rpx;
  box-shadow: 0 24rpx 72rpx rgba(15, 23, 42, 0.18);
}
.password-title {
  display: block;
  font-size: 32rpx;
  font-weight: 800;
  color: #0f172a;
}
.password-subtitle {
  display: block;
  margin-top: 12rpx;
  font-size: 24rpx;
  color: #64748b;
  line-height: 1.6;
}
.password-input {
  margin-top: 28rpx;
  height: 88rpx;
  border-radius: 24rpx;
  background: #f8fafc;
  border: 2rpx solid #e2e8f0;
  padding: 0 24rpx;
  font-size: 28rpx;
  color: #0f172a;
}
.password-placeholder {
  color: #94a3b8;
}
.password-error {
  display: block;
  margin-top: 16rpx;
  font-size: 22rpx;
  color: #ef4444;
}
.password-actions {
  margin-top: 32rpx;
  display: flex;
  gap: 20rpx;
}
.password-btn {
  flex: 1;
  height: 88rpx;
  border-radius: 24rpx;
  display: flex;
  align-items: center;
  justify-content: center;
}
.password-btn-secondary {
  background: #f1f5f9;
}
.password-btn-primary {
  background: #0b50da;
}
.password-btn-text {
  font-size: 28rpx;
  font-weight: 700;
  color: #ffffff;
}
.password-btn-text-secondary {
  color: #475569;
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
