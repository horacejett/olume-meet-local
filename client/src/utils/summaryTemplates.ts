export function resolveDefaultTemplateSelection<T extends { id: string; isDefault?: boolean }>(
  templates: readonly T[],
  value: string,
): string {
  if (value) return value
  const defaultTemplate = templates.find((item) => item.isDefault) || templates[0]
  return defaultTemplate?.id || ''
}

export function shouldShowTemplatePlaceholder(
  loading: boolean,
  error: string,
  templateCount: number,
): boolean {
  return (loading && templateCount === 0) || Boolean(error) || templateCount === 0
}
