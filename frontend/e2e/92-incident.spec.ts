import { expect, test } from '@playwright/test';

import { loginAs, STAFF } from './support/login';
import { clientTicket, clientView } from './support/tickets';

// Сценарий 11 (#261): инцидент SEV. Руководитель объявляет инцидент с шаблоном ответа; оператор
// видит баннер, привязывает обращение своей компании и отвечает шаблоном; руководитель пишет о
// ходе работ, переводит в «Восстановлено, проверяем» и закрывает; баннер у оператора исчезает.
// Нужен стенд после сброса: баннер показывает только самый тяжёлый активный инцидент.

const STAMP = String(Date.now());
const TITLE = `Сквозной: сбой загрузки файлов ${STAMP}`;
const NOTICE = `Идёт сбой загрузки файлов, чиним (${STAMP}).`;
const TEMPLATE = `Мы знаем о сбое загрузки файлов и уже чиним его (${STAMP}).`;
const PROGRESS = `Причина найдена, готовим исправление (${STAMP}).`;
const RESULT = `Загрузка файлов восстановлена (${STAMP}).`;
const SUBJECT = `Сквозной: не грузится файл ${STAMP}`;

// Баннер опрашивается раз в 60 с (Layout.tsx): ждём чуть дольше периода опроса.
const POLL_MS = 60_000;

test('инцидент: баннер, привязка обращения, шаблон, ход работ, закрытие', async ({ browser }) => {
  test.setTimeout(POLL_MS * 3);
  const created = await clientTicket('smirnova', 'monolit', SUBJECT);

  const lead = await browser.newPage();
  await loginAs(lead, STAFF.lead);
  await lead.getByRole('link', { name: 'Инциденты', exact: true }).click();
  await lead.getByRole('button', { name: 'Объявить', exact: true }).click();
  const form = lead.getByRole('form', { name: 'Новый инцидент' });
  await form.getByLabel('Заголовок').fill(TITLE);
  await form.getByLabel('Плашка в продукте').fill(NOTICE);
  await form.getByLabel('Шаблон ответа для операторов').fill(TEMPLATE);
  await form.getByRole('button', { name: 'Объявить инцидент' }).click();
  await expect(lead.getByRole('heading', { level: 1 })).toContainText(TITLE);

  // Оператор: баннер, привязка обращения, шаблон в ответ.
  const olga = await browser.newPage();
  await loginAs(olga, STAFF.olga);
  const banner = olga.getByRole('status').filter({ hasText: TITLE });
  await expect(banner).toContainText('Идёт инцидент');
  await olga.getByRole('link', { name: 'Обращения', exact: true }).click();
  await olga.getByRole('link', { name: SUBJECT }).click();
  await expect(olga).toHaveURL(`/tickets/${created.id}`);
  const panel = olga.getByRole('region', { name: 'Инцидент', exact: true });
  await panel
    .getByRole('list', { name: 'Активные инциденты' })
    .getByRole('listitem')
    .filter({ hasText: TITLE })
    .getByRole('button', { name: 'Привязать' })
    .click();
  await expect(panel.getByRole('link', { name: new RegExp(TITLE) })).toBeVisible();
  await expect(olga.getByRole('combobox', { name: /^Статус/ })).toHaveValue('waiting_staff');
  await panel.getByRole('button', { name: 'Вставить шаблон в ответ' }).click();
  await expect(olga.getByLabel('Ответ пользователю')).toHaveValue(TEMPLATE);
  await olga.getByRole('button', { name: 'Отправить ответ' }).click();
  await expect(olga.getByRole('region', { name: 'Переписка' })).toContainText(TEMPLATE);
  const replied = await clientView('smirnova', 'monolit', created.id);
  expect(replied.messages.filter((m) => !m.mine).map((m) => m.text)).toContain(TEMPLATE);

  // Руководитель: ход работ с подтверждением.
  // Страница руководителя открыта до привязки: перечитываем, чтобы увидеть обращение.
  await lead.reload();
  await expect(lead.getByRole('row').filter({ hasText: SUBJECT })).toBeVisible();
  const progress = lead.getByRole('form', { name: 'Сообщить о ходе работ' });
  await progress.getByLabel('Текст сообщения').fill(PROGRESS);
  await progress.getByRole('button', { name: 'Отправить сообщение' }).click();
  await progress.getByRole('button', { name: 'Подтвердить отправку' }).click();
  await expect(progress.getByText(/Сообщение ушло в 1 обращ\./)).toBeVisible();
  const informed = await clientView('smirnova', 'monolit', created.id);
  expect(informed.messages.filter((m) => !m.mine).map((m) => m.text)).toContain(PROGRESS);

  // «Наблюдение» и закрытие с итогом.
  const status = lead.getByRole('form', { name: 'Статус инцидента' });
  await status.getByLabel('Перевести в').selectOption({ label: 'Восстановлено, проверяем' });
  await status.getByRole('button', { name: 'Сменить статус' }).click();
  const close = lead.getByRole('form', { name: 'Закрыть инцидент' });
  await close.getByLabel('Итоговый текст').fill(RESULT);
  await close.getByLabel('Восстановление проверено').check();
  await close.getByRole('button', { name: 'Закрыть инцидент' }).click();
  await close.getByRole('button', { name: 'Подтвердить закрытие' }).click();
  await expect(lead.getByRole('list', { name: 'Лента инцидента' })).toContainText(RESULT);
  await expect(lead.getByRole('row').filter({ hasText: SUBJECT })).toContainText('Решено');
  await lead.close();

  const resolved = await clientView('smirnova', 'monolit', created.id);
  expect(resolved.status).toBe('resolved');
  expect(resolved.messages.filter((m) => !m.mine).map((m) => m.text)).toContain(RESULT);

  // Баннер у оператора пропадает после очередного опроса.
  await expect(banner).toBeHidden({ timeout: POLL_MS + 15_000 });
  await olga.close();
});
