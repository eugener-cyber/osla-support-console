import type { BaseQueryApi } from '@reduxjs/toolkit/query';

import { serverQuery } from './serverQuery';

const API = {
  signal: new AbortController().signal,
  abort: () => undefined,
  dispatch: () => undefined,
  getState: () => ({}),
  extra: undefined,
  endpoint: 'test',
  type: 'mutation',
} as unknown as BaseQueryApi;

async function messageFor(status: number, body: unknown): Promise<unknown> {
  vi.stubGlobal(
    'fetch',
    vi.fn(async () =>
      Promise.resolve(
        new Response(JSON.stringify(body), {
          status,
          headers: { 'Content-Type': 'application/json' },
        }),
      ),
    ),
  );
  const result = await serverQuery('applications/', API, {});
  return result.error;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('текст ошибки сервера', () => {
  it('400 с ошибкой поля — её текст', async () => {
    expect(await messageFor(400, { inn: ['Неверный ИНН'] })).toEqual({
      status: 400,
      message: 'Неверный ИНН',
    });
  });

  it('detail важнее ошибок полей', async () => {
    expect(await messageFor(400, { detail: 'Заявка уже закрыта', inn: ['x'] })).toEqual({
      status: 400,
      message: 'Заявка уже закрыта',
    });
  });

  it.each([[{ x: { y: 1 } }], [{}], [{ inn: [] }], [{ inn: [1] }]])(
    '400 без списка строк (%j) — общее сообщение',
    async (body) => {
      expect(await messageFor(400, body)).toEqual({
        status: 400,
        message: 'Ошибка сервера (400)',
      });
    },
  );

  it('ошибки полей читаются только у 400', async () => {
    expect(await messageFor(409, { inn: ['x'] })).toEqual({
      status: 409,
      message: 'Ошибка сервера (409)',
    });
  });
});
