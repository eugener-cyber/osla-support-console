import { expect, test } from '@playwright/test';

import { loginAs, STAFF } from './support/login';
import { clientTicket, clientView } from './support/tickets';

// Сценарий 3 (#141): клиент пишет → обращение у закреплённого АМ → ответ и статус → клиент видит.

const SUBJECT = 'Сквозной: не открывается чертёж';
const REPLY = 'Проверили: файл повреждён, загрузите его ещё раз.';

test('обращение клиента доходит до АМ, и клиент видит ответ', async ({ page }) => {
  const created = await clientTicket('smirnova', 'monolit', SUBJECT);

  await loginAs(page, STAFF.olga);
  await page.getByRole('link', { name: 'Обращения' }).click();
  await page.getByRole('link', { name: SUBJECT }).click();
  await expect(page).toHaveURL(`/tickets/${created.id}`);

  await page.getByLabel('Ответ пользователю').fill(REPLY);
  await page.getByRole('button', { name: 'Отправить ответ' }).click();
  await expect(page.getByRole('region', { name: 'Переписка' })).toContainText(REPLY);

  await page.getByLabel('Статус').selectOption({ label: 'Ждёт пользователя' });
  await page.getByRole('button', { name: 'Сохранить', exact: true }).click();
  await expect(page.getByLabel('Статус')).toHaveValue('waiting_user');

  const seen = await clientView('smirnova', 'monolit', created.id);
  expect(seen.status).toBe('waiting_user');
  expect(seen.messages.filter((m) => !m.mine).map((m) => m.text)).toContain(REPLY);
});
