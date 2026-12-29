// 授权只对本次创建有效，切换引擎或文件后必须重新确认。
export function recognitionDefaults(options = {}) {
  const realtimeAllowed = options.realtimeAllowed === true
  const volcengineAvailable = options.volcengineAvailable === true
  return {
    realtimeAllowed,
    volcengineAvailable,
    recognitionEngine: volcengineAvailable && options.defaultEngine === 'volcengine' ? 'volcengine' : 'local',
    realtimeTranscription: realtimeAllowed && options.realtimeDefault === true,
    cloudConsent: false,
  }
}

export function recognitionPayload(choice, live = false) {
  const cloud = choice.recognitionEngine === 'volcengine'
  if (cloud && (choice.volcengineAvailable !== true || choice.cloudConsent !== true)) {
    throw new Error('请先同意经临时中转将音频发送至火山引擎')
  }
  return {
    recognitionEngine: cloud ? 'volcengine' : 'local',
    cloudConsent: cloud,
    realtimeTranscription: Boolean(live && !cloud && choice.realtimeAllowed && choice.realtimeTranscription),
  }
}

export function recordsWithoutStreaming(meeting) {
  return meeting.realtimeTranscription === false || meeting.recognitionEngine === 'volcengine' || meeting.status === 'RECORDING'
}

export function cloudConsentText(live = false, retry = false) {
  const description = retry
    ? '重试可能需要再次发送录音。我已获得授权，同意经临时中转将本场录音发送至火山引擎转写并区分说话人。'
    : live
      ? '我已获得授权，同意会后经临时中转将本场录音发送至火山引擎转写并区分说话人。'
      : '我已获得授权，同意经临时中转将此文件的音频发送至火山引擎转写并区分说话人。'
  return description + '开启自动标注后，将匹配已授权的云端声纹。如需纪要，由本地模型生成。'
}

export function confirmCloudRecognition(retry = false) {
  return new Promise((resolve) => uni.showModal({
    title: retry ? '重试火山引擎转写？' : '允许发送录音？',
    content: cloudConsentText(false, retry),
    confirmText: retry ? '同意重试' : '同意发送',
    cancelText: '取消',
    success: (res) => resolve(res.confirm),
    fail: () => resolve(false),
  }))
}
