/// <reference types="vitest/config" />
import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';

export default defineConfig({
  plugins: [react()],
  test: {
    environment: 'jsdom',
    globals: true,
    // Случайный порядок в каждом прогоне: зависимости между тестами ловятся сразу (#33).
    sequence: { shuffle: true },
    setupFiles: ['./src/test-setup.ts'],
    css: { modules: { classNameStrategy: 'non-scoped' } },
    coverage: {
      include: ['src/**/*.{ts,tsx}'],
      exclude: ['src/main.tsx', 'src/test-setup.ts', 'src/app/api/fixtures/**', 'src/**/*.d.ts'],
      thresholds: { lines: 80 },
    },
  },
});
