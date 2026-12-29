<template>
  <view class="page-bg">
    <view class="nav-bar" :style="navBarStyle">
      <view class="nav-left" @tap="goBack">
        <text class="nav-back">‹</text>
      </view>
      <text class="nav-title">纪要详情</text>
      <view class="nav-right">
        <view
          v-if="!transcriptOnly && !processingFailed"
          class="nav-action action-primary"
          :class="{ 'action-disabled': !isExportReady }"
          @tap="onExportTap"
        >
          <text class="nav-action-text nav-action-text-primary">{{ exportButtonText }}</text>
        </view>
      </view>
    </view>

    <scroll-view scroll-y class="main-scroll">
      <view class="meeting-title-section">
        <view class="meeting-name-row">
          <text class="meeting-name">{{ meeting.title || '加载中...' }}</text>
          <view class="meeting-name-edit" @tap="editMeetingName">
            <text class="meeting-name-edit-text">编辑</text>
          </view>
        </view>
        <view class="meeting-chips">
          <view class="chip chip-blue">
            <text class="chip-text">重点段 {{ segments.length || 0 }}</text>
          </view>
          <view class="chip chip-green">
            <text class="chip-text">待办 {{ activeTodoRows.length || 0 }}</text>
          </view>
          <view class="chip chip-gray">
            <text class="chip-text">{{ durationChipText }}</text>
          </view>
        </view>
        <view class="meeting-meta">
          <view class="meta-item">
            <view class="meta-cal-icon">
              <view class="cal-top"></view>
              <view class="cal-body"></view>
            </view>
            <text class="meta-text">{{ meetingDate }}</text>
          </view>
          <view class="meta-item">
            <view class="meta-mic-icon">
              <view class="mic-pill"></view>
              <view class="mic-stand"></view>
              <view class="mic-base"></view>
            </view>
            <text class="meta-text">{{ meeting.audioFileName || '会议录音' }}</text>
          </view>
        </view>
        <view v-if="focusMeta" class="focus-hint">
          <text class="focus-hint-text">{{ focusMeta }}</text>
        </view>
        <view v-if="statusText" class="status-hint">
          <text class="status-hint-text">{{ statusText }}</text>
        </view>
        <view v-if="errorMsg" class="error-hint">
          <text class="error-hint-text">{{ errorMsg }}</text>
        </view>
        <button v-if="audioLoadFailed" class="processing-retry" :disabled="audioRefreshing" @tap="refreshAudio">
          {{ audioRefreshing ? '正在获取录音…' : '录音暂不可播放，点按刷新' }}
        </button>
        <button v-if="canRetryProcessing" class="processing-retry" :disabled="retrying" @tap="retryProcessing">
          {{ retrying ? '正在提交…' : (meeting.recognitionEngine === 'volcengine' ? '重试火山引擎转写' : '重试本地转写') }}
        </button>
      </view>

      <view class="tab-bar">
        <view v-if="!transcriptOnly" class="tab-item" :class="activeTab === 'all' ? 'tab-active' : 'tab-inactive'" @tap="setActiveTab('all')">
          <text>全程总结</text>
        </view>
        <view class="tab-item" :class="activeTab === 'focus' ? 'tab-active' : 'tab-inactive'" @tap="setActiveTab('focus')">
          <text>{{ transcriptOnly ? '重点段' : '重点总结' }}</text>
        </view>
        <view class="tab-item" :class="activeTab === 'transcript' ? 'tab-active' : 'tab-inactive'" @tap="setActiveTab('transcript')">
          <text>全程转录</text>
        </view>
        <view class="tab-item" :class="activeTab === 'qa' ? 'tab-active' : 'tab-inactive'" @tap="setActiveTab('qa')">
          <text>问答</text>
        </view>
      </view>

      <view v-if="activeTab === 'all' || activeTab === 'focus'" class="content-area">
        <view v-if="activeTab === 'focus'" class="summary-card">
          <view class="card-header">
            <view class="card-icon card-icon-focus"><text>🚩</text></view>
            <text class="card-title">重点段列表</text>
          </view>
          <view v-if="focusSegmentsSorted.length === 0" class="empty-box">
            <text class="empty-text">当前会议未标记重点段，请回到实时录音页开始/结束重点后再查看。</text>
          </view>
          <view v-else class="focus-segment-list">
            <view v-for="(segment, idx) in focusSegmentsSorted" :key="segment.segmentId || idx" class="focus-segment-item">
              <view class="focus-segment-main">
                <text class="focus-segment-index">重点段 {{ idx + 1 }}</text>
                <text class="focus-segment-time">
                  开始 {{ segment.startClockHm || '--:--' }} · 偏移 +{{ formatOffsetMmSs(segment.startOffsetMs || 0) }}
                </text>
                <text class="focus-segment-time">
                  {{ segment.endOffsetMs == null ? '进行中，等待结束重点或结束会议自动收口' : `时长 ${formatOffsetMmSs(Math.max(0, Number(segment.endOffsetMs || 0) - Number(segment.startOffsetMs || 0)))}` }}
                </text>
              </view>
              <view class="focus-play-btn" @tap="playFocusSegment(segment)">
                <text class="focus-play-text">
                  {{ focusPlayingSegmentId === segment.segmentId && isPlaying ? '暂停' : '播放' }}
                </text>
              </view>
            </view>
          </view>
        </view>

        <view v-if="summaryLoading" class="tab-loading">
          <view class="tab-spinner"></view>
          <text class="tab-loading-text">{{ summaryLoadingText }}</text>
        </view>

        <block v-else-if="!transcriptOnly">
        <view v-if="!editing" class="summary-card">
          <view class="card-header">
            <text class="card-title">{{ activeTab === 'focus' ? '重点主题' : '会议主题' }}</text>
            <view class="small-action" @tap="editing = true">
              <text class="small-action-text">编辑</text>
            </view>
          </view>
          <text class="card-body">{{ activeSummary.topic || '暂无主题，请先生成会议总结。' }}</text>
        </view>

        <view v-if="!editing" class="summary-card">
          <view class="card-header">
            <text class="card-title">{{ activeTab === 'focus' ? '重点结论' : '核心结论' }}</text>
          </view>
          <view v-if="!activeSummary.conclusions || activeSummary.conclusions.length === 0" class="empty-box">
            <text class="empty-text">暂无结论内容</text>
          </view>
          <view v-else class="summary-list">
            <view v-for="(item, idx) in activeSummary.conclusions" :key="'c' + idx" class="summary-list-item">
              <view class="summary-dot summary-dot-purple"></view>
              <text class="summary-list-text">{{ item }}</text>
            </view>
          </view>
        </view>

        <view v-if="!editing" class="summary-card">
          <view class="card-header">
            <text class="card-title">{{ activeTab === 'focus' ? '重点决策' : '核心决策' }}</text>
          </view>
          <view v-if="!activeSummary.decisions || activeSummary.decisions.length === 0" class="empty-box">
            <text class="empty-text">暂无决策内容</text>
          </view>
          <view v-else class="summary-list">
            <view v-for="(item, idx) in activeSummary.decisions" :key="'d' + idx" class="summary-list-item">
              <view class="summary-dot"></view>
              <text class="summary-list-text">{{ item }}</text>
            </view>
          </view>
        </view>

        <view v-if="!editing" class="summary-card">
          <view class="card-header">
            <text class="card-title">{{ activeTab === 'focus' ? '重点待办' : '待办事项' }}</text>
          </view>
          <view v-if="activeTodoRows.length === 0" class="empty-box">
            <text class="empty-text">暂无待办事项</text>
          </view>
          <view v-else class="todos-list">
            <view v-for="(todo, idx) in activeTodoRows" :key="'t' + idx" class="todo-item">
              <view class="todo-content">
                <text class="todo-title">{{ todo.title }}</text>
                <view class="todo-meta">
                  <text class="todo-owner">👤 {{ todo.owner || '待指定' }}</text>
                  <text class="todo-deadline">📅 {{ todo.deadline || '待确定' }}</text>
                </view>
              </view>
            </view>
          </view>
        </view>

        <view v-if="editing" class="summary-card">
          <view class="card-header">
            <view class="card-icon card-icon-blue"><text>✏️</text></view>
            <text class="card-title">编辑{{ activeTab === 'focus' ? '重点总结' : '全程总结' }}</text>
            <view class="small-action" @tap="cancelEdit">
              <text class="small-action-text">取消</text>
            </view>
          </view>
          <view class="editor-field">
            <text class="editor-label">主题</text>
            <input class="editor-input" v-model="draftTopic" placeholder="请输入主题" />
          </view>
          <view class="editor-field">
            <text class="editor-label">结论（每行一条）</text>
            <textarea class="editor-textarea" v-model="draftConclusions" auto-height />
          </view>
          <view class="editor-field">
            <text class="editor-label">决策（每行一条）</text>
            <textarea class="editor-textarea" v-model="draftDecisions" auto-height />
          </view>
          <view class="editor-field">
            <text class="editor-label">待办（标题|负责人|截止时间）</text>
            <textarea class="editor-textarea" v-model="draftTodos" auto-height />
          </view>
          <view class="editor-actions">
            <view class="editor-btn editor-btn-primary" @tap="saveCurrent">
              <text class="editor-btn-text">{{ saving ? '保存中...' : '保存总结' }}</text>
            </view>
          </view>
        </view>
        </block>
      </view>

      <view v-if="activeTab === 'transcript'" class="content-area">
        <view class="transcript-card">
          <view class="transcript-card-header">
            <view>
              <text class="transcript-title">全程转录</text>
              <text class="transcript-sub">共 {{ transcriptList.length }} 条记录</text>
            </view>
          </view>
          <view v-if="transcriptLoading" class="tab-loading">
            <view class="tab-spinner"></view>
            <text class="tab-loading-text">{{ transcriptLoadingText }}</text>
          </view>
          <view v-else-if="transcriptList.length === 0" class="loading-hint"><text>暂无转录内容</text></view>
          <view v-else class="transcript-list">
            <view v-for="(item, idx) in transcriptList" :key="item.id || idx" class="transcript-item" :class="{ 'transcript-item-highlight': item.isHighlight }">
              <view class="timeline-dot"></view>
              <view class="timeline-line" v-if="idx < transcriptList.length - 1"></view>
              <view class="transcript-body" hover-class="transcript-body-hover" :hover-stay-time="80" @tap="seekToTranscript(item)">
                <view class="transcript-meta">
                  <text class="transcript-time">{{ item.timestamp || '' }}</text>
                  <text class="transcript-speaker">{{ displaySpeaker(item) }}</text>
                </view>
                <text class="transcript-text">{{ item.content }}</text>
              </view>
            </view>
          </view>
        </view>
      </view>

      <view v-if="activeTab === 'qa'" class="content-area">
        <view class="qa-card">
          <view class="qa-header">
            <text class="qa-title">会议问答</text>
            <text class="qa-hint">基于当前会议内容</text>
          </view>
          <view v-if="qaTabLoading" class="tab-loading">
            <view class="tab-spinner"></view>
            <text class="tab-loading-text">{{ summaryLoadingText }}</text>
          </view>
          <block v-else>
          <scroll-view scroll-y class="qa-messages">
            <view v-for="(msg, idx) in qaMessages" :key="idx" class="qa-msg" :class="msg.role === 'user' ? 'qa-msg-user' : 'qa-msg-ai'">
              <view class="qa-bubble" :class="msg.role === 'user' ? 'qa-bubble-user' : 'qa-bubble-ai'">
                <text v-if="msg.role === 'assistant'" class="qa-from">会议助手</text>
                <text class="qa-text" :class="{ 'qa-text-user': msg.role === 'user' }">{{ msg.text }}</text>
              </view>
            </view>
            <view v-if="qaLoading" class="qa-msg qa-msg-ai">
              <view class="qa-bubble qa-bubble-ai">
                <text class="qa-from">会议助手</text>
                <text class="qa-text qa-loading-text">正在思考中...</text>
              </view>
            </view>
          </scroll-view>
          <view class="qa-input-bar">
            <input class="qa-input" v-model="qaInput" placeholder="输入你的问题..." @confirm="sendQuestion" />
            <view class="qa-send-btn" @tap="sendQuestion">
              <text class="qa-send-text">{{ qaLoading ? '...' : '发送' }}</text>
            </view>
          </view>
          </block>
        </view>
      </view>

      <view v-if="meeting.audioUrl" class="audio-player-spacer"></view>
    </scroll-view>

    <view v-if="meeting.audioUrl" class="audio-player">
      <view class="player-time">
        <text class="time-current">{{ formatPlayTime(currentTime) }}</text>
        <text class="time-total">{{ formatPlayTime(totalDuration) }}</text>
      </view>
      <view
        class="progress-bar"
        @touchstart="onProgressTouchStart"
        @touchmove.stop.prevent="onProgressTouchMove"
        @touchend="onProgressTouchEnd"
        @touchcancel="onProgressTouchEnd"
      >
        <view class="progress-track">
          <view class="progress-fill" :style="{ width: progressPercent + '%' }"></view>
          <view class="progress-thumb" :style="{ left: progressPercent + '%' }"></view>
        </view>
      </view>
      <view class="player-controls">
        <view class="control-btn" @tap="seekBackward">
          <view class="seek-icon seek-icon-back">
            <view class="seek-tri seek-tri-left"></view>
            <view class="seek-tri seek-tri-left"></view>
          </view>
        </view>
        <view class="play-btn" @tap="togglePlay">
          <view v-if="isPlaying" class="pause-icon">
            <view class="pause-bar"></view>
            <view class="pause-bar"></view>
          </view>
          <view v-else class="play-triangle"></view>
        </view>
        <view class="control-btn" @tap="seekForward">
          <view class="seek-icon seek-icon-forward">
            <view class="seek-tri seek-tri-right"></view>
            <view class="seek-tri seek-tri-right"></view>
          </view>
        </view>
      </view>
    </view>

    <view v-if="meetingNameModalVisible" class="meeting-name-mask" @tap="closeMeetingNameModal">
      <view class="meeting-name-dialog" @tap.stop>
        <text class="meeting-name-dialog-title">修改会议名称</text>
        <input
          class="meeting-name-input"
          v-model="meetingNameDraft"
          maxlength="100"
          placeholder="请输入会议名称"
          @input="meetingNameError = ''"
          @confirm="saveMeetingName"
        />
        <text v-if="meetingNameError" class="meeting-name-error">{{ meetingNameError }}</text>
        <view class="meeting-name-actions">
          <view class="meeting-name-btn meeting-name-btn-cancel" @tap="closeMeetingNameModal">
            <text class="meeting-name-btn-cancel-text">取消</text>
          </view>
          <view
            class="meeting-name-btn meeting-name-btn-save"
            :class="{ 'meeting-name-btn-disabled': meetingNameSaving }"
            @tap="saveMeetingName"
          >
            <text class="meeting-name-btn-save-text">{{ meetingNameSaving ? '保存中...' : '保存' }}</text>
          </view>
        </view>
      </view>
    </view>

    <view v-if="showWordWorkspace" class="word-workspace">
      <view class="word-nav" :style="wordNavStyle">
        <view class="word-nav-back" @tap="closeWordWorkspace"><text>‹</text></view>
        <view class="word-nav-title-wrap">
          <text class="word-nav-title">word纪要</text>
          <text class="word-nav-sub">{{ meetingDate }}</text>
        </view>
        <view class="word-nav-action" @tap="wordEditing ? cancelWordEdit() : startWordEdit()">
          <text class="word-nav-action-text">{{ wordEditing ? '预览' : '编辑' }}</text>
        </view>
      </view>

      <scroll-view scroll-y class="word-scroll">
        <view class="word-paper">
          <text class="word-paper-title">{{ meeting.title || '会议纪要' }}</text>
          <text class="word-paper-meta">会议日期：{{ meetingDate }}</text>

          <block v-if="wordEditing">
            <view class="word-edit-field">
              <text class="word-edit-label">会议主题</text>
              <input class="word-edit-input" v-model="wordDraftTopic" placeholder="请输入会议主题" />
            </view>
            <view class="word-edit-field">
              <text class="word-edit-label">核心结论（每行一条）</text>
              <textarea class="word-edit-textarea" v-model="wordDraftConclusions" :maxlength="-1" placeholder="请输入核心结论" />
            </view>
            <view class="word-edit-field">
              <text class="word-edit-label">核心决策（每行一条）</text>
              <textarea class="word-edit-textarea" v-model="wordDraftDecisions" :maxlength="-1" placeholder="请输入核心决策" />
            </view>
            <view class="word-edit-field">
              <text class="word-edit-label">待办事项（事项|负责人|截止时间）</text>
              <textarea class="word-edit-textarea" v-model="wordDraftTodos" :maxlength="-1" placeholder="例如：完成验收方案|张三|7月20日" />
            </view>
          </block>

          <block v-else>
            <view class="word-section">
              <text class="word-section-title">会议主题</text>
              <text class="word-section-body">{{ allSummary.topic || '暂无主题' }}</text>
            </view>
            <view class="word-section">
              <text class="word-section-title">核心结论</text>
              <view v-if="allSummary.conclusions && allSummary.conclusions.length" class="word-list">
                <text v-for="(item, index) in allSummary.conclusions" :key="`word-conclusion-${index}`" class="word-list-item">{{ index + 1 }}. {{ item }}</text>
              </view>
              <text v-else class="word-empty">暂无核心结论</text>
            </view>
            <view class="word-section">
              <text class="word-section-title">核心决策</text>
              <view v-if="allSummary.decisions && allSummary.decisions.length" class="word-list">
                <text v-for="(item, index) in allSummary.decisions" :key="`word-decision-${index}`" class="word-list-item">{{ index + 1 }}. {{ item }}</text>
              </view>
              <text v-else class="word-empty">暂无核心决策</text>
            </view>
            <view class="word-section">
              <text class="word-section-title">待办事项</text>
              <view v-if="allSummary.todos && allSummary.todos.length" class="word-todo-list">
                <view v-for="(todo, index) in allSummary.todos" :key="`word-todo-${index}`" class="word-todo-item">
                  <text class="word-todo-title">{{ index + 1 }}. {{ todo.title }}</text>
                  <text class="word-todo-meta">{{ todo.owner || '待指定' }} · {{ todo.deadline || '待确定' }}</text>
                </view>
              </view>
              <text v-else class="word-empty">暂无待办事项</text>
            </view>
          </block>
        </view>
      </scroll-view>

      <view class="word-footer">
        <view v-if="wordEditing" class="word-footer-btn word-footer-secondary" @tap="cancelWordEdit">
          <text class="word-footer-secondary-text">取消</text>
        </view>
        <view class="word-footer-btn word-footer-primary" @tap="wordEditing ? saveWordSummary() : exportWord()">
          <text class="word-footer-primary-text">{{ wordEditing ? (saving ? '保存中...' : '保存') : (wordExporting ? '生成中...' : '导出 Word') }}</text>
        </view>
      </view>
    </view>
  </view>
