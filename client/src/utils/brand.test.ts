import { File as NodeFile } from 'node:buffer'
import { afterEach, describe, expect, it, vi } from 'vitest'

const TestFile = (globalThis.File ?? NodeFile) as typeof File
import api, { brandApi } from '../services/api'
import { formatDisplayTitle, validateCustomerNameInput, validateLogoFile } from './brand'

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('brand helpers', () => {
  it('formats display title while keeping system name', () => {
    expect(formatDisplayTitle('')).toBe('智能会议助手')
    expect(formatDisplayTitle('   ')).toBe('智能会议助手')
    expect(formatDisplayTitle(' 某某科技 ')).toBe('某某科技 · 智能会议助手')
  })

  it('validates customer name length and control characters', () => {
    expect(validateCustomerNameInput('')).toBe('')
    expect(validateCustomerNameInput(' 客户A ')).toBe('')
    expect(validateCustomerNameInput(` ${'长'.repeat(60)} `)).toBe('')
    expect(validateCustomerNameInput('长'.repeat(61))).not.toBe('')
    expect(validateCustomerNameInput('第一行\n第二行')).not.toBe('')
    expect(validateCustomerNameInput('ab\tcd')).not.toBe('')
  })

  it('validates logo mime type and 2MB size limit', () => {
    expect(validateLogoFile(new TestFile(['png'], 'a.png', { type: 'image/png' }))).toBe('')
    expect(validateLogoFile(new TestFile(['gif'], 'a.gif', { type: 'image/gif' }))).not.toBe('')
    expect(validateLogoFile(new TestFile([new Uint8Array(2 * 1024 * 1024 + 1)], 'a.png', { type: 'image/png' }))).not.toBe('')
  })

  it('uploads FormData with logo field and without preset JSON content type', async () => {
    vi.stubGlobal('localStorage', { getItem: () => null })
    const originalAdapter = api.defaults.adapter
    const calls: Array<{ url?: string; contentType: unknown; hasLogo: boolean; timeout?: number }> = []
    api.defaults.adapter = async (config) => {
      const headers = config.headers as { toJSON?: () => Record<string, unknown>; 'Content-Type'?: unknown }
      const contentType = typeof headers.toJSON === 'function'
        ? headers.toJSON()['Content-Type']
        : headers['Content-Type']
      const form = config.data as FormData
      calls.push({
        url: config.url,
        contentType,
        hasLogo: form instanceof FormData && form.get('logo') instanceof TestFile,
        timeout: config.timeout,
      })
      return {
        data: { customerName: '', logoUrl: '/api/system/logo?v=1', displayTitle: '智能会议助手' },
        status: 200,
        statusText: 'OK',
        headers: {},
        config,
      }
    }
    try {
      await brandApi.uploadLogo(new TestFile(['img'], 'logo.png', { type: 'image/png' }))
    } finally {
      api.defaults.adapter = originalAdapter
    }
    expect(calls).toEqual([{
      url: '/system/logo',
      contentType: undefined,
      hasLogo: true,
      timeout: 30000,
    }])
  })
})
