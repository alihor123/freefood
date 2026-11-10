import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import svgr from 'vite-plugin-svgr'

export default defineConfig({
  plugins: [react(), svgr()],
  server: {
    proxy: {
      '/api': 'http://127.0.0.1:8000',
    },
  },
  build: {
    target: ['chrome111', 'edge111', 'firefox114', 'safari15.5', 'ios15.5'],
    assetsInlineLimit: 0,
  },
})
