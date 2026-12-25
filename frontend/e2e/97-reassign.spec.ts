import { expect, test } from '@playwright/test';

import { loginAs, STAFF } from './support/login';
import { clientTicket } from './support/tickets';

// Сценарий 15 (#285, П5): руководитель вручную меняет исполнителя, одиночно и группой.

const SUBJECT = 'Сквозной: нужен другой исполнитель';
const NOTE = 'Нужен разбор файла чертежа';

test('руководитель передаёт обращение инженеру, затем возвращает группой', async ({
  page,
  browser,
}) => {
  const created = await clientTicket('smirnova', 'monolit', SUBJECT);

  await loginAs(page, STAFF.lead);
  await page.goto(`/tickets/${created.id}`);
  await expect(page.getByText(`Исполнитель: ${STAFF.olga}`, { exact: true })).toBeVisible();
  const select = page.getByLabel('Новый исполнитель');
  // Компания закреплена за Ольгой: другого аккаунт-менеджера в списке нет.
  await expect(select).toContainText(STAFF.engineer);
  await expect(select).not.toContainText(STAFF.oleg);
  await select.selectOption({ label: `${STAFF.engineer} (инженер)` });
  await page.getByLabel('Заметка исполнителю').fill(NOTE);
  await page.getByRole('button', { name: 'Назначить' }).click();
  await expect(page.getByText(`Исполнитель: ${STAFF.engineer}`, { exact: true })).toBeVisible();

  const engineer = await browser.newPage();
  await loginAs(engineer, STAFF.engineer);
  await engineer.goto('/tickets?view=mine');
  await engineer.getByRole('link', { name: SUBJECT }).click();
  await expect(engineer.getByRole('region', { name: 'История' })).toContainText(NOTE);
  await expect(engineer.getByLabel('Новый исполнитель')).toHaveCount(0);
  await engineer.close();

  await page.goto('/tickets');
  await page.getByLabel(`Выбрать № ${String(created.number)}`, { exact: true }).check();
  await page
    .getByRole('combobox', { name: 'Действие' })
    .selectOption({ label: 'Назначить исполнителя' });
  await page
    .getByLabel('Новый исполнитель')
    .selectOption({ label: `${STAFF.olga} (аккаунт-менеджер)` });
  await page.getByRole('button', { name: /^Применить к/ }).click();
  await page.getByRole('button', { name: 'Да, применить' }).click();
  await expect(page.getByText('Сделано: 1. Не удалось: 0.')).toBeVisible();
  await expect(page.getByRole('row', { name: SUBJECT })).toContainText(STAFF.olga);
});
