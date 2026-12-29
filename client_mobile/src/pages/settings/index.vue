<template>
  <view class="page-bg">
    <view class="settings-container">
      <view class="page-header">
        <view class="back-btn" @tap="goBack">
          <text class="back-icon">‹</text>
        </view>
        <text class="page-title">设置</text>
        <view class="placeholder"></view>
      </view>

      <view v-if="statusText" class="status-box">
        <text class="status-text">{{ statusText }}</text>
      </view>

      <view class="setting-card">
        <view class="section-title-row">
          <text class="section-title">声纹管理</text>
          <view class="section-action" @tap="saveVoiceprint">
            <text class="section-action-text">{{ savingVoiceprint ? '保存中...' : '保存' }}</text>
          </view>
        </view>

        <view class="switch-row">
          <view class="setting-info">
            <text class="setting-name">自动标注说话人</text>
            <text class="setting-desc">在后续会议中优先匹配已保存说话人标签</text>
          </view>
          <switch :checked="voiceprint.autoLabelEnabled" color="#2563eb" @change="voiceprint.autoLabelEnabled = $event.detail.value" />
        </view>

        <view class="switch-row">
          <view class="setting-info">
            <text class="setting-name">同步说话人标签</text>
            <text class="setting-desc">保持网页端与移动端的说话人标签一致</text>
          </view>
          <switch :checked="voiceprint.syncLabelsEnabled" color="#2563eb" @change="voiceprint.syncLabelsEnabled = $event.detail.value" />
        </view>

        <view class="stats-grid">
          <view class="mini-stat">
            <text class="mini-stat-label">已录入样本</text>
            <text class="mini-stat-value">{{ voiceprint.sampleCount || 0 }}</text>
          </view>
          <view class="mini-stat">
            <text class="mini-stat-label">最近更新时间</text>
            <text class="mini-stat-value">{{ voiceprint.lastSampleAt ? formatDateTime(voiceprint.lastSampleAt) : '--' }}</text>
          </view>
        </view>

        <view class="speaker-head">
          <text class="speaker-title">已保存说话人</text>
          <view class="speaker-add-btn" @tap="showSampleHint">
            <text class="speaker-add-text">添加样本</text>
          </view>
        </view>
        <view v-if="speakers.length === 0" class="empty-box">
          <text class="empty-text">当前还没有录入说话人样本。</text>
        </view>
        <view v-else class="speaker-list">
          <view v-for="speaker in speakers" :key="speaker.id" class="speaker-item">
            <view class="speaker-main">
              <text class="speaker-name">{{ speaker.name }}</text>
              <text class="speaker-meta">
                {{ speaker.recognitionEngine === 'volcengine' ? '火山引擎' : '本地' }} · {{ speaker.hasEmbedding ? '声纹已录入' : '样本待处理' }}
              </text>
            </view>
            <view class="speaker-delete" @tap="removeSpeaker(speaker)">
              <text class="speaker-delete-text">删除</text>
            </view>
          </view>
        </view>
      </view>

      <view class="setting-card" @tap="goSystemStatus">
        <view class="link-row">
          <view>
            <text class="setting-name">系统状态</text>
            <text class="setting-desc">查看当前模型与服务运行情况</text>
          </view>
          <text class="setting-arrow">›</text>
        </view>
      </view>

    </view>
  </view>
</template>

<script>
import {
  deleteSpeaker,
  getVoiceprintSettings,
  listSpeakers,
  saveVoiceprintSettings,
} from '@/api/meeting'
import { parseMeetingDate } from '@/utils/meeting'

