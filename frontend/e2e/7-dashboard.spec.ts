import { expect, test } from '@playwright/test';

import { loginAs, STAFF } from './support/login';

// Сценарий 7 (#141): дашборд руководителя открывается, в очереди внимания есть пункты (на данных
// стенда — просроченное обращение и застрявшие компании, docs/stand.md).

test('дашборд службы с непустой очередью внимания', async ({ page }) => {
  await loginAs(page, STAFF.lead);
  await page.getByRole('link', { name: 'Дашборд' }).click();
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Дашборд службы');
  const attention = page.getByRole('region', { name: 'Очередь внимания' });
  await expect(attention.getByRole('listitem').first()).toBeVisible();
  await expect(page.getByRole('region', { name: 'Аккаунт-менеджеры' })).toContainText(STAFF.olga);
});
