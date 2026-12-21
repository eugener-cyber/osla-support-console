import { afterEach, describe, expect, it } from 'vitest';

import { HOME, homeFor, roleLabel, sectionsFor } from './access';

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

  it('менеджер продаж начинает с «Продаж», а при выключенном модуле — с базы знаний (#193)', () => {
    expect(homeFor('sales', { crm: true })?.to).toBe('/sales');
    expect(homeFor('sales', { crm: false })?.to).toBe('/kb');
    expect(homeFor('sales')?.to).toBe('/kb');
  });

  it('руководителю «Продажи» в меню — только при включённом модуле', () => {
    expect(sectionsFor('lead').map((s) => s.key)).not.toContain('sales');
    expect(sectionsFor('lead', { crm: true }).map((s) => s.key)).toContain('sales');
    expect(sectionsFor('sales', { crm: true }).map((s) => s.key)).toEqual(['sales', 'kb']);
    expect(sectionsFor('operator', { crm: true }).map((s) => s.key)).not.toContain('sales');
  });

  it('стартовый раздел, недоступный роли, не открывается: ведём в первый доступный', () => {
    HOME.auditor = 'tickets';
    expect(homeFor('auditor')?.to).toBe('/admin');
  });
});

it('роль менеджера продаж названа по-русски', () => {
  expect(roleLabel('sales')).toBe('менеджер продаж');
});
