import { expect, test } from '@playwright/test';

import { loginAs, STAFF } from './support/login';

// Сценарий 8 (#139): администратор меняет рабочие часы службы, руководитель видит, кто их менял,
// и возвращает прежние — остальные сценарии считают сроки по часам стенда.

test('рабочие часы службы меняются на экране и видны руководителю', async ({ browser }) => {
  const admin = await browser.newPage();
  await loginAs(admin, STAFF.admin);
  const hours = admin.getByRole('region', { name: 'Рабочие часы службы' });
  const start = await hours.getByLabel('С', { exact: true }).inputValue();
  const end = await hours.getByLabel('До', { exact: true }).inputValue();
  await hours.getByLabel('С', { exact: true }).fill('09:00');
  await hours.getByLabel('До', { exact: true }).fill('17:45');
  await hours.getByRole('button', { name: 'Сохранить' }).click();
  await expect(hours).toContainText('Сейчас: 09:00–17:45');
  await expect(hours).toContainText(`Изменил ${STAFF.admin}`);
  await admin.close();

  const lead = await browser.newPage();
  await loginAs(lead, STAFF.lead);
  await lead.getByRole('link', { name: 'Администрирование' }).click();
  const seen = lead.getByRole('region', { name: 'Рабочие часы службы' });
  await expect(seen).toContainText('Сейчас: 09:00–17:45');
  await seen.getByLabel('С', { exact: true }).fill(start);
  await seen.getByLabel('До', { exact: true }).fill(end);
  await seen.getByRole('button', { name: 'Сохранить' }).click();
  await expect(seen).toContainText(`Сейчас: ${start}–${end}`);
  await expect(seen).toContainText(`Изменил ${STAFF.lead}`);
  await lead.close();
});
