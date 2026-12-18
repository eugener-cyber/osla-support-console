// Заявки в имитации сервера: те же правила видимости, порядка и статусов, что у API (#105).
import {
  type ApplicationCard,
  type ApplicationClose,
  type ApplicationContact,
  type ApplicationItem,
  type ApplicationsFilter,
  type AssigneeOption,
  type NewApplication,
  OPEN_STATUSES,
  validInn,
} from '../../../entities/application/model';
import { ForbiddenError, ValidationError } from './errors';
import { CURRENT_OPERATOR_ID, operatorLevel } from './session';

// В имитации один вошедший сотрудник — «Анна»: контакты и ручной ввод всегда от её имени, в роли
// руководителя тоже. Распределение не имитируется: заявку руководителя всегда получает «Борис».
const ANNA = { id: CURRENT_OPERATOR_ID, fullName: 'Оператор Анна' };
const BORIS = { id: 'op2', fullName: 'Оператор Борис' };

function seed(): ApplicationCard[] {
  const base = {
    channel: 'site' as const,
    contactPhone: '+7 900 000-00-00',
    contactEmail: '',
    services: 'Задачник и Диск',
    rejectReason: null,
    duplicateOf: null,
    closedAt: null,
    overdue: false,
  };
  return [
    {
      ...base,
      id: 'a1',
      number: 101,
      receivedAt: '2026-12-15T07:00:00Z',
      organization: 'ООО «Северный мост»',
      inn: '7707083893',
      contactName: 'Иванова Анна',
      status: 'new',
      assignee: ANNA,
      firstContactDueAt: '2026-12-15T09:00:00Z',
      firstContactAt: null,
      overdue: true,
      events: [
        {
          kind: 'created',
          at: '2026-12-15T07:00:00Z',
          staff: null,
          channel: null,
          text: null,
          details: {},
        },
      ],
    },
    {
      ...base,
      id: 'a2',
      number: 102,
      receivedAt: '2026-12-15T08:00:00Z',
      organization: 'ИП Смирнов',
      inn: '500100732259',
      contactName: 'Смирнов Олег',
      status: 'in_work',
      assignee: ANNA,
      firstContactDueAt: '2026-12-15T10:00:00Z',
      firstContactAt: '2026-12-15T08:30:00Z',
      events: [],
    },
    {
      ...base,
      id: 'a3',
      number: 103,
      receivedAt: '2026-12-15T09:00:00Z',
      organization: 'АО «Монолит»',
      inn: '0274062111',
      contactName: 'Петров Пётр',
      status: 'new',
      assignee: BORIS,
      firstContactDueAt: null,
      firstContactAt: null,
      events: [],
    },
  ];
}

let store = seed();

/** Только для тестов: вернуть заявки имитации в исходное состояние. */
export function resetApplications(): void {
  store = seed();
}

function isLead(): boolean {
  return operatorLevel() === 'lead';
}

function visible(): ApplicationCard[] {
  return isLead() ? store : store.filter((app) => app.assignee?.id === CURRENT_OPERATOR_ID);
}

function item(app: ApplicationCard): ApplicationItem {
  const { id, number, receivedAt, organization, inn, status, assignee } = app;
  return {
    id, number, receivedAt, organization, inn, status, assignee, overdue: app.overdue,
    firstContactDueAt: app.firstContactDueAt, firstContactAt: app.firstContactAt,
  }; // prettier-ignore
}

function queueKey(app: ApplicationCard): [number, number, number, number] {
  const contacted = app.firstContactAt !== null ? 1 : 0;
  const due = app.firstContactDueAt === null ? null : Date.parse(app.firstContactDueAt);
  return [
    contacted,
    contacted || due !== null ? 1 : 0,
    contacted ? 0 : (due ?? 0),
    -Date.parse(app.receivedAt),
  ];
}

function compare(a: ApplicationCard, b: ApplicationCard): number {
  const [x, y] = [queueKey(a), queueKey(b)];
  return x.map((value, i) => value - (y[i] ?? 0)).find((diff) => diff !== 0) ?? 0;
}

export function getApplications(filter: ApplicationsFilter): ApplicationItem[] {
  return visible()
    .filter((app) =>
      filter === 'all'
        ? true
        : filter === 'open'
          ? OPEN_STATUSES.has(app.status)
          : app.status === filter,
    )
    .sort(compare)
    .map(item);
}

