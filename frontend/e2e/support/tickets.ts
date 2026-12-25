import { expect } from '@playwright/test';

import { clientApi } from './stand';

export interface ClientTicket {
  id: string;
  number: number;
  status: string;
  messages: { mine: boolean; text: string }[];
}

/**
 * Клиент заглушки пишет в поддержку через API клиента, как приложение OSLA. По умолчанию — консультация:
 * её получает аккаунт-менеджер компании, на нём построены сценарии; техническое ушло бы инженеру.
 */
export async function clientTicket(
  user: string,
  company: string,
  subject: string,
  type: 'consultation' | 'commercial' = 'consultation',
): Promise<ClientTicket> {
  const api = await clientApi(user, company);
  const response = await api.post('tickets/', {
    data: { subject, type, text: 'Не открывается файл чертежа' },
  });
  expect(response.status()).toBe(201);
  const ticket = (await response.json()) as ClientTicket;
  await api.dispose();
  return ticket;
}

/** Обращение глазами клиента. */
export async function clientView(user: string, company: string, id: string): Promise<ClientTicket> {
  const api = await clientApi(user, company);
  const response = await api.get(`tickets/${id}/`);
  expect(response.status()).toBe(200);
  const ticket = (await response.json()) as ClientTicket;
  await api.dispose();
  return ticket;
}

/** Чужое обращение глазами клиента: его нет — 404 (допускаем и 403), и данных в ответе нет. */
export async function clientCannotSee(user: string, company: string, id: string): Promise<void> {
  const api = await clientApi(user, company);
  const response = await api.get(`tickets/${id}/`);
  expect([403, 404]).toContain(response.status());
  expect(await response.text()).not.toContain(id);
  await api.dispose();
}
