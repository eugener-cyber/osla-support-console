import { readFile } from 'node:fs/promises';

import { expect, test } from '@playwright/test';

import { loginAs, STAFF } from './support/login';

// Сценарий 6 (#141): аудитор видит в журнале шаги сценариев 3–5, цепочка цела, CSV скачивается.

const steps = [
  { action: 'Изменение обращения', actor: STAFF.olga }, // сценарий 3: ответ и статус
  { action: 'Связь заявки с компанией', actor: STAFF.olga }, // сценарий 4
  { action: 'Смена закрепления', actor: STAFF.lead }, // сценарий 5
];

test('журнал доступа показывает шаги, цепочка цела, выгрузка скачивается', async ({ page }) => {
  await loginAs(page, STAFF.auditor);
  const journal = page.getByRole('region', { name: 'Журнал доступа' });

  for (const { action, actor } of steps) {
    await journal.getByLabel('Действие').selectOption({ label: action });
    await expect(journal.getByRole('row').filter({ hasText: actor }).first()).toBeVisible();
  }

  await journal.getByRole('button', { name: 'Проверить цепочку' }).click();
  await expect(journal.getByRole('status')).toContainText('Цепочка цела');

  // CSV — только за период с обоими концами (#153): вчера — завтра по Москве.
  const moscow = (shiftDays: number) =>
    new Date(Date.now() + shiftDays * 86_400_000 + 3 * 3_600_000).toISOString().slice(0, 16);
  await journal.getByLabel('С (МСК)').fill(moscow(-1));
  await journal.getByLabel('По (МСК)').fill(moscow(1));
  await journal.getByRole('button', { name: 'Показать' }).click();
  const download = page.waitForEvent('download');
  await journal.getByRole('link', { name: 'Выгрузить CSV' }).click();
  const csv = await readFile(await (await download).path(), 'utf8');
  const [header, ...rows] = csv.trim().split('\n');
  expect(header).toContain('action');
  expect(rows.length).toBeGreaterThan(0);
});