export default {
  data() {
    return {
      voiceprint: {
        autoLabelEnabled: true,
        syncLabelsEnabled: true,
        sampleCount: 0,
        lastSampleAt: '',
      },
      speakers: [],
      savingVoiceprint: false,
      statusText: '',
    }
  },
  onShow() {
    this.loadData()
  },
  methods: {
    async loadData() {
      try {
        const [voiceprint, speakers] = await Promise.all([
          getVoiceprintSettings(),
          listSpeakers(),
        ])
        this.voiceprint = voiceprint
        this.speakers = speakers || []
      } catch (e) {
        this.statusText = e.message || '设置加载失败'
      }
    },

    formatDateTime(value) {
      try {
        return parseMeetingDate(value).toLocaleString('zh-CN')
      } catch {
        return value || '--'
      }
    },

    async saveVoiceprint() {
      if (this.savingVoiceprint) return
      this.savingVoiceprint = true
      this.statusText = ''
      try {
        this.voiceprint = await saveVoiceprintSettings({
          autoLabelEnabled: this.voiceprint.autoLabelEnabled,
          syncLabelsEnabled: this.voiceprint.syncLabelsEnabled,
        })
        this.statusText = '声纹设置已保存'
      } catch (e) {
        this.statusText = e.message || '声纹设置保存失败'
      } finally {
        this.savingVoiceprint = false
      }
    },

    async removeSpeaker(speaker) {
      const speakerId = speaker.id
      const engine = speaker.recognitionEngine === 'volcengine' ? '火山引擎' : '本地'
      uni.showModal({
        title: '确认删除',
        content: `确定删除${engine}的「${speaker.name}」声纹吗？删除后无法恢复。`,
        confirmText: '删除',
        success: async (res) => {
          if (!res.confirm) return
          try {
            await deleteSpeaker(speakerId)
            this.speakers = this.speakers.filter((item) => item.id !== speakerId)
            this.voiceprint = {
              ...this.voiceprint,
              sampleCount: Math.max(0, Number(this.voiceprint.sampleCount || 0) - 1),
            }
            uni.showToast({ title: '已删除', icon: 'success' })
          } catch (e) {
            uni.showToast({ title: e.message || '删除失败', icon: 'none' })
          }
        },
      })
    },

    showSampleHint() {
      uni.showModal({
        title: '添加说话人样本',
        content: '请在电脑端声纹管理中选择本地或火山引擎并录入样本。两个引擎的声纹库相互独立。',
        showCancel: false,
      })
    },

    goBack() {
      uni.navigateBack({ fail: () => uni.switchTab({ url: '/pages/mine/index' }) })
    },

    goSystemStatus() {
      uni.navigateTo({ url: '/pages/system/status' })
    },
  },
}
</script>

<style scoped>
.page-bg {
  min-height: 100vh;
  background: linear-gradient(135deg, #e8edff 0%, #dff1ff 50%, #e2faf2 100%);
}

.settings-container {
  max-width: 750rpx;
  margin: 0 auto;
  padding: 0 32rpx 60rpx;
  padding-top: calc(env(safe-area-inset-top) + 96rpx);
}

.page-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 20rpx;
}

.back-btn {
  width: 80rpx;
  height: 80rpx;
  border-radius: 50%;
  background: #fff;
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
  font-size: 36rpx;
  font-weight: 600;
  color: #0f172a;
}

.placeholder {
  width: 80rpx;
}

.status-box {
  margin-bottom: 20rpx;
  padding: 20rpx 24rpx;
  border-radius: 24rpx;
  background: rgba(11, 80, 218, 0.08);
}

.status-text {
  font-size: 24rpx;
  color: #0b50da;
}

.setting-card {
  border-radius: 40rpx;
  background: #fff;
  padding: 32rpx;
  box-shadow: 0 4rpx 12rpx rgba(0, 0, 0, 0.04);
  margin-bottom: 20rpx;
}

.section-title-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 24rpx;
}

.section-title {
  font-size: 30rpx;
  font-weight: 700;
  color: #0f172a;
}

.section-action {
  padding: 10rpx 20rpx;
  border-radius: 999rpx;
  background: #eff6ff;
}

.section-action-text {
  font-size: 22rpx;
  font-weight: 700;
  color: #0b50da;
}

