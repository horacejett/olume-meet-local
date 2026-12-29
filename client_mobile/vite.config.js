import { defineConfig, loadEnv } from 'vite'
import uni from '@dcloudio/vite-plugin-uni'

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')

  return {
    plugins: [uni()],
    define: {
      __APP_API_BASE__: JSON.stringify(env.VITE_API_BASE || ''),
      __APP_WS_BASE__: JSON.stringify(env.VITE_WS_BASE || ''),
      __APP_WX_AUTH_BASE__: JSON.stringify(env.VITE_WX_AUTH_BASE || ''),
    },
  }
})
