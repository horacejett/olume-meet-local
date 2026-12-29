// 文件与流式转写分别授权。旧服务端没有实时能力标记时，仅开放文件模式。
export function recognitionDefaults(options = {}, live = true) {
  const state = {
    realtimeAllowed: options.realtimeAllowed === true,
    volcengineAvailable: options.volcengineAvailable === true,
    volcengineRealtimeAvailable: options.volcengineRealtimeAvailable === true,
    realtimeTranscription: options.realtimeDefault === true,
  }
  const cloud = options.defaultEngine === 'volcengine' && canSelectCloud(state, live)
  return selectRecognitionEngine(state, cloud ? 'volcengine' : 'local', live)
}

export function canSelectCloud(choice, live) {
  return choice.volcengineAvailable === true || (live && canStreamCloud(choice))
}

export function canStreamCloud(choice) {
  return choice.realtimeAllowed === true && choice.volcengineRealtimeAvailable === true
}

export function selectRecognitionEngine(choice, engine, live) {
  const cloud = engine === 'volcengine'
  const streaming = live && choice.realtimeAllowed && (cloud
    ? canStreamCloud(choice) && (!choice.volcengineAvailable || choice.realtimeTranscription)
    : choice.realtimeTranscription)
  return { ...choice, recognitionEngine: engine, realtimeTranscription: !!streaming, cloudConsent: false }
}

export function setRealtimeTranscription(choice, enabled) {
  const cloud = choice.recognitionEngine === 'volcengine'
  const streaming = !!enabled && choice.realtimeAllowed && (!cloud || canStreamCloud(choice))
  // 仅有实时权限时，关闭开关也应能保留会后转写，且不再向云端发送音频。
  const localOnly = cloud && !choice.volcengineAvailable && !streaming
  return {
    ...choice,
    recognitionEngine: localOnly ? 'local' : choice.recognitionEngine,
    realtimeTranscription: !!streaming,
    cloudConsent: false,
  }
}

export function recognitionReady(choice, live) {
  if (choice.recognitionEngine === 'local') return true
  const streaming = live && choice.realtimeTranscription === true
  return choice.cloudConsent === true && (streaming ? canStreamCloud(choice) : choice.volcengineAvailable === true)
}

export function recognitionPayload(choice, live = false) {
  const cloud = choice.recognitionEngine === 'volcengine'
  if (!recognitionReady(choice, live)) throw new Error('请检查火山引擎权限并同意本次音频发送')
  const realtime = !!live && choice.realtimeAllowed === true && choice.realtimeTranscription === true
  const payload = {
    recognitionEngine: cloud ? 'volcengine' : 'local',
    cloudConsent: cloud,
    realtimeTranscription: realtime,
  }
  if (cloud && realtime) {
    payload.cloudRealtimeConsent = true
    payload.cloudFileFallback = choice.volcengineAvailable === true
  }
  return payload
}

// 与网页端 client/src/utils/recognition.ts 保持同一判定，降级不会扩大原有授权。
export function isCloudLiveMeeting(meeting) {
  return meeting.recognitionEngine === 'volcengine' &&
    (meeting.realtimeTranscription === true || meeting.cloudRealtimeConsent === true)
}

export function canRetryFromFile(meeting) {
  return meeting.errorCode !== 'CLOUD_LIVE_INCOMPLETE' &&
    (!isCloudLiveMeeting(meeting) || meeting.cloudFileFallback === true)
}

export function recordsWithoutStreaming(meeting) {
  if (meeting.status === 'RECORDING') return true
  return meeting.recognitionEngine === 'volcengine'
    ? meeting.realtimeTranscription !== true
    : meeting.realtimeTranscription === false
}

export function cloudRealtimeConsentText(fileFallback) {
  const failure = fileFallback
    ? '若实时转写异常，同意会后经临时中转发送完整录音补转。'
    : '若实时转写异常，仅在本地保留录音和已有转写，不再补转。'
  return '我已获得授权，同意在会中将音频发送至火山引擎实时转写。开启自动标注后，将匹配已授权的云端声纹。' +
    '正常结束后不重复提交录音。' + failure + '纪要在本地生成。'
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
