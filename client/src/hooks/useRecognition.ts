import { useEffect, useState } from 'react'
import { meetingApi, type RecognitionEngine, type RecognitionOptions } from '../services/api'
import { recognitionDefaults, recognitionPayload, selectRealtime, type RecognitionUse } from '../utils/recognition'

export function useRecognition(usage: RecognitionUse, active = true) {
  const [options, setOptions] = useState<RecognitionOptions | null>(null)
  const [engine, setEngine] = useState<RecognitionEngine>('local')
  const [realtime, setRealtime] = useState(false)
  const [consent, setConsent] = useState(false)
  const [failed, setFailed] = useState(false)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let cancelled = false
    setOptions(null)
    setFailed(false)
    setConsent(false)
    if (!active) return
    meetingApi.recognitionOptions().then((next) => {
      if (cancelled) return
      const defaults = recognitionDefaults(next, usage)
      setEngine(defaults.engine)
      setRealtime(defaults.realtime)
      setOptions(next)
    }).catch(() => {
      if (!cancelled) setFailed(true)
    })
    return () => { cancelled = true }
  }, [usage, active, attempt])

  return {
    usage, options, engine, realtime, consent, failed,
    retry: () => setAttempt(n => n + 1),
    setConsent,
    setRealtime: (next: boolean) => {
      // As on Folio, a streaming-only account cannot create a cloud file job.
      if (!next && engine === 'volcengine' && !options?.volcengineAvailable) setEngine('local')
      setRealtime(next)
      setConsent(false)
    },
    selectEngine: (next: RecognitionEngine) => {
      if (!options) return
      setEngine(next)
      setRealtime(selectRealtime(options, usage, next, realtime))
      setConsent(false)
    },
    payload: recognitionPayload(options, usage, engine, realtime, consent),
  }
}
