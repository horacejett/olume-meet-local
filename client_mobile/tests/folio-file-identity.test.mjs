import assert from 'node:assert/strict'
import test from 'node:test'

import {
  buildFolioDisplayName,
  buildFolioFileKey,
  collectDuplicateFolioFileNames,
  findMatchingFolioRecord,
  isShortFolioFileName,
} from '../src/utils/folioFileIdentity.js'
import {
  buildFileDownloadPayload,
  encodeFolioFileNameHex,
  getFileDownloadSerialHex,
  parseFileListItem,
} from '../src/utils/folioProtocol.js'

test('short YYYYMM file names are treated as unsynced device timestamps', () => {
  assert.equal(isShortFolioFileName('202609'), true)
  assert.equal(buildFolioDisplayName('202609'), '一会 录音 2026-09')
  assert.equal(isShortFolioFileName('20260918105500'), false)
  assert.equal(buildFolioDisplayName('20260918105500'), '一会 录音 2026-09-18 10:55:00')
})

test('same device file name with different size/index gets distinct UI keys', () => {
  const first = buildFolioFileKey({ fileName: '202609', fileIndex: 0, fileSize: 225587 })
  const second = buildFolioFileKey({ fileName: '202609', fileIndex: 4, fileSize: 2285896 })
  assert.notEqual(first, second)
})

test('duplicate short names are detected and do not share a failed record by name only', () => {
  const items = [
    { fileName: '202609', fileIndex: 0, fileSize: 225587 },
    { fileName: '202609', fileIndex: 1, fileSize: 275968 },
    { fileName: '202207', fileIndex: 6, fileSize: 517734 },
  ]
  const duplicates = collectDuplicateFolioFileNames(items)
  assert.equal(duplicates.has('202609'), true)
  assert.equal(duplicates.has('202207'), false)

  const records = [{
    fileName: '202609',
    fileSize: 2285896,
    fileIndex: 4,
    status: 'FAILED',
    errorMessage: 'Folio 文件下载超时：设备长时间无数据返回',
  }]

  assert.equal(findMatchingFolioRecord(records, items[0]), null)
  assert.equal(findMatchingFolioRecord(records, {
    fileName: '202609',
    fileIndex: 4,
    fileSize: 2285896,
  }).status, 'FAILED')
})

test('file list parser keeps 14-byte name hex and stops at the first NUL', () => {
  // status=01, size=0x00004053, name="202609" + padding zeros
  const item = parseFileListItem('01000040533230323630390000000000000000')
  assert.equal(item.fileName, '202609')
  assert.equal(item.fileSize, 0x00004053)
  assert.equal(item.fileNameHex, encodeFolioFileNameHex('202609'))
  assert.equal(item.fileNameHex.length, 28)
})

test('download payload uses a fixed 14-byte name and 0x0000 serial', () => {
  const payload = buildFileDownloadPayload('202609', 0)
  assert.equal(payload.length, (14 + 4) * 2)
  assert.equal(payload.startsWith(encodeFolioFileNameHex('202609')), true)
  assert.equal(getFileDownloadSerialHex(), '0000')
})