</template>

<script>
import {
  getMeeting,
  getMeetingDetail,
  getProcessingStatus,
  startProcessing,
  getSummary,
  exportSummaryWord,
  meetingQA,
  pushTodos,
  updateMeeting,
  updateSummary,
} from '@/api/meeting'
import { formatOffsetMmSs, buildSpeakerDisplayMap, speakerDisplayName, parseMeetingDate } from '@/utils/meeting'
import { canRetryFromFile, confirmCloudRecognition } from '@/utils/recognition'
import { resolveApiUrl } from '@/utils/request'

function listToText(list) {
  return (list || []).join('\n')
}

function textToList(text) {
  return String(text || '')
    .split('\n')
    .map((item) => item.trim())
    .filter(Boolean)
}

function parseTodoDraft(text) {
  return String(text || '')
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean)
    .map((line) => {
      const [title, owner, deadline] = line.split('|').map((item) => item.trim())
      return { title, owner, deadline }
    })
    .filter((item) => item.title)
}

export default {
  data() {
    return {
      meetingId: '',
      activeTab: 'all',
      showWordWorkspace: false,
      wordEditing: false,
      wordExporting: false,
      loading: false,
      retrying: false,
      audioLoadFailed: false,
      audioRefreshing: false,
      saving: false,
      pushingTodos: false,
      editing: false,
      errorMsg: '',
      statusText: '',
      meeting: {},
      allSummary: { topic: '', conclusions: [], decisions: [], todos: [] },
      focusSummary: { topic: '', conclusions: [], decisions: [], todos: [] },
      segments: [],
      transcriptList: [],
      selectedTodos: [],
      draftTopic: '',
      draftConclusions: '',
      draftDecisions: '',
      draftTodos: '',
      wordDraftTopic: '',
      wordDraftConclusions: '',
      wordDraftDecisions: '',
      wordDraftTodos: '',
      isPlaying: false,
      currentTime: 0,
      totalDuration: 0,
      isSeeking: false,
      progressBarRect: null,
      innerAudioContext: null,
      statusTimer: null,
      prevSummaryStatus: null,
      prevMeetingStatus: null,
      qaInput: '',
      qaLoading: false,
      qaMessages: [
        { role: 'assistant', text: '可以直接问我：这次会议的核心决策、待办事项、负责人与截止时间等。' },
      ],
      focusPlayingSegmentId: '',
      focusPlayEndTime: null,
      navPaddingTopPx: 44,
      navContentHeightPx: 44,
      pendingOpenWord: false,
      meetingNameModalVisible: false,
      meetingNameDraft: '',
      meetingNameError: '',
      meetingNameSaving: false,
    }
  },
  computed: {
    navBarStyle() {
      return `padding-top: ${this.navPaddingTopPx}px; min-height: ${this.navContentHeightPx}px;`
    },
    wordNavStyle() {
      return `padding-top: ${this.navPaddingTopPx}px; min-height: ${this.navContentHeightPx}px;`
    },
    progressPercent() {
      return this.totalDuration ? (this.currentTime / this.totalDuration) * 100 : 0
    },
    meetingDate() {
      const updatedAt = this.activeSummary.updatedAt || this.allSummary.updatedAt
      if (updatedAt) return parseMeetingDate(updatedAt).toLocaleDateString('zh-CN')
      if (this.meeting.createdAt) return String(this.meeting.createdAt).slice(0, 10)
      return '--'
    },
    activeSummary() {
      return this.activeTab === 'focus' ? this.focusSummary : this.allSummary
    },
    activeTodoRows() {
      return Array.isArray(this.activeSummary.todos) ? this.activeSummary.todos : []
    },
    focusSegmentsSorted() {
      return (this.segments || []).slice().sort((a, b) => Number(a.startOffsetMs || 0) - Number(b.startOffsetMs || 0))
    },
    focusMeta() {
      if (this.segments.length === 0) return ''
      const activeCount = this.segments.filter((item) => item.endOffsetMs == null).length
      return `已标记 ${this.segments.length} 段重点${activeCount ? `，其中 ${activeCount} 段仍在进行中` : ''}`
    },
    durationChipText() {
      const sec = Number(this.meeting.audioDurationSec || this.totalDuration || 0)
      if (!sec) return '全程 --'
      if (sec < 60) return `全程 ${sec}秒`
      const minutes = Math.round(sec / 60)
      return `全程 ${minutes}分`
    },
    transcriptOnly() {
      return this.meeting.taskType === 'TRANSCRIPT_ONLY'
    },
    processingFailed() {
      return this.meeting.status === 'FAILED' || this.meeting.status === 'UPLOADED'
    },
    canRetryProcessing() {
      return this.processingFailed && canRetryFromFile(this.meeting) && !!this.meeting.audioUrl && !String(this.meetingId).startsWith('guest-')
    },
    isExportReady() {
      if (!this.meetingId) return false
      if (this.meeting.status !== 'COMPLETED') return false
      return this.meeting.summaryStatus === 'COMPLETED'
    },
    exportButtonText() {
      return this.isExportReady ? '导出' : 'AI生成中...'
    },
    hasSummaryContent() {
      const s = this.activeSummary || {}
      return Boolean(
        (s.topic && String(s.topic).trim()) ||
        (Array.isArray(s.conclusions) && s.conclusions.length) ||
        (Array.isArray(s.decisions) && s.decisions.length) ||
        (Array.isArray(s.todos) && s.todos.length),
      )
    },
    // 总结 tab（全程/重点）：模型转录或 AI 总结仍在进行、数据未就绪时显示局部 loading
    summaryLoading() {
      if (this.transcriptOnly) return false
      if (this.loading) return true
      if (this.hasSummaryContent) return false
      const status = this.meeting.status
      const ss = this.meeting.summaryStatus
      if (this.processingFailed || ss === 'FAILED') return false
      if (status && status !== 'COMPLETED') return true
      if (ss === 'GENERATING') return true
      return false
    },
    summaryLoadingText() {
      if (this.loading) return '加载中...'
      if (this.meeting.status && this.meeting.status !== 'COMPLETED') return '会议转录解析中，请稍候...'
      if (this.meeting.summaryStatus === 'GENERATING') return 'AI 总结生成中，请稍候...'
      return '加载中...'
    },
    // 转录 tab：转录尚未完成且暂无转录内容时显示局部 loading
    transcriptLoading() {
      if (this.loading) return true
      if (this.transcriptList.length > 0) return false
      return !this.processingFailed && Boolean(this.meeting.status && this.meeting.status !== 'COMPLETED')
    },
    transcriptLoadingText() {
      if (this.loading) return '加载中...'
      return '会议转录生成中，请稍候...'
    },
    // 问答 tab：会议转录完成前问答不可用，显示局部 loading
    qaTabLoading() {
      if (this.loading) return true
      return !this.processingFailed && Boolean(this.meeting.status && this.meeting.status !== 'COMPLETED')
    },
    // 参考实时会议：未命中预录声纹的发言人按出现顺序显示为 甲乙丙丁…
    speakerDisplayMap() {
      return buildSpeakerDisplayMap(this.transcriptList)
    },
  },
  created() {
    this.setupNavMetrics()
  },
  watch: {
    isExportReady(ready) {
      if (ready && this.pendingOpenWord) {
        this.pendingOpenWord = false
        this.openWordWorkspace()
      }
    },
  },
  onLoad(options) {
    if (options.id) {
      this.meetingId = options.id
      this.loadDetail()
      this.startStatusPolling()
    }
    if (options && options.panel === 'export') {
      this.pendingOpenWord = true
    }
  },
  onUnload() {
    if (this.statusTimer) clearInterval(this.statusTimer)
    if (this.innerAudioContext) {
      this.innerAudioContext.destroy()
    }
  },
  methods: {
    formatOffsetMmSs,
    displaySpeaker(item) {
      return speakerDisplayName(item, this.speakerDisplayMap)
    },
    setupNavMetrics() {
      let statusBar = 20
      try {
        const sys = uni.getSystemInfoSync ? uni.getSystemInfoSync() : null
        if (sys && sys.statusBarHeight) statusBar = sys.statusBarHeight
      } catch (e) { /* ignore */ }
      let paddingTop = statusBar
      let contentHeight = 44
      // #ifdef MP-WEIXIN || MP-BAIDU || MP-TOUTIAO || MP-QQ
      try {
        if (typeof uni.getMenuButtonBoundingClientRect === 'function') {
          const rect = uni.getMenuButtonBoundingClientRect() || {}
          if (rect.top && rect.height) {
            contentHeight = rect.height
            paddingTop = Math.max(statusBar, rect.top - statusBar) + statusBar
          }
        }
      } catch (e) { /* ignore */ }
      // #endif
      this.navPaddingTopPx = paddingTop
      this.navContentHeightPx = contentHeight
    },
    goBack() {
      uni.navigateBack({ fail: () => uni.switchTab({ url: '/pages/meetings/list' }) })
    },

    editMeetingName() {
      if (!this.meetingId) return
      this.meetingNameDraft = this.meeting.title || ''
      this.meetingNameError = ''
      this.meetingNameModalVisible = true
    },

    closeMeetingNameModal() {
      if (this.meetingNameSaving) return
      this.meetingNameModalVisible = false
      this.meetingNameError = ''
    },

    async saveMeetingName() {
      if (this.meetingNameSaving) return
      const next = String(this.meetingNameDraft || '').trim()
      if (!next) {
        this.meetingNameError = '会议名称不能为空'
        return
      }
      const current = String(this.meeting.title || '').trim()
      if (next === current) {
        this.closeMeetingNameModal()
        return
      }
      this.meetingNameSaving = true
      this.meetingNameError = ''
      try {
        const updated = await updateMeeting(this.meetingId, { title: next })
        this.meeting = { ...this.meeting, title: (updated && updated.title) || next }
        this.meetingNameModalVisible = false
        uni.showToast({ title: '会议名称已更新', icon: 'success' })
      } catch (e) {
        this.meetingNameError = (e && e.message) || '修改失败，请重试'
      } finally {
        this.meetingNameSaving = false
      }
    },

    async retryProcessing() {
      if (this.retrying || !this.canRetryProcessing) return
      this.retrying = true
      try {
        if (this.meeting.recognitionEngine === 'volcengine') {
          const agreed = await confirmCloudRecognition(true)
          if (!agreed) return
        }
        await startProcessing(this.meetingId)
        await this.loadDetail()
      } catch (e) {
        this.errorMsg = e.message || '重试失败，请稍后再试'
      } finally {
        this.retrying = false
      }
    },

    setProcessingFailure(status) {
      this.statusText = ''
      if (status.errorCode === 'CLOUD_LIVE_INCOMPLETE') {
        if (this.prevMeetingStatus !== status.status) this.activeTab = 'transcript'
        this.errorMsg = status.errorMessage || '实时转写未完整确认，本场未授权会后补转。已保留录音和已有文字，可在下方回听。'
        return
      }
      this.errorMsg = status.errorMessage || (status.status === 'UPLOADED' ? '录音已保存，尚未开始转写。' : '转写失败，请检查服务状态。')
    },

    async loadDetail() {
      this.loading = true
      this.errorMsg = ''
      try {
        const detail = await getMeetingDetail(this.meetingId)
        this.meeting = {
          ...detail,
          audioUrl: resolveApiUrl(detail.audioUrl || ''),
        }
        this.prevMeetingStatus = detail.status
        this.prevSummaryStatus = detail.summaryStatus
        if (this.transcriptOnly || this.processingFailed) this.activeTab = 'transcript'
        if (this.processingFailed) this.setProcessingFailure(detail)
        this.transcriptList = detail.transcripts || []
        this.segments = detail.focusSegments || []
        if (this.meeting.audioUrl) this.initAudioPlayer(this.meeting.audioUrl)
        if (detail.errorCode === 'CLOUD_LIVE_INCOMPLETE') return
        const [allSummary, focusSummary] = await Promise.all([
          getSummary(this.meetingId, 'all'),
          getSummary(this.meetingId, 'focus'),
        ])
        this.allSummary = allSummary || { topic: '', conclusions: [], decisions: [], todos: [] }
        this.focusSummary = focusSummary || { topic: '', conclusions: [], decisions: [], todos: [] }
        this.resetSelectedTodos()
        this.syncDraftFromActiveSummary()
      } catch (e) {
        this.errorMsg = e.message || '加载纪要失败'
      } finally {
        this.loading = false
      }
    },

    async refreshAudio() {
      if (this.audioRefreshing || !this.meetingId) return
      this.audioRefreshing = true
      try {
        // 后台转码完成后，原始 Folio 容器会替换为可播放格式，并签发新的回听地址。
        const current = await getMeeting(this.meetingId)
        if (!current.audioUrl) throw new Error('录音尚未就绪，请稍后重试')
        this.meeting.audioUrl = resolveApiUrl(current.audioUrl)
        this.initAudioPlayer(this.meeting.audioUrl)
      } catch (error) {
        uni.showToast({ title: error.message || '录音刷新失败，请稍后重试', icon: 'none' })
      } finally {
        this.audioRefreshing = false
      }
    },

    initAudioPlayer(url) {
      this.audioLoadFailed = false
      if (this.innerAudioContext) {
        this.innerAudioContext.destroy()
      }
      const ctx = uni.createInnerAudioContext()
      ctx.src = url
      ctx.onTimeUpdate(() => {
        this.currentTime = Math.floor(ctx.currentTime || 0)
        if (this.focusPlayEndTime != null && ctx.currentTime >= this.focusPlayEndTime) {
          ctx.pause()
          this.isPlaying = false
          this.focusPlayingSegmentId = ''
          this.focusPlayEndTime = null
        }
      })
      ctx.onCanplay(() => {
        this.totalDuration = Math.floor(ctx.duration || this.meeting.audioDurationSec || 0)
      })
      ctx.onEnded(() => {
        this.isPlaying = false
        this.focusPlayingSegmentId = ''
        this.focusPlayEndTime = null
      })
      ctx.onError(() => {
        if (url !== this.meeting.audioUrl) return
        this.isPlaying = false
        this.audioLoadFailed = true
      })
      this.innerAudioContext = ctx
      this.totalDuration = this.meeting.audioDurationSec || 0
    },

    setActiveTab(tab) {
      this.activeTab = tab
      this.editing = false
      this.resetSelectedTodos()
      this.syncDraftFromActiveSummary()
    },

    syncDraftFromActiveSummary() {
      const summary = this.activeSummary || { topic: '', conclusions: [], decisions: [], todos: [] }
      this.draftTopic = summary.topic || ''
      this.draftConclusions = listToText(summary.conclusions || [])
      this.draftDecisions = listToText(summary.decisions || [])
      this.draftTodos = (summary.todos || [])
        .map((item) => `${item.title}${item.owner ? `|${item.owner}` : ''}${item.deadline ? `|${item.deadline}` : ''}`)
        .join('\n')
    },

    cancelEdit() {
      this.editing = false
      this.syncDraftFromActiveSummary()
    },

    resetSelectedTodos() {
      this.selectedTodos = this.activeTodoRows.map(() => true)
    },

    toggleTodo(index) {
      const next = [...this.selectedTodos]
      next[index] = !next[index]
      this.selectedTodos = next
    },

    startStatusPolling() {
      this.statusTimer = setInterval(async () => {
        if (!this.meetingId) return
        try {
          const status = await getProcessingStatus(this.meetingId)
          // keep meeting.status/summaryStatus in sync so reactive UI (export button) updates
          if (this.meeting && typeof this.meeting === 'object') {
            if (status.status) this.meeting.status = status.status
            this.meeting.errorCode = status.errorCode
            if (status.summaryStatus) this.meeting.summaryStatus = status.summaryStatus
          }
          if (this.processingFailed) {
            this.setProcessingFailure(status)
            this.prevMeetingStatus = status.status
            this.prevSummaryStatus = status.summaryStatus
            return
          }
          if (status.summaryStatus === 'GENERATING') {
            this.statusText = 'AI 总结生成中...'
            this.errorMsg = ''
            this.prevSummaryStatus = 'GENERATING'
            this.prevMeetingStatus = status.status
            return
          }
          if (status.summaryStatus === 'FAILED') {
            this.statusText = 'AI 总结生成失败，可点击重新生成'
            this.errorMsg = status.errorMessage || ''
            this.prevSummaryStatus = status.summaryStatus
            this.prevMeetingStatus = status.status
            return
          }
          this.statusText = status.status === 'QUEUED' ? '录音已保存，正在排队转写。' : ''
          const summaryJustCompleted = this.prevSummaryStatus !== 'COMPLETED' && status.summaryStatus === 'COMPLETED'
          const meetingJustCompleted = status.status === 'COMPLETED' && this.prevMeetingStatus !== 'COMPLETED'
          if (summaryJustCompleted || meetingJustCompleted) {
            await this.loadDetail()
          }
          this.prevSummaryStatus = status.summaryStatus
          this.prevMeetingStatus = status.status
        } catch (e) {
          // ignore polling error
        }
      }, 2500)
    },

    onExportTap() {
      if (!this.isExportReady) {
        uni.showToast({ title: 'AI 正在生成，请稍候', icon: 'none' })
        return
      }
      this.openWordWorkspace()
    },

    openWordWorkspace() {
      this.editing = false
      this.wordEditing = false
      this.syncWordDraft()
      this.showWordWorkspace = true
    },

    closeWordWorkspace() {
      this.showWordWorkspace = false
      this.wordEditing = false
    },

    syncWordDraft() {
      const summary = this.allSummary || { topic: '', conclusions: [], decisions: [], todos: [] }
      this.wordDraftTopic = summary.topic || ''
      this.wordDraftConclusions = listToText(summary.conclusions || [])
      this.wordDraftDecisions = listToText(summary.decisions || [])
      this.wordDraftTodos = (summary.todos || [])
        .map((item) => `${item.title}${item.owner ? `|${item.owner}` : ''}${item.deadline ? `|${item.deadline}` : ''}`)
        .join('\n')
    },

    startWordEdit() {
      this.syncWordDraft()
      this.wordEditing = true
    },

    cancelWordEdit() {
      this.wordEditing = false
      this.syncWordDraft()
    },

    async saveWordSummary() {
      if (!this.meetingId || this.saving) return
      this.saving = true
      this.errorMsg = ''
      try {
        const saved = await updateSummary(this.meetingId, {
          mode: 'all',
          topic: this.wordDraftTopic.trim(),
          conclusions: textToList(this.wordDraftConclusions),
          decisions: textToList(this.wordDraftDecisions),
          todos: parseTodoDraft(this.wordDraftTodos),
        })
        this.allSummary = saved
        this.wordEditing = false
        this.statusText = '已保存'
        this.resetSelectedTodos()
      } catch (e) {
        this.errorMsg = e.message || '保存失败'
        uni.showToast({ title: this.errorMsg, icon: 'none' })
      } finally {
        this.saving = false
      }
    },

    async exportWord() {
      if (!this.meetingId || this.wordExporting) return
      this.wordExporting = true
      try {
        const buffer = await exportSummaryWord(this.meetingId)
        if (!(buffer instanceof ArrayBuffer) || buffer.byteLength === 0) {
          throw new Error('Word 文件为空，请稍后重试')
        }
        const safeName = String(this.meeting.title || '会议纪要').replace(/[\\/:*?"<>|]/g, '_')
        const wxApi = typeof wx !== 'undefined' ? wx : null
        const userDataPath = wxApi && wxApi.env && wxApi.env.USER_DATA_PATH
        if (!userDataPath || !wxApi || typeof wxApi.getFileSystemManager !== 'function') {
          throw new Error('当前环境不支持 Word 文件预览')
        }
        const filePath = `${userDataPath}/${safeName}_会议纪要.docx`
        const fileSystemManager = wxApi.getFileSystemManager()
        await new Promise((resolve, reject) => {
          fileSystemManager.writeFile({
            filePath,
            data: buffer,
            success: resolve,
            fail: reject,
          })
        })
        await new Promise((resolve, reject) => {
          wxApi.openDocument({
            filePath,
            fileType: 'docx',
            showMenu: true,
            success: resolve,
            fail: reject,
          })
        })
      } catch (e) {
        const message = e.message || 'Word 导出失败'
        uni.showToast({ title: message, icon: 'none' })
      } finally {
        this.wordExporting = false
      }
    },

    async saveCurrent() {
      if (!this.meetingId || this.saving) return
      this.saving = true
      this.errorMsg = ''
      try {
        const payload = {
          mode: this.activeTab === 'focus' ? 'focus' : 'all',
          topic: this.draftTopic.trim(),
          conclusions: textToList(this.draftConclusions),
          decisions: textToList(this.draftDecisions),
          todos: parseTodoDraft(this.draftTodos),
        }
        const saved = await updateSummary(this.meetingId, payload)
        if (this.activeTab === 'focus') {
          this.focusSummary = saved
        } else {
          this.allSummary = saved
        }
        this.editing = false
        this.statusText = '已保存'
        this.resetSelectedTodos()
      } catch (e) {
        this.errorMsg = e.message || '保存失败'
      } finally {
        this.saving = false
      }
    },

    async sendQuestion() {
      if (!this.meetingId || this.qaLoading) return
      const text = String(this.qaInput || '').trim()
      if (!text) return
      this.qaMessages.push({ role: 'user', text })
      this.qaInput = ''
      this.qaLoading = true
      try {
        const result = await meetingQA(this.meetingId, text)
        this.qaMessages.push({ role: 'assistant', text: result.answer || '未获取到回答' })
      } catch (e) {
        this.qaMessages.push({ role: 'assistant', text: e.message || 'AI 回答失败，请稍后重试' })
      } finally {
        this.qaLoading = false
      }
    },

    async handlePushTodos() {
      if (!this.meetingId || this.pushingTodos) return
      const todos = this.activeTodoRows.filter((item, idx) => this.selectedTodos[idx])
      if (todos.length === 0) {
        uni.showToast({ title: '请至少选择一条待办', icon: 'none' })
        return
      }
      uni.showActionSheet({
        itemList: ['推送到企业微信', '推送到钉钉'],
        success: async (res) => {
          const channel = res.tapIndex === 1 ? 'dingtalk' : 'wechat'
          this.pushingTodos = true
          try {
            const result = await pushTodos(this.meetingId, {
              channel,
              todos: todos.map((item) => ({
                title: item.title,
                owner: item.owner,
                deadline: item.deadline,
              })),
            })
            uni.showToast({ title: result.message || '推送成功', icon: 'success' })
          } catch (e) {
            uni.showToast({ title: e.message || '推送失败', icon: 'none' })
          } finally {
            this.pushingTodos = false
          }
        },
      })
    },

    formatPlayTime(sec) {
      const total = Math.max(0, Number(sec || 0))
      const h = String(Math.floor(total / 3600)).padStart(2, '0')
      const m = String(Math.floor((total % 3600) / 60)).padStart(2, '0')
      const s = String(Math.floor(total % 60)).padStart(2, '0')
      return `${h}:${m}:${s}`
    },

    togglePlay() {
      if (!this.innerAudioContext) return
      if (this.isPlaying) {
        this.innerAudioContext.pause()
        this.isPlaying = false
        this.focusPlayingSegmentId = ''
        this.focusPlayEndTime = null
      } else {
        this.innerAudioContext.play()
        this.isPlaying = true
      }
    },

    playFocusSegment(segment) {
      if (!this.innerAudioContext || !this.meeting.audioUrl) {
        uni.showToast({ title: '当前会议没有可播放音频', icon: 'none' })
        return
      }
      const segmentId = segment.segmentId || segment.id
      if (this.focusPlayingSegmentId === segmentId && this.isPlaying) {
        this.innerAudioContext.pause()
        this.isPlaying = false
        this.focusPlayingSegmentId = ''
        this.focusPlayEndTime = null
        return
      }
      const startSec = Math.max(0, Number(segment.startOffsetMs || 0) / 1000)
      this.innerAudioContext.seek(startSec)
      this.focusPlayEndTime = segment.endOffsetMs == null ? null : Number(segment.endOffsetMs || 0) / 1000
      this.focusPlayingSegmentId = segmentId
      this.innerAudioContext.play()
      this.isPlaying = true
    },

    seekBackward() {
      if (!this.innerAudioContext) return
      this.innerAudioContext.seek(Math.max(0, this.currentTime - 10))
    },

    seekToTranscript(item) {
      if (!this.innerAudioContext || !this.meeting.audioUrl) {
        uni.showToast({ title: '当前会议没有可播放音频', icon: 'none' })
        return
      }
      const startMs = Number(item.startMs || 0)
      if (!startMs) {
        uni.showToast({ title: '该段无时间信息', icon: 'none' })
        return
      }
      this.focusPlayEndTime = null
      this.focusPlayingSegmentId = ''
      this.innerAudioContext.seek(startMs / 1000)
      this.currentTime = Math.floor(startMs / 1000)
      if (!this.isPlaying) {
        this.innerAudioContext.play()
        this.isPlaying = true
      }
    },

    seekForward() {
      if (!this.innerAudioContext) return
      this.innerAudioContext.seek(Math.min(this.totalDuration, this.currentTime + 10))
    },

    calcProgressRatio(clientX, rect) {
      if (!rect || !rect.width) return 0
      return Math.max(0, Math.min(1, (clientX - rect.left) / rect.width))
    },

    seekToRatio(ratio, fromUser = false) {
      if (!this.innerAudioContext || !this.totalDuration) return
      const nextTime = this.totalDuration * ratio
      this.innerAudioContext.seek(nextTime)
      this.currentTime = Math.floor(nextTime)
      if (fromUser) {
        this.focusPlayEndTime = null
        this.focusPlayingSegmentId = ''
      }
    },

    queryProgressBarRect(callback) {
      uni.createSelectorQuery()
        .in(this)
        .select('.progress-bar')
        .boundingClientRect((rect) => {
          this.progressBarRect = rect
          if (callback) callback(rect)
        })
        .exec()
    },

    onProgressTouchStart(e) {
      if (!this.innerAudioContext || !this.totalDuration) return
      this.isSeeking = true
      const touch = (e.touches && e.touches[0]) || {}
      const clientX = touch.clientX || 0
      this.queryProgressBarRect((rect) => {
        if (!rect || !rect.width) return
        this.seekToRatio(this.calcProgressRatio(clientX, rect), true)
      })
    },

    onProgressTouchMove(e) {
      if (!this.isSeeking) return
      const touch = (e.touches && e.touches[0]) || {}
      const clientX = touch.clientX || 0
      if (this.progressBarRect) {
        this.seekToRatio(this.calcProgressRatio(clientX, this.progressBarRect), true)
        return
      }
      this.queryProgressBarRect((rect) => {
        if (!rect || !rect.width) return
        this.seekToRatio(this.calcProgressRatio(clientX, rect), true)
      })
    },

    onProgressTouchEnd(e) {
      if (!this.isSeeking) return
      const touch = (e.changedTouches && e.changedTouches[0]) || {}
      const clientX = touch.clientX || 0
      if (this.progressBarRect) {
        this.seekToRatio(this.calcProgressRatio(clientX, this.progressBarRect), true)
      }
      this.isSeeking = false
      this.progressBarRect = null
    },

  },
}
</script>

<style scoped>
.processing-retry {
  margin-top: 16rpx;
  padding: 18rpx;
  border-radius: 18rpx;
  font-size: 28rpx;
  line-height: 1.5;
  background: #eaf1ff;
  color: #0b50da;
}
.processing-retry::after { border: none; }

.page-bg {
  height: 100vh;
  background: linear-gradient(135deg, #e8edff 0%, #dff1ff 50%, #e2faf2 100%);
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.nav-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12rpx;
  padding: 12rpx 32rpx 20rpx;
  box-sizing: border-box;
}

.nav-left {
  width: 80rpx;
  height: 80rpx;
  border-radius: 50%;
  background: rgba(255, 255, 255, 0.9);
  display: flex;
  align-items: center;
  justify-content: center;
}

.nav-back {
  font-size: 48rpx;
  color: #334155;
  font-weight: 300;
}

.nav-title {
  flex: 1;
  min-width: 0;
  font-size: 36rpx;
  font-weight: 700;
  color: #1e293b;
  text-align: left;
  margin-left: 12rpx;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}

.nav-right {
  flex: 0 0 auto;
  margin-left: auto;
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 12rpx;
  min-width: 0;
}

.nav-action {
  padding: 12rpx 26rpx;
  border-radius: 999rpx;
  min-width: 96rpx;
  display: flex;
  align-items: center;
  justify-content: center;
}

.action-ghost {
  background: rgba(255, 255, 255, 0.8);
}

.action-primary {
  background: #0b50da;
  box-shadow: 0 8rpx 24rpx rgba(11, 80, 218, 0.2);
}

.action-disabled {
  background: #94a3b8 !important;
  box-shadow: none !important;
  opacity: 0.75;
}

.nav-action-text {
  font-size: 24rpx;
  font-weight: 700;
  color: #475569;
  letter-spacing: 2rpx;
}

.nav-action-text-primary {
  color: #ffffff;
}

.main-scroll {
  flex: 1;
  min-height: 0;
  padding: 0 32rpx;
  box-sizing: border-box;
  overflow: hidden;
}

.audio-player-spacer {
  width: 100%;
  height: calc(260rpx + env(safe-area-inset-bottom));
}

.meeting-title-section {
  margin-bottom: 24rpx;
}

.meeting-name-row {
  display: flex;
  align-items: flex-start;
  gap: 16rpx;
  margin-bottom: 16rpx;
}

.meeting-name {
  flex: 1;
  min-width: 0;
  font-size: 40rpx;
  font-weight: 700;
  color: #0f172a;
  line-height: 1.3;
  word-break: break-all;
}

.meeting-name-edit {
  flex-shrink: 0;
  margin-top: 6rpx;
  padding: 8rpx 22rpx;
  border-radius: 999rpx;
  background: #eff6ff;
}

.meeting-name-edit-text {
  font-size: 22rpx;
  font-weight: 700;
  color: #0b50da;
}

.meeting-name-mask {
  position: fixed;
  inset: 0;
  z-index: 120;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 32rpx;
  box-sizing: border-box;
  background: rgba(15, 23, 42, 0.45);
}

.meeting-name-dialog {
  width: 100%;
  max-width: 640rpx;
  padding: 36rpx 32rpx 32rpx;
  border-radius: 28rpx;
  box-sizing: border-box;
  background: #ffffff;
  box-shadow: 0 24rpx 72rpx rgba(15, 23, 42, 0.2);
}

.meeting-name-dialog-title {
  display: block;
  font-size: 32rpx;
  font-weight: 700;
  color: #0f172a;
}

.meeting-name-input {
  width: 100%;
  height: 88rpx;
  margin-top: 28rpx;
  padding: 0 24rpx;
  border: 2rpx solid #cbd5e1;
  border-radius: 16rpx;
  box-sizing: border-box;
  background: #f8fafc;
  font-size: 28rpx;
  color: #0f172a;
}

.meeting-name-error {
  display: block;
  margin-top: 12rpx;
  font-size: 24rpx;
  color: #dc2626;
}

.meeting-name-actions {
  display: flex;
  justify-content: flex-end;
  gap: 16rpx;
  margin-top: 32rpx;
}

.meeting-name-btn {
  min-width: 144rpx;
  height: 76rpx;
  border-radius: 16rpx;
  display: flex;
  align-items: center;
  justify-content: center;
}

.meeting-name-btn-cancel {
  background: #f1f5f9;
}

.meeting-name-btn-save {
  background: #0b50da;
}

.meeting-name-btn-disabled {
  opacity: 0.65;
}

.meeting-name-btn-cancel-text,
.meeting-name-btn-save-text {
  font-size: 26rpx;
  font-weight: 700;
}

.meeting-name-btn-cancel-text {
  color: #475569;
}

.meeting-name-btn-save-text {
  color: #ffffff;
}

.meeting-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 12rpx;
  margin-bottom: 16rpx;
}
.chip {
  padding: 6rpx 16rpx;
  border-radius: 20rpx;
}
.chip-blue {
  background: #EFF6FF;
}
.chip-blue .chip-text {
  color: #1D4ED8;
}
.chip-green {
  background: #ECFDF5;
}
.chip-green .chip-text {
  color: #047857;
}
.chip-gray {
  background: #F8FAFC;
  border: 2rpx solid #E2E8F0;
}
.chip-gray .chip-text {
  color: #475569;
}
.chip-text {
  font-size: 20rpx;
  font-weight: 800;
}

.meeting-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 20rpx 32rpx;
  min-width: 0;
}

.meta-item {
  display: flex;
  align-items: center;
  gap: 10rpx;
  min-width: 0;
  max-width: 100%;
}

.meta-cal-icon {
  position: relative;
  width: 28rpx;
  height: 28rpx;
}
.meta-cal-icon .cal-top {
  position: absolute;
  top: 0;
  left: 2rpx;
  right: 2rpx;
  height: 6rpx;
  background: #94A3B8;
  border-radius: 3rpx 3rpx 0 0;
}
.meta-cal-icon .cal-body {
  position: absolute;
  top: 6rpx;
  left: 2rpx;
  right: 2rpx;
  bottom: 0;
  border: 2rpx solid #94A3B8;
  border-radius: 0 0 4rpx 4rpx;
  background: #ffffff;
}
.meta-mic-icon {
  position: relative;
  width: 24rpx;
  height: 28rpx;
}
.meta-mic-icon .mic-pill {
  position: absolute;
  top: 0;
  left: 6rpx;
  width: 12rpx;
  height: 18rpx;
  border-radius: 6rpx;
  background: #94A3B8;
}
.meta-mic-icon .mic-stand {
  position: absolute;
  bottom: 4rpx;
  left: 11rpx;
  width: 2rpx;
  height: 4rpx;
  background: #94A3B8;
}
.meta-mic-icon .mic-base {
  position: absolute;
  bottom: 0;
  left: 6rpx;
  width: 12rpx;
  height: 3rpx;
  background: #94A3B8;
  border-radius: 2rpx;
}

.meta-text {
  font-size: 24rpx;
  color: #64748b;
  min-width: 0;
  word-break: break-all;
  line-height: 1.5;
}

.focus-hint,
.status-hint,
.error-hint {
  margin-top: 12rpx;
  border-radius: 16rpx;
  padding: 12rpx 16rpx;
}

.focus-hint {
  background: rgba(11, 80, 218, 0.08);
}

.focus-hint-text {
  font-size: 22rpx;
  color: #0b50da;
}

.status-hint {
  background: #eff6ff;
}

.status-hint-text {
  font-size: 24rpx;
  color: #3b82f6;
}

.error-hint {
  background: #fef2f2;
}

.error-hint-text {
  font-size: 24rpx;
  color: #ef4444;
}

.tab-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 12rpx;
  padding: 6rpx;
  margin-bottom: 24rpx;
  background: rgba(148, 163, 184, 0.15);
  border-radius: 24rpx;
}

