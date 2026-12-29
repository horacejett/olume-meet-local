import assert from 'node:assert/strict'
import test from 'node:test'

import { computeDurationSec, parseMeetingDate } from '../src/utils/meeting.js'

test('meeting dates with a space separator are normalized for iOS parsing', () => {
  const date = parseMeetingDate('2026-07-17 12:34:56')

  assert.equal(date.getFullYear(), 2026)
  assert.equal(date.getMonth(), 6)
  assert.equal(date.getDate(), 17)
  assert.equal(date.getHours(), 12)
  assert.equal(date.getMinutes(), 34)
  assert.equal(date.getSeconds(), 56)
})

test('meeting duration accepts server-side datetime strings on iOS', () => {
  assert.equal(computeDurationSec({
    startedAt: '2026-07-17 12:00:00',
    endedAt: '2026-07-17 12:10:00',
  }), 600)
})
