import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import { fileURLToPath, URL } from 'node:url'

const backendUrl = process.env.VITE_BACKEND_URL || 'http://127.0.0.1:8765'
const devPort = Number(process.env.VITE_PORT || 5173)

export default defineConfig({
  plugins: [vue()],
  build: {
    outDir: 'dist',
    emptyOutDir: true,
  },
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  server: {
    // 仅绑 IPv4，避免仅监听 [::1] 时 127.0.0.1:5173 打不开、/desk 代理失效
    host: '127.0.0.1',
    port: devPort,
    strictPort: true,
    proxy: {
      '/desk': {
        target: backendUrl,
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/desk/, ''),
        configure: (proxy) => {
          proxy.on('proxyReq', (proxyReq) => {
            proxyReq.removeHeader('origin')
          })
          proxy.on('proxyRes', (proxyRes) => {
            const raw = proxyRes.headers['location']
            if (typeof raw === 'string') {
              if (raw === '/' || raw.startsWith(`${backendUrl}/`)) {
                const tail = raw === '/' ? '/' : raw.slice(backendUrl.length)
                proxyRes.headers['location'] = '/desk' + (tail.startsWith('/') ? tail : `/${tail}`)
              } else if (raw.startsWith('/?')) {
                proxyRes.headers['location'] = '/desk' + raw
              }
            }
            const cookies = proxyRes.headers['set-cookie']
            if (!cookies) return
            proxyRes.headers['set-cookie'] = cookies.map((line) =>
              line
                .replace(/;\s*SameSite=Strict/i, '; SameSite=Lax')
                .replace(/;\s*Secure/i, ''),
            )
          })
        },
      },
    },
  },
})