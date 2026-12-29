import { canSelectCloud, canStreamCloud } from '../utils/recognition'
import type { useRecognition } from '../hooks/useRecognition'

interface Props {
  settings: ReturnType<typeof useRecognition>
  disabled?: boolean
}

export default function RecognitionSettings({ settings, disabled }: Props) {
  const { usage, options, engine, realtime, consent, failed, retry, setRealtime, setConsent, selectEngine } = settings
  if (failed) {
    return (
      <p role="alert" className="text-sm text-rose-700">
        无法获取识别设置。<button type="button" className="ml-1 underline" onClick={retry}>重新加载</button>
      </p>
    )
  }
  if (!options) return <p role="status" className="text-sm text-slate-500">正在获取识别设置…</p>
  const cloud = engine === 'volcengine'
  const voiceprint = usage === 'voiceprint'
  const canStream = cloud ? canStreamCloud(options) : options.realtimeAllowed
  const cloudLive = cloud && usage === 'recording' && canStream && realtime
  const missingFile = cloud && !cloudLive && !options.volcengineAvailable
  const liveConsent = '我已获得授权，同意在会中将音频发送至火山引擎实时转写。正常结束后不重复提交录音。' +
    (options.volcengineAvailable
      ? '若实时转写异常，同意会后经临时中转发送完整录音补转。'
      : '若实时转写异常，仅保留录音和已有转写，不再补转。')
  const fileConsent = voiceprint
    ? '我已获得本人授权，同意经临时中转将声音样本和随机别名发送至火山引擎注册声纹。姓名仅保存在本地。'
    : usage === 'recording'
      ? '我已获得授权，同意会后经临时中转将本场录音发送至火山引擎转写并区分说话人。'
      : '我已获得授权，同意经临时中转将此文件的音频发送至火山引擎转写并区分说话人。'
  return (
    <fieldset className="space-y-3 min-w-0" disabled={disabled}>
      <legend className="text-sm font-medium text-slate-700">{voiceprint ? '声纹注册位置' : '转写引擎'}</legend>
      <div className="grid grid-cols-2 gap-2">
        {(['local', 'volcengine'] as const).map((value) => {
          const locked = value === 'volcengine' && !canSelectCloud(options, usage)
          return (
            <label key={value} className={`flex min-h-11 items-center gap-2 rounded-xl border px-3 text-sm font-medium ${locked
              ? 'cursor-not-allowed text-slate-500 bg-slate-100 border-slate-200'
              : engine === value ? 'cursor-pointer text-primary bg-indigo-50 border-indigo-400' : 'cursor-pointer text-slate-700 bg-white border-slate-200'}`}>
              <input type="radio" name="recognitionEngine" value={value} disabled={locked} checked={engine === value}
                onChange={() => selectEngine(value)} className="h-4 w-4 shrink-0 accent-primary" />
              {value === 'local' ? '本地' : '火山引擎'}
              {locked && <span className="text-xs hidden sm:inline">未启用</span>}
            </label>
          )
        })}
      </div>
      {usage === 'recording' && (
        <label className={`flex min-h-11 items-center justify-between gap-3 ${canStream ? 'cursor-pointer' : ''}`}>
          <span>
            <span className="block text-sm font-medium text-slate-800">实时转写</span>
            <span aria-live="polite" className="block text-xs mt-1 leading-relaxed text-slate-600">
              {missingFile ? '火山引擎未启用会后转写，请开启实时转写或选择本地。'
                : cloud && !canStream ? '当前火山引擎仅支持会后转写，会中只录音。'
                : !canStream ? '管理员已关闭实时转写。录音将在会后转写。'
                  : cloudLive && !options.volcengineAvailable ? '当前只开通了火山实时转写。关闭后将改用本地会后转写。'
                  : cloudLive ? '会中由火山引擎实时转写发言。'
                  : realtime ? '边录音边显示发言内容。' : '会中只录音，可标记重点。结束后自动转写。'}
            </span>
          </span>
          <input type="checkbox" role="switch" aria-label="实时转写" checked={canStream && realtime} disabled={!canStream}
            onChange={e => setRealtime(e.target.checked)} className="sr-only peer" />
          <span className="relative shrink-0 w-11 h-6 rounded-full bg-slate-400 peer-checked:bg-primary peer-disabled:bg-slate-300 peer-focus-visible:ring-2 peer-focus-visible:ring-offset-2 peer-focus-visible:ring-indigo-500 after:absolute after:top-0.5 after:left-0.5 after:w-5 after:h-5 after:bg-white after:rounded-full after:transition-transform peer-checked:after:translate-x-full" />
        </label>
      )}
      {cloud && !missingFile && (
        <label className="flex gap-2 items-start cursor-pointer rounded-xl p-3 bg-indigo-50 text-indigo-950 text-[13px] leading-relaxed">
          <input type="checkbox" checked={consent} onChange={e => setConsent(e.target.checked)} className="mt-0.5 h-4 w-4 shrink-0 accent-primary" />
          <span>{cloudLive ? liveConsent : fileConsent}{!voiceprint && '开启自动标注后，将匹配已授权的云端声纹。'}</span>
        </label>
      )}
    </fieldset>
  )
}
