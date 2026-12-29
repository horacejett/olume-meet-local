<template>
  <view class="overlay" @tap="close">
    <view class="sheet" :class="{ 'sheet-enter': mounted }" @tap.stop>
      <!-- Handle -->
      <view class="handle-bar">
        <view class="handle"></view>
      </view>

      <!-- Header -->
      <view class="sheet-header">
        <text class="sheet-title">导入本地音视频</text>
        <view class="close-btn" @tap="close">
          <text class="close-icon">✕</text>
        </view>
      </view>

      <!-- Scrollable Content -->
      <scroll-view scroll-y class="sheet-body">
        <view class="sheet-content">
          <!-- Upload Area -->
          <view class="upload-area" @tap="chooseFile">
            <view class="upload-icon-wrap">
              <view class="cloud-icon">
                <view class="cloud-body-l"></view>
                <view class="cloud-body-m"></view>
                <view class="cloud-body-r"></view>
                <view class="cloud-base"></view>
                <view class="cloud-arrow-stem"></view>
                <view class="cloud-arrow-head"></view>
              </view>
            </view>
            <text class="upload-title">点击或拖拽音视频文件至此</text>
            <text class="upload-hint">支持 mp3, wav, mp4, m4a 等主流格式</text>
            <view v-if="!selectedFile" class="upload-btn" @tap.stop="chooseFile">
              <text class="upload-btn-text">选择文件</text>
            </view>
            <view v-else class="file-info">
              <text class="file-name">{{ selectedFile.name }}</text>
              <view class="file-remove" @tap.stop="removeFile">
                <text class="file-remove-text">移除</text>
              </view>
            </view>
          </view>

          <!-- Task Type -->
          <view v-if="choice.recognitionEngine === 'local'" class="section">
            <text class="section-label">任务类型</text>
            <view class="radio-grid">
              <view
                class="radio-card"
                :class="{ 'radio-card-active': taskType === 'normal' }"
                @tap="taskType = 'normal'"
              >
                <view class="radio-dot-wrap">
                  <view class="radio-dot" :class="{ 'radio-dot-checked': taskType === 'normal' }">
                    <view v-if="taskType === 'normal'" class="radio-dot-inner"></view>
                  </view>
                </view>
                <text class="radio-label">普通会议</text>
                <text class="radio-desc">适用于标准普通话会议</text>
              </view>
              <view
                class="radio-card"
                :class="{ 'radio-card-active': taskType === 'dialect' }"
                @tap="taskType = 'dialect'"
              >
                <view class="radio-dot-wrap">
                  <view class="radio-dot" :class="{ 'radio-dot-checked': taskType === 'dialect' }">
                    <view v-if="taskType === 'dialect'" class="radio-dot-inner"></view>
                  </view>
                </view>
                <text class="radio-label">方言会议</text>
                <text class="radio-desc">仅支持陕西话</text>
              </view>
            </view>
          </view>

          <RecognitionOptions :choice="choice" :loading="loading" :warning="warning" :disabled="submitting"
            @change="choice = $event" />

          <!-- Summary Template -->
          <view class="section">
            <text class="section-label">会议总结模版</text>
            <picker
              v-if="summaryTemplates.length > 0"
              :range="templateNames"
              :value="templateIndex"
              @change="onTemplateChange"
            >
              <view class="template-picker">
                <text class="template-picker-text">{{ templateNames[templateIndex] }}</text>
                <text class="template-picker-arrow">▾</text>
              </view>
            </picker>
            <view v-else class="template-empty">
              <text class="template-empty-text">暂无可选模版，将使用系统默认总结规则</text>
            </view>
            <text v-if="selectedTemplate && selectedTemplate.description" class="template-desc">
              {{ selectedTemplate.description }}
            </text>
          </view>

          <!-- Encryption Toggle -->
          <view class="encrypt-row">
            <view class="encrypt-info">
              <text class="encrypt-title">访问加密保护</text>
              <text class="encrypt-desc">开启后在列表查看时需验证密码</text>
            </view>
            <switch :checked="encrypted" color="#0b50da" @change="onEncryptChange" />
          </view>

          <!-- Password Panel -->
          <view v-if="encrypted" class="password-panel">
            <view class="password-header">
              <view class="password-key-icon">
                <view class="key-circle"></view>
                <view class="key-stem"></view>
                <view class="key-teeth"></view>
              </view>
              <text class="password-label">设置访问密码</text>
            </view>
            <input
              class="password-input"
              type="number"
              :password="true"
              maxlength="4"
              v-model="password"
              placeholder="请输入 4 位密码"
              placeholder-class="password-placeholder"
              @input="onPasswordInput"
            />
            <text v-if="passwordError" class="password-error">{{ passwordError }}</text>
            <text class="password-hint">开启后在列表查看时需输入你设置的 4 位密码。</text>
          </view>
        </view>
      </scroll-view>

      <!-- Footer -->
      <view class="sheet-footer">
        <view class="submit-btn" :class="{ 'submit-btn-disabled': !ready || !selectedFile || submitting || (encrypted && !/^\d{4}$/.test(password)) }" @tap="submit">
          <text class="submit-btn-text">{{ submitting ? '解析中...' : '开始解析' }}</text>
        </view>
      </view>

      <!-- Safe area bottom -->
      <view class="safe-bottom"></view>
    </view>
  </view>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import RecognitionOptions from '@/components/RecognitionOptions.vue'