.tab-item {
  flex: 1;
  min-width: 140rpx;
  padding: 20rpx 0;
  text-align: center;
  font-size: 28rpx;
  font-weight: 500;
  border-radius: 20rpx;
  box-sizing: border-box;
}

.tab-active {
  background: #fff;
  color: #0b50da;
  box-shadow: 0 6rpx 16rpx rgba(11, 80, 218, 0.12);
  font-weight: 600;
}

.tab-inactive {
  color: #64748b;
}

.content-area {
  padding-bottom: 32rpx;
}

.summary-card,
.transcript-card,
.qa-card {
  width: 100%;
  background: #fff;
  border-radius: 40rpx;
  padding: 32rpx;
  margin-bottom: 24rpx;
  box-shadow: 0 4rpx 20rpx rgba(0, 0, 0, 0.04);
  box-sizing: border-box;
  overflow: hidden;
}

.card-header {
  display: flex;
  align-items: center;
  gap: 16rpx;
  margin-bottom: 16rpx;
  min-width: 0;
}

.card-icon {
  width: 56rpx;
  height: 56rpx;
  border-radius: 16rpx;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 28rpx;
}

.card-icon-blue {
  background: rgba(11, 80, 218, 0.1);
}

.card-icon-green {
  background: #ecfdf5;
}

