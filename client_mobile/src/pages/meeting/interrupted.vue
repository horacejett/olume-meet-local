<template>
  <view class="page-bg">
    <view class="mask-panel">
      <view class="status-badge">
        <view class="status-dot"></view>
        <text class="status-text">连接已中断</text>
      </view>
      <view class="icon-wrap">
        <text class="icon-text">📡</text>
      </view>
      <text class="title">会议连接已中断</text>
      <text class="subtitle">{{ meetingTitle }}</text>
      <text class="description">
        请检查本地网络或录音设备连接。请先重连设备继续录音，或确认保存当前已录内容。
      </text>
      <view v-if="errorMsg" class="error-box">
        <text class="error-text">{{ errorMsg }}</text>
      </view>
      <view class="actions">
        <button class="action-btn action-primary" :disabled="submitting" @tap="resumeCurrent">
          {{ submitting === 'resume' ? '恢复中...' : '继续录音' }}
        </button>
        <button v-if="canFinish" class="action-btn action-secondary" :disabled="submitting" @tap="finishCurrent">
          {{ submitting === 'end' ? '结束中...' : '结束会议' }}
        </button>
      </view>
      <text class="hint-text">保存录音前，请勿清除小程序本地数据。</text>
    </view>
  </view>
</template>

<script setup>
import { ref } from 'vue'
import { onLoad } from '@dcloudio/uni-app'
import { getMeeting, resumeMeeting } from '@/api/meeting'
import { recordsWithoutStreaming } from '@/utils/recognition'
import { readRecording, recordingKey } from '@/utils/recordingRecovery'

const INTERRUPT_ACTION_KEY = 'meeting_interrupt_action'

const meetingId = ref('')
const meetingTitle = ref('当前会议')
const errorMsg = ref('')
const submitting = ref('')
const canFinish = ref(false)

onLoad(async (options) => {
  meetingId.value = options.id || ''
  canFinish.value = openedFromRecordingPage()
  if (options.title) {
    meetingTitle.value = decodeURIComponent(options.title)
    return
  }
  if (!meetingId.value) return
  try {
    const detail = await getMeeting(meetingId.value)
    meetingTitle.value = detail.title || '当前会议'
  } catch {
    // ignore detail fetch error
  }
})

function openedFromRecordingPage() {
  try {
    const pages = getCurrentPages()
    const previous = pages[pages.length - 2]
    return previous && previous.route === 'pages/meeting/recording'
  } catch {
    return false
  }
}

async function resumeCurrent() {
  if (!meetingId.value || submitting.value) return
  submitting.value = 'resume'
  errorMsg.value = ''
  if (openedFromRecordingPage()) {
    uni.setStorageSync(INTERRUPT_ACTION_KEY, JSON.stringify({ meetingId: meetingId.value, type: 'resume' }))
    uni.navigateBack()
    submitting.value = ''
    return
  }
  try {
    const detail = await getMeeting(meetingId.value)
    if (!recordsWithoutStreaming(detail) && !readRecording(recordingKey(meetingId.value))) {
      await resumeMeeting(meetingId.value)
    }
    uni.redirectTo({ url: `/pages/meeting/recording?id=${encodeURIComponent(meetingId.value)}` })
  } catch (e) {
    errorMsg.value = e.message || '恢复失败，请重试'
  } finally {
    submitting.value = ''
  }
}

async function finishCurrent() {
  if (!meetingId.value || submitting.value) return
  submitting.value = 'end'
  errorMsg.value = ''
  if (openedFromRecordingPage()) {
    uni.setStorageSync(INTERRUPT_ACTION_KEY, JSON.stringify({ meetingId: meetingId.value, type: 'end' }))
    uni.navigateBack()
    submitting.value = ''
    return
  }
  submitting.value = ''
  canFinish.value = false
}
</script>

<style scoped>
.page-bg {
  min-height: 100vh;
  padding: 32rpx;
  padding-top: calc(env(safe-area-inset-top) + 120rpx);
  background: linear-gradient(135deg, #eef4ff 0%, #e0f2fe 55%, #ecfdf5 100%);
  box-sizing: border-box;
}

.mask-panel {
  background: rgba(255, 255, 255, 0.92);
  border-radius: 40rpx;
  padding: 48rpx 36rpx;
  box-shadow: 0 24rpx 80rpx rgba(15, 23, 42, 0.12);
}

.status-badge {
  display: inline-flex;
  align-items: center;
  gap: 10rpx;
  padding: 10rpx 18rpx;
  border-radius: 999rpx;
  background: rgba(245, 158, 11, 0.12);
}

.status-dot {
  width: 14rpx;
  height: 14rpx;
  border-radius: 50%;
  background: #f59e0b;
}

.status-text {
  font-size: 22rpx;
  font-weight: 700;
  color: #b45309;
}

.icon-wrap {
  width: 120rpx;
  height: 120rpx;
  border-radius: 50%;
  background: #fff7ed;
  display: flex;
  align-items: center;
  justify-content: center;
  margin: 32rpx auto 24rpx;
}

.icon-text {
  font-size: 60rpx;
}

.title {
  display: block;
  text-align: center;
  font-size: 40rpx;
  font-weight: 700;
  color: #0f172a;
}

.subtitle {
  display: block;
  text-align: center;
  margin-top: 12rpx;
  font-size: 26rpx;
  color: #475569;
}

.description {
  display: block;
  margin-top: 28rpx;
  font-size: 26rpx;
  line-height: 1.7;
  color: #64748b;
  text-align: center;
}

.error-box {
  margin-top: 24rpx;
  padding: 20rpx 24rpx;
  border-radius: 24rpx;
  background: #fef2f2;
}

.error-text {
  font-size: 24rpx;
  color: #dc2626;
  line-height: 1.6;
}

.actions {
  margin-top: 36rpx;
  display: flex;
  flex-direction: column;
  gap: 20rpx;
}

.action-btn {
  height: 92rpx;
  border-radius: 24rpx;
  font-size: 28rpx;
  font-weight: 700;
  display: flex;
  align-items: center;
  justify-content: center;
}

.action-primary {
  color: #ffffff;
  background: #0b50da;
}

.action-secondary {
  color: #334155;
  background: #ffffff;
  border: 2rpx solid #e2e8f0;
}

.hint-text {
  display: block;
  margin-top: 28rpx;
  text-align: center;
  font-size: 22rpx;
  color: #94a3b8;
}
</style>
