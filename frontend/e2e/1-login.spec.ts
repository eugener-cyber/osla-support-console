import { expect, test } from '@playwright/test';

import { loginAs, STAFF } from './support/login';

// Сценарий 1 (#141): каждая роль попадает в свой стартовый раздел, отказы объяснены на /login.

const HOME = [
  { account: STAFF.lead, path: '/portfolio', role: 'руководитель' },
  { account: STAFF.olga, path: '/portfolio', role: 'аккаунт-менеджер' },
  { account: STAFF.engineer, path: '/tickets', role: 'инженер' },
  { account: STAFF.auditor, path: '/admin', role: 'аудитор' },
  { account: STAFF.admin, path: '/admin', role: 'администратор' },
];

for (const { account, path, role } of HOME) {
  test(`${account} входит и попадает в ${path}`, async ({ page }) => {
    await loginAs(page, account);
    await expect(page).toHaveURL(path);
    // Шапка: «Имя, роль». Имя само по себе может встретиться и в данных раздела (журнал аудитора).
    await expect(page.getByText(`${account}, ${role}`, { exact: true })).toBeVisible();
  });
}

const DENIED = [
  {
    account: 'Без Второго Фактора',
    reason: 'no_2fa',
    text: 'Включите двухфакторную защиту',
  },
  { account: 'Уволенный Фёдор', reason: 'blocked_in_360', text: 'аккаунт Яндекса заблокирован' },
  { account: 'Заблокированный Борис', reason: 'blocked', text: 'Доступ к консоли заблокирован' },
  { account: 'Личный Аккаунт', reason: 'not_in_org', text: 'не из организации OSLA' },
  { account: 'Посторонний Павел', reason: 'not_staff', text: 'не заведён в консоли' },
];

for (const { account, reason, text } of DENIED) {
  test(`${account}: отказ ${reason}`, async ({ page }) => {
    await loginAs(page, account);
    await expect(page).toHaveURL(`/login?error=${reason}`);
    await expect(page.getByRole('alert')).toContainText(text);
  });
}
