import type { SystemSettings, SystemSettingsSavePayload } from '../services/api'

export const DEFAULT_SYSTEM_SETTINGS: SystemSettings = {
  modelMode: 'local',
  realtimeAllowed: true,
  realtimeDefault: true,
  localSummaryBaseUrl: 'http://127.0.0.1:8000/v1',
  localSummaryModel: 'qwen3.5-4b-awq',
  localAsrEndpoint: 'http://127.0.0.1:8002/v1/audio/transcriptions',
  localAsrModel: 'qwen3-asr-1.7b-awq',
  onlineSummaryBaseUrl: '',
  onlineSummaryModel: '',
  onlineAsrEndpoint: '',
  onlineAsrModel: '',
  onlineAsrApiStyle: 'openai',
  onlineSummaryHasKey: false,
  onlineAsrHasKey: false,
}

export type ModelSettingsFields = Pick<
  SystemSettings,
  | 'modelMode'
  | 'localSummaryBaseUrl'
  | 'localSummaryModel'
  | 'localAsrEndpoint'
  | 'localAsrModel'
  | 'onlineSummaryBaseUrl'
  | 'onlineSummaryModel'
  | 'onlineAsrEndpoint'
  | 'onlineAsrModel'
  | 'onlineAsrApiStyle'
> & {
  onlineSummaryApiKey?: string
  onlineAsrApiKey?: string
}

export type ModelSettingsPayload = SystemSettingsSavePayload

function isHttpUrl(value: string): boolean {
  if (typeof value !== 'string' || !value.trim() || value.length > 512 || /\s/.test(value.trim())) {
    return false
  }
  try {
    const url = new URL(value.trim())
    return (
      (url.protocol === 'http:' || url.protocol === 'https:') &&
      Boolean(url.hostname) &&
      !url.username &&
      !url.password
    )
  } catch {
    return false
  }
}

function validOptionalApiKey(value: string | undefined): boolean {
  if (value === undefined || value === '') return true
  const trimmed = value.trim()
  if (!trimmed) return false
  return trimmed.length <= 512 && !/\s/.test(trimmed)
}

export function onlineUsesLocalAddress(settings: Pick<ModelSettingsFields, 'onlineSummaryBaseUrl' | 'onlineAsrEndpoint'>): boolean {
  return [settings.onlineSummaryBaseUrl, settings.onlineAsrEndpoint].some((raw) => {
    if (!raw || !raw.trim()) return false
    try {
      const hostname = new URL(raw.trim()).hostname.toLowerCase().replace(/^\[|\]$/g, '')
      return hostname === '127.0.0.1' || hostname === 'localhost'
    } catch {
      return false
    }
  })
}

export function validateSystemSettings(settings: ModelSettingsFields): string | null {
  if (settings.modelMode !== 'online' && settings.modelMode !== 'local') return '请选择有效的模型运行模式'
  if (!isHttpUrl(settings.localSummaryBaseUrl)) return '本地总结服务 Base URL 需为有效的 http/https 地址'
  if (!settings.localSummaryModel.trim()) return '请填写本地总结模型名称'
  if (!isHttpUrl(settings.localAsrEndpoint)) return '本地离线 ASR 接口地址需为有效的 http/https 地址'
  if (!settings.localAsrModel.trim()) return '请填写本地 ASR 模型名称'
  if (settings.onlineAsrApiStyle !== 'openai' && settings.onlineAsrApiStyle !== 'vllm') {
    return '在线 ASR 接口协议需为 openai 或 vllm'
  }
  if (settings.modelMode === 'online') {
    if (!isHttpUrl(settings.onlineSummaryBaseUrl)) return '请填写有效的在线总结服务 Base URL（http/https）'
    if (!settings.onlineSummaryModel.trim()) return '请填写在线总结模型名称'
    if (!isHttpUrl(settings.onlineAsrEndpoint)) return '请填写有效的在线离线 ASR 接口地址（http/https）'
    if (!settings.onlineAsrModel.trim()) return '请填写在线 ASR 模型名称'
  }
  if (!validOptionalApiKey(settings.onlineSummaryApiKey)) return '总结接口 API Key 格式无效（不能含空白字符，长度不超过 512）'
  if (!validOptionalApiKey(settings.onlineAsrApiKey)) return '离线 ASR API Key 格式无效（不能含空白字符，长度不超过 512）'
  return null
}

export function buildModelSettingsPayload(settings: ModelSettingsFields): ModelSettingsPayload {
  const payload: ModelSettingsPayload = {
    modelMode: settings.modelMode,
    localSummaryBaseUrl: settings.localSummaryBaseUrl.trim(),
    localSummaryModel: settings.localSummaryModel.trim(),
    localAsrEndpoint: settings.localAsrEndpoint.trim(),
    localAsrModel: settings.localAsrModel.trim(),
    onlineSummaryBaseUrl: settings.onlineSummaryBaseUrl.trim(),
    onlineSummaryModel: settings.onlineSummaryModel.trim(),
    onlineAsrEndpoint: settings.onlineAsrEndpoint.trim(),
    onlineAsrModel: settings.onlineAsrModel.trim(),
    onlineAsrApiStyle: settings.onlineAsrApiStyle,
  }
  const summaryKey = settings.onlineSummaryApiKey?.trim()
  const asrKey = settings.onlineAsrApiKey?.trim()
  if (summaryKey) payload.onlineSummaryApiKey = summaryKey
  if (asrKey) payload.onlineAsrApiKey = asrKey
  return payload
}
