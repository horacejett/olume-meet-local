import axios from 'axios'

const apiBaseUrl = (import.meta.env.VITE_API_BASE_URL || '/api').trim()
const wsBaseUrl = (import.meta.env.VITE_WS_BASE_URL || '').trim()

// 全局默认 5 分钟：会议总结 / QA 启用 Qwen3 深度思考模式后，单次推理最长可能 3-5 分钟
// （思考链 8k tokens + 答案 1-2k tokens）。普通 CRUD 接口实际几十毫秒返回，不受影响。
const api = axios.create({
  baseURL: apiBaseUrl,
  timeout: 300000,
  headers: {
    'Content-Type': 'application/json',
  },
})

export function buildRealtimeWsUrl(meetingId: string, token: string, recordingId?: string) {
  const protocol = window.location.protocol === 'https:' ? 'wss' : 'ws'
  const base =
    wsBaseUrl ||
    `${protocol}://${window.location.host}`
  const binding = recordingId ? `&recordingId=${encodeURIComponent(recordingId)}` : ''
  return `${base}/ws/meetings/${encodeURIComponent(meetingId)}/realtime?token=${encodeURIComponent(token)}${binding}`
}

// React Router matches this route case-insensitively and accepts trailing slashes.
export function isRecordingPath(pathname: string) {
  return /^\/transcript\/*$/i.test(pathname)
}

// 请求拦截器 - 添加 JWT Token
api.interceptors.request.use((config) => {
  const token = localStorage.getItem('token')
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})

// 响应拦截器 - 处理 401
api.interceptors.response.use(
  (response) => response,
  (error) => {
    if (error.response?.status === 401) {
      // An old request may finish after the user has logged back in in another tab.
      const token = localStorage.getItem('token')
      if (token && error.config?.headers?.Authorization !== 'Bearer ' + token) return Promise.reject(error)
      localStorage.removeItem('token')
      localStorage.removeItem('user')
      // Do not navigate away from a recording or a failed upload. The user may still download it.
      if (!isRecordingPath(window.location.pathname)) window.location.href = '/login'
    }
    return Promise.reject(error)
  }
)

export interface User {
  id: number
  username: string
  email?: string | null
  displayName?: string
  role?: string
  status?: string
  lastLoginAt?: string | null
  created_at?: string
}

export type RecognitionEngine = 'local' | 'volcengine'

export interface RecognitionOptions {
  realtimeAllowed: boolean
  realtimeDefault: boolean
  volcengineAvailable: boolean
  volcengineRealtimeAvailable?: boolean
  defaultEngine: RecognitionEngine
}

export interface Meeting {
  isOwner?: boolean
  recordingId?: string
  resumeOffsetMs?: number
  cloudStreamFinalized?: boolean
  cloudRealtimeConsent?: boolean
  cloudFileFallback?: boolean
  realtimeTranscription?: boolean
  recognitionEngine?: RecognitionEngine
  id: string
  title: string
  description?: string | null
  status: string
  sourceType: string
  liveSource?: string | null
  taskType?: string | null
  audioFileName?: string | null
  audioUrl?: string | null
  audioDurationSec?: number
  summaryTemplateId?: string | null
  summaryTemplateName?: string | null
  processingProgress?: number
  transcriptCount?: number
  focusSegmentCount?: number
  isEncrypted?: boolean
  hasPassword?: boolean
  connectionStatus?: string
  summaryStatus?: 'IDLE' | 'GENERATING' | 'COMPLETED' | 'FAILED' | string
  /** 实时会议结束后用离线 pipeline 整段修正转录的状态 */
  refineStatus?: 'IDLE' | 'PENDING' | 'RUNNING' | 'COMPLETED' | 'FAILED' | string
  errorCode?: string | null
  errorMessage?: string | null
  startedAt?: string | null
  endedAt?: string | null
  createdAt?: string | null
  updatedAt?: string | null
  speakerNames?: string[]
  speakerCount?: number
}

export interface FocusSegment {
  segmentId: string
  meetingId: string
  startOffsetMs: number
  endOffsetMs: number | null
  rawStartOffsetMs?: number
  rawEndOffsetMs?: number | null
  startClockHm?: string | null
  endReason?: string | null
  boundaryStatus?: 'raw' | 'processing' | 'resolved' | 'pending_full_audio' | 'failed' | string | null
  boundarySource?: 'live_buffer' | 'uploaded_audio' | string | null
}

