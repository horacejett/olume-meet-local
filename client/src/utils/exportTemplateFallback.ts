export function shouldFallbackToBuiltinWordTemplate(err: unknown): boolean {
  const status = (err as { response?: { status?: number } } | null)?.response?.status
  return status === 404 || status === 400
}
