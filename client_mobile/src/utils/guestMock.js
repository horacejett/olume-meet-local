function clone(value) {
  return JSON.parse(JSON.stringify(value))
}

function isoFromNow(offsetMs) {
  return new Date(Date.now() + offsetMs).toISOString()
}

function createInitialState() {
  const meetings = [
    {
      id: 'guest-realtime-1',
      title: '产品周会 · 游客示例',
      status: 'COMPLETED',
      sourceType: 'REALTIME',
      liveSource: 'EXTERNAL_AUDIO',
      taskType: 'REALTIME_SUMMARY',
      createdAt: isoFromNow(-1000 * 60 * 60 * 26),
      updatedAt: isoFromNow(-1000 * 60 * 50),
      startedAt: isoFromNow(-1000 * 60 * 60 * 27),
      endedAt: isoFromNow(-1000 * 60 * 60 * 26 - 1000 * 60 * 12),
      audioDurationSec: 3120,
      audioFileName: 'folio-demo-realtime.wav',
      speakerNames: ['李明', '王工', '陈雨'],
      speakerCount: 3,
      isEncrypted: false,
      hasPassword: false,
      summaryStatus: 'COMPLETED',
      processingProgress: 100,
      connectionStatus: 'CONNECTED',
    },
    {
      id: 'guest-upload-1',
      title: '客户回访录音 · 游客示例',
      status: 'COMPLETED',
      sourceType: 'UPLOAD',
      liveSource: '',
      taskType: 'REALTIME_SUMMARY',
      createdAt: isoFromNow(-1000 * 60 * 60 * 72),
      updatedAt: isoFromNow(-1000 * 60 * 60 * 70),
      startedAt: isoFromNow(-1000 * 60 * 60 * 73),
      endedAt: isoFromNow(-1000 * 60 * 60 * 72 - 1000 * 60 * 18),
      audioDurationSec: 1880,
      audioFileName: 'customer-followup.m4a',
      speakerNames: ['陈雨', '客户代表'],
      speakerCount: 2,
      isEncrypted: true,
      hasPassword: true,
      summaryStatus: 'COMPLETED',
      processingProgress: 100,
      connectionStatus: 'CONNECTED',
      mockPassword: '2468',
    },
    {
      id: 'guest-interrupted-1',
      title: '渠道对齐会 · 游客示例',
      status: 'INTERRUPTED',
      sourceType: 'REALTIME',
      liveSource: 'EXTERNAL_AUDIO',
      taskType: 'BUSINESS',
      createdAt: isoFromNow(-1000 * 60 * 30),
      updatedAt: isoFromNow(-1000 * 60 * 8),
      startedAt: isoFromNow(-1000 * 60 * 42),
      endedAt: null,
      audioDurationSec: 1260,
      audioFileName: 'folio-interrupted.wav',
      speakerNames: ['运营负责人', '商务经理'],
      speakerCount: 2,
      isEncrypted: false,
      hasPassword: false,
      summaryStatus: 'IDLE',
      processingProgress: 45,
      connectionStatus: 'INTERRUPTED',
    },
    {
      id: 'guest-live-debug-1',
      title: 'Folio 蓝牙调试模式',
      status: 'TRANSCRIBING',
      sourceType: 'REALTIME',
      liveSource: 'EXTERNAL_AUDIO',
      taskType: 'REALTIME_SUMMARY',
      createdAt: isoFromNow(-1000 * 60 * 5),
      updatedAt: isoFromNow(-1000 * 60),
      startedAt: isoFromNow(-1000 * 60 * 5),
      endedAt: null,
      audioDurationSec: 0,
      audioFileName: '',
      speakerNames: [],
      speakerCount: 0,
      isEncrypted: false,
      hasPassword: false,
      summaryStatus: 'IDLE',
      processingProgress: 0,
      connectionStatus: 'CONNECTED',
    },
  ]

  const details = {
    'guest-realtime-1': {
      transcripts: [
        { id: 'rt-1', timestamp: '09:00', speaker: '李明', content: '本周重点是把 Folio 设备录音链路稳定下来。', isHighlight: true },
        { id: 'rt-2', timestamp: '09:08', speaker: '王工', content: '移动端已经能直接接收设备流，接下来要补游客体验。', isHighlight: false },
        { id: 'rt-3', timestamp: '09:18', speaker: '陈雨', content: '外部客户更关注首次进入时不要立刻弹手机号授权。', isHighlight: true },
      ],
      focusSegments: [
        { id: 'fs-1', segmentId: 'fs-1', startOffsetMs: 120000, endOffsetMs: 360000, startClockHm: '09:02' },
        { id: 'fs-2', segmentId: 'fs-2', startOffsetMs: 900000, endOffsetMs: 1140000, startClockHm: '09:15' },
      ],
      summaries: {
        all: {
          topic: '游客模式与创建前授权体验设计',
          conclusions: ['首页、会议列表、详情页均应允许游客直接浏览。', '真正写入用户资产的动作统一在创建会议前触发授权。'],
          decisions: ['移动端默认进入游客模式并提供 mock 数据。', '实时会议和离线导入在提交时拉起微信手机号授权。'],
          todos: [
            { title: '补齐游客 mock 数据', owner: '王工', deadline: '今天 18:00' },
            { title: '优化授权回跳体验', owner: '李明', deadline: '明天中午' },
          ],
          updatedAt: isoFromNow(-1000 * 60 * 40),
        },
        focus: {
          topic: '创建前授权',
          conclusions: ['审核阶段优先避免首屏强授权。'],
          decisions: ['创建会议时再换取手机号授权登录态。'],
          todos: [{ title: '整理审核说明文案', owner: '陈雨', deadline: '本周五' }],
          updatedAt: isoFromNow(-1000 * 60 * 35),
        },
      },
    },
    'guest-upload-1': {
      transcripts: [
        { id: 'up-1', timestamp: '14:03', speaker: '陈雨', content: '客户希望回访纪要可以直接看到重点结论和待办。', isHighlight: true },
        { id: 'up-2', timestamp: '14:10', speaker: '客户代表', content: '如果移动端能先看示例，再决定是否登录，会更自然。', isHighlight: false },
      ],
      focusSegments: [
        { id: 'fs-3', segmentId: 'fs-3', startOffsetMs: 300000, endOffsetMs: 540000, startClockHm: '14:05' },
      ],
      summaries: {
        all: {
          topic: '客户回访需求确认',
          conclusions: ['客户更接受先体验后授权的路径。', '录音导入后的纪要摘要仍然是高频需求。'],
          decisions: ['保留离线导入能力，并在提交时授权。'],
          todos: [{ title: '设计游客导入前提示', owner: '产品经理', deadline: '下周一' }],
          updatedAt: isoFromNow(-1000 * 60 * 90),
        },
        focus: {
          topic: '离线导入授权时机',
          conclusions: ['不要在进入页面前触发授权。'],
          decisions: ['用户选择文件并提交时再拉起授权。'],
          todos: [{ title: '补联调验证', owner: '移动端', deadline: '下周二' }],
          updatedAt: isoFromNow(-1000 * 60 * 80),
        },
      },
    },
    'guest-interrupted-1': {
      transcripts: [
        { id: 'it-1', timestamp: '16:01', speaker: '运营负责人', content: '设备刚才断开了，先记录一下现状。', isHighlight: false },
      ],
      focusSegments: [],
      summaries: {
        all: {
          topic: '连接中断示例会议',
          conclusions: ['游客模式下可浏览中断页示例。'],
          decisions: ['恢复真实会议仍需先完成授权创建。'],
          todos: [{ title: '优化中断提示', owner: '移动端', deadline: '本周内' }],
          updatedAt: isoFromNow(-1000 * 60 * 12),
        },
        focus: {
          topic: '中断页浏览体验',
          conclusions: ['需要明确区分示例数据与真实会议。'],
          decisions: ['游客只能结束示例，不支持恢复录音。'],
          todos: [],
          updatedAt: isoFromNow(-1000 * 60 * 12),
        },
      },
    },
    'guest-live-debug-1': {
      transcripts: [],
      focusSegments: [],
      summaries: {
        all: {
          topic: 'Folio 蓝牙前端调试',
          conclusions: [],
          decisions: [],
          todos: [],
          updatedAt: isoFromNow(0),
        },
        focus: {
          topic: 'Folio 蓝牙前端调试',
          conclusions: [],
          decisions: [],
          todos: [],
          updatedAt: isoFromNow(0),
        },
      },
    },
  }

  return {
    meetings,
    details,
    voiceprint: {
      autoLabelEnabled: true,
      syncLabelsEnabled: true,
      sampleCount: 2,
      lastSampleAt: isoFromNow(-1000 * 60 * 60 * 6),
    },
    speakers: [
      { id: 'guest-spk-1', name: '李明', hasEmbedding: true },
      { id: 'guest-spk-2', name: '陈雨', hasEmbedding: true },
    ],
    channelConfigs: {
      wechat: { appKey: 'guest-wechat-app-key', appSecret: '', testedAt: isoFromNow(-1000 * 60 * 60 * 24) },
      dingtalk: { appKey: 'guest-dingtalk-app-key', appSecret: '', testedAt: isoFromNow(-1000 * 60 * 60 * 48) },
    },
  }
}

