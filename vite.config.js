import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig({
  root: 'frontend',
  plugins: [react()],
  server: {
    host: process.env.PRAKRIYA_WEB_HOST ?? '127.0.0.1',
    proxy: { '/api': process.env.PRAKRIYA_API_TARGET ?? 'http://127.0.0.1:8000' },
  },
  build: {
    rollupOptions: {
      output: {
        manualChunks: id => id.endsWith('/three/build/three.core.js') ? 'three-core' : undefined,
      },
    },
  },
  preview: {
    proxy: { '/api': process.env.PRAKRIYA_API_TARGET ?? 'http://127.0.0.1:8000' },
  },
});
