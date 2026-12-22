import type { Person } from '../staffing/model';

/** Эскалация компании на технического специалиста L3 (#210, ADR-0002). */
export interface Escalation {
  id: string;
  companyId: string;
  engineer: Person;
  openedBy: Person;
  openedAt: string;
  dueAt: string;
  closedAt: string | null;
}

export interface NewEscalation {
  companyId: string;
  engineerId: string;
  dueAt: string;
}

/** Самый дальний срок от текущего момента, дней — как ESCALATION_MAX_DAYS на сервере. */
export const MAX_DAYS = 30;

/** «открыта», «срок вышел» или «закрыта». */
export function escalationStatus(escalation: Escalation, now: Date = new Date()): string {
  if (escalation.closedAt !== null) {
    return 'закрыта';
  }
  return new Date(escalation.dueAt) <= now ? 'срок вышел' : 'открыта';
}

const moscowInput = new Intl.DateTimeFormat('sv-SE', {
  timeZone: 'Europe/Moscow',
  year: 'numeric',
  month: '2-digit',
  day: '2-digit',
  hour: '2-digit',
  minute: '2-digit',
});

/** Значение поля datetime-local по Москве: «2026-12-25T10:30». */
export function toMoscowInput(moment: Date): string {
  return moscowInput.format(moment).replace(' ', 'T');
}
