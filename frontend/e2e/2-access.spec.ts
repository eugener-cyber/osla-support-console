import { expect, test } from '@playwright/test';

import { loginAs, STAFF } from './support/login';
import { uid } from './support/stand';
import { clientTicket, type ClientTicket } from './support/tickets';

// Сценарий 2 (#141): границы доступа. Чужое для оператора не существует — 404 без данных; раздел
// не своей роли — 403 от сервера и пояснение на экране.

const MONOLIT = uid('company:monolit'); // закреплена за Ольгой

let olgas: ClientTicket;

test.beforeAll(async () => {
  olgas = await clientTicket('smirnova', 'monolit', 'Доступ: обращение Монолита');
});

test('Олег не видит компанию Ольги ни на экране, ни в API', async ({ page }) => {
  await loginAs(page, STAFF.oleg);
  const response = await page.request.get(`/api/v1/companies/${MONOLIT}/`);
  expect(response.status()).toBe(404);
  const body = await response.text();
  expect(body).not.toContain('Монолит');
  expect(body).not.toContain(MONOLIT);

  await page.goto(`/companies/${MONOLIT}`);
  await expect(page.getByRole('heading', { name: 'Страница не найдена' })).toBeVisible();
  await expect(page.getByText('Монолит')).toHaveCount(0);
});

test('Олег не видит обращение Ольги ни на экране, ни в API', async ({ page }) => {
  await loginAs(page, STAFF.oleg);
  const response = await page.request.get(`/api/v1/tickets/${olgas.id}/`);
  expect(response.status()).toBe(404);
  expect(await response.text()).not.toContain('Доступ: обращение Монолита');

  await page.goto(`/tickets/${olgas.id}`);
  await expect(page.getByRole('heading', { name: 'Страница не найдена' })).toBeVisible();
  await expect(page.getByText('Доступ: обращение Монолита')).toHaveCount(0);
});

test('Инженер не попадает в администрирование', async ({ page }) => {
  await loginAs(page, STAFF.engineer);
  const response = await page.request.get('/api/v1/staff/');
  expect(response.status()).toBe(403);

  await page.goto('/admin');
  await expect(page.getByRole('alert')).toHaveText(
    'Раздел «Администрирование» недоступен для роли «инженер».',
  );
  await expect(page.getByRole('link', { name: 'Администрирование' })).toHaveCount(0);
});
