import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import test from 'node:test'

const loginPagePath = new URL('../src/pages/login/index.vue', import.meta.url)

test('login privacy link opens the in-page privacy policy', async () => {
  const source = await readFile(loginPagePath, 'utf8')

  assert.match(source, /v-if="privacyPolicyVisible"/)
  assert.match(source, /《隐私政策》/)
  assert.match(source, /一、我们处理哪些信息/)
  assert.match(source, /function openPrivacy\(\)\s*\{\s*privacyPolicyVisible\.value = true/)
  assert.match(source, /function closePrivacyPolicy\(\)\s*\{\s*privacyPolicyVisible\.value = false/)
})

test('login service link opens the in-page service agreement', async () => {
  const source = await readFile(loginPagePath, 'utf8')

  assert.match(source, /v-if="serviceAgreementVisible"/)
  assert.match(source, /《平台会员服务协议》/)
  assert.match(source, /四、智能转写与会议纪要/)
  assert.match(source, /function openService\(\)\s*\{\s*serviceAgreementVisible\.value = true/)
  assert.match(source, /function closeServiceAgreement\(\)\s*\{\s*serviceAgreementVisible\.value = false/)
})