import { recognitionPayload } from '@/utils/recognition'
import { useRecognition } from '@/utils/useRecognition'
import { onShow } from '@dcloudio/uni-app'
import { createMeeting, uploadAudio, startProcessing, ensureOffline, listSummaryTemplates, updateMeeting } from '@/api/meeting'
import { AUTH_ACTIONS, consumePendingAuthorizedAction, promptPhoneLoginForAction } from '@/utils/authFlow'
import { isAuthenticated } from '@/utils/request'

const MINIAPP_FILE_EXTENSIONS = ['mp3', 'wav', 'mp4', 'm4a', 'aac', 'flac', 'ogg', 'webm']
const H5_FILE_EXTENSIONS = ['.mp3', '.wav', '.mp4', '.m4a', '.aac', '.flac', '.ogg', '.webm']

const mounted = ref(false)
const taskType = ref('normal')
const encrypted = ref(false)
const password = ref('')
const passwordError = ref('')
const selectedFile = ref(null)
const submitting = ref(false)

// 会议总结模版（仅选择，不做预览与编辑）：登录后从后端拉取启用中的模版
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
    // 模版加载失败时静默回退到系统默认总结规则，不阻断导入流程
  }
}

function onTemplateChange(e) {
  templateIndex.value = Number(e.detail.value)
}

onMounted(() => {
  setTimeout(() => {
    mounted.value = true
  }, 50)
  loadSummaryTemplates()
})

const { choice, ready, loading, warning, loadRecognition, resetConsent } = useRecognition()

onShow(async () => {
  await loadRecognition()
  // 从登录页授权返回后补拉一次模版列表
  loadSummaryTemplates()
  if (consumePendingAuthorizedAction(AUTH_ACTIONS.UPLOAD_CREATE)) {
    submit()
  }
})

function close() {
  if (submitting.value) return
  uni.navigateBack({ fail: () => uni.switchTab({ url: '/pages/index/index' }) })
}

