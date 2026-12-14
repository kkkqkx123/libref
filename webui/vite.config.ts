import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

const here = path.dirname(fileURLToPath(import.meta.url))

// Preview mode swaps the API client for the in-repo preview backend at build
// time, so pages, stores and the router guard run unchanged. The swap is
// selected by the Vite mode (`preview` or `mock`), never by a runtime flag,
// and production builds keep pointing at the real service.
export default defineConfig(({ mode }) => {
  const preview = mode === 'preview' || mode === 'mock'
  return {
    plugins: [vue()],
    resolve: {
      alias: preview
        ? [
            {
              find: /^.*\/api\/client$/,
              replacement: path.join(here, 'src/api/client.preview.ts'),
            },
          ]
        : [],
    },
    server: {
      port: 5173,
    },
    build: {
      outDir: 'dist',
      assetsDir: 'assets',
      sourcemap: false,
    },
  }
})
