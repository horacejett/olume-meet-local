import { Navigate, Route, Routes, useLocation } from 'react-router-dom'
import type { ReactNode } from 'react'
import HomePage from './pages/HomePage'
import MeetingsPage from './pages/MeetingsPage'
import RealtimePage from './pages/RealtimePage'
import SummaryPage from './pages/SummaryPage'
import ImportPage from './pages/ImportPage'
import InterruptedPage from './pages/InterruptedPage'
import LoginPage from './pages/LoginPage'
import RegisterPage from './pages/RegisterPage'
import VoiceprintPage from './pages/VoiceprintPage'
import SystemSettingsPage from './pages/SystemSettingsPage'
import HotwordSettingsPage from './pages/HotwordSettingsPage'
import BrandProvider from './components/BrandContext'
import { authApi, isRecordingPath } from './services/api'

function RequireAuth({ children }: { children: ReactNode }) {
  const token = localStorage.getItem('token')
  const location = useLocation()
  if (!token) return <Navigate to="/login" replace />
  const showLogout = !isRecordingPath(location.pathname)
  return (
    <>
      {showLogout && (
        <div className="fixed bottom-4 right-4 z-[80]">
          <button
            type="button"
            className="glass-card rounded-full px-3 py-1.5 text-xs font-semibold text-slate-600 hover:bg-white/60 transition-colors flex items-center gap-1.5"
            onClick={async () => {
              try {
                await authApi.logout()
              } catch {
                // ignore logout error and clear local state anyway
              }
              localStorage.removeItem('token')
              localStorage.removeItem('user')
              window.location.href = '/login'
            }}
          >
            <span className="material-symbols-outlined text-sm">logout</span>
            退出登录
          </button>
        </div>
      )}
      {children}
    </>
  )
}

function App() {
  return (
    <BrandProvider>
      <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route path="/register" element={<RegisterPage />} />
      <Route
        path="/"
        element={(
          <RequireAuth>
            <HomePage />
          </RequireAuth>
        )}
      />
      <Route
        path="/meetings"
        element={(
          <RequireAuth>
            <MeetingsPage />
          </RequireAuth>
        )}
      />
      <Route
        path="/transcript"
        element={(
          <RequireAuth>
            <RealtimePage />
          </RequireAuth>
        )}
      />
      <Route
        path="/summary"
        element={(
          <RequireAuth>
            <SummaryPage />
          </RequireAuth>
        )}
      />
      <Route
        path="/import"
        element={(
          <RequireAuth>
            <ImportPage />
          </RequireAuth>
        )}
      />
      <Route
        path="/interrupted"
        element={(
          <RequireAuth>
            <InterruptedPage />
          </RequireAuth>
        )}
      />
      <Route
        path="/voiceprint"
        element={(
          <RequireAuth>
            <VoiceprintPage />
          </RequireAuth>
        )}
      />
      <Route
        path="/settings"
        element={(
          <RequireAuth>
            <SystemSettingsPage />
          </RequireAuth>
        )}
      />
      <Route
        path="/settings/hotwords"
        element={(
          <RequireAuth>
            <HotwordSettingsPage />
          </RequireAuth>
        )}
      />
      <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </BrandProvider>
  )
}

export default App