function chooseFile() {
  if (submitting.value) return
  // #ifdef H5
  uni.chooseFile({
    count: 1,
    extension: H5_FILE_EXTENSIONS,
    success(res) {
      const file = res?.tempFiles?.[0]
      if (!file) return
      resetConsent()
      selectedFile.value = {
        name: file.name || '未命名文件',
        path: file.path || '',
        size: file.size || 0,
        uploadSource: file,
      }
    },
    fail(err) {
      uni.showToast({ title: err?.errMsg || '选择文件失败', icon: 'none' })
    },
  })
  // #endif

  // #ifndef H5
  uni.chooseMessageFile({
    count: 1,
    type: 'file',
    extension: MINIAPP_FILE_EXTENSIONS,
    success(res) {
      const file = res?.tempFiles?.[0]
      if (!file) return
      resetConsent()
      selectedFile.value = {
        name: file.name,
        path: file.path,
        size: file.size,
        uploadSource: file.path,
      }
    },
    fail(err) {
      uni.showToast({ title: err?.errMsg || '选择文件失败', icon: 'none' })
    },
  })
  // #endif
}

function removeFile() {
  if (submitting.value) return
  resetConsent()
  selectedFile.value = null
}

// #ifndef H5
// uni.uploadFile 的 multipart `Content-Disposition: filename=` 取自 filePath 的临时文件名，
// 应用层控制不到。若该临时名含中文/空格，部分微信版本会算错 Content-Length，导致服务端
// 一直等剩余字节、最终 120s 超时（uploadFile:fail timeout）。
// 故上传前把文件复制到 USER_DATA_PATH 下的纯 ASCII 文件名再传；原始名仅经 formData.fileName
// （已 encodeURIComponent，服务端 unquote 还原）上送。复制失败则回退原路径，绝不阻断上传。
async function toAsciiTempPath(srcPath, originalName) {
  try {
    const base = (typeof wx !== 'undefined' && wx.env && wx.env.USER_DATA_PATH) || ''
    if (!base || !srcPath) return srcPath
    const dot = (originalName || '').lastIndexOf('.')
    const ext = dot >= 0 ? originalName.slice(dot + 1).toLowerCase().replace(/[^a-z0-9]/g, '') : 'dat'
    const destPath = `${base}/upload_${Date.now()}.${ext || 'dat'}`
    await new Promise((resolve, reject) =>
      uni.getFileSystemManager().copyFile({ srcPath, destPath, success: resolve, fail: reject }))
    return destPath
  } catch (e) {
    console.warn('[import] ascii temp copy failed, fallback to src path', e)
    return srcPath
  }
}
// #endif

function onEncryptChange(e) {
  encrypted.value = e.detail.value
  if (!e.detail.value) {
    password.value = ''
    passwordError.value = ''
  }
}

function onPasswordInput(e) {
  const val = (e.detail.value || '').replace(/\D/g, '').slice(0, 4)
  password.value = val
  if (!val) {
    passwordError.value = '请先设置会议访问密码'
  } else if (val.length < 4) {
    passwordError.value = '密码需为 4 位数字'
  } else {
    passwordError.value = ''
  }
}

