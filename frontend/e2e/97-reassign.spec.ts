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

// #326. Сотрудник свой и в конце остаётся заблокированным: второй работающий инженер изменил бы
// распределение обращений в сценарии 98.
const LEAVER = 'Семёнов Семён';

test('обращения заблокированного сотрудника находят отбором и передают группой', async ({
  page,
  browser,
}) => {
  const subjects = ['Сквозной: первое от ушедшего', 'Сквозной: второе от ушедшего'];
  const created = [
    await clientTicket('smirnova', 'monolit', subjects[0] ?? ''),
    await clientTicket('smirnova', 'monolit', subjects[1] ?? ''),
  ];

  const admin = await browser.newPage();
  await loginAs(admin, STAFF.admin);
  await admin.goto('/admin');
  const form = admin.getByRole('form', { name: 'Новый сотрудник' });
  await form.getByLabel('ФИО').fill(LEAVER);
  await form.getByLabel('Логин Яндекс 360').fill('semenov@osla-stand.example');
  await form.getByLabel('Роль').selectOption({ label: 'инженер' });
  await form.getByRole('button', { name: 'Завести' }).click();
  const person = admin.getByRole('row', { name: LEAVER });
  await expect(person).toBeVisible();

  await loginAs(page, STAFF.lead);
  for (const ticket of created) {
    await page.goto(`/tickets/${ticket.id}`);
    await page.getByLabel('Новый исполнитель').selectOption({ label: `${LEAVER} (инженер)` });
    await page.getByRole('button', { name: 'Назначить' }).click();
    await expect(page.getByText(`Исполнитель: ${LEAVER}`, { exact: true })).toBeVisible();
  }

  await person.getByRole('button', { name: 'Заблокировать' }).click();
  await person.getByRole('button', { name: 'Нажмите ещё раз, чтобы заблокировать' }).click();
  await expect(person.getByRole('button', { name: 'Разблокировать' })).toBeVisible();
  await admin.close();

  await page.goto('/tickets');
  const filter = page.getByRole('combobox', { name: /^Исполнитель/ });
  await filter.selectOption({ label: `${LEAVER} (не работает с обращениями)` });
  for (const subject of subjects) {
    await expect(page.getByRole('link', { name: subject })).toBeVisible();
  }
  await page.getByLabel(/^Выбрать все на странице/).check();
  await page
    .getByRole('combobox', { name: 'Действие' })
    .selectOption({ label: 'Назначить исполнителя' });
  const next = page.getByLabel('Новый исполнитель');
  await expect(next).toContainText(STAFF.engineer);
  await expect(next).not.toContainText(LEAVER);
  await next.selectOption({ label: `${STAFF.engineer} (инженер)` });
  await page.getByRole('button', { name: /^Применить к/ }).click();
  await page.getByRole('button', { name: 'Да, применить' }).click();
  await expect(page.getByText('Сделано: 2. Не удалось: 0.')).toBeVisible();
  await expect(filter.locator('option:checked')).toHaveText('Сотрудник без открытых обращений');

  // Кто ведёт обращение, аккаунт-менеджер видит в карточке; сменить исполнителя не может.
  const manager = await browser.newPage();
  await loginAs(manager, STAFF.olga);
  await manager.goto(`/tickets/${created[0]?.id ?? ''}`);
  await expect(manager.getByText(`Исполнитель: ${STAFF.engineer}`, { exact: true })).toBeVisible();
  await expect(manager.getByLabel('Новый исполнитель')).toHaveCount(0);
  await manager.close();
});
