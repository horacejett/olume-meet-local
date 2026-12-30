import { describe, expect, it } from 'vitest'
import { shouldFallbackToBuiltinWordTemplate } from './exportTemplateFallback'

describe('word export preview fallback', () => {
  it('falls back for missing word template file (404) or unusable template (400)', () => {
    expect(shouldFallbackToBuiltinWordTemplate({ response: { status: 404 } })).toBe(true)
    expect(shouldFallbackToBuiltinWordTemplate({ response: { status: 400 } })).toBe(true)
  })

  it('keeps network/server failures visible', () => {
    expect(shouldFallbackToBuiltinWordTemplate({ response: { status: 502 } })).toBe(false)
    expect(shouldFallbackToBuiltinWordTemplate(new Error('Request failed with status code 404'))).toBe(false)
    expect(shouldFallbackToBuiltinWordTemplate(null)).toBe(false)
  })
})
