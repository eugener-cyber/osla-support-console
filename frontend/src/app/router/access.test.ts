import { afterEach, describe, expect, it } from 'vitest';

import {
  HOME,
  homeFor,
  managesTicketsInBulk,
  roleLabel,
  sectionsFor,
  seesCompanies,
} from './access';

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

it('коммерческий специалист: обращения, макросы и база знаний, без карточек и групповых действий (#285)', () => {
  expect(homeFor('commercial')?.to).toBe('/tickets');
  expect(sectionsFor('commercial', { crm: true }).map((s) => s.key)).toEqual([
    'tickets',
    'macros',
    'kb',
  ]);
  expect(roleLabel('commercial')).toBe('коммерческий специалист');
  expect([seesCompanies('commercial'), managesTicketsInBulk('commercial')]).toEqual([false, false]);
  expect([seesCompanies('operator'), managesTicketsInBulk('operator')]).toEqual([true, true]);
  expect(seesCompanies(undefined)).toBe(false);
});

it('роль менеджера продаж названа по-русски', () => {
  expect(roleLabel('sales')).toBe('менеджер продаж');
});
