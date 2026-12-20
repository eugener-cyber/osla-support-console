// Закрепления (замещения — следующим PR) в имитации сервера: те же правила, что в support/staffing.py (#128).
import type {
  AssignRequest,
  AssignResult,
  CompanyAssignment,
  Person,
} from '../../../entities/staffing/model';
import { ForbiddenError, ValidationError } from './errors';
import { operatorLevel } from './session';

const MANAGERS: Person[] = [
  { id: 'am1', fullName: 'Анна Смирнова' },
  { id: 'am2', fullName: 'Борис Петров' },
  { id: 'am3', fullName: 'Вера Ким' },
];

interface Company extends CompanyAssignment {
  /** Открытые обращения текущего АМ: при передаче они переходят новому. */
  openTickets: number;
}

function seed(): Company[] {
  return [
    { companyId: 'c1', name: 'ООО «Альфа»', inn: '7707083893', operator: MANAGERS[0] ?? null,
      since: '2026-11-01T09:00:00Z', openTickets: 2 },
    { companyId: 'c2', name: 'ООО «Бета»', inn: null, operator: null, since: null,
      openTickets: 0 },
    { companyId: 'c3', name: 'ООО «Гамма»', inn: '7736050003', operator: MANAGERS[1] ?? null,
      since: '2026-12-01T09:00:00Z', openTickets: 0 },
  ]; // prettier-ignore
}

let companies = seed();

/** Только для тестов: вернуть закрепления имитации в исходное состояние. */
export function resetStaffing(): void {
  companies = seed();
}

/** Как IsLead на сервере. */
function onlyLead(): void {
  if (operatorLevel() !== 'lead') {
    throw new ForbiddenError('Закрепления и замещения меняет руководитель');
  }
}

function manager(id: string): Person {
  const found = MANAGERS.find((person) => person.id === id);
  if (found === undefined) {
    throw new ValidationError('Нужен действующий аккаунт-менеджер');
  }
  return found;
}

export function getManagers(): Person[] {
  onlyLead();
  return MANAGERS;
}

export function getAssignments(): CompanyAssignment[] {
  onlyLead();
  return companies.map((row) => ({
    companyId: row.companyId,
    name: row.name,
    inn: row.inn,
    operator: row.operator,
    since: row.since,
  }));
}

export function assignCompany({ company, operator }: AssignRequest): AssignResult {
  onlyLead();
  const person = manager(operator);
  const row = companies.find((item) => item.companyId === company);
  if (row === undefined) {
    throw new ValidationError('Компания не найдена');
  }
  if (row.operator?.id === person.id) {
    throw new ValidationError('Компания уже закреплена за этим аккаунт-менеджером');
  }
  const moved = row.operator === null ? 0 : row.openTickets;
  row.operator = person;
  row.since = new Date().toISOString();
  return { companyId: row.companyId, operator: person, movedTickets: moved };
}
