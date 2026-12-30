import { describe, expect, it } from 'vitest'
import { buildDefaultMeetingTitle } from './meetingTitle'

describe('buildDefaultMeetingTitle', () => {
  it('formats clear date and time with separators and no colon', () => {
    const title = buildDefaultMeetingTitle()
    expect(title).toMatch(/^会议 \d{4}-\d{2}-\d{2} \d{2}-\d{2}-\d{2}$/)
    expect(title).not.toContain(':')
  })

  it('supports custom prefix and empty prefix', () => {
    expect(buildDefaultMeetingTitle('周例会')).toMatch(/^周例会 \d{4}-\d{2}-\d{2} \d{2}-\d{2}-\d{2}$/)
    expect(buildDefaultMeetingTitle('')).toMatch(/^\d{4}-\d{2}-\d{2} \d{2}-\d{2}-\d{2}$/)
  })
})