async function submit() {
  if (!ready.value || !selectedFile.value || submitting.value) return
  if (!isAuthenticated()) {
    promptPhoneLoginForAction({
      action: AUTH_ACTIONS.UPLOAD_CREATE,
      title: '导入文件前需要授权',
      content: '导入文件会创建你的会议记录并上传音视频，请先完成微信手机号授权登录。',
    })
    return
  }
  if (encrypted.value && !/^\d{4}$/.test(password.value)) {
    passwordError.value = password.value ? '密码需为 4 位数字' : '请先设置会议访问密码'
    return
  }
  submitting.value = true
  let uploadHintVisible = false
  let meetingId = ''
  let uploaded = false

  try {
    // 后台预热离线模型，不阻塞上传与跳转：FunASR/总结服务首次启动可能耗时较久，
    // 若在此 await 会卡住「解析中」并导致后续上传接口迟迟无法调用。
    const recognition = recognitionPayload(choice.value)
    if (recognition.recognitionEngine === 'local') ensureOffline().catch(() => {})

    const meetingRes = await createMeeting({
      ...recognition,
      title: selectedFile.value.name.replace(/\.[^/.]+$/, ''),
      sourceType: 'UPLOAD',
      taskType: recognition.recognitionEngine === 'local' && taskType.value === 'dialect' ? 'DIALECT' : 'REALTIME_SUMMARY',
      summaryTemplateId: selectedTemplateId.value || undefined,
      isEncrypted: encrypted.value,
      password: encrypted.value ? password.value : undefined,
    })
    meetingId = meetingRes.data?.id || meetingRes.id
    if (!meetingId) throw new Error('创建会议失败')

    let uploadPath = selectedFile.value.uploadSource || selectedFile.value.path
    let cleanupPath = ''
    // #ifndef H5
    console.log('[import] tempFile:', selectedFile.value.path, selectedFile.value.name, selectedFile.value.size)
    const ascii = await toAsciiTempPath(selectedFile.value.path, selectedFile.value.name)
    if (ascii && ascii !== selectedFile.value.path) {
      uploadPath = ascii
      cleanupPath = ascii
    }
    // #endif

    // toast 最长约 10s，大文件上传可达 120s；用带遮罩的 loading 持续提示直至上传完成。
    uni.showLoading({ title: '正在上传中', mask: true })
    uploadHintVisible = true

    try {
      await uploadAudio(meetingId, uploadPath, undefined, selectedFile.value.name)
      uploaded = true
    } finally {
      // #ifndef H5
      if (cleanupPath) {
        try {
          uni.getFileSystemManager().unlink({ filePath: cleanupPath, success() {}, fail() {} })
        } catch (e) {}
      }
      // #endif
    }

    uni.hideLoading()
    uploadHintVisible = false

    await startProcessing(meetingId)

    uni.redirectTo({ url: `/pages/meeting/detail?id=${meetingId}` })
  } catch (err) {
    if (uploadHintVisible) {
      uni.hideLoading()
      uploadHintVisible = false
    }
    if (meetingId && !uploaded) {
      try {
        await updateMeeting(meetingId, {
          status: 'FAILED',
          errorCode: 'AUDIO_UPLOAD_INCOMPLETE',
          errorMessage: '音频未完整上传',
        })
      } catch (e) { /* ignore */ }
    }
    uni.showToast({ title: err.message || '解析失败，请重试', icon: 'none' })
  } finally {
    resetConsent()
    submitting.value = false
  }
}
</script>

<style scoped>
.overlay {
  position: fixed;
  top: 0;
  left: 0;
  right: 0;
  bottom: 0;
  z-index: 999;
  background: rgba(15, 23, 42, 0.4);
  display: flex;
  flex-direction: column;
  justify-content: flex-end;
}

/* Sheet slide-up animation */
@keyframes sheet-in {
  from {
    opacity: 0;
    transform: translateY(72rpx);
  }
  to {
    opacity: 1;
    transform: translateY(0);
  }
}

.sheet {
  background: #ffffff;
  border-top-left-radius: 32rpx;
  border-top-right-radius: 32rpx;
  box-shadow: 0 -8rpx 60rpx rgba(15, 23, 42, 0.12);
  display: flex;
  flex-direction: column;
  max-height: 90vh;
  opacity: 0;
  transform: translateY(72rpx);
}

.sheet-enter {
  animation: sheet-in 0.48s ease-out forwards;
}

/* Handle */
.handle-bar {
  display: flex;
  justify-content: center;
  align-items: center;
  height: 40rpx;
  padding-top: 8rpx;
}

.handle {
  width: 80rpx;
  height: 10rpx;
  border-radius: 10rpx;
  background: #e2e8f0;
}

/* Header */
.sheet-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 16rpx 32rpx;
  border-bottom: 2rpx solid #f1f5f9;
}

.sheet-title {
  font-size: 32rpx;
  font-weight: 700;
  color: #0f172a;
}

.close-btn {
  width: 56rpx;
  height: 56rpx;
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
}

.close-icon {
  font-size: 32rpx;
  color: #94a3b8;
}

/* Body */
.sheet-body {
  flex: 1;
  max-height: 60vh;
}

