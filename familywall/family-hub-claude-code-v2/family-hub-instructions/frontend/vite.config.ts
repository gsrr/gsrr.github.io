/// <reference types="vitest" />
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import path from 'node:path'

// Sub-path the app is served under, e.g. APP_BASE_PATH=/familywall (empty = domain root).
const basePath = (process.env.APP_BASE_PATH ?? '').replace(/^\/+|\/+$/g, '')

export default defineConfig({
  base: basePath ? `/${basePath}/` : '/',
  plugins: [react()],
  resolve: { alias: { '@': path.resolve(__dirname, 'src') } },
  server: {
    // local dev only: proxy API to a backend on localhost:8000
    proxy: { '/api': 'http://localhost:8000' },
  },
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: ['./src/test/setup.ts'],
    css: false,
  },
})
