import { defineConfig } from 'vitest/config';
import react from '@vitejs/plugin-react';

// El frontend compilado se sirve desde el monitor de Python, en el mismo origen.
// `npm run dev` reenvía /api al monitor local para desarrollar.
export default defineConfig({
  plugins: [react()],
  base: '/',
  build: { outDir: 'dist', emptyOutDir: true, sourcemap: false, target: 'es2022' },
  server: { host: '127.0.0.1', port: 5173, proxy: { '/api': 'http://127.0.0.1:8765' } },
  test: { environment: 'node', include: ['src/**/*.test.{ts,tsx}'], restoreMocks: true },
});
