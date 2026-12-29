/** 新建会议时的默认标题：会议 + 本地时间戳（YYYYMMDDHHmmss）。 */
export function buildDefaultMeetingTitle(prefix = '会议'): string {
  const now = new Date()
  const pad = (value: number) => String(value).padStart(2, '0')
  const stamp = [
    now.getFullYear(),
    pad(now.getMonth() + 1),
    pad(now.getDate()),
    pad(now.getHours()),
    pad(now.getMinutes()),
    pad(now.getSeconds()),
  ].join('')
  return `${prefix}${stamp}`
}
