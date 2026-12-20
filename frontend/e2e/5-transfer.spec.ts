import { expect, test } from '@playwright/test';

import { loginAs, STAFF } from './support/login';
import { clientTicket } from './support/tickets';

// Сценарий 5 (#141): руководитель передаёт «Новую компанию» Ольги Олегу → открытое обращение
// переходит к Олегу. «СК Монолит» из сценариев 2–3 не трогаем.

const SUBJECT = 'Сквозной: обращение Новой компании';

test('передача компании переводит открытые обращения новому АМ', async ({ browser }) => {
  const created = await clientTicket('novikov', 'new', SUBJECT);

  const lead = await browser.newPage();
  await loginAs(lead, STAFF.lead);
  await lead.getByRole('link', { name: 'Администрирование' }).click();
  const row = lead
    .getByRole('region', { name: 'Закрепления' })
    .getByRole('row', { name: /Новая компания/ });
  await expect(row).toContainText(STAFF.olga);
  await row.getByLabel('Передать').selectOption({ label: STAFF.oleg });
  await row.getByRole('button', { name: 'Передать' }).click();
  await row
    .getByRole('button', { name: 'Нажмите ещё раз: открытые обращения перейдут новому' })
    .click();
  await expect(lead.getByRole('status')).toHaveText('Передано. Обращений перешло: 1');
  await expect(
    lead.getByRole('region', { name: 'Закрепления' }).getByRole('row', { name: /Новая компания/ }),
  ).toContainText(STAFF.oleg);
  await lead.close();

  const oleg = await browser.newPage();
  await loginAs(oleg, STAFF.oleg);
  await oleg.goto(`/tickets/${created.id}`);
  await expect(oleg.getByRole('heading', { level: 1 })).toContainText(SUBJECT);
  await oleg.close();

  const olga = await browser.newPage();
  await loginAs(olga, STAFF.olga);
  const response = await olga.request.get(`/api/v1/tickets/${created.id}/`);
  expect(response.status()).toBe(404);
  await olga.close();
});
