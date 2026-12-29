import assert from 'node:assert/strict'
import test from 'node:test'

import { isFolioBleDevice } from '../src/utils/folioProtocol.js'

const FOLIO_SERVICE_UUID = '0000EBE0-0000-1000-8000-00805F9B34FB'
const FOLIO_AIR_ADVERTISED_SERVICE_UUID = '0000AF30-0000-1000-8000-00805F9B34FB'

function hexToArrayBuffer(hex) {
  const bytes = hex.match(/.{1,2}/g).map((b) => parseInt(b, 16))
  return Uint8Array.from(bytes).buffer
}

test('renamed recording cards are identified by their service UUID, not their display name', () => {
  assert.equal(isFolioBleDevice({
    deviceId: 'renamed-card',
    name: '会议录音卡',
    advertisServiceUUIDs: [FOLIO_SERVICE_UUID],
  }), true)

  assert.equal(isFolioBleDevice({
    deviceId: 'cb-card',
    localName: 'CB-Recorder',
    advertisServiceUUIDs: [FOLIO_SERVICE_UUID],
  }), true)
})

test('Folio Air cards advertising the AF30 service UUID are identified', () => {
  assert.equal(isFolioBleDevice({
    deviceId: 'folio-air',
    name: 'Folio Air',
    advertisServiceUUIDs: [FOLIO_AIR_ADVERTISED_SERVICE_UUID],
  }), true)
})

test('cards are identified by the 0x414A manufacturer data even without name or service uuid', () => {
  assert.equal(isFolioBleDevice({
    deviceId: 'manufacturer-card',
    name: '',
    advertisServiceUUIDs: [],
    advertisData: hexToArrayBuffer('414A0011223344556677'),
  }), true)
})

test('the previously paired card stays discoverable when its name changes', () => {
  assert.equal(isFolioBleDevice({
    deviceId: 'paired-card',
    name: '新名称',
    advertisServiceUUIDs: [],
  }, { lastDeviceId: 'paired-card' }), true)
})

test('an unknown renamed device without the recording-card service is not shown', () => {
  assert.equal(isFolioBleDevice({
    deviceId: 'unknown-card',
    name: '新名称',
    advertisServiceUUIDs: [],
  }), false)
})
