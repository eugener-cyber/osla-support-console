import { expect, test } from '@playwright/test';

import { loginAs, STAFF } from './support/login';

// Сценарий 4 (#141): руководитель заводит заявку → по ИНН она уходит АМ, у которого компания с
// тем же ИНН (Ольга, «СК Монолит») → АМ записывает первый контакт и связывает заявку с компанией.
// Из компаний заглушки контрольную сумму проходит только ИНН «СК Монолит».

const ORGANIZATION = 'ООО «СК Монолит», новый объект';
const MONOLIT_INN = '7701000001';

test('заявка доходит до АМ по ИНН и связывается с компанией', async ({ browser }) => {
  const lead = await browser.newPage();
  await loginAs(lead, STAFF.lead);
  await lead.getByRole('link', { name: 'Заявки' }).click();
  await lead.getByRole('link', { name: 'Новая заявка' }).click();
  await lead.getByLabel('Организация').fill(ORGANIZATION);
  await lead.getByLabel('ИНН').fill(MONOLIT_INN);
  await lead.getByLabel('Контактное лицо').fill('Иван Сквозной');
  await lead.getByLabel('Телефон').fill('+7 900 000-00-00');
  await lead.getByRole('button', { name: 'Завести заявку' }).click();
  await expect(lead.getByRole('heading', { name: new RegExp(ORGANIZATION) })).toBeVisible();
  const card = new URL(lead.url()).pathname;
  const data = lead.getByRole('region', { name: 'Данные' });
  await expect(data).toContainText(STAFF.olga);
  await lead.close();

  const am = await browser.newPage();
  await loginAs(am, STAFF.olga);
  await am.goto(card);
  await am.getByLabel('О чём договорились').fill('Созвонились, нужен доступ для прораба');
  await am.getByRole('button', { name: 'Записать контакт' }).click();
  await expect(am.getByLabel('О чём договорились')).toHaveValue('');

  const company = am.getByRole('region', { name: 'Компания' });
  await company.getByRole('button', { name: 'Связать' }).click();
  await company.getByRole('button', { name: 'Подтвердить связь с «СК Монолит»' }).click();
  await expect(company).toContainText('Связана: СК Монолит');
  await expect(am.getByRole('region', { name: 'Данные' })).toContainText('Связана с компанией');
  await am.close();
});
