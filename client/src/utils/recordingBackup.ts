// Browser-local recovery only. The authenticated meeting must be loaded before this is read.
export function recordingKey(meetingId: string) {
  try {
    const id = JSON.parse(localStorage.getItem('user') || '{}')?.id
    if (id != null) return `recording:${id}:${meetingId}`
  } catch { /* no authenticated profile */ }
  return ''
}

interface Part {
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
  return transact(key, store => store.add(part, [key, part.index]))
}

export async function recoverRecording(key: string) {
  const parts: Part[] = await transact(key, store => store.getAll(range(key)))
  if (!parts.length) return null
  // A storage quota error may leave gaps. Only the contiguous prefix has a valid header.
  const gap = parts.findIndex((part, index) => part.index !== index)
  if (gap === 0) throw new Error('录音缺少开头，无法自动恢复')
  const prefix = gap < 0 ? parts : parts.slice(0, gap)
  return {
    audio: new Blob(prefix.map(part => part.audio), { type: prefix[0].audio.type }),
    elapsedMs: prefix[prefix.length - 1].elapsedMs,
  }
}

export function clearRecording(key: string) {
  return transact(key, store => store.delete(range(key)))
}
