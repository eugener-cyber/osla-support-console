import { expect, test } from '@playwright/test';

import { loginAs, STAFF } from './support/login';
import { clientCannotSee, clientTicket, clientView } from './support/tickets';

// Сценарий 10 (#261): раздел продукта и проблема. Администратор добавляет раздел; руководитель
// ставит его обращению, заводит из карточки проблему и привязывает обращение другой компании →
// «Ждём специалиста»; «Сообщить всем затронутым» решает оба, и каждый клиент видит ответ.
// Руководитель, а не оператор: обращения «Монолита» и «Севера» вместе видит только он.

const STAMP = String(Date.now());
const CODE = `e2e${STAMP}`;
const SECTION = `Раздел e2e ${STAMP}`;
const PROBLEM = `Сквозной: не грузится чертёж ${STAMP}`;
const MONOLIT_SUBJECT = `Сквозной: чертёж (монолит) ${STAMP}`;
const SEVER_SUBJECT = `Сквозной: чертёж (север) ${STAMP}`;
const REPLY = `Исправили загрузку чертежей (${STAMP}), откройте файл ещё раз.`;

test('проблема объединяет обращения двух компаний, ответ уходит обоим клиентам', async ({
  browser,
}) => {
  const admin = await browser.newPage();
  await loginAs(admin, STAFF.admin);
  await admin.getByRole('link', { name: 'Администрирование' }).click();
  const sections = admin.getByRole('region', { name: 'Разделы продукта' });
  await sections.getByLabel('Код нового раздела').fill(CODE);
  await sections.getByLabel('Название нового раздела').fill(SECTION);
  await sections.getByRole('button', { name: 'Добавить' }).click();
  await expect(sections.getByRole('form', { name: `Раздел ${SECTION}` })).toBeVisible();
  await admin.close();

  const monolit = await clientTicket('smirnova', 'monolit', MONOLIT_SUBJECT);
  const sever = await clientTicket('orlov', 'sever', SEVER_SUBJECT);
  await clientCannotSee('orlov', 'sever', monolit.id);
  await clientCannotSee('smirnova', 'monolit', sever.id);

  const lead = await browser.newPage();
  await loginAs(lead, STAFF.lead);

  // Первое обращение: раздел и новая проблема из карточки.
  await lead.getByRole('link', { name: 'Обращения', exact: true }).click();
  await lead.getByRole('link', { name: MONOLIT_SUBJECT }).click();
  await expect(lead).toHaveURL(`/tickets/${monolit.id}`);
  await lead.getByLabel('Раздел продукта').selectOption({ label: SECTION });
  await lead.getByRole('button', { name: 'Сохранить раздел' }).click();
  await expect(lead.getByRole('button', { name: 'Сохранить раздел' })).toBeDisabled();

  const panel = lead.getByRole('region', { name: 'Проблема продукта', exact: true });
  await panel.getByRole('button', { name: 'Новая проблема' }).click();
  await panel.getByLabel('Заголовок').fill(PROBLEM);
  await panel.getByLabel('Раздел продукта').selectOption({ label: SECTION });
  await panel.getByRole('button', { name: 'Завести проблему' }).click();
  const problemLink = panel.getByRole('link', { name: new RegExp(`P-\\d+ · ${PROBLEM}`) });
  await expect(problemLink).toBeVisible();
  await expect(lead.getByRole('combobox', { name: /^Статус/ })).toHaveValue('waiting_staff');

  // Второе обращение, другая компания: привязка найденной проблемы.
  await lead.getByRole('link', { name: 'Обращения', exact: true }).click();
  await lead.getByRole('link', { name: SEVER_SUBJECT }).click();
  await expect(lead).toHaveURL(`/tickets/${sever.id}`);
  const second = lead.getByRole('region', { name: 'Проблема продукта', exact: true });
  await second.getByLabel('Найти проблему').fill(PROBLEM);
  await second
    .getByRole('list', { name: 'Найденные проблемы' })
    .getByRole('listitem')
    .filter({ hasText: PROBLEM })
    .getByRole('button', { name: 'Привязать' })
    .click();
  await expect(second.getByRole('link', { name: new RegExp(PROBLEM) })).toBeVisible();
  await expect(lead.getByRole('combobox', { name: /^Статус/ })).toHaveValue('waiting_staff');

  // Карточка проблемы: оба обращения, исправлена → ответ всем затронутым с подтверждением.
  await second.getByRole('link', { name: new RegExp(PROBLEM) }).click();
  await expect(lead.getByRole('heading', { level: 1 })).toContainText(PROBLEM);
  await expect(lead.getByText(new RegExp(`${SECTION} · задача разработки`))).toBeVisible();
  for (const subject of [MONOLIT_SUBJECT, SEVER_SUBJECT]) {
    await expect(lead.getByRole('row').filter({ hasText: subject })).toContainText(
      'Ждём специалиста',
    );
  }
  await lead.getByLabel('Перевести в').selectOption({ label: 'Исправлена' });
  await lead.getByRole('button', { name: 'Сменить статус' }).click();
  await lead.getByLabel('Текст ответа').fill(REPLY);
  await lead.getByRole('button', { name: 'Отправить ответ' }).click();
  await lead
    .getByRole('group', { name: 'Подтверждение' })
    .getByRole('button', {
      name: 'Подтвердить отправку',
    })
    .click();
  await expect(lead.getByText(/Ответ ушёл в 2 обращ\./)).toBeVisible();
  for (const subject of [MONOLIT_SUBJECT, SEVER_SUBJECT]) {
    await expect(lead.getByRole('row').filter({ hasText: subject })).toContainText('Решено');
  }
  await lead.close();

  for (const [user, company, ticket] of [
    ['smirnova', 'monolit', monolit],
    ['orlov', 'sever', sever],
  ] as const) {
    const seen = await clientView(user, company, ticket.id);
    expect(seen.status).toBe('resolved');
    expect(seen.messages.filter((m) => !m.mine).map((m) => m.text)).toContain(REPLY);
  }
});
