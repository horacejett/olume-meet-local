import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import test from 'node:test'

const meetingListPath = new URL('../src/pages/meetings/list.vue', import.meta.url)
const homePagePath = new URL('../src/pages/index/index.vue', import.meta.url)

test('meeting list clears account data and reloads whenever auth state changes', async () => {
  const source = await readFile(meetingListPath, 'utf8')

  assert.match(source, /const authChanged = loadedAuthState !== null && loadedAuthState !== authenticated/)
  assert.match(source, /if \(authChanged\) \{[\s\S]*meetings\.value = \[\][\s\S]*total\.value = 0/)
  assert.match(source, /onShow\(\(\) => \{[\s\S]*loadMeetings\(true, true\)/)
  assert.doesNotMatch(source, /if \(loadedAuthState === authenticated\) return/)
  assert.match(source, /let latestLoadRequestId = 0/)
  assert.match(source, /const requestId = \+\+latestLoadRequestId/)
  assert.match(source, /if \(requestId !== latestLoadRequestId\) return/)
})

test('home page refreshes meetings whenever the tab becomes visible', async () => {
  const source = await readFile(homePagePath, 'utf8')

  assert.match(source, /onShow\(\(\) => \{\s*loadMeetings\(\)\s*\}\)/)
  assert.doesNotMatch(source, /loadedAuthState === authenticated/)
  assert.match(source, /let latestLoadRequestId = 0/)
  assert.match(source, /const requestId = \+\+latestLoadRequestId/)
  assert.match(source, /if \(requestId !== latestLoadRequestId\) return/)
})

test('home page does not use the all-time meeting total when this week is empty', async () => {
  const source = await readFile(homePagePath, 'utf8')

  assert.doesNotMatch(source, /cnt = res\.total/)
  assert.doesNotMatch(source, /if \(cnt === 0\)/)
})
