import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// En dev, /api est relayé vers l'API FastAPI locale (en prod : nginx, cf. nginx.conf).
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: { '/api': { target: process.env.API_TARGET || 'http://localhost:8000', rewrite: (p) => p.replace(/^\/api/, '') } },
  },
})
