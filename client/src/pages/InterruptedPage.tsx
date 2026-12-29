import { Navigate, useSearchParams } from 'react-router-dom'

// Legacy meeting links must inspect the same local backup and acquire the same lock as /transcript.
export default function InterruptedPage() {
  const [params] = useSearchParams()
  const id = params.get('meetingId')
  return <Navigate replace to={id ? `/transcript?meetingId=${encodeURIComponent(id)}&recover=1` : '/meetings'} />
}
