import { expect, test } from '@playwright/test';

import { loginAs, STAFF } from './support/login';

// Сценарий 13 (#261): продажи (CRM). Пока модуль выключен, менеджер продаж попадает в базу
// знаний; администратор включает модуль; руководитель заводит сделку на менеджера; менеджер
// ведёт задачу и закрывает сделку отказом. Остальные роли раздела «Продажи» не видят.
// CRM после сценария остаётся включённым: сценарий последний.

const STAMP = String(Date.now());
const DEAL = `Сквозной: сделка ${STAMP}`;
const TASK = `Позвонить клиенту ${STAMP}`;
const LOSS = `Выбрали другой сервис (${STAMP})`;

test('CRM: включение, сделка, задача, отказ', async ({ browser }) => {
  const sales = await browser.newPage();
  await loginAs(sales, STAFF.sales);
  await expect(sales).toHaveURL('/kb');
  await expect(sales.getByRole('link', { name: 'Продажи', exact: true })).toHaveCount(0);

  const admin = await browser.newPage();
  await loginAs(admin, STAFF.admin);
  const module = admin.getByRole('region', { name: 'Модули' });
  const crm = module.getByRole('checkbox', { name: 'Продажи (CRM)' });
  await expect(crm).not.toBeChecked();
  await crm.click();
  await expect(crm).toBeChecked();
  await expect(module).toContainText(`Включил ${STAFF.admin}`);
  await admin.close();

  const lead = await browser.newPage();
  await loginAs(lead, STAFF.lead);
  await lead.getByRole('link', { name: 'Продажи', exact: true }).click();
  await lead.getByRole('link', { name: 'Новая сделка' }).click();
  await lead.getByLabel('Название').fill(DEAL);
  await lead.getByLabel('Ответственный').selectOption({ label: STAFF.sales });
  await lead.getByRole('button', { name: 'Завести сделку' }).click();
  await expect(lead.getByRole('heading', { level: 1 })).toContainText(DEAL);
  await expect(lead.getByRole('definition').filter({ hasText: STAFF.sales })).toBeVisible();
  await lead.close();

  // Менеджер продаж: сессия началась до включения — перечитываем, чтобы появилось меню.
  await sales.goto('/');
  await sales.getByRole('link', { name: 'Продажи', exact: true }).click();
  await expect(sales).toHaveURL(/\/sales/);
  await sales.getByRole('button', { name: 'Мои сделки' }).click();
  await sales.getByRole('link', { name: DEAL }).click();
  await expect(sales.getByRole('heading', { level: 1 })).toContainText(DEAL);

  await expect(sales.getByRole('heading', { name: 'Задачи (0)' })).toBeVisible();
  const task = sales.getByRole('form', { name: 'Новая задача' });
  await task.getByRole('textbox', { name: 'Задача' }).fill(TASK);
  await task.getByRole('button', { name: 'Добавить' }).click();
  await expect(sales.getByRole('heading', { name: 'Задачи (1)' })).toBeVisible();
  await sales.getByRole('checkbox', { name: TASK }).click();
  await expect(sales.getByRole('heading', { name: 'Задачи (0)' })).toBeVisible();
  await expect(sales.getByRole('checkbox', { name: TASK })).toBeChecked();

  const lose = sales.getByRole('form', { name: 'Отказ' });
  await lose.getByLabel('Причина').selectOption({ label: 'Сроки' });
  await lose.getByLabel('Пояснение').fill(LOSS);
  await lose.getByRole('button', { name: 'Закрыть сделку' }).click();
  await expect(sales.getByText('Сделка закрыта, действий нет.')).toBeVisible();
  await expect(sales.getByText(LOSS).first()).toBeVisible();
  await sales.close();

  for (const account of [STAFF.olga, STAFF.engineer, STAFF.auditor, STAFF.admin]) {
    const page = await browser.newPage();
    await loginAs(page, account);
    await expect(page.getByRole('navigation', { name: 'Разделы SupDesk' })).toBeVisible();
    await expect(page.getByRole('link', { name: 'Продажи', exact: true })).toHaveCount(0);
    await page.close();
  }
});
