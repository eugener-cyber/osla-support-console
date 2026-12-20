import { defineConfig, devices } from '@playwright/test';

/**
 * Сквозные тесты на внутреннем стенде (docs/stand.md, #141). Запуск — `make e2e`: он сбрасывает
 * стенд к данным заглушки. Тесты меняют общие данные, поэтому один поток и строгий порядок файлов.
 * Отчёт и трассы — в `e2e/.out/`: в них данные стенда и пропуск клиента, наружу их не выкладывать.
 */
export default defineConfig({
  testDir: '.',
  outputDir: '.out/results',
  workers: 1,
  fullyParallel: false,
  retries: 0,
  reporter: [['list'], ['html', { outputFolder: '.out/report', open: 'never' }]],
  use: {
    baseURL: 'http://localhost:8080',
    locale: 'ru-RU',
    timezoneId: 'Europe/Moscow',
    trace: 'retain-on-failure',
  },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
});
