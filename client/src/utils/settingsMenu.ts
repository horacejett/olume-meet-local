export type SettingsMenuAction = 'toggle' | 'open' | 'close'

export function nextMenuOpen(current: boolean, action: SettingsMenuAction): boolean {
  if (action === 'open') return true
  if (action === 'close') return false
  return !current
}
