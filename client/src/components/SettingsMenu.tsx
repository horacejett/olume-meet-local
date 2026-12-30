import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { nextMenuOpen } from '../utils/settingsMenu'

interface SettingsMenuProps {
  variant?: 'glass' | 'plain'
  onNavigate?: (to: string) => void
}

const MENU_ITEMS = [
  { label: '系统配置', icon: 'tune', to: '/settings' },
  { label: '热词表配置', icon: 'menu_book', to: '/settings/hotwords' },
  { label: '声纹管理', icon: 'record_voice_over', to: '/voiceprint' },
  { label: '渠道管理', icon: 'hub', to: '/summary?openChannelConfig=1' },
  { label: '会议总结模板管理', icon: 'article', to: '/meetings?openTemplates=1' },
]

export default function SettingsMenu({ variant = 'glass', onNavigate }: SettingsMenuProps) {
  const [open, setOpen] = useState(false)
  const rootRef = useRef<HTMLDivElement>(null)
  const buttonRef = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    if (!open) return
    const handlePointerDown = (event: PointerEvent) => {
      if (!rootRef.current?.contains(event.target as Node)) setOpen(false)
    }
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setOpen(false)
        buttonRef.current?.focus()
      }
    }
    document.addEventListener('pointerdown', handlePointerDown)
    document.addEventListener('keydown', handleKeyDown)
    return () => {
      document.removeEventListener('pointerdown', handlePointerDown)
      document.removeEventListener('keydown', handleKeyDown)
    }
  }, [open])

  return (
    <div
      ref={rootRef}
      className="relative"
      onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setOpen(false)
      }}
    >
      <button
        ref={buttonRef}
        type="button"
        aria-label="设置"
        aria-expanded={open}
        aria-haspopup="menu"
        onClick={() => setOpen((current) => nextMenuOpen(current, 'toggle'))}
        className={variant === 'glass'
          ? 'glass-button size-9 rounded-full flex items-center justify-center'
          : 'p-2 rounded-lg hover:bg-white/40 transition-colors'}
      >
        <span className={variant === 'glass'
          ? 'material-symbols-outlined text-[20px] text-slate-600'
          : 'material-symbols-outlined text-slate-500'}>
          settings
        </span>
      </button>
      {open && (
        <div className="absolute right-0 top-full pt-2 z-50">
          <div
            role="menu"
            aria-label="设置菜单"
            className={variant === 'glass'
              ? 'w-48 py-2 rounded-xl glass-dropdown'
              : 'w-48 py-2 rounded-xl bg-white/95 border border-white/60 shadow-xl backdrop-blur'}
          >
            {MENU_ITEMS.map((item) => (
              <Link
                key={item.to}
                to={item.to}
                role="menuitem"
                onClick={(event) => {
                  setOpen(false)
                  if (!onNavigate) return
                  if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return
                  event.preventDefault()
                  onNavigate(item.to)
                }}
                className={variant === 'glass'
                  ? 'flex items-center gap-2 px-4 py-2.5 text-sm whitespace-nowrap text-slate-600 hover:text-primary hover:bg-white/40 transition-colors'
                  : 'flex w-full items-center gap-2 px-4 py-2.5 text-sm whitespace-nowrap text-slate-600 hover:text-[#4F46E5] hover:bg-white/70 transition-colors'}
              >
                <span className="material-symbols-outlined text-base">{item.icon}</span>
                {item.label}
              </Link>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}
