import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { authApi } from '../services/api'

export default function RegisterPage() {
  const navigate = useNavigate()
  const [username, setUsername] = useState('')
  const [displayName, setDisplayName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  return (
    <div className="min-h-screen flex items-center justify-center px-6">
      <div className="bg-orb w-[480px] h-[480px] bg-violet-300 top-[-120px] right-[-120px]" style={{ opacity: 0.55 }} />
      <div className="bg-orb w-[560px] h-[560px] bg-cyan-200 bottom-[-150px] left-[-150px]" style={{ opacity: 0.5 }} />
      <div className="w-full max-w-md glass-container rounded-3xl p-8">
        <div className="flex items-center gap-3 mb-6">
          <div className="w-9 h-9 bg-indigo-600 rounded-lg flex items-center justify-center shadow-md shadow-indigo-500/20">
            <span className="material-symbols-outlined text-white">person_add</span>
          </div>
          <div>
            <h1 className="text-xl font-bold text-slate-800">注册账号</h1>
            <p className="text-xs text-slate-500">创建会议系统用户</p>
          </div>
        </div>

        <form
          className="space-y-4"
          onSubmit={async (e) => {
            e.preventDefault()
            setError('')
            setLoading(true)
            try {
              await authApi.register({ username, password, email: email || undefined, displayName: displayName || undefined })
              const loginResp = await authApi.login({ username, password })
              localStorage.setItem('token', loginResp.access_token)
              localStorage.setItem('user', JSON.stringify(loginResp.user))
              navigate('/')
            } catch (err: unknown) {
              const message = (err as { response?: { data?: { error?: string } } })?.response?.data?.error || '注册失败'
              setError(message)
            } finally {
              setLoading(false)
            }
          }}
        >
          <div>
            <label className="block text-xs font-semibold text-slate-500 mb-1.5 uppercase tracking-wider">用户名</label>
            <input value={username} onChange={(e) => setUsername(e.target.value)} className="w-full bg-white/60 border border-white/70 rounded-xl px-4 py-2.5 text-sm text-slate-800 outline-none" required />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-500 mb-1.5 uppercase tracking-wider">显示名称</label>
            <input value={displayName} onChange={(e) => setDisplayName(e.target.value)} className="w-full bg-white/60 border border-white/70 rounded-xl px-4 py-2.5 text-sm text-slate-800 outline-none" />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-500 mb-1.5 uppercase tracking-wider">邮箱</label>
            <input value={email} onChange={(e) => setEmail(e.target.value)} className="w-full bg-white/60 border border-white/70 rounded-xl px-4 py-2.5 text-sm text-slate-800 outline-none" type="email" />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-500 mb-1.5 uppercase tracking-wider">密码</label>
            <input value={password} onChange={(e) => setPassword(e.target.value)} className="w-full bg-white/60 border border-white/70 rounded-xl px-4 py-2.5 text-sm text-slate-800 outline-none" type="password" required />
          </div>
          {error && <p className="text-sm text-rose-500">{error}</p>}
          <button type="submit" disabled={loading} className="w-full px-6 py-2.5 text-sm font-bold text-white bg-indigo-600 rounded-xl hover:bg-indigo-700 transition-all shadow-lg shadow-indigo-500/25 disabled:opacity-60">
            {loading ? '注册中...' : '注册并登录'}
          </button>
        </form>

        <p className="text-sm text-slate-500 mt-4">
          已有账号？{' '}
          <Link to="/login" className="text-indigo-600 font-semibold hover:underline">
            去登录
          </Link>
        </p>
      </div>
    </div>
  )
}