.switch-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 24rpx;
  margin-bottom: 24rpx;
}

.setting-info {
  flex: 1;
}

.setting-name {
  display: block;
  font-size: 28rpx;
  font-weight: 600;
  color: #0f172a;
}

.setting-desc {
  display: block;
  margin-top: 8rpx;
  font-size: 22rpx;
  color: #94a3b8;
  line-height: 1.6;
}

.stats-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 16rpx;
  margin-bottom: 24rpx;
}

.mini-stat {
  border-radius: 24rpx;
  background: #f8fafc;
  padding: 24rpx;
}

.mini-stat-label {
  display: block;
  font-size: 20rpx;
  color: #94a3b8;
}

.mini-stat-value {
  display: block;
  margin-top: 10rpx;
  font-size: 24rpx;
  font-weight: 700;
  color: #0f172a;
}

.speaker-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 16rpx;
}

.speaker-title {
  font-size: 26rpx;
  font-weight: 700;
  color: #1e293b;
}

.speaker-add-btn {
  padding: 8rpx 18rpx;
  border-radius: 999rpx;
  background: rgba(37, 99, 235, 0.08);
}

.speaker-add-text {
  font-size: 22rpx;
  color: #2563eb;
}

.speaker-list {
  display: flex;
  flex-direction: column;
  gap: 16rpx;
}

.speaker-item {
  display: flex;
  align-items: center;
  gap: 20rpx;
  border-radius: 24rpx;
  background: #f8fafc;
  padding: 20rpx 24rpx;
}

.speaker-main {
  flex: 1;
}

.speaker-name {
  display: block;
  font-size: 26rpx;
  font-weight: 700;
  color: #0f172a;
}

.speaker-meta {
  display: block;
  margin-top: 6rpx;
  font-size: 22rpx;
  color: #94a3b8;
}

.speaker-delete {
  padding: 8rpx 18rpx;
  border-radius: 999rpx;
  background: #fef2f2;
}

.speaker-delete-text {
  font-size: 22rpx;
  color: #dc2626;
}

.channel-tabs {
  display: flex;
  gap: 12rpx;
  padding: 8rpx;
  border-radius: 24rpx;
  background: rgba(148, 163, 184, 0.12);
  margin-bottom: 20rpx;
}

.channel-tab {
  flex: 1;
  text-align: center;
  padding: 16rpx 0;
  border-radius: 18rpx;
  color: #64748b;
}

.channel-tab-active {
  background: #fff;
  box-shadow: 0 6rpx 16rpx rgba(11, 80, 218, 0.12);
}

.channel-tab-text-active {
  color: #0b50da;
  font-weight: 700;
}

.editor-field {
  margin-bottom: 20rpx;
}

.editor-input {
  width: 100%;
  height: 88rpx;
  margin-top: 12rpx;
  border-radius: 24rpx;
  background: #f8fafc;
  border: 2rpx solid #e2e8f0;
  padding: 0 24rpx;
  box-sizing: border-box;
  font-size: 26rpx;
  color: #0f172a;
}

.channel-actions {
  display: flex;
  justify-content: flex-end;
}

.channel-test-btn {
  padding: 16rpx 24rpx;
  border-radius: 20rpx;
  background: #eff6ff;
}

.channel-test-text {
  font-size: 24rpx;
  font-weight: 700;
  color: #0b50da;
}

.hint-box,
.empty-box {
  margin-top: 16rpx;
  border-radius: 24rpx;
  background: #f8fafc;
  padding: 20rpx 24rpx;
}

.hint-text,
.empty-text {
  font-size: 24rpx;
  color: #64748b;
  line-height: 1.6;
}

.link-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16rpx;
}

.setting-arrow {
  font-size: 32rpx;
  color: #94a3b8;
}

.divider {
  height: 2rpx;
  background: #f1f5f9;
  margin: 24rpx 0;
}
</style>
