// Эскалации в имитации сервера: те же правила, что в support/escalations.py (#210).
// Упрощение: видимость компании не проверяется — аккаунт-менеджер имитации видит любую.
import type { Escalation, NewEscalation } from '../../../entities/escalation/model';
import { MAX_DAYS } from '../../../entities/escalation/model';
import type { Person } from '../../../entities/staffing/model';
import { ConflictError, ForbiddenError, ValidationError } from './errors';
import { CURRENT_OPERATOR_ID, operatorLevel } from './session';

/** Инженеры имитации; их же проверяет имитация замещений (#285). */
export const ENGINEERS: Person[] = [
  { id: 'st3', fullName: 'Инженер Пётр' },
  { id: 'st5', fullName: 'Инженер Ольга' },
];
const ME: Person = { id: CURRENT_OPERATOR_ID, fullName: 'Оператор Анна' };
const DAY = 24 * 60 * 60 * 1000;

let escalations: Escalation[] = [];
let next = 1;

/** Только для тестов: вернуть эскалации имитации в исходное состояние. */
export function resetEscalations(): void {
  escalations = [];
  next = 1;
}

function manager(): void {
  if (operatorLevel() !== 'L2' && operatorLevel() !== 'lead') {
    throw new ForbiddenError('Эскалирует и продлевает руководитель или аккаунт-менеджер компании');
  }
}

function checkDue(dueAt: string): void {
  const due = new Date(dueAt).getTime();
  if (Number.isNaN(due) || due <= Date.now()) {
    throw new ValidationError('Срок эскалации должен быть позже текущего момента');
  }
  if (due > Date.now() + MAX_DAYS * DAY) {
    throw new ValidationError(`Срок эскалации — не дальше ${String(MAX_DAYS)} дней от сегодня`);
  }
}

export function getEngineers(): Person[] {
  manager();
  return ENGINEERS;
}

export function getCompanyEscalations(companyId: string): Escalation[] {
  return escalations
    .filter((item) => item.companyId === companyId)
    .sort((a, b) => b.openedAt.localeCompare(a.openedAt));
}

export function openEscalation({ companyId, engineerId, dueAt }: NewEscalation): Escalation {
  manager();
  const engineer = ENGINEERS.find((person) => person.id === engineerId);
  if (engineer === undefined) {
    throw new ValidationError('Нужен действующий технический специалист L3');
  }
  checkDue(dueAt);
  const open = escalations.some(
    (item) =>
      item.companyId === companyId && item.engineer.id === engineerId && item.closedAt === null,
  );
  if (open) {
    throw new ConflictError(
      'Компания уже эскалирована этому инженеру: продлите срок открытой эскалации',
    );
  }
  const made: Escalation = {
    id: `e${String(next++)}`,
    companyId,
    engineer,
    openedBy: ME,
    openedAt: new Date().toISOString(),
    dueAt: new Date(dueAt).toISOString(),
    closedAt: null,
  };
  escalations = [...escalations, made];
  return made;
}

function replace(id: string, change: (item: Escalation) => Escalation): Escalation | null {
  const found = escalations.find((item) => item.id === id);
  if (found === undefined) {
    return null;
  }
  const changed = change(found);
  escalations = escalations.map((item) => (item === found ? changed : item));
  return changed;
}

export function extendEscalation({ id, dueAt }: { id: string; dueAt: string }): Escalation | null {
  manager();
  return replace(id, (item) => {
    if (item.closedAt !== null) {
      throw new ConflictError('Эскалация закрыта: откройте новую');
    }
    checkDue(dueAt);
    return { ...item, dueAt: new Date(dueAt).toISOString() };
  });
}

/** Инженер имитации — уровень L3 («Инженер Пётр»). */
const ENGINEER_ID = 'st3';

export function closeEscalation(id: string): Escalation | null {
  if (!['L2', 'L3', 'lead'].includes(operatorLevel())) {
    throw new ForbiddenError('Закрывает руководитель, аккаунт-менеджер или инженер');
  }
  // Инженер закрывает только свою эскалацию; чужая для него не существует (404), как на сервере.
  const found = escalations.find((item) => item.id === id);
  if (operatorLevel() === 'L3' && found?.engineer.id !== ENGINEER_ID) {
    return null;
  }
  return replace(id, (item) =>
    item.closedAt === null ? { ...item, closedAt: new Date().toISOString() } : item,
  );
}
