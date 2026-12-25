import { expect, test } from '@playwright/test';

import { loginAs, STAFF } from './support/login';
import { clientTicket } from './support/tickets';

// Сценарий 14 (#285, П4): смена типа передаёт обращение в другую очередь и обратно.

const SUBJECT = 'Сквозной: не сохраняется маршрут';
const NOTE = 'Ошибка при сохранении, а не вопрос о настройке';

test('консультация уходит инженеру и возвращается аккаунт-менеджеру', async ({ page, browser }) => {
  const created = await clientTicket('smirnova', 'monolit', SUBJECT);

  await loginAs(page, STAFF.olga);
  await page.goto(`/tickets/${created.id}`);
  await page.getByLabel('Тип').selectOption({ label: 'Технический вопрос' });
  await expect(page.getByText(/Обращение уйдёт: Техническая, исполнитель/)).toContainText(
    STAFF.engineer,
  );
  const send = page.getByRole('button', { name: 'Сохранить и передать' });
  await expect(send).toBeDisabled();
  await page.getByLabel('Почему передаёте').fill(NOTE);
  await send.click();
  // Компания закреплена за Ольгой: обращение она по-прежнему видит.
  await expect(page.getByRole('region', { name: 'История' })).toContainText(NOTE);

  const engineer = await browser.newPage();
  await loginAs(engineer, STAFF.engineer);
  await engineer.goto('/tickets?view=mine');
  await engineer.getByRole('link', { name: SUBJECT }).click();
  await expect(engineer.getByRole('region', { name: 'История' })).toContainText(
    `Исполнитель: ${STAFF.olga} → ${STAFF.engineer}`,
  );
  await engineer.getByLabel('Тип').selectOption({ label: 'Консультация' });
  await engineer.getByLabel('Почему передаёте').fill('Маршрут настроен неверно');
  await engineer.getByRole('button', { name: 'Сохранить и передать' }).click();
  await expect(engineer).toHaveURL('/tickets');
  await expect(engineer.getByText('Обращение передано: Аккаунт-менеджер компании')).toBeVisible();
  await engineer.goto(`/tickets/${created.id}`);
  await expect(engineer.getByText(/не найден/i).first()).toBeVisible();
  await engineer.close();
});
