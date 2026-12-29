<template>
  <view class="overlay" @tap="onClose">
    <view class="sheet" :class="{ 'sheet-up': visible }" @tap.stop>
      <view class="handle-bar">
        <view class="handle"></view>
      </view>

      <view class="header">
        <view class="header-close" @tap="onClose">
          <text class="icon-close">×</text>
        </view>
        <text class="header-title">新建会议</text>
        <view class="header-placeholder"></view>
      </view>

      <scroll-view scroll-y class="form-scroll">
        <view class="form-content">
          <!-- Meeting name -->
          <view class="field">
            <text class="label">会议名称</text>
            <input
              class="input"
              v-model="form.title"
              placeholder="周例会-项目A"
              placeholder-class="placeholder"
            />
          </view>

          <!-- Grid: source + task -->
          <view class="grid-row">
            <view class="grid-col">
              <text class="label">会议接入方式</text>
              <picker :range="sourceOptions" :value="sourceIndex" @change="onSourceChange">
                <view class="picker-box">
                  <text class="picker-text">{{ sourceOptions[sourceIndex] }}</text>
                  <text class="picker-arrow">▾</text>
                </view>
              </picker>
            </view>
            <view class="grid-col">
              <text class="label">任务类型</text>
              <picker :range="taskOptions" :value="taskIndex" @change="onTaskChange">
                <view class="picker-box">
                  <text class="picker-text">{{ taskOptions[taskIndex] }}</text>
                  <text class="picker-arrow">▾</text>
                </view>
              </picker>
            </view>
          </view>

          <RecognitionOptions :choice="choice" :loading="loading" :warning="warning" :disabled="submitting" live
            @change="choice = $event" />

          <!-- Summary template -->
          <view v-if="taskIndex !== 1" class="field">
            <text class="label">会议总结模版</text>
            <picker
              v-if="summaryTemplates.length > 0"
              :range="templateNames"
              :value="templateIndex"
              @change="onTemplateChange"
            >
              <view class="picker-box">
                <text class="picker-text">{{ templateNames[templateIndex] }}</text>
                <text class="picker-arrow">▾</text>
              </view>
            </picker>
            <view v-else class="template-empty">
              <text class="template-empty-text">暂无可选模版，将使用系统默认总结规则</text>
            </view>
            <text v-if="selectedTemplate && selectedTemplate.description" class="template-desc">
              {{ selectedTemplate.description }}
            </text>
          </view>

          <!-- Remarks -->
          <view class="field">
            <text class="label">会议内容备注（可选）</text>
            <textarea
              class="textarea"
              v-model="form.description"
              placeholder="重点关注预算风险与排期冲突"
              placeholder-class="placeholder"
              :maxlength="500"
              auto-height
              :rows="2"
            />
          </view>

          <!-- Encryption toggle -->
          <view class="encrypt-row">
            <view class="encrypt-left">
              <view class="encrypt-icon">
                <view class="lock-body"></view>
                <view class="lock-shackle"></view>
              </view>
              <view class="encrypt-info">
                <text class="encrypt-title">访问加密保护</text>
                <text class="encrypt-sub">开启后在列表查看时需验证密码</text>
              </view>
            </view>
            <switch
              :checked="form.isEncrypted"
              color="#0b50da"
              @change="onSwitchChange"
            />
          </view>

          <!-- Password panel -->
          <view v-if="form.isEncrypted" class="password-panel">
            <view class="password-panel-header">
              <view class="password-key-icon">
                <view class="key-circle"></view>
                <view class="key-stem"></view>
                <view class="key-teeth"></view>
              </view>
              <text class="password-panel-title">设置访问密码</text>
            </view>
            <view class="pin-row">
              <input
                v-for="(_, i) in 4"
                :key="i"
                class="pin-input"
                :class="{ 'pin-error': pwdError }"
                type="number"
                :maxlength="1"
                :value="pinDigits[i]"
                :focus="focusIdx === i"
                @input="onPinInput($event, i)"
                @focus="focusIdx = i"
              />
            </view>
            <text v-if="pwdError" class="error-text">请输入4位数字密码</text>
            <text v-else class="password-tip">开启后在列表查看时需输入你设置的 4 位密码。</text>
          </view>
        </view>
      </scroll-view>

      <view class="footer">
        <view
          class="submit-btn"
          :class="{ 'btn-disabled': !canSubmit }"
          @tap="onSubmit"
        >
          <view class="submit-icon">
            <view class="mic-stick"></view>
            <view class="mic-base"></view>
          </view>
          <text class="btn-text">进入录音</text>
          <view class="btn-shine"></view>
        </view>
      </view>
    </view>
  </view>
</template>

