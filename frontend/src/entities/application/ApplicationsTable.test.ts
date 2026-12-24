import { describe, expect, it } from 'vitest';

import { applicationNorm } from './ApplicationsTable';
import { APPLICATION_STATUSES, type ApplicationItem, type ApplicationStatus } from './model';

function app(status: ApplicationStatus, overdue: boolean): ApplicationItem {
  return { status, overdue } as ApplicationItem;
}

describe('подсветка строки заявки (#266)', () => {
  it('просроченный первый контакт у открытой заявки — подсвечен', () => {
    expect(applicationNorm(app('new', true))).toBe('danger');
    expect(applicationNorm(app('in_work', true))).toBe('danger');
  });

  it.each(APPLICATION_STATUSES.filter((s) => s !== 'new' && s !== 'in_work'))(
    'заявка «%s» не подсвечивается, даже если контакта не было',
    (status) => {
      expect(applicationNorm(app(status, true))).toBeUndefined();
    },
  );

  it('без просрочки — без подсветки', () => {
    expect(applicationNorm(app('new', false))).toBeUndefined();
  });
});