.card-icon-orange {
  background: #fff7ed;
}

.card-icon-purple {
  background: #f5f3ff;
}

.card-icon-focus {
  background: rgba(239, 68, 68, 0.08);
}

.card-title {
  flex: 1;
  min-width: 0;
  font-size: 30rpx;
  font-weight: 700;
  color: #1e293b;
  word-break: break-all;
}

.card-body {
  font-size: 28rpx;
  color: #475569;
  line-height: 1.7;
  word-break: break-all;
}

.small-action {
  background: #eff6ff;
  border-radius: 999rpx;
  padding: 10rpx 20rpx;
  flex-shrink: 0;
}

.small-action-text {
  font-size: 22rpx;
  color: #0b50da;
  font-weight: 600;
}

.summary-list,
.focus-segment-list,
.todos-list {
  display: flex;
  flex-direction: column;
  gap: 24rpx;
}

.summary-list-item {
  display: flex;
  gap: 20rpx;
  min-width: 0;
}

.summary-dot {
  width: 16rpx;
  height: 16rpx;
  border-radius: 50%;
  background: #34d399;
  flex-shrink: 0;
  margin-top: 12rpx;
}

.summary-dot-purple {
  background: #8b5cf6;
}

.summary-list-text {
  flex: 1;
  min-width: 0;
  font-size: 28rpx;
  color: #475569;
  line-height: 1.6;
  word-break: break-all;
}

