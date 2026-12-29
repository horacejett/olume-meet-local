<template>
  <view class="recognition">
    <view class="recognition-row">
      <text>会后转写与说话人识别</text>
      <picker :range="engines" :value="cloud ? 1 : 0" :disabled="locked || !choice.volcengineAvailable" @change="selectEngine">
        <view class="engine">{{ loading ? '读取中…' : engines[cloud ? 1 : 0] }}{{ choice.volcengineAvailable ? '  ▾' : '' }}</view>
      </picker>
    </view>
    <view v-if="live" class="recognition-row">
      <text>实时转写</text>
      <switch color="#0b50da" :checked="streaming" :disabled="locked || cloud || !choice.realtimeAllowed"
        @change="update({ realtimeTranscription: $event.detail.value })" />
    </view>
    <text v-if="warning" class="hint">{{ warning }}</text>
    <text v-else-if="live && !loading && !streaming" class="hint">{{ cloud ? '火山引擎仅支持会后转写。' : '' }}会议中保留录音和重点标记，结束后再转写。</text>
    <checkbox-group v-if="cloud" @change="update({ cloudConsent: $event.detail.value.length > 0 })">
      <label class="consent">
        <checkbox value="allow" color="#0b50da" :checked="choice.cloudConsent" :disabled="locked" />
        <text>{{ cloudConsentText(live) }}</text>
      </label>
    </checkbox-group>
  </view>
</template>

<script setup>
import { computed } from 'vue'
import { cloudConsentText } from '@/utils/recognition'
const props = defineProps({
  choice: { type: Object, required: true },
  live: Boolean,
  disabled: Boolean,
  loading: Boolean,
  warning: String,
})
const emit = defineEmits(['change'])
const engines = ['本地', '火山引擎']
const cloud = computed(() => props.choice.recognitionEngine === 'volcengine')
const streaming = computed(() => !cloud.value && props.choice.realtimeAllowed && props.choice.realtimeTranscription)
const locked = computed(() => props.disabled || props.loading)
function update(patch) {
  if (!locked.value) emit('change', { ...props.choice, ...patch })
}
function selectEngine(event) {
  update({ recognitionEngine: Number(event.detail.value) === 1 ? 'volcengine' : 'local', cloudConsent: false })
}
</script>

<style scoped>
.recognition { padding: 12rpx 24rpx; border-radius: 20rpx; background: #f4f7fc; color: #1e293b; font-size: 28rpx; }
.recognition-row { min-height: 88rpx; display: flex; align-items: center; justify-content: space-between; gap: 12rpx; }
.engine { padding: 24rpx 0 24rpx 12rpx; color: #0b50da; white-space: nowrap; }
.consent, .hint { display: flex; align-items: flex-start; padding: 10rpx 0 16rpx; color: #475569; font-size: 25rpx; line-height: 1.55; }
.consent checkbox { flex-shrink: 0; margin-right: 12rpx; }
</style>
