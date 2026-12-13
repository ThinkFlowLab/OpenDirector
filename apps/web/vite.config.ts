import {defineConfig} from 'vite';
import react from '@vitejs/plugin-react';
import {fileURLToPath} from 'node:url';

export default defineConfig({
  plugins: [react()],
  cacheDir: fileURLToPath(new URL('../../.local/vite', import.meta.url)),
  server: {host: '127.0.0.1', port: 5173, strictPort: true,
    proxy: {'/api': 'http://127.0.0.1:8765'}},
  preview: {host: '127.0.0.1'},
});
