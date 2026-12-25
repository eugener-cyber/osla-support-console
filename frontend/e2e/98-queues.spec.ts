import { expect, test } from '@playwright/test';

import { loginAs, STAFF } from './support/login';
import { clientTicket } from './support/tickets';

// Сценарий 16 (#285, П6): перевод в другую очередь виден на дашборде и в отборе «Очередь».
// Обращение остаётся у инженера и открывает ему компанию, поэтому сценарий — после тех, где
// инженер компанию видеть не должен (93, 96).

test('руководитель видит перевод на дашборде и отбирает обращения по очереди', async ({ page }) => {
  const subject = 'Сквозной: перевод для дашборда';
  const created = await clientTicket('smirnova', 'monolit', subject);
  await loginAs(page, STAFF.lead);
  await page.goto('/dashboard');
  const topics = page.getByRole('region', { name: 'Точность тем за 30 дней' });
  const share = topics.getByRole('definition').first();
  await expect(share).toHaveText(/^\d+ из \d+ \(/);
  const before = Number.parseInt((await share.textContent()) ?? '', 10);
  const received = page
    .getByRole('region', { name: 'Инженеры и коммерческие специалисты' })
    .getByRole('row', { name: STAFF.engineer })
    .getByRole('cell')
    .first();
  const had = Number(await received.textContent());

  await page.goto(`/tickets/${created.id}`);
  await page.getByLabel('Тип').selectOption({ label: 'Технический вопрос' });
  await page.getByLabel('Почему передаёте').fill('Ошибка, а не вопрос о настройке');
  await page.getByRole('button', { name: 'Сохранить и передать' }).click();
  await expect(page.getByText(`Исполнитель: ${STAFF.engineer}`, { exact: true })).toBeVisible();

  await page.goto('/dashboard');
  await expect(share).toHaveText(new RegExp(`^${String(before + 1)} из `));
  await expect(
    topics.getByRole('row', { name: /Аккаунт-менеджер компании Техническая/ }),
  ).toBeVisible();
  await expect(received).toHaveText(String(had + 1));

  await page.goto('/tickets');
  await page.getByLabel('Очередь').selectOption({ label: 'Техническая' });
  await expect(page.getByRole('link', { name: subject })).toBeVisible();
  await page.getByLabel('Очередь').selectOption({ label: 'Коммерческая' });
  await expect(page.getByRole('link', { name: subject })).toHaveCount(0);
});
