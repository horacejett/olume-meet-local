import { Link, useLocation } from 'react-router-dom'
import { HomeIcon, CalendarDaysIcon } from '@heroicons/react/24/outline'

interface LayoutProps {
  children: React.ReactNode
}

export default function Layout({ children }: LayoutProps) {
  const location = useLocation()

  const navItems = [
    { path: '/', label: '首页', icon: HomeIcon },
    { path: '/meetings', label: '我的会议', icon: CalendarDaysIcon },
  ]

  return (
    <div className="min-h-screen bg-gray-950 text-white">
      <header className="h-14 border-b border-white/10 bg-gray-950/80 backdrop-blur-sm flex items-center justify-between px-6">
        <div className="flex items-center gap-5">
          <h1 className="text-base font-bold">我的会议助手</h1>
          <nav className="flex items-center gap-2">
            {navItems.map(({ path, label, icon: Icon }) => (
              <Link
                key={path}
                to={path}
                className={`flex items-center gap-2 px-3 py-2 rounded-lg text-sm transition-colors ${
                  location.pathname === path
                    ? 'bg-emerald-500/20 text-emerald-400 border border-emerald-500/30'
                    : 'text-gray-400 hover:text-white hover:border-gray-600'
                }`}
              >
                <Icon className="w-4 h-4" />
                {label}
              </Link>
            ))}
          </nav>
        </div>
      </header>
      <main className="p-6">{children}</main>
    </div>
  )
}
