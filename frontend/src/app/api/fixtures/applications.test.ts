import { describe, expect, it } from 'vitest';

import {
  closeApplication,
  createApplication,
  getAssignees,
  reassignApplication,
  resetApplications,
} from './applications';
import { ForbiddenError, ValidationError } from './errors';
import { setOperatorLevel } from './session';

beforeEach(() => {
  resetApplications();
});

afterEach(() => {
  setOperatorLevel('L2');
});

describe('имитация заявок — те же отказы, что у API', () => {
  it.each([
    [{ status: 'rejected' as const }, 'Причина'],
    [{ status: 'spam' as const, rejectReason: 'no_answer' as const }, 'Причина'],
    [{ status: 'duplicate' as const }, 'Для дубля'],
    [{ status: 'spam' as const, duplicateOf: 102 }, 'Для дубля'],
    [{ status: 'duplicate' as const, duplicateOf: 999 }, 'не найдена'],
  ])('закрытие %j — ошибка проверки', (close, text) => {
    expect(() => closeApplication({ id: 'a1', ...close })).toThrow(ValidationError);
    expect(() => closeApplication({ id: 'a1', ...close })).toThrow(text);
  });

  it('время поступления в будущем — ошибка проверки', () => {
    expect(() =>
      createApplication({
        channel: 'phone',
        receivedAt: '2099-01-01T07:00:00Z',
        organization: 'ООО «Ромашка»',
        inn: '7707083893',
        contactName: 'Иванова Анна',
        contactPhone: '+7 900 000-00-00',
        contactEmail: '',
        services: '',
      }),
    ).toThrow('в будущем');
  });

  it('основной не может быть закрытая заявка', () => {
    const copy = createApplication({
      channel: 'phone',
      organization: 'ООО «Северный мост»',
      inn: '7707083893',
      contactName: 'Иванова Анна',
      contactPhone: '+7 900 000-00-01',
      contactEmail: '',
      services: '',
    });
    closeApplication({ id: 'a1', status: 'spam' });

    expect(() => closeApplication({ id: copy.id, status: 'duplicate', duplicateOf: 101 })).toThrow(
      'открытая или связанная',
    );
  });

  it('дубль открытой заявки с тем же ИНН закрывается', () => {
    const copy = createApplication({
      channel: 'phone',
      organization: 'ООО «Северный мост»',
      inn: '7707083893',
      contactName: 'Иванова Анна',
      contactPhone: '',
      contactEmail: 'a@example.test',
      services: '',
    });

    expect(closeApplication({ id: copy.id, status: 'duplicate', duplicateOf: 101 })).toMatchObject({
      status: 'duplicate',
      duplicateOf: 101,
    });
  });

  it('переназначение и список ответственных — только руководителю', () => {
    expect(() => reassignApplication('a1', 'op2')).toThrow(ForbiddenError);
    expect(() => getAssignees()).toThrow(ForbiddenError);

    setOperatorLevel('lead');
    expect(reassignApplication('a1', 'op2')?.assignee?.id).toBe('op2');
    expect(() => reassignApplication('a1', 'nobody')).toThrow('активного');
  });
});