<script setup>
import { ref, reactive, computed, onMounted } from 'vue'
import RecognitionOptions from '@/components/RecognitionOptions.vue'
import { recognitionPayload } from '@/utils/recognition'
import { useRecognition } from '@/utils/useRecognition'
import { onShow } from '@dcloudio/uni-app'
import { createMeeting, listSummaryTemplates } from '@/api/meeting'
import { buildDefaultMeetingTitle } from '@/utils/meeting'
import { AUTH_ACTIONS, consumePendingAuthorizedAction, promptPhoneLoginForAction } from '@/utils/authFlow'
import { isAuthenticated } from '@/utils/request'
import folioBleManager from '@/utils/folioBleManager'

function isFolioConnected() {
  try {
    const state = folioBleManager.getState() || {}
    return Boolean(state.connected)
  } catch (e) {
    return false
  }
}

function redirectToMineForBluetooth() {
  uni.switchTab({
    url: '/pages/mine/index',
    fail: () => {
      uni.navigateTo({ url: '/pages/mine/index' })
    },
  })
}

const visible = ref(false)

onMounted(() => {
  setTimeout(() => { visible.value = true }, 50)
  loadSummaryTemplates()
})

const { choice, ready, loading, warning, loadRecognition, resetConsent } = useRecognition(true)

onShow(async () => {
  await loadRecognition()
  // 从登录页授权返回后补拉一次模版列表
  loadSummaryTemplates()
  if (consumePendingAuthorizedAction(AUTH_ACTIONS.REALTIME_CREATE)) {
    onSubmit()
  }
})

const sourceOptions = ['蓝牙录音卡']
const sourceMap = ['EXTERNAL_AUDIO']
const sourceIndex = ref(0)

const taskOptions = ['转写与总结', '仅转写', '商务洽谈']
const taskMap = ['REALTIME_SUMMARY', 'TRANSCRIPT_ONLY', 'BUSINESS']
const taskIndex = ref(0)

// 会议总结模版（仅选择，不做在线编辑）：登录后从后端拉取启用中的模版
const summaryTemplates = ref([])
const templateIndex = ref(0)
const templatesLoaded = ref(false)

const templateNames = computed(() => summaryTemplates.value.map((t) => t.name))
const selectedTemplate = computed(() => summaryTemplates.value[templateIndex.value] || null)
const selectedTemplateId = computed(() => (selectedTemplate.value ? selectedTemplate.value.id : ''))

async function loadSummaryTemplates() {
  if (templatesLoaded.value || !isAuthenticated()) return
  try {
    const res = await listSummaryTemplates()
    const items = (res && res.items) || []
    summaryTemplates.value = items
    if (items.length > 0) {
      const defaultIdx = items.findIndex((t) => t.isDefault)
      templateIndex.value = defaultIdx >= 0 ? defaultIdx : 0
    }
    templatesLoaded.value = true
  } catch (e) {
    // 模版加载失败时静默回退到系统默认总结规则，不阻断建会流程
  }
}

function onTemplateChange(e) {
  templateIndex.value = Number(e.detail.value)
}

const form = reactive({
  title: buildDefaultMeetingTitle(),
  description: '',
  isEncrypted: false,
})

const pinDigits = ref(['', '', '', ''])
const focusIdx = ref(-1)
const pwdError = ref(false)
const submitting = ref(false)

const password = computed(() => pinDigits.value.join(''))

const canSubmit = computed(() => {
  if (!ready.value || !form.title.trim()) return false
  if (submitting.value) return false
  if (form.isEncrypted) {
    return /^\d{4}$/.test(password.value)
  }
  return true
})

function onSourceChange(e) {
  sourceIndex.value = e.detail.value
}

function onTaskChange(e) {
  taskIndex.value = e.detail.value
}

function onSwitchChange(e) {
  form.isEncrypted = e.detail.value
  if (!form.isEncrypted) {
    pinDigits.value = ['', '', '', '']
    pwdError.value = false
  }
}

function onPinInput(e, idx) {
  const val = e.detail.value.replace(/\D/g, '')
  pinDigits.value[idx] = val.slice(0, 1)
  pwdError.value = false
  if (val && idx < 3) {
    focusIdx.value = idx + 1
  }
}

function onClose() {
  visible.value = false
  setTimeout(() => { uni.navigateBack() }, 280)
}

