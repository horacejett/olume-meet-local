export type MicAvailability =
  | { ok: true }
  | { ok: false; code: 'insecure_context' | 'unsupported' | 'recorder_unsupported'; message: string }

export function checkMicAvailability(options: {
  hasGetUserMedia: boolean
  isSecureContext?: boolean
  hasMediaRecorder?: boolean
}): MicAvailability {
  if (!options.hasGetUserMedia) {
    if (options.isSecureContext === false) {
      return {
        ok: false,
        code: 'insecure_context',
        message: '当前使用 HTTP 局域网地址访问，浏览器安全策略禁止调用麦克风（不是浏览器故障）。请切换到 HTTPS 地址，或在本机使用 http://localhost 访问。',
      }
    }
    return {
      ok: false,
      code: 'unsupported',
      message: '当前浏览器不支持麦克风采集，请使用新版 Chrome、Edge 或 Safari 浏览器。',
    }
  }
  if (options.hasMediaRecorder === false) {
    return {
      ok: false,
      code: 'recorder_unsupported',
      message: '当前浏览器不支持录音编码（MediaRecorder），请使用新版 Chrome、Edge 或 Safari 浏览器。',
    }
  }
  return { ok: true }
}

export function describeMicrophoneError(err: unknown): string {
  const name = String((err as { name?: string } | null)?.name || '')
  switch (name) {
    case 'NotAllowedError':
    case 'PermissionDeniedError':
    case 'SecurityError':
      return '麦克风权限被拒绝。请点击浏览器地址栏左侧的锁形/设置图标，将“麦克风”改为允许后重试；若曾点拒绝，也可检查系统浏览器的麦克风权限设置。'
    case 'NotFoundError':
    case 'DevicesNotFoundError':
      return '未检测到可用的麦克风设备，请确认已插入麦克风或耳机并连接正常。'
    case 'NotReadableError':
    case 'AbortError':
    case 'TrackStartError':
      return '麦克风无法读取，可能被视频会议等其他应用占用，请关闭占用麦克风的程序后重试。'
    case 'OverconstrainedError':
      return '当前麦克风不支持请求的采样参数，请更换麦克风或在设备上检查音频设置。'
    default:
      return '无法开始录音，请检查麦克风权限、设备和网络连接。'
  }
}

export function buildHttpsMicUrl(hostname: string, pathname: string): string {
  const host = hostname.includes(':') && !hostname.startsWith('[') ? `[${hostname}]` : hostname
  const path = pathname || '/transcript'
  return `https://${host}${path.startsWith('/') ? path : `/${path}`}`
}
