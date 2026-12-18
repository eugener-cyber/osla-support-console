// Заявки в имитации сервера: те же правила видимости, порядка и статусов, что у API (#105).
import {
  type ApplicationCard,
  type ApplicationItem,
  type ApplicationsFilter,
  OPEN_STATUSES,
} from '../../../entities/application/model';
import { CURRENT_OPERATOR_ID, operatorLevel } from './session';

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