.sheet-content {
  padding: 24rpx;
  display: flex;
  flex-direction: column;
  gap: 24rpx;
}

/* Upload Area */
.upload-area {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 20rpx;
  border: 4rpx dashed #cbd5e1;
  border-radius: 24rpx;
  background: rgba(248, 250, 252, 0.5);
  padding: 40rpx 32rpx;
}

.upload-icon-wrap {
  width: 96rpx;
  height: 96rpx;
  border-radius: 50%;
  background: rgba(11, 80, 218, 0.1);
  display: flex;
  align-items: center;
  justify-content: center;
}

.cloud-icon {
  position: relative;
  width: 56rpx;
  height: 56rpx;
}
.cloud-body-l,
.cloud-body-m,
.cloud-body-r {
  position: absolute;
  border-radius: 50%;
  background: #0b50da;
}
.cloud-body-l {
  left: 4rpx;
  top: 20rpx;
  width: 16rpx;
  height: 16rpx;
}
.cloud-body-m {
  left: 14rpx;
  top: 12rpx;
  width: 24rpx;
  height: 24rpx;
}
.cloud-body-r {
  right: 4rpx;
  top: 18rpx;
  width: 18rpx;
  height: 18rpx;
}
.cloud-base {
  position: absolute;
  left: 4rpx;
  right: 4rpx;
  top: 30rpx;
  height: 10rpx;
  background: #0b50da;
  border-radius: 4rpx;
}
.cloud-arrow-stem {
  position: absolute;
  left: 50%;
  top: 22rpx;
  transform: translateX(-50%);
  width: 4rpx;
  height: 16rpx;
  background: #ffffff;
}
.cloud-arrow-head {
  position: absolute;
  top: 18rpx;
  left: 50%;
  transform: translateX(-50%) rotate(-45deg);
  width: 12rpx;
  height: 12rpx;
  border-left: 3rpx solid #ffffff;
  border-top: 3rpx solid #ffffff;
}

.upload-title {
  font-size: 28rpx;
  font-weight: 600;
  color: #0f172a;
  text-align: center;
}

.upload-hint {
  font-size: 24rpx;
  color: #64748b;
  text-align: center;
}

.upload-btn {
  background: #0b50da;
  border-radius: 16rpx;
  padding: 16rpx 48rpx;
}

.upload-btn-text {
  font-size: 28rpx;
  font-weight: 600;
  color: #ffffff;
}

/* File info (when selected) */
.file-info {
  display: flex;
  align-items: center;
  gap: 16rpx;
  background: #f0f4ff;
  border-radius: 16rpx;
  padding: 16rpx 24rpx;
}

.file-name {
  font-size: 26rpx;
  font-weight: 500;
  color: #0b50da;
  max-width: 400rpx;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.file-remove {
  padding: 4rpx 16rpx;
  border-radius: 8rpx;
  background: rgba(239, 68, 68, 0.1);
}

.file-remove-text {
  font-size: 22rpx;
  color: #ef4444;
  font-weight: 500;
}

/* Task Type Section */
.section {
  display: flex;
  flex-direction: column;
  gap: 16rpx;
}

.section-label {
  font-size: 28rpx;
  font-weight: 700;
  color: #0f172a;
}

.radio-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 20rpx;
}

.radio-card {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8rpx;
  border: 2rpx solid #e2e8f0;
  border-radius: 16rpx;
  padding: 20rpx 12rpx;
  text-align: center;
  transition: border-color 0.2s ease, background-color 0.2s ease;
}

.radio-card-active {
  border-color: #0b50da;
  background: rgba(11, 80, 218, 0.04);
}

.radio-dot-wrap {
  margin-bottom: 4rpx;
}

.radio-dot {
  width: 36rpx;
  height: 36rpx;
  border-radius: 50%;
  border: 4rpx solid #cbd5e1;
  display: flex;
  align-items: center;
  justify-content: center;
  transition: border-color 0.2s ease;
}

