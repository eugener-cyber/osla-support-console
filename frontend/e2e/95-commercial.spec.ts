import { expect, test } from '@playwright/test';

import { loginAs, STAFF } from './support/login';
import { clientTicket, clientView } from './support/tickets';

// Сценарий 13 (#285): коммерческий вопрос клиента по умолчанию уходит коммерческому специалисту.

const SUBJECT = 'Сквозной: нужен счёт на продление';
const REPLY = 'Счёт отправили на почту организации.';

test('коммерческий вопрос доходит до специалиста, после решения доступ закрыт', async ({
  page,
  browser,
}) => {
  const created = await clientTicket('smirnova', 'monolit', SUBJECT, 'commercial');

  await loginAs(page, STAFF.commercial);
  await page.getByRole('link', { name: SUBJECT }).click();
  await expect(page).toHaveURL(`/tickets/${created.id}`);
  await expect(page.getByText(`Аккаунт-менеджер: ${STAFF.olga}`)).toBeVisible();
  await expect(page.getByRole('region', { name: 'Лента автора' })).toHaveCount(0);

  await page.getByLabel('Ответ пользователю').fill(REPLY);
  await page.getByRole('button', { name: 'Отправить ответ' }).click();
  await expect(page.getByRole('region', { name: 'Переписка' })).toContainText(REPLY);

  // Аккаунт-менеджер компании видит обращение, хотя исполнитель — не он.
  const olga = await browser.newPage();
  await loginAs(olga, STAFF.olga);
  await olga.goto(`/tickets/${created.id}`);
  await expect(olga.getByRole('heading', { level: 1 })).toContainText(SUBJECT);
  await olga.close();

  await page.getByLabel('Статус').selectOption({ label: 'Решено' });
  await page.getByLabel('Причина закрытия').selectOption('Дана инструкция');
  await page.getByRole('button', { name: 'Сохранить', exact: true }).click();
  await expect(page.getByText('Обращение решено, доступ к нему закончился')).toBeVisible();
  await page.getByRole('link', { name: '← Обращения' }).click();
  await expect(page.getByRole('link', { name: SUBJECT })).toHaveCount(0);

  const seen = await clientView('smirnova', 'monolit', created.id);
  expect(seen.messages.filter((m) => !m.mine).map((m) => m.text)).toContain(REPLY);
});
