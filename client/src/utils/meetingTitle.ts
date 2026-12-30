/** 新建会议时的默认标题：会议 YYYY-MM-DD HH-mm-ss（分隔清晰且不含冒号，便于跨平台导出文件名）。 */
export function buildDefaultMeetingTitle(prefix = '会议'): string {
  const now = new Date()
  const pad = (value: number) => String(value).padStart(2, '0')
  const day = [now.getFullYear(), pad(now.getMonth() + 1), pad(now.getDate())].join('-')
  const time = [pad(now.getHours()), pad(now.getMinutes()), pad(now.getSeconds())].join('-')
  const head = prefix.trim()
  return `${head ? `${head} ` : ''}${day} ${time}`
}
