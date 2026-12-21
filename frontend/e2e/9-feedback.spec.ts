import { expect, test } from '@playwright/test';

import { loginAs, STAFF } from './support/login';

// Замечания о консоли (#172): сотрудник отправляет замечание со снимком экрана, руководитель
// видит снимок через образ интерфейса (CSP, ADR-0005) и отмечает «Исправлено», автор принимает.

test('замечание со снимком: отправка, разбор, приёмка', async ({ browser }) => {
  const text = `Сквозной тест замечаний ${String(Date.now())}`;

  const author = await browser.newPage();
  await loginAs(author, STAFF.olga);
  await author.getByRole('button', { name: 'Идея / Проблема' }).click();
  const form = author.getByRole('dialog', { name: 'Сообщить о находке' });
  await expect(form.getByRole('img', { name: 'Снимок экрана' })).toBeVisible();
  await form.getByLabel('Что случилось и где').fill(text);
  await form.getByRole('button', { name: 'Отправить' }).click();
  await expect(author.getByRole('status').filter({ hasText: 'сохранено' })).toBeVisible();

  const lead = await browser.newPage();
  await loginAs(lead, STAFF.lead);
  await lead.getByRole('link', { name: /^Замечания/ }).click();
  await lead.getByRole('row').filter({ hasText: text }).getByRole('link').click();
  const shot = lead.getByRole('img', { name: /Снимок экрана к замечанию/ });
  await expect(shot).toBeVisible();
  // Картинка действительно загрузилась: CSP образа пускает снимок с того же origin.
  expect(await shot.evaluate((img: HTMLImageElement) => img.naturalWidth)).toBeGreaterThan(0);
  const review = lead.getByRole('form', { name: 'Разбор' });
  await review.getByLabel('Статус').selectOption('testing');
  await review.getByRole('button', { name: 'Сохранить' }).click();
  await expect(lead.getByRole('list', { name: 'История' })).toContainText('→ Исправлено');

  await author.reload();
  await author.getByRole('link', { name: /^Замечания/ }).click();
  await author.getByRole('row').filter({ hasText: text }).getByRole('link').click();
  await author
    .getByRole('group', { name: 'Приёмка' })
    .getByRole('button', { name: 'Принять' })
    .click();
  await expect(author.getByRole('list', { name: 'История' })).toContainText('Исправлено → Принято');
});
