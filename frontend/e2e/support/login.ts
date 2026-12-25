import { expect, type Page } from '@playwright/test';

/** Сотрудники стенда — имена аккаунтов на странице заглушки «войти как…» (docs/stand.md). */
export const STAFF = {
  lead: 'Руководитель Лидия',
  olga: 'Оператор Ольга',
  oleg: 'Оператор Олег',
  engineer: 'Инженер Игорь',
  auditor: 'Аудитор Алла',
  admin: 'Администратор Артём',
  sales: 'Менеджер продаж Мария',
  commercial: 'Коммерческий специалист Кира',
} as const;

/** Пройти вход так же, как человек: кнопка консоли, затем аккаунт на странице заглушки Яндекса. */
export async function loginAs(page: Page, account: string): Promise<void> {
  await page.goto('/login');
  await page.getByRole('link', { name: 'Войти через Яндекс' }).click();
  await expect(page.getByRole('heading', { name: /войти как/ })).toBeVisible();
  await page.getByRole('link', { name: account, exact: true }).click();
}
