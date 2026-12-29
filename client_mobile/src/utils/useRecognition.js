import { computed, ref } from 'vue'
import { getRecognitionOptions } from '@/api/meeting'
import { isAuthenticated } from '@/utils/request'
import { recognitionDefaults, recognitionReady } from '@/utils/recognition'

export function useRecognition(live = false) {
  const choice = ref(recognitionDefaults())
  const loading = ref(false)
  const warning = ref('')
  const ready = computed(() => !loading.value && recognitionReady(choice.value, live))
  let loaded = false

  async function loadRecognition() {
    if (!isAuthenticated() || loaded || loading.value) return
    loading.value = true
    try {
      const options = await getRecognitionOptions()
      choice.value = recognitionDefaults(options, live)
      warning.value = ''
      loaded = true
    } catch {
      warning.value = '暂时无法读取转写设置，已选用本地会后转写。'
      choice.value = recognitionDefaults()
    } finally {
      loading.value = false
    }
  }

  function resetConsent() {
    choice.value.cloudConsent = false
  }

  return { choice, loading, warning, ready, loadRecognition, resetConsent }
}
