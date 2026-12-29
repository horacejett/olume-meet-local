// Browser-local recovery only. The authenticated meeting must be loaded before this is read.
export function recordingKey(meetingId: string, recordingId?: string) {
  try {
    const id = JSON.parse(localStorage.getItem('user') || '{}')?.id
    if (id != null) return `recording:${id}:${meetingId}${recordingId ? ':' + recordingId : ''}`
  } catch { /* no authenticated profile */ }
  return ''
}

// Each new MediaRecorder has its own container header. Never join independent sessions in a Blob.
export const MAX_RECORDINGS = 32
export const MAX_RECORDING_BYTES = 200 * 1024 * 1024

interface Part {
  segment?: number
  mimeType?: string
  audio: Blob
  elapsedMs: number
  index: number
}

const storeName = 'parts'
let database: Promise<IDBDatabase> | undefined
function open() {
  database ??= new Promise<IDBDatabase>((resolve, reject) => {
    const request = indexedDB.open('olume-recordings', 1)
    request.onupgradeneeded = () => request.result.createObjectStore(storeName)
    request.onerror = () => reject(request.error)
    request.onsuccess = () => resolve(request.result)
  })
  return database
}

async function transact<T>(key: string, action: (store: IDBObjectStore) => IDBRequest<T>) {
  if (!key) throw new Error('缺少录音用户信息')
  const db = await open()
  return new Promise<T>((resolve, reject) => {
    const tx = db.transaction(storeName, 'readwrite')
    const request = action(tx.objectStore(storeName))
    tx.oncomplete = () => resolve(request.result)
    tx.onabort = () => reject(tx.error)
  })
}

function range(key: string) {
  return IDBKeyRange.bound([key, 0], [key, Number.MAX_SAFE_INTEGER])
}

export function savePart(key: string, part: Part) {
  return transact(key, store => store.add(part, [key, part.segment ?? 0, part.index]))
}

export function restoreParts(parts: Part[]) {
  if (!parts.length) return null
  // Version 1 stored [key, index]. Those chunks all belong to segment zero.
  const groups = new Map<number, Part[]>()
  for (const part of parts) {
    const segment = part.segment ?? 0
    if (!groups.has(segment)) groups.set(segment, [])
    groups.get(segment)!.push(part)
  }
  const recordings: Blob[] = []
  let elapsedMs = 0
  let nextSegment = 0
  let incomplete = false
  for (const [segment, chunks] of [...groups].sort(([a], [b]) => a - b)) {
    chunks.sort((a, b) => a.index - b.index)
    const gap = chunks.findIndex((part, index) => part.index !== index)
    if (gap >= 0 || segment !== nextSegment) incomplete = true
    nextSegment = segment + 1
    if (gap === 0) continue // Without the first chunk this session has no media header.
    const prefix = gap < 0 ? chunks : chunks.slice(0, gap)
    const type = prefix[0].audio.type || prefix[0].mimeType || 'audio/webm'
    recordings.push(new Blob(prefix.map(part => part.audio), { type }))
    elapsedMs = Math.max(elapsedMs, prefix[prefix.length - 1].elapsedMs)
  }
  if (!recordings.length) throw new Error('录音缺少开头，无法自动恢复')
  return { recordings, elapsedMs, nextSegment, incomplete }
}

export async function recoverRecording(key: string) {
  return restoreParts(await transact(key, store => store.getAll(range(key))))
}

export function clearRecording(key: string) {
  return transact(key, store => store.delete(range(key)))
}