const guestState = createInitialState()

const GUEST_USER = {
  id: 'guest-user',
  username: 'guest_demo',
  displayName: '游客体验账号',
  role: '游客模式',
  email: '',
  phoneNumber: '',
  phoneNumberMasked: '创建会议时再授权',
  authProvider: 'GUEST',
  status: 'ACTIVE',
}

function findMeeting(meetingId) {
  return guestState.meetings.find((item) => String(item.id) === String(meetingId)) || null
}

function ensureDetail(meetingId) {
  return guestState.details[String(meetingId)] || {
    transcripts: [],
    focusSegments: [],
    summaries: {
      all: { topic: '', conclusions: [], decisions: [], todos: [], updatedAt: isoFromNow(0) },
      focus: { topic: '', conclusions: [], decisions: [], todos: [], updatedAt: isoFromNow(0) },
    },
  }
}

export function getGuestUser() {
  return clone(GUEST_USER)
}

export function getGuestMeetings(params = {}) {
  const page = Math.max(1, Number(params.page || 1))
  const pageSize = Math.max(1, Number(params.pageSize || 20))
  const keyword = String(params.keyword || '').trim().toLowerCase()
  const sourceType = String(params.sourceType || '').trim()
  const status = String(params.status || '').trim()
  const date = String(params.date || '').trim()

  let items = guestState.meetings.slice()
  if (keyword) {
    items = items.filter((item) => String(item.title || '').toLowerCase().includes(keyword))
  }
  if (sourceType) {
    items = items.filter((item) => item.sourceType === sourceType)
  }
  if (status) {
    const statusValues = status.split(',').map((item) => item.trim().toUpperCase()).filter(Boolean)
    items = items.filter((item) => statusValues.includes(String(item.status || '').toUpperCase()))
  }
  if (date) {
    items = items.filter((item) => String(item.createdAt || '').slice(0, 10) === date)
  }

  items.sort((a, b) => String(b.createdAt || '').localeCompare(String(a.createdAt || '')))
  const total = items.length
  const start = (page - 1) * pageSize
  return {
    items: clone(items.slice(start, start + pageSize)),
    total,
    page,
    pageSize,
  }
}