async function onSubmit() {
  if (!canSubmit.value) return

  if (!isAuthenticated()) {
    promptPhoneLoginForAction({
      action: AUTH_ACTIONS.REALTIME_CREATE,
      title: '开始会议前需要授权',
      content: '实时会议会保存你的录音设备连接、转写内容和会议数据，请先完成微信手机号授权登录。',
    })
    return
  }

  if (form.isEncrypted && !/^\d{4}$/.test(password.value)) {
    pwdError.value = true
    return
  }

  if (!isFolioConnected()) {
    const toastDuration = 1800
    uni.showToast({
      title: '未连接蓝牙录音设备，请先在"我的"页面完成连接',
      icon: 'none',
      duration: toastDuration,
    })
    setTimeout(() => {
      redirectToMineForBluetooth()
    }, toastDuration)
    return
  }

  submitting.value = true
  try {
    const payload = {
      ...recognitionPayload(choice.value, true),
      title: form.title.trim(),
      sourceType: 'REALTIME',
      liveSource: sourceMap[sourceIndex.value],
      taskType: taskMap[taskIndex.value],
      summaryTemplateId: taskIndex === 1 ? undefined : selectedTemplateId.value || undefined,
      description: form.description.trim() || undefined,
      isEncrypted: form.isEncrypted,
      password: form.isEncrypted ? password.value : undefined,
    }
    const res = await createMeeting(payload)
    const meetingId = (res && res.data && res.data.id) || (res && res.id)
    if (!meetingId) throw new Error('创建会议失败')
    uni.navigateTo({ url: `/pages/meeting/recording?id=${meetingId}&title=${encodeURIComponent(form.title.trim())}` })
  } catch (err) {
    uni.showToast({ title: (err && err.message) || '创建失败', icon: 'none' })
  } finally {
    resetConsent()
    submitting.value = false
  }
}
</script>

<style scoped>
.overlay {
  position: fixed;
  inset: 0;
  background: rgba(15, 23, 42, 0.6);
  z-index: 999;
  display: flex;
  align-items: flex-end;
  justify-content: center;
  backdrop-filter: blur(8rpx);
}

.sheet {
  width: 100%;
  max-height: 94vh;
  background: #ffffff;
  border-radius: 40rpx 40rpx 0 0;
  box-shadow: 0 -12rpx 60rpx rgba(0, 0, 0, 0.2);
  display: flex;
  flex-direction: column;
  transform: translateY(100%);
  transition: transform 0.35s cubic-bezier(0.22, 0.68, 0, 1);
}
.sheet-up {
  transform: translateY(0);
}

.handle-bar {
  display: flex;
  justify-content: center;
  padding: 16rpx 0 4rpx;
}
.handle {
  width: 72rpx;
  height: 8rpx;
  border-radius: 4rpx;
  background: #e2e8f0;
}

.header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 16rpx 32rpx 24rpx;
  border-bottom: 2rpx solid #f1f5f9;
}
.header-close {
  width: 56rpx;
  height: 56rpx;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 50%;
  background: #f8fafc;
}
.icon-close {
  font-size: 36rpx;
  color: #94a3b8;
  line-height: 1;
}
.header-title {
  font-size: 34rpx;
  font-weight: 800;
  color: #0f172a;
}
.header-placeholder {
  width: 56rpx;
}

.form-scroll {
  flex: 1;
  max-height: 68vh;
}
.form-content {
  padding: 28rpx 32rpx 16rpx;
  display: flex;
  flex-direction: column;
  gap: 28rpx;
}

.field {
  display: flex;
  flex-direction: column;
}
.label {
  font-size: 26rpx;
  font-weight: 700;
  color: #334155;
  margin-bottom: 12rpx;
}

.input {
  height: 92rpx;
  padding: 0 28rpx;
  border: 2rpx solid #e2e8f0;
  border-radius: 28rpx;
  background: #f8fafc;
  font-size: 28rpx;
  color: #0f172a;
}

.textarea {
  min-height: 128rpx;
  padding: 20rpx 28rpx;
  border: 2rpx solid #e2e8f0;
  border-radius: 28rpx;
  background: #f8fafc;
  font-size: 28rpx;
  color: #0f172a;
  line-height: 1.6;
  width: calc(100% - 56rpx);
}
.placeholder {
  color: #94a3b8;
  font-size: 28rpx;
}