export interface Transcript {
  id: string
  meetingId: string
  speaker?: string | null
  role?: string | null
  content: string
  timestamp?: string | null
  offsetMs?: number
  startMs?: number
  endMs?: number
  speakerId?: string | null
  isHighlight?: boolean
}

export interface Keyword {
  id: string
  meetingId: string
  keyword: string
  weight: number
  isFocus: boolean
}

export interface SummaryPayload {
  meetingId: string
  summaryTemplateId?: string | null
  mode: 'all' | 'focus'
  topic: string
  conclusions: string[]
  decisions: string[]
  todos: Array<{ title: string; owner?: string; deadline?: string }>
  summaryStatus?: string
  updatedAt?: string
}

export interface SummaryTemplate {
  id: string
  name: string
  description: string
  prompt: string
  templateFileName?: string | null
  templateFilePath?: string | null
  status: string
  enabled: boolean
  isDefault: boolean
  placeholderSchema?: string | null
  createdAt?: string | null
  updatedAt?: string | null
}

export interface TemplatePlaceholderMapping {
  key: string
  placeholder: string
  sourceText: string
  confidence?: number
  enabled?: boolean
  reason?: string
  supported?: boolean
}

export interface TemplatePlaceholderOption {
  key: string
  placeholder: string
  description?: string
}

export interface TemplateAnalyzeResult {
  templateId?: string
  fileName?: string | null
  contentPreview: string
  placeholderSchema: string
  placeholders: TemplatePlaceholderOption[]
  mappings: TemplatePlaceholderMapping[]
  warnings: string[]
  provider: string
  promptSuggestion?: string
}

export interface VoiceprintSettings {
  autoLabelEnabled: boolean
  syncLabelsEnabled: boolean
  sampleCount: number
  lastSampleAt?: string | null
  updatedAt?: string | null
}

export interface SpeakerProfileItem {
  recognitionEngine?: RecognitionEngine
  id: number
  name: string
  hasEmbedding: boolean
  createdAt?: string | null
  updatedAt?: string | null
}

export interface ChannelConfigPayload {
  channel: 'wechat' | 'dingtalk'
  appKey: string
  secretMasked?: string
  enabled: boolean
  testedAt?: string | null
  updatedAt?: string | null
}

export interface ModelHealthItem {
  name: 'realtime_asr' | 'offline_asr' | 'realtime_speaker' | 'summary' | string
  provider: string
  endpoint: string
  status: 'healthy' | 'degraded' | 'down' | 'mock' | 'unknown' | string
  ok: boolean
  detail: string
  latency_ms: number
  upstream_provider?: string
}

export interface ModelHealthPayload {
  overall: 'healthy' | 'degraded' | 'down' | string
  updatedAt: number
  items: ModelHealthItem[]
  counts: {
    healthy: number
    degraded: number
    down: number
    mock: number
  }
}

export const authApi = {
  async login(payload: { username: string; password: string }) {
    const { data } = await api.post<{ access_token: string; user: User }>('/auth/login', payload)
    return data
  },
  async register(payload: { username: string; password: string; email?: string; displayName?: string }) {
    const { data } = await api.post<{ message: string; user: User }>('/auth/register', payload)
    return data
  },
  async me() {
    const { data } = await api.get<User>('/auth/me')
    return data
  },
  async logout() {
    const { data } = await api.post<{ message: string }>('/auth/logout')
    return data
  },
}