export function getGuestMeeting(meetingId) {
  const meeting = findMeeting(meetingId)
  if (!meeting) throw new Error('示例会议不存在')
  return clone(meeting)
}

export function getGuestMeetingDetail(meetingId) {
  const meeting = findMeeting(meetingId)
  if (!meeting) throw new Error('示例会议不存在')
  const detail = ensureDetail(meetingId)
  return clone({
    ...meeting,
    audioUrl: '',
    transcripts: detail.transcripts || [],
    focusSegments: detail.focusSegments || [],
    keywords: [],
  })
}

export function verifyGuestMeetingPassword(meetingId, password) {
  const meeting = findMeeting(meetingId)
  if (!meeting) throw new Error('示例会议不存在')
  if (!meeting.hasPassword) return { ok: true }
  return password === meeting.mockPassword
    ? { ok: true }
    : { ok: false, message: '示例会议密码错误，可输入 2468 体验' }
}

export function deleteGuestMeeting(meetingId) {
  const index = guestState.meetings.findIndex((item) => String(item.id) === String(meetingId))
  if (index < 0) throw new Error('示例会议不存在')
  guestState.meetings.splice(index, 1)
  delete guestState.details[String(meetingId)]
  return { message: '示例会议已删除' }
}

export function getGuestSummary(meetingId, mode = 'all') {
  const detail = ensureDetail(meetingId)
  return clone(detail.summaries[mode === 'focus' ? 'focus' : 'all'])
}

export function updateGuestSummary(meetingId, payload = {}) {
  const detail = ensureDetail(meetingId)
  const mode = payload.mode === 'focus' ? 'focus' : 'all'
  detail.summaries[mode] = {
    topic: payload.topic || '',
    conclusions: Array.isArray(payload.conclusions) ? payload.conclusions : [],
    decisions: Array.isArray(payload.decisions) ? payload.decisions : [],
    todos: Array.isArray(payload.todos) ? payload.todos : [],
    updatedAt: isoFromNow(0),
  }
  guestState.details[String(meetingId)] = detail
  return clone(detail.summaries[mode])
}