.grid-row {
  display: flex;
  gap: 24rpx;
}
.grid-col {
  flex: 1;
  display: flex;
  flex-direction: column;
  min-width: 0;
}
.picker-box {
  height: 92rpx;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 28rpx;
  border: 2rpx solid #e2e8f0;
  border-radius: 28rpx;
  background: #f8fafc;
}
.picker-text {
  font-size: 26rpx;
  color: #0f172a;
  font-weight: 500;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.picker-arrow {
  font-size: 26rpx;
  color: #94a3b8;
  margin-left: 8rpx;
}

.template-empty {
  height: 92rpx;
  display: flex;
  align-items: center;
  padding: 0 28rpx;
  border: 2rpx dashed #e2e8f0;
  border-radius: 28rpx;
  background: #f8fafc;
}
.template-empty-text {
  font-size: 24rpx;
  color: #94a3b8;
}
.template-desc {
  display: block;
  margin-top: 12rpx;
  font-size: 22rpx;
  line-height: 1.6;
  color: #64748b;
}

/* Encryption */
.encrypt-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 24rpx 28rpx;
  background: #f8fafc;
  border-radius: 28rpx;
  border: 2rpx solid #f1f5f9;
  gap: 16rpx;
}
.encrypt-left {
  display: flex;
  align-items: center;
  gap: 20rpx;
  flex: 1;
  min-width: 0;
}
.encrypt-icon {
  position: relative;
  width: 64rpx;
  height: 64rpx;
  border-radius: 20rpx;
  background: rgba(11, 80, 218, 0.12);
  flex-shrink: 0;
}
.lock-body {
  position: absolute;
  bottom: 16rpx;
  left: 50%;
  transform: translateX(-50%);
  width: 28rpx;
  height: 22rpx;
  background: #0b50da;
  border-radius: 4rpx;
}
.lock-shackle {
  position: absolute;
  top: 14rpx;
  left: 50%;
  transform: translateX(-50%);
  width: 22rpx;
  height: 18rpx;
  border: 3rpx solid #0b50da;
  border-bottom: 0;
  border-top-left-radius: 11rpx;
  border-top-right-radius: 11rpx;
  box-sizing: border-box;
}
.encrypt-info {
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 4rpx;
  min-width: 0;
}
.encrypt-title {
  font-size: 28rpx;
  font-weight: 800;
  color: #0f172a;
}
.encrypt-sub {
  font-size: 22rpx;
  color: #64748b;
}

.password-panel {
  padding: 24rpx;
  background: rgba(248, 250, 252, 0.8);
  border-radius: 28rpx;
  border: 2rpx solid #e2e8f0;
}
.password-panel-header {
  display: flex;
  align-items: center;
  gap: 12rpx;
  margin-bottom: 16rpx;
}
.password-key-icon {
  position: relative;
  width: 36rpx;
  height: 36rpx;
}
.key-circle {
  position: absolute;
  top: 6rpx;
  left: 4rpx;
  width: 16rpx;
  height: 16rpx;
  border-radius: 50%;
  border: 3rpx solid #0b50da;
  box-sizing: border-box;
}
.key-stem {
  position: absolute;
  top: 14rpx;
  left: 20rpx;
  width: 14rpx;
  height: 3rpx;
  background: #0b50da;
}
.key-teeth {
  position: absolute;
  top: 18rpx;
  left: 28rpx;
  width: 3rpx;
  height: 8rpx;
  background: #0b50da;
}
.password-panel-title {
  font-size: 26rpx;
  font-weight: 800;
  color: #0f172a;
}
.pin-row {
  display: flex;
  gap: 20rpx;
}
.pin-input {
  flex: 1;
  height: 96rpx;
  text-align: center;
  font-size: 40rpx;
  font-weight: 800;
  color: #0f172a;
  background: #ffffff;
  border: 2rpx solid #e2e8f0;
  border-radius: 24rpx;
  letter-spacing: 0.2em;
}
.pin-input.pin-error {
  border-color: #ef4444;
  background: #fef2f2;
}
.error-text {
  display: block;
  font-size: 22rpx;
  color: #ef4444;
  margin-top: 12rpx;
  font-weight: 600;
}
.password-tip {
  display: block;
  font-size: 22rpx;
  color: #64748b;
  margin-top: 12rpx;
}

.footer {
  padding: 20rpx 32rpx;
  padding-bottom: calc(20rpx + env(safe-area-inset-bottom));
  border-top: 2rpx solid #f1f5f9;
  background: #f8fafc;
}
.submit-btn {
  position: relative;
  overflow: hidden;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 12rpx;
  width: 100%;
  height: 104rpx;
  background: linear-gradient(120deg, #0b50da 0%, #1496e8 100%);
  border-radius: 32rpx;
  box-shadow: 0 16rpx 40rpx rgba(11, 80, 218, 0.25);
}
.btn-disabled {
  opacity: 0.5;
  box-shadow: none;
}
.submit-icon {
  position: relative;
  width: 32rpx;
  height: 32rpx;
}
.mic-stick {
  position: absolute;
  top: 2rpx;
  left: 50%;
  transform: translateX(-50%);
  width: 10rpx;
  height: 20rpx;
  border-radius: 6rpx;
  background: #ffffff;
}
.mic-base {
  position: absolute;
  bottom: 2rpx;
  left: 50%;
  transform: translateX(-50%);
  width: 18rpx;
  height: 8rpx;
  border-radius: 4rpx;
  background: #ffffff;
}
.btn-text {
  font-size: 30rpx;
  font-weight: 800;
  color: #ffffff;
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
@keyframes shine {
  0% { left: -130%; }
  45% { left: 145%; }
  100% { left: 145%; }
}
</style>
