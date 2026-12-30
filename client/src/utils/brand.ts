export const BRAND_SYSTEM_NAME = '智能会议助手'

export const LOGO_MAX_BYTES = 2 * 1024 * 1024
export const LOGO_ALLOWED_TYPES = ['image/png', 'image/jpeg', 'image/webp']
export const LOGO_ACCEPT = 'image/png,image/jpeg,image/webp,.png,.jpg,.jpeg,.webp'

export function formatDisplayTitle(customerName: string): string {
  const trimmed = customerName.trim()
  return trimmed ? `${trimmed} · ${BRAND_SYSTEM_NAME}` : BRAND_SYSTEM_NAME
}

export function validateCustomerNameInput(value: string): string {
  for (let i = 0; i < value.length; i++) {
    const code = value.charCodeAt(i)
    if (code < 32 || (code >= 127 && code <= 159)) return '客户名称不能包含换行或控制字符'
  }
  if (value.trim().length > 60) return '客户名称不能超过 60 个字符'
  return ''
}

export function validateLogoFile(file: File): string {
  if (!LOGO_ALLOWED_TYPES.includes(file.type)) return 'Logo 仅支持 PNG、JPG、JPEG、WEBP 格式'
  if (file.size <= 0) return 'Logo 图片不能为空'
  if (file.size > LOGO_MAX_BYTES) return 'Logo 图片大小不能超过 2MB'
  return ''
}
