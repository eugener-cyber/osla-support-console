import { type Browser, expect, test } from '@playwright/test';

import { loginAs, STAFF } from './support/login';
import { clientTicket, clientView } from './support/tickets';

// Сценарий 13 (#285, П3б): коммерческий вопрос клиента уходит коммерческому специалисту. Правило
// «Коммерческий вопрос → Коммерческая» сценарий включает сам и возвращает прежнее в afterAll.

const SUBJECT = 'Сквозной: нужен счёт на продление';
const REPLY = 'Счёт отправили на почту организации.';

let before = 'owner';

/** Выбрать очередь коммерческих вопросов от имени руководителя; вернуть прежнюю. */
async function route(browser: Browser, queue: string): Promise<string> {
  const lead = await browser.newPage();
  await loginAs(lead, STAFF.lead);
  await lead.getByRole('link', { name: 'Администрирование' }).click();
  const section = lead.getByRole('region', { name: 'Очереди обращений' });
  const field = section.getByLabel('Очередь: Коммерческий вопрос');
  const previous = await field.inputValue();
  if (previous !== queue) {
    await field.selectOption(queue);
    await section.getByRole('button', { name: 'Сохранить' }).click();
    await expect(section.getByRole('status')).toHaveText('Сохранено.');
  }
  await lead.close();
  return previous;
}

test.beforeAll(async ({ browser }) => {
  before = await route(browser, 'commercial');
});

test.afterAll(async ({ browser }) => {
  await route(browser, before);
});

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
