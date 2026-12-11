import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// En desarrollo, /api va al backend (capas 1-3 y 5). En Docker lo hace nginx.
const proxy = { '/api': process.env.BACKEND_URL || 'http://127.0.0.1:8080' }

export default defineConfig({
  plugins: [react()],
  server: { port: 5173, proxy },
  // `vite preview` sirve la web compilada (más rápida por internet) con el mismo reenvío al backend.
  // Para compartirla con un túnel de Cloudflare (servir_para_companeros.ps1) se aceptan sus dominios *.trycloudflare.com;
  // Vite rechaza cualquier otro nombre de host que no sea localhost.
  preview: { host: '127.0.0.1', port: 4173, strictPort: true, proxy, allowedHosts: ['.trycloudflare.com'] },
})
