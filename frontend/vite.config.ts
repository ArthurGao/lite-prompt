import { fileURLToPath } from 'node:url'
import tailwindcss from '@tailwindcss/vite'
import { tanstackRouter } from '@tanstack/router-plugin/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

// Port 8781 is registered for the lite-prompt Vite dev server in the KB ports registry (8780 is the
// viewer). One JS and one CSS file, as lite-eval's Viewer (rolldown: `output.codeSplitting: false`).
export default defineConfig({
  plugins: [tanstackRouter({ target: 'react', autoCodeSplitting: false }), react(), tailwindcss()],
  resolve: { alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) } },
  server: {
    port: 8781,
    strictPort: true,
    host: '127.0.0.1',
    // `pnpm dev` against a running `liteprompt view` on 8780
    proxy: { '/api': 'http://127.0.0.1:8780' },
  },
  build: { rolldownOptions: { output: { codeSplitting: false } } },
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.ts'],
    include: ['src/**/*.test.{ts,tsx}'],
    css: false,
  },
})