.radio-dot-checked {
  border-color: #0b50da;
}

.radio-dot-inner {
  width: 18rpx;
  height: 18rpx;
  border-radius: 50%;
  background: #0b50da;
}

.radio-label {
  font-size: 28rpx;
  font-weight: 600;
  color: #0f172a;
}

.radio-desc {
  font-size: 22rpx;
  color: #64748b;
}

/* Summary Template Picker */
.template-picker {
  height: 88rpx;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 28rpx;
  border: 2rpx solid #e2e8f0;
  border-radius: 16rpx;
  background: #f8fafc;
}
.template-picker-text {
  font-size: 28rpx;
  color: #0f172a;
  font-weight: 500;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.template-picker-arrow {
  font-size: 26rpx;
  color: #94a3b8;
  margin-left: 8rpx;
}
.template-empty {
  height: 88rpx;
  display: flex;
  align-items: center;
  padding: 0 28rpx;
  border: 2rpx dashed #e2e8f0;
  border-radius: 16rpx;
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
  background: #f8fafc;
  border-radius: 16rpx;
  padding: 24rpx;
}

.encrypt-info {
  display: flex;
  flex-direction: column;
  gap: 4rpx;
  flex: 1;
  margin-right: 16rpx;
}

.encrypt-title {
  font-size: 28rpx;
  font-weight: 600;
  color: #0f172a;
}

.encrypt-desc {
  font-size: 22rpx;
  color: #64748b;
}

/* Password Panel */
.password-panel {
  border: 2rpx solid #f1f5f9;
  background: rgba(248, 250, 252, 0.7);
  border-radius: 24rpx;
  padding: 24rpx;
}
.password-header {
  display: flex;
  align-items: center;
  gap: 12rpx;
  margin-bottom: 16rpx;
}
.password-key-icon {
  position: relative;
  width: 32rpx;
  height: 32rpx;
}
.key-circle {
  position: absolute;
  top: 4rpx;
  left: 2rpx;
  width: 18rpx;
  height: 18rpx;
  border: 3rpx solid #0b50da;
  border-radius: 50%;
  background: transparent;
}
.key-stem {
  position: absolute;
  top: 12rpx;
  left: 18rpx;
  width: 14rpx;
  height: 3rpx;
  background: #0b50da;
}
.key-teeth {
  position: absolute;
  top: 15rpx;
  left: 24rpx;
  width: 3rpx;
  height: 7rpx;
  background: #0b50da;
}
.password-label {
  font-size: 28rpx;
  font-weight: 600;
  color: #0f172a;
}
.password-input {
  width: 100%;
  padding: 20rpx 24rpx;
  border-radius: 24rpx;
  border: 2rpx solid #e2e8f0;
  background: #f8fafc;
  font-size: 32rpx;
  letter-spacing: 12rpx;
  color: #0f172a;
}
.password-placeholder {
  letter-spacing: 0;
  color: #94a3b8;
  font-size: 28rpx;
}
.password-error {
  font-size: 22rpx;
  color: #f43f5e;
  display: block;
  margin-top: 8rpx;
}
.password-hint {
  font-size: 22rpx;
  color: #64748b;
  display: block;
  margin-top: 8rpx;
}

/* Footer */
.sheet-footer {
  padding: 20rpx 24rpx;
  border-top: 2rpx solid #f1f5f9;
  background: #ffffff;
}

.submit-btn {
  width: 100%;
  background: #0b50da;
  border-radius: 24rpx;
  padding: 24rpx 0;
  display: flex;
  align-items: center;
  justify-content: center;
  box-shadow: 0 8rpx 24rpx rgba(11, 80, 218, 0.2);
}

.submit-btn-disabled {
  opacity: 0.5;
}

.submit-btn-text {
  font-size: 30rpx;
  font-weight: 700;
  color: #ffffff;
}

.safe-bottom {
  height: env(safe-area-inset-bottom);
  background: #ffffff;
}
</style>