.empty-box {
  border-radius: 24rpx;
  background: #f8fafc;
  padding: 24rpx;
}

.empty-text {
  font-size: 24rpx;
  color: #64748b;
  line-height: 1.7;
}

.focus-segment-item {
  display: flex;
  align-items: center;
  gap: 20rpx;
  border-radius: 28rpx;
  background: #f8fafc;
  padding: 24rpx;
  box-sizing: border-box;
}

.focus-segment-main {
  flex: 1;
  min-width: 0;
}

.focus-segment-index {
  display: block;
  font-size: 26rpx;
  font-weight: 700;
  color: #0f172a;
}

.focus-segment-time {
  display: block;
  margin-top: 8rpx;
  font-size: 22rpx;
  color: #64748b;
  line-height: 1.6;
  word-break: break-all;
}

.focus-play-btn {
  padding: 16rpx 20rpx;
  border-radius: 20rpx;
  background: #eff6ff;
  flex-shrink: 0;
}

.focus-play-text {
  font-size: 22rpx;
  font-weight: 700;
  color: #0b50da;
}

.todo-item {
  display: flex;
  gap: 20rpx;
  align-items: flex-start;
  min-width: 0;
}

.todo-content {
  flex: 1;
  min-width: 0;
}

.todo-title {
  font-size: 28rpx;
  font-weight: 600;
  color: #1e293b;
  display: block;
  margin-bottom: 8rpx;
  word-break: break-all;
}

