// Закрепления и замещения в имитации сервера: те же правила, что в support/staffing.py (#128).
import type {
  AssignRequest,
  AssignResult,
  CompanyAssignment,
  NewSubstitution,
  Person,
  Substitution,
} from '../../../entities/staffing/model';
import { ForbiddenError, ValidationError } from './errors';
import { ENGINEERS } from './escalations';
import { operatorLevel } from './session';

const MANAGERS: Person[] = [
  { id: 'am1', fullName: 'Анна Смирнова' },
  { id: 'am2', fullName: 'Борис Петров' },
  { id: 'am3', fullName: 'Вера Ким' },
];

export const SPECIALISTS: Person[] = [
  { id: 'cs1', fullName: 'Кира Лебедева' },
  { id: 'cs2', fullName: 'Марк Юдин' },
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
let substitutions: Substitution[] = [];
let next = 1;

/** Только для тестов: вернуть закрепления и замещения имитации в исходное состояние. */
export function resetStaffing(): void {
  companies = seed();
  substitutions = [];
  next = 1;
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

export function getSpecialists(): Person[] {
  onlyLead();
  return SPECIALISTS;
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

function live(now: number): Substitution[] {
  return substitutions.filter((item) => Date.parse(item.endsAt) > now);
}

export function getSubstitutions(): Substitution[] {
  onlyLead();
  return live(Date.now()).sort((a, b) => a.startsAt.localeCompare(b.startsAt));
}

/** Замещают друг друга аккаунт-менеджеры, инженеры и специалисты, внутри своей роли (#285). */
function sameRolePair(absentId: string, substituteId: string): [Person, Person] {
  const roles = [MANAGERS, ENGINEERS, SPECIALISTS];
  const find = (id: string) => roles.flat().find((person) => person.id === id);
  const [absent, substitute] = [find(absentId), find(substituteId)];
  if (absent === undefined || substitute === undefined) {
    throw new ValidationError('Нужен действующий сотрудник');
  }
  if (!roles.some((people) => people.includes(absent) && people.includes(substitute))) {
    throw new ValidationError('Замещающий должен быть той же роли');
  }
  return [absent, substitute];
}

export function createSubstitution(data: NewSubstitution): Substitution {
  onlyLead();
  const [absent, substitute] = sameRolePair(data.absent, data.substitute);
  const start = Date.parse(data.startsAt);
  const end = Date.parse(data.endsAt);
  if (absent.id === substitute.id) {
    throw new ValidationError('Сотрудник не может замещать сам себя');
  }
  if (end <= start) {
    throw new ValidationError('Конец замещения должен быть позже начала');
  }
  if (start < Date.now() - 5 * 60_000) {
    throw new ValidationError('Замещение не назначается задним числом');
  }
  const overlapping = substitutions.filter(
    (item) => Date.parse(item.startsAt) < end && Date.parse(item.endsAt) > start,
  );
  if (overlapping.some((item) => item.absent.id === absent.id)) {
    throw new ValidationError('У сотрудника уже есть замещение на эти даты');
  }
  if (overlapping.some((item) => item.absent.id === substitute.id)) {
    throw new ValidationError('Замещающий сам отсутствует в эти даты');
  }
  if (overlapping.some((item) => item.substitute.id === absent.id)) {
    throw new ValidationError(
      'Отсутствующий в эти даты сам замещает другого: сначала назначьте замену ему',
    );
  }
  const made: Substitution = {
    id: `sub${String(next++)}`,
    absent,
    substitute,
    startsAt: new Date(start).toISOString(),
    endsAt: new Date(end).toISOString(),
  };
  substitutions.push(made);
  return made;
}

/** Идущее заканчивается сейчас, не начавшееся отменяется и пропадает из списка. */
export function endSubstitution(id: string): Substitution | null {
  onlyLead();
  const now = Date.now();
  const found = substitutions.find((item) => item.id === id);
  if (found === undefined) {
    return null;
  }
  if (Date.parse(found.endsAt) <= now) {
    throw new ValidationError('Замещение уже закончилось или отменено');
  }
  if (Date.parse(found.startsAt) >= now) {
    substitutions = substitutions.filter((item) => item.id !== id);
    return found;
  }
  found.endsAt = new Date(now).toISOString();
  return found;
}
