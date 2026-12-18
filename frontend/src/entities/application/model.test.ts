import { describe, expect, it } from 'vitest';

import { validInn } from './model';

describe('проверка ИНН — как на сервере', () => {
  it.each(['7707083893', '0274062111', '500100732259', '001234567887', ' 7707 083893 '])(
    '%s — верный',
    (inn) => {
      expect(validInn(inn)).toBe(true);
    },
  );

  it.each(['7707083894', '500100732269', '500100732258', '77070838', '770708389a', ''])(
    '%s — неверный',
    (inn) => {
      expect(validInn(inn)).toBe(false);
    },
  );
});