.todo-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 12rpx 24rpx;
}

.todo-owner,
.todo-deadline {
  font-size: 22rpx;
  color: #94a3b8;
  word-break: break-all;
}

.editor-field {
  margin-top: 20rpx;
}

.editor-label {
  display: block;
  margin-bottom: 12rpx;
  font-size: 24rpx;
  font-weight: 600;
  color: #475569;
}

.editor-input,
.editor-textarea {
  width: 100%;
  border-radius: 24rpx;
  background: #f8fafc;
  border: 2rpx solid #e2e8f0;
  padding: 20rpx 24rpx;
  box-sizing: border-box;
  font-size: 26rpx;
  color: #1e293b;
}

/* 小程序 input 上下 padding 会导致单行文字在框内可滑动，固定高度并去掉垂直 padding */
.editor-input {
  height: 80rpx;
  padding-top: 0;
  padding-bottom: 0;
  line-height: 80rpx;
}

.editor-actions {
  margin-top: 24rpx;
}

.editor-btn {
  height: 88rpx;
  border-radius: 24rpx;
  display: flex;
  align-items: center;
  justify-content: center;
}

.editor-btn-primary {
  background: #0b50da;
}

.editor-btn-text {
  font-size: 28rpx;
  font-weight: 700;
  color: #ffffff;
}

