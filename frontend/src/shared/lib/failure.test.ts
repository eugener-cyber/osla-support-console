import { describe, expect, it } from 'vitest';

import { failure } from './failure';

describe('failure', () => {
  const fallback = 'Не удалось сохранить.';

  it('на 400, 403 и 409 с текстом — текст сервера', () => {
    expect(failure({ status: 409, message: 'Уже эскалирована' }, fallback)).toBe(
      'Уже эскалирована',
    );
    expect(failure({ status: 400, message: 'Нельзя перевести' }, fallback)).toBe(
      'Нельзя перевести',
    );
    expect(failure({ status: 403, message: 'Только руководитель' }, fallback)).toBe(
      'Только руководитель',
    );
  });

  it('без текста, на другой код или без ответа — запасной текст', () => {
    expect(failure({ status: 400 }, fallback)).toBe(fallback);
    expect(failure({ status: 403, message: '' }, fallback)).toBe(fallback);
    expect(failure({ status: 500, message: 'сбой' }, fallback)).toBe(fallback);
    expect(failure(undefined, fallback)).toBe(fallback);
  });
});
