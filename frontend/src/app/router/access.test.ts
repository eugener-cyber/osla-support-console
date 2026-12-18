import { afterEach, describe, expect, it } from 'vitest';

import { HOME, homeFor } from './access';

describe('стартовый раздел роли', () => {
  afterEach(() => {
    delete HOME.auditor;
  });

  it('инженер начинает с обращений, остальные — с первого раздела меню', () => {
    expect(homeFor('engineer')?.to).toBe('/tickets');
    expect(homeFor('operator')?.to).toBe('/portfolio');
    expect(homeFor('lead')?.to).toBe('/portfolio');
    expect(homeFor('admin')?.to).toBe('/admin');
  });

  it('стартовый раздел, недоступный роли, не открывается: ведём в первый доступный', () => {
    HOME.auditor = 'tickets';
    expect(homeFor('auditor')?.to).toBe('/admin');
  });
});