.transcript-card-header {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  margin-bottom: 24rpx;
  gap: 16rpx;
  min-width: 0;
}

.transcript-title {
  font-size: 32rpx;
  font-weight: 600;
  color: #0f172a;
  display: block;
}

.transcript-sub {
  font-size: 22rpx;
  color: #94a3b8;
  display: block;
  margin-top: 4rpx;
}

.loading-hint {
  padding: 40rpx;
  text-align: center;
  color: #94a3b8;
  font-size: 26rpx;
}

.tab-loading {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 20rpx;
  width: 100%;
  background: #fff;
  border-radius: 40rpx;
  padding: 72rpx 32rpx;
  margin-bottom: 24rpx;
  box-shadow: 0 4rpx 20rpx rgba(0, 0, 0, 0.04);
  box-sizing: border-box;
}

.tab-spinner {
  width: 56rpx;
  height: 56rpx;
  border-radius: 50%;
  border: 6rpx solid rgba(11, 80, 218, 0.15);
  border-top-color: #0b50da;
  animation: tab-spin 0.8s linear infinite;
}

@keyframes tab-spin {
  to {
    transform: rotate(360deg);
  }
}

.tab-loading-text {
  font-size: 26rpx;
  color: #64748b;
}

.transcript-list {
  display: flex;
  flex-direction: column;
  gap: 28rpx;
}

.transcript-item {
  position: relative;
  padding-left: 28rpx;
}

.transcript-item-highlight .transcript-body {
  background: #eef4ff;
}

.timeline-dot {
  position: absolute;
  left: 0;
  top: 8rpx;
  width: 12rpx;
  height: 12rpx;
  border-radius: 50%;
  background: #bfdbfe;
}

.timeline-line {
  position: absolute;
  left: 5rpx;
  top: 24rpx;
  bottom: -28rpx;
  width: 3rpx;
  background: linear-gradient(180deg, #bfdbfe, #e2e8f0);
}

.transcript-body {
  padding: 20rpx 24rpx;
  border-radius: 24rpx;
  background: #f8fafc;
  box-sizing: border-box;
  overflow: hidden;
}

.transcript-body-hover {
  background: #e0ecff;
}

.transcript-meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 12rpx;
  margin-bottom: 8rpx;
  min-width: 0;
}

.transcript-time {
  font-size: 22rpx;
  font-weight: 600;
  color: #0b50da;
}

.transcript-speaker {
  font-size: 22rpx;
  color: #94a3b8;
}

.transcript-text {
  font-size: 26rpx;
  color: #334155;
  line-height: 1.7;
  word-break: break-all;
}

.qa-card {
  display: flex;
  flex-direction: column;
  min-height: 680rpx;
}

.qa-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 24rpx;
}

.qa-title {
  font-size: 30rpx;
  font-weight: 700;
  color: #1e293b;
}

.qa-hint {
  font-size: 22rpx;
  color: #94a3b8;
}

.qa-messages {
  flex: 1;
  min-height: 400rpx;
  max-height: 800rpx;
}

