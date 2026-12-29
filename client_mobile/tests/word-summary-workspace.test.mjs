import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import test from 'node:test'

const detailPagePath = new URL('../src/pages/meeting/detail.vue', import.meta.url)
const meetingApiPath = new URL('../src/api/meeting.js', import.meta.url)

test('word workspace replaces the multi-format export sheet', async () => {
  const source = await readFile(detailPagePath, 'utf8')

  assert.match(source, /showWordWorkspace/)
  assert.match(source, /word纪要/)
  assert.match(source, /class="word-nav" :style="wordNavStyle"/)
  assert.match(source, /wordNavStyle\(\)/)
  assert.match(source, /<view class="nav-right">/)
  assert.match(source, /<view class="word-nav-action" @tap=/)
  assert.match(source, /wordDraftConclusions" :maxlength="-1"/)
  assert.match(source, /\.word-edit-input \{[\s\S]*height: 88rpx/)
  assert.match(source, /\.word-edit-textarea \{[\s\S]*height: 320rpx/)
  assert.match(source, /wxApi\.getFileSystemManager\(\)/)
  assert.match(source, /wxApi\.openDocument\(/)
  assert.doesNotMatch(source, /encoding: 'binary'/)
  assert.match(source, /async saveWordSummary\(\)/)
  assert.match(source, /async exportWord\(\)/)
  assert.doesNotMatch(source, /showExportSheet/)
  assert.doesNotMatch(source, /handleExport\(/)
})

test('word export always regenerates from the latest saved summary', async () => {
  const source = await readFile(meetingApiPath, 'utf8')

  assert.match(source, /function exportSummaryWord\(meetingId\)/)
  assert.match(source, /summary\/export-template-word\?force_generate=true/)
  assert.match(source, /data: \{ mode: 'all' \}/)
  assert.match(source, /timeout: 120000/)
})

test('guest meeting IDs keep using mock data after login', async () => {
  const source = await readFile(meetingApiPath, 'utf8')

  assert.match(source, /function isGuestMeeting\(meetingId\)/)
  assert.match(source, /String\(meetingId \|\| ''\)\.startsWith\('guest-'\)/)
  assert.match(source, /function shouldUseGuestMeetingApi\(meetingId\)/)
  assert.match(source, /getMeetingDetail\(meetingId\)[\s\S]*shouldUseGuestMeetingApi\(meetingId\)/)
  assert.match(source, /getSummary\(meetingId, mode = 'all'\)[\s\S]*shouldUseGuestMeetingApi\(meetingId\)/)
  assert.match(source, /getProcessingStatus\(meetingId\)[\s\S]*shouldUseGuestMeetingApi\(meetingId\)/)
})

test('empty meeting title keeps the edit dialog open and shows an error', async () => {
  const source = await readFile(detailPagePath, 'utf8')

  assert.match(source, /v-if="meetingNameModalVisible"/)
  assert.match(source, /meetingNameError/)
  assert.match(source, /if \(!next\) \{[\s\S]*meetingNameError = '会议名称不能为空'[\s\S]*return/)
  assert.match(source, /await updateMeeting\(this\.meetingId, \{ title: next \}\)[\s\S]*meetingNameModalVisible = false/)
  assert.doesNotMatch(source, /editMeetingName\(\) \{[\s\S]*uni\.showModal\(/)
})
