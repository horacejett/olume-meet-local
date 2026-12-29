import { useNavigate, useSearchParams } from 'react-router-dom'
import { meetingApi } from '../services/api'

export default function InterruptedPage() {
  const navigate = useNavigate()
  const [searchParams] = useSearchParams()
  const meetingId = searchParams.get('meetingId') || ''

  return (
    <div className="min-h-screen overflow-hidden">
      <div className="bg-orb w-[480px] h-[480px] bg-violet-300 top-[-120px] right-[-120px]" style={{ opacity: 0.55 }} />
      <div className="bg-orb w-[560px] h-[560px] bg-cyan-200 bottom-[-150px] left-[-150px]" style={{ opacity: 0.5 }} />

      <div className="opacity-50 pointer-events-none select-none">
        <nav className="h-16 flex items-center justify-between px-8 glass-container sticky top-0 z-50">
          <div className="flex items-center space-x-6">
            <h1 className="text-xl font-bold tracking-tight text-indigo-600">智能会议助手</h1>
            <div className="flex space-x-1">
              <button className="px-4 py-1.5 rounded-full text-sm font-medium">首页</button>
              <button className="px-4 py-1.5 rounded-full text-sm font-medium bg-blue-100 text-blue-700">会议列表</button>
            </div>
          </div>
          <div className="flex items-center space-x-4">
            <div className="flex items-center px-3 py-1 bg-amber-50 border border-amber-200 rounded-full">
              <span className="w-2 h-2 rounded-full bg-amber-500 mr-2" />
              <span className="text-xs font-medium text-amber-700 tracking-wider">连接已中断</span>
            </div>
            <button className="p-2 rounded-full">
              <span className="material-symbols-outlined text-[20px]">settings</span>
            </button>
          </div>
        </nav>
      </div>

      <div className="fixed inset-0 z-[60] bg-slate-900/40 backdrop-blur-sm flex items-center justify-center">
        <div className="max-w-md w-full mx-4 bg-white rounded-2xl shadow-2xl p-8 border border-slate-200 text-center">
          <div className="w-16 h-16 bg-amber-50 rounded-full flex items-center justify-center mx-auto mb-6">
            <span className="material-symbols-outlined text-amber-500 text-4xl">wifi_off</span>
          </div>
          <h3 className="text-xl font-bold text-slate-900 mb-3">会议连接已中断</h3>
          <p className="text-slate-500 mb-8 leading-relaxed">请检查本地网络或设备连接。您可以选择继续录制音频（稍后同步）或直接结束当前会议。</p>
          <div className="grid grid-cols-2 gap-4">
            <button
              className="flex items-center justify-center px-4 py-3 bg-blue-600 hover:bg-blue-700 text-white rounded-xl text-sm font-semibold transition-all shadow-lg shadow-blue-200"
              onClick={async () => {
                if (meetingId) await meetingApi.resume(meetingId)
                navigate(`/transcript?meetingId=${encodeURIComponent(meetingId)}`)
              }}
            >
              <span className="material-symbols-outlined mr-2 text-[20px]">mic</span>
              继续录音
            </button>
            <button
              className="flex items-center justify-center px-4 py-3 bg-white border border-slate-200 hover:bg-slate-50 text-slate-700 rounded-xl text-sm font-semibold transition-all"
              onClick={async () => {
                if (meetingId) await meetingApi.end(meetingId)
                navigate(`/summary?meetingId=${encodeURIComponent(meetingId)}`)
              }}
            >
              <span className="material-symbols-outlined mr-2 text-[20px]">logout</span>
              结束会议
            </button>
          </div>
          <div className="mt-6 flex items-center justify-center space-x-2 text-xs text-slate-400">
            <span className="w-1.5 h-1.5 rounded-full bg-slate-300 animate-pulse" />
            <span>正在尝试重新连接服务器...</span>
          </div>
        </div>
      </div>
    </div>
  )
}