/** Счётчик на пункте меню: видимые открытые заявки без первого контакта. */
export function getApplicationsCounter(): { waiting: number } {
  const waiting = visible().filter(
    (app) => OPEN_STATUSES.has(app.status) && app.firstContactAt === null,
  ).length;
  return { waiting };
}

export function getApplication(id: string): ApplicationCard | null {
  return visible().find((app) => app.id === id) ?? null;
}

function now(): string {
  return new Date().toISOString();
}

export function createApplication(data: NewApplication): ApplicationCard {
  if (!validInn(data.inn)) {
    throw new ValidationError('Неверный ИНН: нужно 10 или 12 цифр с верной контрольной суммой');
  }
  if (data.receivedAt !== undefined && Date.parse(data.receivedAt) > Date.now()) {
    throw new ValidationError('Время поступления не может быть в будущем');
  }
  if (data.contactPhone === '' && data.contactEmail === '') {
    throw new ValidationError('Укажите телефон или почту контактного лица');
  }
  const receivedAt = data.receivedAt ?? now();
  const mine = !isLead();
  const app: ApplicationCard = {
    ...data,
    id: `a${String(store.length + 1)}`,
    number: 100 + store.length + 1,
    receivedAt,
    inn: data.inn.replace(/\s/g, ''),
    status: mine ? 'in_work' : 'new',
    assignee: mine ? ANNA : BORIS,
    firstContactDueAt: null,
    firstContactAt: mine ? receivedAt : null,
    overdue: false,
    rejectReason: null,
    duplicateOf: null,
    closedAt: null,
    events: [
      { kind: 'created', at: receivedAt, staff: ANNA, channel: null, text: null, details: {} },
    ],
  };
  store = [...store, app];
  return app;
}

function openOne(id: string): ApplicationCard | null {
  const app = getApplication(id);
  if (app !== null && !OPEN_STATUSES.has(app.status)) {
    throw new ValidationError('Заявка уже закрыта');
  }
  return app;
}

function replace(next: ApplicationCard): ApplicationCard {
  store = store.map((app) => (app.id === next.id ? next : app));
  return next;
}

export function contactApplication(contact: ApplicationContact): ApplicationCard | null {
  const app = openOne(contact.id);
  if (app === null) {
    return null;
  }
  const at = now();
  return replace({
    ...app,
    status: 'in_work',
    firstContactAt: app.firstContactAt ?? at,
    overdue: false,
    events: [
      ...app.events,
      {
        kind: 'contact',
        at,
        staff: ANNA,
        channel: contact.channel,
        text: contact.text || null,
        details: {},
      },
    ],
  });
}

export function closeApplication(close: ApplicationClose): ApplicationCard | null {
  const app = openOne(close.id);
  if (app === null) {
    return null;
  }
  if ((close.status === 'rejected') !== (close.rejectReason !== undefined)) {
    throw new ValidationError('Причина указывается только при отказе и для него обязательна');
  }
  if ((close.status === 'duplicate') !== (close.duplicateOf !== undefined)) {
    throw new ValidationError('Для дубля нужна основная заявка');
  }
  if (close.status === 'duplicate') {
    const original = visible().find((other) => other.number === close.duplicateOf);
    if (original === undefined || original.id === app.id || original.inn !== app.inn) {
      throw new ValidationError('Основная заявка не найдена');
    }
    if (!OPEN_STATUSES.has(original.status) && original.status !== 'linked') {
      throw new ValidationError('Основной может быть только открытая или связанная заявка');
    }
  }
  return replace({
    ...app,
    status: close.status,
    rejectReason: close.rejectReason ?? null,
    duplicateOf: close.duplicateOf ?? null,
    closedAt: now(),
  });
}

export function getAssignees(): AssigneeOption[] {
  if (!isLead()) {
    throw new ForbiddenError('Список доступен только руководителю');
  }
  const load = (id: string) =>
    store.filter((app) => app.assignee?.id === id && OPEN_STATUSES.has(app.status)).length;
  return [ANNA, BORIS].map((person) => ({ ...person, load: load(person.id) }));
}

export function reassignApplication(id: string, assignee: string): ApplicationCard | null {
  if (!isLead()) {
    throw new ForbiddenError('Переназначает только руководитель');
  }
  const app = openOne(id);
  const person = [ANNA, BORIS].find((p) => p.id === assignee);
  if (app === null) {
    return null;
  }
  if (person === undefined) {
    throw new ValidationError('Назначить можно только активного аккаунт-менеджера');
  }
  return replace({ ...app, assignee: person });
}
