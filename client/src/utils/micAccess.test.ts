import { describe, expect, it } from 'vitest'
import { buildHttpsMicUrl, checkMicAvailability, describeMicrophoneError } from './micAccess'

describe('microphone availability and errors', () => {
  it('distinguishes HTTP insecure context from real browser unsupported', () => {
    const insecure = checkMicAvailability({ hasGetUserMedia: false, isSecureContext: false, hasMediaRecorder: true })
    expect(insecure.ok).toBe(false)
    if (!insecure.ok) expect(insecure.code).toBe('insecure_context')

    const unsupported = checkMicAvailability({ hasGetUserMedia: false, isSecureContext: true, hasMediaRecorder: true })
    expect(unsupported.ok).toBe(false)
    if (!unsupported.ok) expect(unsupported.code).toBe('unsupported')
  })

  it('reports permission denied, missing device and busy device distinctly', () => {
    expect(describeMicrophoneError({ name: 'NotAllowedError' })).toContain('权限被拒绝')
    expect(describeMicrophoneError({ name: 'NotFoundError' })).toContain('未检测到可用的麦克风设备')
    expect(describeMicrophoneError({ name: 'NotReadableError' })).toContain('占用')
  })

  it('builds https url for ipv4 and ipv6 hosts', () => {
    expect(buildHttpsMicUrl('192.168.11.191', '/transcript')).toBe('https://192.168.11.191/transcript')
    expect(buildHttpsMicUrl('::1', '/transcript')).toBe('https://[::1]/transcript')
  })
})
