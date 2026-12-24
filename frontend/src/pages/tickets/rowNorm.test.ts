import { describe, expect, it } from 'vitest';

import type { FirstResponse, TicketQueueItem, TicketStatus } from '../../entities/ticket/model';
import { rowNorm } from './TicketsPage';

const DUE = '2026-12-17T10:00:00Z';

function item(status: TicketStatus, firstResponse: FirstResponse): TicketQueueItem {
  return { status, firstResponse } as TicketQueueItem;
}

function running(left: number): FirstResponse {
  return { state: 'running', dueAt: DUE, workMinutesLeft: left, workMinutesTotal: 240 };
}

const OVERDUE: FirstResponse = {
  state: 'overdue',
  dueAt: DUE,
  workMinutesLeft: -40,
  workMinutesTotal: 240,
};

describe('подсветка строки очереди (#266)', () => {
  it.each([
    ['просрочено', item('new', OVERDUE), 'danger'],
    ['осталось 19 %', item('in_progress', running(45)), 'danger'],
    ['осталось 42 %', item('new', running(100)), 'warning'],
    ['осталось 75 %', item('new', running(180)), undefined],
    [
      'ответ дан',
      item('in_progress', { state: 'met', dueAt: DUE, respondedAt: DUE, workMinutesSpent: 5 }),
      undefined,
    ],
    ['срок не рассчитан', item('new', { state: 'unknown', dueAt: null }), undefined],
  ] as const)('%s — %s', (_name, ticket, level) => {
    expect(rowNorm(ticket)).toBe(level);
  });

  it('решённые и закрытые без ответа не подсвечиваются', () => {
    expect(rowNorm(item('resolved', OVERDUE))).toBeUndefined();
    expect(rowNorm(item('closed', OVERDUE))).toBeUndefined();
  });
});
