import { expect, test } from '@playwright/test';

import { loginAs, STAFF } from './support/login';
import { uid } from './support/stand';

// Сценарий 12 (#261): эскалация на L3. Ольга эскалирует «Монолит» на Игоря — он видит компанию;
// руководитель продлевает срок и закрывает эскалацию — компания у Игоря снова пропадает.
// Нужен стенд после сброса: других открытых эскалаций у «Монолита» нет.

const MONOLIT = uid('company:monolit'); // закреплена за Ольгой
const DAY = 24 * 60 * 60 * 1000;
const MOSCOW_OFFSET = 3 * 60 * 60 * 1000;

interface EscalationRow {
  engineer: { fullName: string };
  dueAt: string;
  closedAt: string | null;
}

test('эскалация: Игорь видит компанию, срок продлён, закрыта', async ({ browser }) => {
  const engineer = await browser.newPage();
  await loginAs(engineer, STAFF.engineer);
  const company = `/api/v1/companies/${MONOLIT}/`;
  expect((await engineer.request.get(company)).status()).toBe(404);

  const olga = await browser.newPage();
  await loginAs(olga, STAFF.olga);
  await olga.goto(`/companies/${MONOLIT}`);
  const open = olga.getByRole('form', { name: 'Эскалировать' });
  await open.getByLabel('Инженер').selectOption({ label: STAFF.engineer });
  await open.getByRole('button', { name: 'Эскалировать' }).click();
  await expect(olga.getByText(new RegExp(`${STAFF.engineer} — открыта`))).toBeVisible();
  await olga.close();
  expect((await engineer.request.get(company)).status()).toBe(200);

  const lead = await browser.newPage();
  await loginAs(lead, STAFF.lead);
  await lead.goto(`/companies/${MONOLIT}`);
  const item = lead.getByRole('listitem').filter({ hasText: `${STAFF.engineer} — открыта` });
  // Срок датой по Москве через 5 суток: поле datetime-local в формате «2026-12-28T10:30».
  const due = new Date(Date.now() + 5 * DAY + MOSCOW_OFFSET).toISOString().slice(0, 16);
  await item.getByLabel('Новый срок').fill(due);
  await item.getByRole('button', { name: 'Продлить' }).click();
  await expect
    .poll(async () => {
      const rows = (await (
        await lead.request.get(`/api/v1/companies/${MONOLIT}/escalations/`)
      ).json()) as EscalationRow[];
      const mine = rows.find(
        (row) => row.engineer.fullName === STAFF.engineer && row.closedAt === null,
      );
      return mine === undefined ? 0 : Date.parse(mine.dueAt) - Date.now();
    })
    .toBeGreaterThan(4 * DAY);

  await item.getByRole('button', { name: 'Закрыть' }).click();
  await expect(lead.getByText(new RegExp(`${STAFF.engineer} — закрыта`))).toBeVisible();
  await expect(lead.getByRole('button', { name: 'Продлить' })).toHaveCount(0);
  await lead.close();

  expect((await engineer.request.get(company)).status()).toBe(404);
  await engineer.close();
});
