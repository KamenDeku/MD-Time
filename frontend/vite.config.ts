import { defineConfig } from 'vite';
import { svelte } from '@sveltejs/vite-plugin-svelte';

// En desarrollo, /api va al backend local. En producción el backend sirve frontend/dist.
const BACKEND = 'http://127.0.0.1:8765';

export default defineConfig({
  plugins: [svelte()],
  server: {
    host: '127.0.0.1',
    port: 5173,
    strictPort: true,
    proxy: {
      '/api': {
        target: BACKEND,
        changeOrigin: true,
      },
    },
  },
  build: {
    outDir: 'dist',
    emptyOutDir: true,
    // La política de seguridad no admite data: en imágenes: los iconos SVG de los CSS salen como archivos propios.
    assetsInlineLimit: (file) => (file.endsWith('.svg') ? false : undefined),
  },
});