export function getGuestProcessingStatus(meetingId) {
  const meeting = findMeeting(meetingId)
  if (!meeting) throw new Error('示例会议不存在')
  return {
    status: meeting.status,
    summaryStatus: meeting.summaryStatus || (meeting.status === 'COMPLETED' ? 'COMPLETED' : 'IDLE'),
    processingProgress: meeting.processingProgress || 0,
    errorMessage: '',
  }
}

export function generateGuestSummary(meetingId) {
  const meeting = findMeeting(meetingId)
  if (!meeting) throw new Error('示例会议不存在')
  meeting.summaryStatus = 'COMPLETED'
  return { ok: true, message: '示例总结已刷新' }
}

export function guestMeetingQA(meetingId, question) {
  const summary = getGuestSummary(meetingId, 'all')
  const text = String(question || '').trim()
  return {
    answer: text
      ? `游客模式回答：当前会议主题是「${summary.topic || '示例会议'}」，核心结论有 ${summary.conclusions.length || 0} 条，待办有 ${summary.todos.length || 0} 项。登录后可基于真实会议内容继续问答。`
      : '游客模式下暂无问题内容。',
  }
}

export function pushGuestTodos(_meetingId, payload = {}) {
  const channel = payload.channel === 'dingtalk' ? '钉钉' : '企业微信'
  return { message: `游客模式已模拟推送到${channel}` }
}

export function endGuestMeeting(meetingId) {
  const meeting = findMeeting(meetingId)
  if (!meeting) throw new Error('示例会议不存在')
  meeting.status = 'COMPLETED'
  meeting.summaryStatus = 'COMPLETED'
  meeting.processingProgress = 100
  meeting.endedAt = isoFromNow(0)
  meeting.updatedAt = isoFromNow(0)
  return { message: '示例会议已结束' }
}

export function resumeGuestMeeting() {
  throw new Error('游客模式仅支持浏览中断页示例，恢复真实会议请先授权并创建会议')
}

export function getGuestModelHealth() {
  const items = [
    { name: '实时转写服务', ok: true, detail: '游客模式示例数据', latency_ms: 38 },
    { name: '离线解析服务', ok: true, detail: '游客模式示例数据', latency_ms: 62 },
    { name: '总结服务', ok: true, detail: '游客模式示例数据', latency_ms: 54 },
  ]
  return {
    overall: 'healthy',
    items,
  }
}

export function getGuestModelStatus() {
  return {
    realtime: { ready: true, status: 'ready', label: '实时转写已就绪（游客示例）' },
    offline: { ready: true, status: 'ready', label: '离线解析已就绪（游客示例）' },
    summary: { ready: true, status: 'ready', label: '总结模型已就绪（游客示例）' },
  }
}

export function getGuestVoiceprintSettings() {
  return clone(guestState.voiceprint)
}

export function saveGuestVoiceprintSettings(payload = {}) {
  guestState.voiceprint = {
    ...guestState.voiceprint,
    autoLabelEnabled: Boolean(payload.autoLabelEnabled),
    syncLabelsEnabled: Boolean(payload.syncLabelsEnabled),
  }
  return clone(guestState.voiceprint)
}

export function listGuestSpeakers() {
  return clone(guestState.speakers)
}

export function deleteGuestSpeaker(speakerId) {
  guestState.speakers = guestState.speakers.filter((item) => item.id !== speakerId)
  guestState.voiceprint.sampleCount = guestState.speakers.length
  return { message: '示例说话人已删除' }
}

export function getGuestChannelConfig(channel) {
  return clone(guestState.channelConfigs[channel] || { appKey: '', appSecret: '', testedAt: '' })
}

export function saveGuestChannelConfig(channel, payload = {}) {
  guestState.channelConfigs[channel] = {
    ...(guestState.channelConfigs[channel] || {}),
    appKey: payload.appKey || '',
    appSecret: payload.appSecret || '',
    testedAt: isoFromNow(0),
  }
  return clone(guestState.channelConfigs[channel])
}

export function testGuestChannelConfig(channel) {
  return {
    message: `${channel === 'dingtalk' ? '钉钉' : '企业微信'}示例连接测试通过`,
  }
}