export const meetingApi = {
  async recognitionOptions() {
    const { data } = await api.get<RecognitionOptions>('/meetings/recognition-options', { timeout: 10000 })
    return data
  },
  async recordingHeartbeat(meetingId: string, recordingId?: string) {
    await api.post(`/meetings/${meetingId}/recording-heartbeat`, { recordingId }, { timeout: 10000 })
  },
  async startRecording(meetingId: string, recordingId?: string) {
    const { data } = await api.post<{ meeting: Meeting }>(`/meetings/${meetingId}/start-recording`, { recordingId }, { timeout: 10000 })
    return data
  },
  async list(params?: {
    keyword?: string
    sourceType?: string
    status?: string
    date?: string
    page?: number
    pageSize?: number
  }) {
    const { data } = await api.get<{ items: Meeting[]; total: number; page: number; pageSize: number }>('/meetings', { params })
    return data
  },
  async create(payload: Record<string, unknown>) {
    const { data } = await api.post<Meeting>('/meetings', payload)
    return data
  },
  async get(meetingId: string) {
    const { data } = await api.get<Meeting>(`/meetings/${meetingId}`)
    return data
  },
  async detail(meetingId: string) {
    const { data } = await api.get<
      Meeting & {
        focusSegments: FocusSegment[]
        transcripts: Transcript[]
        keywords: Keyword[]
      }
    >(`/meetings/${meetingId}/detail`)
    return data
  },
  async update(meetingId: string, payload: Record<string, unknown>) {
    const { data } = await api.put<Meeting>(`/meetings/${meetingId}`, payload)
    return data
  },
  async remove(meetingId: string) {
    const { data } = await api.delete<{ message: string }>(`/meetings/${meetingId}`)
    return data
  },
  async uploadAudio(meetingId: string, file: File, durationSec = 0) {
    const form = new FormData()
    form.append('file', file)
    form.append('durationSec', String(durationSec))
    const { data } = await api.post(`/meetings/${meetingId}/upload-audio`, form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
    return data
  },
  async uploadRealtimeAudio(meetingId: string, files: File | File[], durationSec = 0, recordingId?: string) {
    const form = new FormData()
    for (const file of Array.isArray(files) ? files : [files]) form.append('file', file)
    if (recordingId) form.append('recordingId', recordingId)
    form.append('durationSec', String(durationSec))
    const { data } = await api.post<{
      message: string
      meeting: Meeting
      audioFile: unknown
      offlineTriggered?: boolean
      queued?: boolean
      summaryEnqueued?: boolean
    }>(`/meetings/${meetingId}/upload-realtime-audio`, form, {
      timeout: 660000,
      headers: { 'Content-Type': 'multipart/form-data' },
    })
    return data
  },
  /**
   * 手动触发 / 重试"实时会议离线整段修正"。
   *
   * 兜底入口，**默认不应在前端 UI 暴露**：
   * - 服务端默认 `REALTIME_REFINE_ENABLED=0` 关闭自动 refine（per-segment Qwen
   *   已经在实时阶段把字面准确性补上）；
   * - refine 把 FunASR 切片合并成 17-22s 长片段送 Qwen3-ASR 整段重写时，会触发
   *   "客服腔/电视剧片头"长片段幻听（详见 m_136/m_149 故障复盘）；
   * - 即使保留 API 也建议仅运维 / 开发者用 curl 手动调用。
   */
  async refineRealtime(meetingId: string) {
    const { data } = await api.post<{ message: string; meeting: Meeting }>(
      `/meetings/${meetingId}/refine`,
    )
    return data
  },
  async startProcessing(meetingId: string) {
    const { data } = await api.post<{ message: string; meeting: Meeting; queued?: boolean }>(`/meetings/${meetingId}/start-processing`)
    return data
  },
  async end(meetingId: string, recordingId?: string) {
    const { data } = await api.post<{ message: string; meeting: Meeting; queued?: boolean }>(`/meetings/${meetingId}/end`, { recordingId })
    return data
  },
  async resume(meetingId: string, elapsedMs: number, recordingId?: string) {
    const { data } = await api.post<{ meeting: Meeting }>(
      `/meetings/${meetingId}/resume`, { elapsedMs, recordingId }, { timeout: 10000 },
    )
    return data
  },
  async connectionStatus(meetingId: string) {
    const { data } = await api.get<{ meetingId: string; connectionStatus: string; status: string }>(`/meetings/${meetingId}/connection-status`)
    return data
  },
  async processingStatus(meetingId: string) {
    const { data } = await api.get<{
      meetingId: string
      status: string
      processingProgress: number
      summaryStatus: string
      refineStatus?: string
      errorCode?: string | null
      errorMessage?: string | null
    }>(`/meetings/${meetingId}/processing-status`)
    return data
  },
  async verifyPassword(meetingId: string, password: string) {
    const { data } = await api.post<{ ok: boolean; message: string }>(
      `/meetings/${meetingId}/verify-password`,
      { password },
    )
    return data
  },
  async modelHealth() {
    const { data } = await api.get<ModelHealthPayload>('/meetings/model-health')
    return data
  },
}

export const realtimeApi = {
  async listTranscripts(meetingId: string) {
    const { data } = await api.get<Transcript[]>(`/meetings/${meetingId}/transcripts`)
    return data
  },
  async addTranscript(meetingId: string, payload: Record<string, unknown>) {
    const { data } = await api.post<Transcript>(`/meetings/${meetingId}/transcripts`, payload)
    return data
  },
  async updateTranscript(meetingId: string, transcriptId: string, payload: Record<string, unknown>) {
    const { data } = await api.patch<Transcript>(`/meetings/${meetingId}/transcripts/${transcriptId}`, payload)
    return data
  },
  async listFocusSegments(meetingId: string) {
    const { data } = await api.get<FocusSegment[]>(`/meetings/${meetingId}/focus-segments`)
    return data
  },
  async startFocusSegment(meetingId: string, payload: Record<string, unknown>) {
    const { data } = await api.post<FocusSegment>(`/meetings/${meetingId}/focus-segments`, payload, { timeout: 10000 })
    return data
  },
  async endFocusSegment(meetingId: string, segmentId: string, payload: Record<string, unknown>) {
    const { data } = await api.patch<FocusSegment>(`/meetings/${meetingId}/focus-segments/${segmentId}`, payload, { timeout: 10000 })
    return data
  },
  async listKeywords(meetingId: string) {
    const { data } = await api.get<Keyword[]>(`/meetings/${meetingId}/keywords`)
    return data
  },
}

export const modelApi = {
  /** 确保实时模式依赖可用：Qwen3-ASR + FunASR */
  async ensureRealtime() {
    const { data } = await api.post<{ success: boolean; mode: string; status: string }>('/models/realtime/ensure')
    return data
  },
  /** 确保离线模式依赖可用：FunASR + vLLM */
  async ensureOffline() {
    const { data } = await api.post<{ success: boolean; mode: string; status: string; error?: string }>('/models/offline/ensure')
    return data
  },
  /** 确保总结模式依赖可用：vLLM + summary_server */
  async ensureSummary() {
    const { data } = await api.post<{ success: boolean; mode: string; status: string }>('/models/summary/ensure')
    return data
  },
  /** 获取模型运行状态 */
  async getStatus() {
    const { data } = await api.get<{ mode: string; qwen_asr: boolean; funasr: boolean; vllm?: boolean; summary?: boolean }>('/models/status')
    return data
  },
}

export const summaryApi = {
  async getSummary(meetingId: string, mode: 'all' | 'focus') {
    const { data } = await api.get<SummaryPayload>(`/meetings/${meetingId}/summary`, { params: { mode } })
    return data
  },
  async saveSummary(meetingId: string, payload: Omit<SummaryPayload, 'meetingId'>) {
    const { data } = await api.put<SummaryPayload>(`/meetings/${meetingId}/summary`, payload)
    return data
  },
  async generateSummary(meetingId: string, payload?: { summaryTemplateId?: string }) {
    const { data } = await api.post<{ message: string; meeting: Meeting }>(`/meetings/${meetingId}/generate-summary`, payload || {})
    return data
  },
  async exportTemplateWord(meetingId: string, mode: 'all' | 'focus' = 'all') {
    const response = await api.post<Blob>(
      `/meetings/${meetingId}/summary/export-template-word`,
      { mode },
      { responseType: 'blob' },
    )
    return response.data
  },
  async getSavedWord(meetingId: string, mode: 'all' | 'focus' = 'all') {
    try {
      const response = await api.get<Blob>(`/meetings/${meetingId}/summary/saved-word`, {
        params: { mode },
        responseType: 'blob',
      })
      const savedAt = (response.headers['x-saved-at'] as string | undefined) || null
      return { blob: response.data, savedAt }
    } catch (error) {
      if (axios.isAxiosError(error) && error.response?.status === 404) {
        return null
      }
      throw error
    }
  },
  async saveSavedWord(meetingId: string, mode: 'all' | 'focus', file: File) {
    const form = new FormData()
    form.append('file', file)
    form.append('mode', mode)
    const { data } = await api.post<{ ok: boolean; filename: string; savedAt: string; mode: string }>(
      `/meetings/${meetingId}/summary/saved-word`,
      form,
      { headers: { 'Content-Type': 'multipart/form-data' } },
    )
    return data
  },
  async pushTodos(
    meetingId: string,
    payload: {
      channel: 'wechat' | 'dingtalk'
      todos: Array<{ title: string; owner?: string; deadline?: string; description?: string }>
    },
  ) {
    const { data } = await api.post<{ ok: boolean; meetingId: string; channel: string; pushedCount: number; message: string }>(
      `/meetings/${meetingId}/todos/push`,
      payload,
    )
    return data
  },
  async askQuestion(
    meetingId: string,
    question: string,
    history?: Array<{ role: 'user' | 'assistant'; text: string }>,
  ) {
    // QA 启用 Qwen3 深度思考模式后，思考链可达 4096 tokens，单次推理 30-180s。
    // 单独覆写超时到 10 分钟，对齐后端 SUMMARY_HTTP_TIMEOUT_SEC=600。
    // history：最近几轮对话历史，让模型理解“他/那个/第二个”这类追问指代。
    const payload: Record<string, unknown> = { question }
    if (history && history.length > 0) {
      payload.history = history
    }
    const { data } = await api.post<{
      answer: string
      provider?: string
      error?: string
      stats?: { chunkCount?: number; retrievedCount?: number; historyMessages?: number }
    }>(
      `/meetings/${meetingId}/qa`,
      payload,
      { timeout: 600000 },
    )
    return data
  },
}

export const summaryTemplateApi = {
  async list(params?: { enabledOnly?: boolean }) {
    const { data } = await api.get<{ items: SummaryTemplate[] }>('/summary-templates', { params })
    return data
  },
  async create(payload: {
    name: string
    description?: string
    prompt?: string
    enabled?: boolean
    isDefault?: boolean
    placeholderSchema?: string
    file?: File | null
  }) {
    const form = new FormData()
    form.append('name', payload.name)
    form.append('description', payload.description || '')
    form.append('prompt', payload.prompt || '')
    form.append('enabled', String(payload.enabled ?? true))
    form.append('isDefault', String(payload.isDefault ?? false))
    form.append('placeholderSchema', payload.placeholderSchema || '')
    if (payload.file) form.append('file', payload.file)
    const { data } = await api.post<SummaryTemplate>('/summary-templates', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
    return data
  },
  async update(templateId: string, payload: {
    name: string
    description?: string
    prompt?: string
    enabled?: boolean
    isDefault?: boolean
    placeholderSchema?: string
    file?: File | null
  }) {
    const form = new FormData()
    form.append('name', payload.name)
    form.append('description', payload.description || '')
    form.append('prompt', payload.prompt || '')
    form.append('enabled', String(payload.enabled ?? true))
    form.append('isDefault', String(payload.isDefault ?? false))
    form.append('placeholderSchema', payload.placeholderSchema || '')
    if (payload.file) form.append('file', payload.file)
    const { data } = await api.put<SummaryTemplate>(`/summary-templates/${templateId}`, form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
    return data
  },
  async copy(templateId: string) {
    const { data } = await api.post<SummaryTemplate>(`/summary-templates/${templateId}/copy`)
    return data
  },
  async analyzePreview(file: File, payload?: { name?: string; prompt?: string }) {
    const form = new FormData()
    form.append('file', file)
    form.append('name', payload?.name || '')
    form.append('prompt', payload?.prompt || '')
    const { data } = await api.post<TemplateAnalyzeResult>('/summary-templates/analyze-preview', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
    return data
  },
  async analyzePlaceholders(templateId: string, payload?: { persist?: boolean }) {
    const { data } = await api.post<TemplateAnalyzeResult>(
      `/summary-templates/${templateId}/analyze-placeholders`,
      payload || {},
    )
    return data
  },
  async applyPlaceholders(
    templateId: string,
    payload: { mappings: TemplatePlaceholderMapping[]; warnings?: string[] },
  ) {
    const { data } = await api.post<{
      template: SummaryTemplate
      replacedCount: number
      placeholderSchema: string
    }>(`/summary-templates/${templateId}/apply-placeholders`, payload)
    return data
  },
  async previewPlaceholders(templateId: string, payload: { mappings: TemplatePlaceholderMapping[] }) {
    const response = await api.post<Blob>(
      `/summary-templates/${templateId}/preview-placeholders`,
      payload,
      { responseType: 'blob' },
    )
    return response.data
  },
  async previewPlaceholdersFromFile(file: File, payload: { mappings: TemplatePlaceholderMapping[] }) {
    const form = new FormData()
    form.append('file', file)
    form.append('mappings', JSON.stringify(payload.mappings || []))
    const response = await api.post<Blob>('/summary-templates/preview-placeholders', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
      responseType: 'blob',
    })
    return response.data
  },
  async fileBlob(templateId: string) {
    const response = await api.get<Blob>(`/summary-templates/${templateId}/file`, { responseType: 'blob' })
    return response.data
  },
  async updateStatus(templateId: string, payload: { enabled?: boolean; isDefault?: boolean }) {
    const { data } = await api.patch<SummaryTemplate>(`/summary-templates/${templateId}/status`, payload)
    return data
  },
  async remove(templateId: string) {
    const { data } = await api.delete<{ message: string }>(`/summary-templates/${templateId}`)
    return data
  },
}

export const settingsApi = {
  async getVoiceprintSettings() {
    const { data } = await api.get<VoiceprintSettings>('/meetings/voiceprint/settings')
    return data
  },
  async saveVoiceprintSettings(payload: Partial<VoiceprintSettings> & { refreshSampleAt?: boolean }) {
    const { data } = await api.put<VoiceprintSettings>('/meetings/voiceprint/settings', payload)
    return data
  },
  async listSpeakers() {
    const { data } = await api.get<SpeakerProfileItem[]>('/meetings/speakers')
    return data
  },
  async registerSpeaker(payload: { name: string; audio_base64: string; format?: string; recognitionEngine: RecognitionEngine; cloudConsent: boolean }) {
    const { data } = await api.post<SpeakerProfileItem>('/meetings/speakers/register', payload)
    return data
  },
  async updateSpeaker(speakerId: number, payload: { name: string }) {
    const { data } = await api.patch<SpeakerProfileItem>(`/meetings/speakers/${speakerId}`, payload)
    return data
  },
  async deleteSpeaker(speakerId: number) {
    const { data } = await api.delete(`/meetings/speakers/${speakerId}`)
    return data
  },
  async getChannelConfig(channel: 'wechat' | 'dingtalk') {
    const { data } = await api.get<ChannelConfigPayload>(`/meetings/channel-config/${channel}`)
    return data
  },
  async saveChannelConfig(
    channel: 'wechat' | 'dingtalk',
    payload: { appKey: string; appSecret: string; enabled?: boolean },
  ) {
    const { data } = await api.put<ChannelConfigPayload>(`/meetings/channel-config/${channel}`, payload)
    return data
  },
  async testChannelConfig(channel: 'wechat' | 'dingtalk') {
    const { data } = await api.post<{ ok: boolean; message: string; testedAt?: string | null }>(
      `/meetings/channel-config/${channel}/test`,
    )
    return data
  },
}

export interface SystemSettings {
  modelMode: 'local' | 'online'
  realtimeAllowed: boolean
  realtimeDefault: boolean
  localSummaryBaseUrl: string
  localSummaryModel: string
  localAsrEndpoint: string
  localAsrModel: string
  onlineSummaryBaseUrl: string
  onlineSummaryModel: string
  onlineAsrEndpoint: string
  onlineAsrModel: string
  onlineAsrApiStyle: 'openai' | 'vllm'
  onlineSummaryHasKey: boolean
  onlineAsrHasKey: boolean
}

export type SystemSettingsSavePayload = Partial<SystemSettings> & {
  onlineSummaryApiKey?: string
  onlineAsrApiKey?: string
}

export interface SystemSettingsProbeResult {
  summary: { ok: boolean; model: string; latencyMs: number; detail: string }
  asr: { ok: boolean; model: string; latencyMs: number; detail: string }
}

export const systemSettingsApi = {
  async get() {
    const { data } = await api.get<SystemSettings>('/system/settings')
    return data
  },
  async save(payload: SystemSettingsSavePayload) {
    const { data } = await api.put<SystemSettings>('/system/settings', payload)
    return data
  },
  async probe() {
    const { data } = await api.post<SystemSettingsProbeResult>('/system/settings/probe')
    return data
  },
}

export interface HotwordListItem {
  id: string
  name: string
  enabled: boolean
  content: string
}

export interface HotwordConfig {
  enabled: boolean
  lists: HotwordListItem[]
  saved?: boolean
  effectiveCount?: number
}

export const hotwordApi = {
  async get() {
    const { data } = await api.get<HotwordConfig>('/system/hotwords')
    return data
  },
  async save(payload: { enabled: boolean; lists: HotwordListItem[] }) {
    const { data } = await api.put<HotwordConfig>('/system/hotwords', payload)
    return data
  },
}

export interface BrandInfo {
  customerName: string
  logoUrl: string
  displayTitle: string
}

export const brandApi = {
  async get() {
    const { data } = await api.get<BrandInfo>('/system/brand')
    return data
  },
  async save(customerName: string) {
    const { data } = await api.put<BrandInfo>('/system/brand', { customerName })
    return data
  },
  async uploadLogo(file: File) {
    const form = new FormData()
    form.append('logo', file)
    const { data } = await api.post<BrandInfo>('/system/logo', form, {
      headers: { 'Content-Type': null },
      timeout: 30000,
    })
    return data
  },
}

export default api
