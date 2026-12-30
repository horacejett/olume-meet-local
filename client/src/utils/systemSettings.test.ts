import { describe, expect, it } from 'vitest'
import { nextMenuOpen } from './settingsMenu'
import { resolveDefaultTemplateSelection, shouldShowTemplatePlaceholder } from './summaryTemplates'
import {
  DEFAULT_SYSTEM_SETTINGS,
  buildModelSettingsPayload,
  onlineUsesLocalAddress,
  validateSystemSettings,
} from './systemSettings'

describe('nextMenuOpen', () => {
  it('toggles explicitly and supports open/close actions', () => {
    expect(nextMenuOpen(false, 'toggle')).toBe(true)
    expect(nextMenuOpen(true, 'toggle')).toBe(false)
    expect(nextMenuOpen(false, 'open')).toBe(true)
    expect(nextMenuOpen(true, 'open')).toBe(true)
    expect(nextMenuOpen(true, 'close')).toBe(false)
  })
})

describe('summary template pure helpers', () => {
  const templates = [
    { id: 'first', isDefault: false },
    { id: 'preferred', isDefault: true },
  ]

  it('keeps an existing value and otherwise chooses default or first template', () => {
    expect(resolveDefaultTemplateSelection(templates, 'chosen')).toBe('chosen')
    expect(resolveDefaultTemplateSelection(templates, '')).toBe('preferred')
    expect(resolveDefaultTemplateSelection([templates[0]], '')).toBe('first')
    expect(resolveDefaultTemplateSelection([], '')).toBe('')
  })

  it('only shows placeholder without templates and never unloads existing choices while loading', () => {
    expect(shouldShowTemplatePlaceholder(true, '', 0)).toBe(true)
    expect(shouldShowTemplatePlaceholder(false, '', 0)).toBe(true)
    expect(shouldShowTemplatePlaceholder(true, '', 2)).toBe(false)
    expect(shouldShowTemplatePlaceholder(false, '', 2)).toBe(false)
    expect(shouldShowTemplatePlaceholder(false, '加载失败', 2)).toBe(true)
  })
})