.qa-msg {
  margin-bottom: 20rpx;
  min-width: 0;
}

.qa-msg-user {
  display: flex;
  justify-content: flex-end;
}

.qa-msg-ai {
  display: flex;
  justify-content: flex-start;
}

.qa-bubble {
  max-width: 80%;
  border-radius: 32rpx;
  padding: 20rpx 24rpx;
  box-sizing: border-box;
}

.qa-bubble-ai {
  background: #f8fafc;
  border: 1rpx solid #f1f5f9;
  border-top-left-radius: 8rpx;
}

.qa-bubble-user {
  background: #0b50da;
  border-top-right-radius: 8rpx;
}

.qa-from {
  font-size: 22rpx;
  font-weight: 700;
  color: #0b50da;
  display: block;
  margin-bottom: 8rpx;
}

.qa-text {
  font-size: 26rpx;
  color: #334155;
  line-height: 1.6;
  word-break: break-all;
}

.qa-text-user {
  color: #fff;
}

.qa-loading-text {
  color: #94a3b8;
}

.qa-input-bar {
  display: flex;
  gap: 16rpx;
  padding-top: 20rpx;
  border-top: 1rpx solid #f1f5f9;
  margin-top: 16rpx;
  min-width: 0;
}

.qa-input {
  flex: 1;
  min-width: 0;
  height: 72rpx;
  padding: 0 24rpx;
  background: #f8fafc;
  border: 1rpx solid #e2e8f0;
  border-radius: 999rpx;
  font-size: 26rpx;
  color: #1e293b;
  box-sizing: border-box;
}

.qa-send-btn {
  background: #0b50da;
  border-radius: 999rpx;
  padding: 0 32rpx;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

.qa-send-text {
  font-size: 26rpx;
  font-weight: 600;
  color: #fff;
}

.audio-player {
  position: fixed;
  bottom: 0;
  left: 0;
  right: 0;
  background: rgba(255, 255, 255, 0.92);
  backdrop-filter: blur(10px);
  border-top: 1rpx solid #f1f5f9;
  padding: 20rpx 32rpx;
  padding-bottom: calc(20rpx + env(safe-area-inset-bottom));
  z-index: 50;
  box-sizing: border-box;
}

.player-time {
  display: flex;
  justify-content: space-between;
  margin-bottom: 12rpx;
  padding: 0 4rpx;
}

.time-current {
  font-size: 20rpx;
  font-weight: 700;
  color: #0b50da;
}

.time-total {
  font-size: 20rpx;
  color: #94a3b8;
}

.progress-bar {
  width: 100%;
  padding: 24rpx 0;
  margin-bottom: 8rpx;
  position: relative;
  box-sizing: border-box;
}

.progress-track {
  width: 100%;
  height: 8rpx;
  background: #e2e8f0;
  border-radius: 999rpx;
  position: relative;
}

.progress-fill {
  height: 100%;
  background: #0b50da;
  border-radius: 999rpx;
  position: relative;
}

.progress-thumb {
  position: absolute;
  top: 50%;
  transform: translate(-50%, -50%);
  width: 28rpx;
  height: 28rpx;
  border-radius: 50%;
  background: #fff;
  border: 4rpx solid #0b50da;
  box-shadow: 0 4rpx 8rpx rgba(0, 0, 0, 0.1);
}

.player-controls {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 64rpx;
}

.control-btn {
  width: 80rpx;
  height: 80rpx;
  border-radius: 50%;
  background: rgba(11, 80, 218, 0.08);
  display: flex;
  align-items: center;
  justify-content: center;
}

.seek-icon {
  display: flex;
  align-items: center;
  gap: 4rpx;
}

.seek-tri {
  width: 0;
  height: 0;
  border-top: 12rpx solid transparent;
  border-bottom: 12rpx solid transparent;
}

.seek-tri-left {
  border-right: 14rpx solid #0b50da;
}

.seek-tri-right {
  border-left: 14rpx solid #0b50da;
}

.play-btn {
  width: 112rpx;
  height: 112rpx;
  border-radius: 50%;
  background: #0b50da;
  display: flex;
  align-items: center;
  justify-content: center;
  box-shadow: 0 12rpx 24rpx rgba(11, 80, 218, 0.2);
}

.play-triangle {
  width: 0;
  height: 0;
  border-top: 22rpx solid transparent;
  border-bottom: 22rpx solid transparent;
  border-left: 32rpx solid #ffffff;
  margin-left: 8rpx;
}

.pause-icon {
  display: flex;
  align-items: center;
  gap: 10rpx;
}

.pause-bar {
  width: 10rpx;
  height: 40rpx;
  background: #ffffff;
  border-radius: 4rpx;
}

.word-workspace {
  position: fixed;
  inset: 0;
  z-index: 90;
  display: flex;
  flex-direction: column;
  background: #eef6ff;
  box-sizing: border-box;
}

.word-nav {
  display: flex;
  align-items: center;
  gap: 20rpx;
  padding: calc(env(safe-area-inset-top) + 16rpx) 32rpx 20rpx;
  background: rgba(255, 255, 255, 0.94);
  border-bottom: 1rpx solid #e2e8f0;
}

.word-nav-back,
.word-nav-action {
  height: 64rpx;
  min-width: 64rpx;
  padding: 0 18rpx;
  border-radius: 32rpx;
  display: flex;
  align-items: center;
  justify-content: center;
  box-sizing: border-box;
}

.word-nav-back {
  padding: 0;
  background: #f1f5f9;
  font-size: 48rpx;
  line-height: 1;
  color: #334155;
}

.word-nav-title-wrap {
  flex: 1;
  min-width: 0;
}

.word-nav-title {
  display: block;
  font-size: 32rpx;
  font-weight: 700;
  color: #0f172a;
}

.word-nav-sub {
  display: block;
  margin-top: 4rpx;
  font-size: 20rpx;
  color: #94a3b8;
}

.word-nav-action {
  margin-left: auto;
  background: #eff6ff;
}

.word-nav-action-text {
  font-size: 24rpx;
  font-weight: 700;
  color: #0b50da;
}

.word-scroll {
  flex: 1;
  min-height: 0;
  padding: 28rpx 24rpx;
  box-sizing: border-box;
}

.word-paper {
  min-height: 100%;
  padding: 48rpx 40rpx 64rpx;
  background: #ffffff;
  border-radius: 20rpx;
  box-shadow: 0 12rpx 32rpx rgba(15, 23, 42, 0.08);
  box-sizing: border-box;
}

.word-paper-title {
  display: block;
  font-size: 38rpx;
  font-weight: 800;
  line-height: 1.4;
  color: #0f172a;
  text-align: center;
}

.word-paper-meta {
  display: block;
  margin-top: 16rpx;
  padding-bottom: 32rpx;
  border-bottom: 1rpx solid #e2e8f0;
  font-size: 22rpx;
  color: #64748b;
  text-align: center;
}

.word-section,
.word-edit-field {
  margin-top: 40rpx;
}

.word-section-title,
.word-edit-label {
  display: block;
  margin-bottom: 16rpx;
  font-size: 28rpx;
  font-weight: 800;
  color: #1e3a8a;
}

.word-section-body,
.word-list-item,
.word-todo-title {
  display: block;
  font-size: 27rpx;
  line-height: 1.8;
  color: #334155;
  word-break: break-all;
}

.word-list-item + .word-list-item {
  margin-top: 12rpx;
}

.word-empty,
.word-todo-meta {
  display: block;
  font-size: 24rpx;
  line-height: 1.6;
  color: #94a3b8;
}

.word-todo-item + .word-todo-item {
  margin-top: 20rpx;
}

.word-todo-meta {
  margin-top: 4rpx;
}

.word-edit-input,
.word-edit-textarea {
  width: 100%;
  padding: 20rpx 22rpx;
  border: 1rpx solid #dbeafe;
  border-radius: 12rpx;
  background: #f8fbff;
  box-sizing: border-box;
  font-size: 27rpx;
  line-height: 1.7;
  color: #1e293b;
}

.word-edit-input {
  height: 88rpx;
  padding-top: 0;
  padding-bottom: 0;
  line-height: 88rpx;
}

.word-edit-textarea {
  height: 320rpx;
}

.word-footer {
  display: flex;
  gap: 16rpx;
  padding: 20rpx 32rpx calc(20rpx + env(safe-area-inset-bottom));
  background: rgba(255, 255, 255, 0.96);
  border-top: 1rpx solid #e2e8f0;
}

.word-footer-btn {
  flex: 1;
  height: 88rpx;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 44rpx;
}

.word-footer-secondary {
  background: #f1f5f9;
}

.word-footer-primary {
  background: #0b50da;
  box-shadow: 0 8rpx 20rpx rgba(11, 80, 218, 0.2);
}

.word-footer-secondary-text,
.word-footer-primary-text {
  font-size: 28rpx;
  font-weight: 700;
}

.word-footer-secondary-text {
  color: #475569;
}

.word-footer-primary-text {
  color: #ffffff;
}
</style>
