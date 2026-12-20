/// <reference types="vitest/config" />
import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';

// Стенд (#76): консоль и API — один origin http://localhost:8080, иначе кука сессии и CSRF
// не работают. Прокси без changeOrigin: Django должен видеть Host localhost:8080, тот же,
// что в Origin, — иначе проверка CSRF отклонит POST и PATCH (ревью #76, п. 2).
const API = 'http://127.0.0.1:8000';
const STAND = {
  host: '127.0.0.1', // слушаем только локально; в браузере — http://localhost:8080
  port: 8080,
  strictPort: true,
  // Объект, а не строка: строковая запись в Vite включает changeOrigin.
  proxy: {
    '/api': { target: API, changeOrigin: false },
    '/auth': { target: API, changeOrigin: false },
  },
};

export default defineConfig({
  plugins: [react()],
  server: STAND,
  preview: STAND,
  test: {
    environment: 'jsdom',
    globals: true,
    // Сквозные тесты Playwright (e2e/) идут отдельно, через `make e2e` (#141).
    include: ['src/**/*.test.{ts,tsx}'],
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