describe('system settings validation', () => {
  const completeOnline = {
    ...DEFAULT_SYSTEM_SETTINGS,
    modelMode: 'online' as const,
    onlineSummaryBaseUrl: 'https://llm.example.com/v1',
    onlineSummaryModel: 'model-a',
    onlineAsrEndpoint: 'https://asr.example.com/v1/audio/transcriptions',
    onlineAsrModel: 'asr-a',
  }

  it('ships local vLLM defaults on machine and empty online defaults', () => {
    expect(DEFAULT_SYSTEM_SETTINGS).toEqual({
      modelMode: 'local',
      realtimeAllowed: true,
      realtimeDefault: true,
      localSummaryBaseUrl: 'http://127.0.0.1:8000/v1',
      localSummaryModel: 'qwen3.5-4b-awq',
      localAsrEndpoint: 'http://127.0.0.1:8002/v1/audio/transcriptions',
      localAsrModel: 'qwen3-asr-1.7b-awq',
      onlineSummaryBaseUrl: '',
      onlineSummaryModel: '',
      onlineAsrEndpoint: '',
      onlineAsrModel: '',
      onlineAsrApiStyle: 'openai',
      onlineSummaryHasKey: false,
      onlineAsrHasKey: false,
    })
    expect(validateSystemSettings(DEFAULT_SYSTEM_SETTINGS)).toBeNull()
  })

  it('trims model fields and only includes non-empty API keys in payload', () => {
    const dirty = {
      ...completeOnline,
      onlineSummaryBaseUrl: ' https://llm.example.com/v1 ',
      onlineSummaryModel: ' model-a ',
      onlineSummaryApiKey: '  sk-summary-key  ',
      onlineAsrApiKey: '',
    }
    expect(validateSystemSettings(dirty)).toBeNull()
    const payload = buildModelSettingsPayload(dirty)
    expect(payload).toEqual({
      modelMode: 'online',
      localSummaryBaseUrl: 'http://127.0.0.1:8000/v1',
      localSummaryModel: 'qwen3.5-4b-awq',
      localAsrEndpoint: 'http://127.0.0.1:8002/v1/audio/transcriptions',
      localAsrModel: 'qwen3-asr-1.7b-awq',
      onlineSummaryBaseUrl: 'https://llm.example.com/v1',
      onlineSummaryModel: 'model-a',
      onlineAsrEndpoint: 'https://asr.example.com/v1/audio/transcriptions',
      onlineAsrModel: 'asr-a',
      onlineAsrApiStyle: 'openai',
      onlineSummaryApiKey: 'sk-summary-key',
    })
    expect('onlineAsrApiKey' in payload).toBe(false)
    expect('onlineSummaryHasKey' in buildModelSettingsPayload(DEFAULT_SYSTEM_SETTINGS)).toBe(false)
  })

  it('requires online fields only in online mode and validates http(s) without userinfo', () => {
    expect(validateSystemSettings({
      ...DEFAULT_SYSTEM_SETTINGS,
      onlineSummaryBaseUrl: '',
      onlineSummaryModel: '',
    })).toBeNull()

    expect(validateSystemSettings({ ...DEFAULT_SYSTEM_SETTINGS, modelMode: 'online' })).toContain('在线总结服务 Base URL')
    expect(validateSystemSettings({ ...completeOnline, onlineSummaryModel: '  ' })).toContain('在线总结模型名称')
    expect(validateSystemSettings({ ...completeOnline, onlineAsrEndpoint: 'ftp://asr.example.com/v1' })).toContain('在线离线 ASR')
    expect(validateSystemSettings({ ...completeOnline, onlineAsrModel: '' })).toContain('在线 ASR 模型名称')
    expect(validateSystemSettings({ ...completeOnline, onlineSummaryBaseUrl: 'http://user:pw@example.com/v1' })).toContain('在线总结服务 Base URL')

    expect(validateSystemSettings({ ...DEFAULT_SYSTEM_SETTINGS, localSummaryBaseUrl: 'ftp://example.com' })).toContain('本地总结服务 Base URL')
    expect(validateSystemSettings({ ...DEFAULT_SYSTEM_SETTINGS, localAsrEndpoint: 'not-a-url' })).toContain('本地离线 ASR')
    expect(validateSystemSettings({ ...DEFAULT_SYSTEM_SETTINGS, localSummaryModel: '  ' })).toContain('本地总结模型名称')
    expect(validateSystemSettings({ ...DEFAULT_SYSTEM_SETTINGS, localAsrModel: '' })).toContain('本地 ASR 模型名称')
  })

  it('flags localhost/127.0.0.1 online URLs as warning helper without failing validation', () => {
    expect(onlineUsesLocalAddress({ ...completeOnline, onlineSummaryBaseUrl: 'http://127.0.0.1:8000/v1' })).toBe(true)
    expect(onlineUsesLocalAddress({ ...completeOnline, onlineAsrEndpoint: 'http://localhost:8002/v1/audio/transcriptions' })).toBe(true)
    expect(onlineUsesLocalAddress({
      ...completeOnline,
      onlineSummaryBaseUrl: 'http://192.168.1.100:8000/v1',
      onlineAsrEndpoint: 'https://api.example.com/v1/audio/transcriptions',
    })).toBe(false)
    expect(onlineUsesLocalAddress(DEFAULT_SYSTEM_SETTINGS)).toBe(false)

    const localInOnline = { ...completeOnline, onlineSummaryBaseUrl: 'http://127.0.0.1:8000/v1' }
    expect(onlineUsesLocalAddress(localInOnline)).toBe(true)
    expect(validateSystemSettings(localInOnline)).toBeNull()
  })
})
