// Заявки в имитации сервера: те же правила видимости, порядка и статусов, что у API (#105).
import {
  type ApplicationCard,
  type ApplicationClose,
  type ApplicationContact,
  type ApplicationItem,
  type ApplicationLinked,
  type ApplicationsFilter,
  type AssigneeOption,
  type CompanyOption,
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
    innElsewhere: null,
    companyMatch: false,
    companyId: null,
    company: null,
    consent: { version: '2026-12', at: '2026-12-15T06:59:00Z' },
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

interface CoreCompany {
  id: string;
  name: string;
  inn: string;
  owner: { id: string; fullName: string } | null;
}

/**
 * Компании копии Core для связи (#115): свободная с ИНН заявки №101, компания Бориса с ИНН
 * заявки №102 и свободная для ручного поиска. Карточек этих компаний в имитации нет.
 */
function seedCore(): CoreCompany[] {
  return [
    { id: 'f1', name: 'ООО «Северный мост»', inn: '7707083893', owner: null },
    { id: 'f2', name: 'ООО «Смирнов и партнёры»', inn: '500100732259', owner: BORIS },
    { id: 'f3', name: 'ООО «Ромашка»', inn: '7736050003', owner: null },
  ];
}

let store = seed();
let core = seedCore();

/** Только для тестов: вернуть заявки имитации в исходное состояние. */
export function resetApplications(): void {
  store = seed();
  core = seedCore();
}

function isLead(): boolean {
  return operatorLevel() === 'lead';
}

function visible(): ApplicationCard[] {
  return isLead() ? store : store.filter((app) => app.assignee?.id === CURRENT_OPERATOR_ID);
}

/** Пометки по ИНН, как у сервера: другой АМ с этим ИНН и есть ли компания в Core. */
function flags(app: ApplicationCard): Pick<ApplicationItem, 'innElsewhere' | 'companyMatch'> {
  const sameInn = core.filter((company) => company.inn === app.inn);
  const holders = [
    ...sameInn.map((company) => company.owner),
    ...store
      .filter((other) => other.inn === app.inn && OPEN_STATUSES.has(other.status))
      .map((other) => other.assignee),
  ]
    .filter(
      (person): person is { id: string; fullName: string } =>
        person !== null && person.id !== app.assignee?.id,
    )
    .sort((a, b) => a.fullName.localeCompare(b.fullName)); // как на сервере: первый по имени
  return { innElsewhere: holders[0]?.fullName ?? null, companyMatch: sameInn.length > 0 };
}

function item(app: ApplicationCard): ApplicationItem {
  const { id, number, receivedAt, organization, inn, status, assignee } = app;
  return {
    id, number, receivedAt, organization, inn, status, assignee, overdue: app.overdue,
    firstContactDueAt: app.firstContactDueAt, firstContactAt: app.firstContactAt,
    companyId: app.companyId, ...flags(app),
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
  const app = visible().find((one) => one.id === id);
  return app === undefined ? null : { ...app, ...flags(app) };
}

function option(company: CoreCompany, app: ApplicationCard): CompanyOption {
  const mine = company.owner !== null && company.owner.id === app.assignee?.id;
  if (company.owner !== null && !mine && !isLead()) {
    return { id: null, name: null, inn: null, owner: company.owner.fullName, mine: false };
  }
  const { id, name, inn } = company;
  return { id, name, inn, owner: company.owner?.fullName ?? null, mine };
}

/** Компании для связи: без запроса — по ИНН заявки, с запросом — свободные по названию или ИНН. */
export function getApplicationCompanies(id: string, q?: string): CompanyOption[] | null {
  const app = getApplication(id);
  if (app === null) {
    return null;
  }
  if (q === undefined) {
    return core.filter((company) => company.inn === app.inn).map((c) => option(c, app));
  }
  const text = q.trim().toLowerCase();
  if (text.length < 2) {
    throw new ValidationError('Не меньше 2 символов');
  }
  const digits = text.replace(/\D/g, '');
  return core
    .filter((company) => company.owner === null)
    .filter(
      (company) =>
        company.name.toLowerCase().includes(text) ||
        (digits.length >= 3 && company.inn.includes(digits)),
    )
    .map((company) => option(company, app));
}

export function linkApplication(id: string, companyId: string): ApplicationLinked | null {
  const app = openOne(id);
  if (app === null) {
    return null;
  }
  const company = core.find((one) => one.id === companyId);
  if (app.assignee === null) {
    throw new ValidationError('Сначала назначьте аккаунт-менеджера');
  }
  if (company === undefined) {
    throw new ValidationError('Компания не найдена');
  }
  if (company.owner !== null && company.owner.id !== app.assignee.id && !isLead()) {
    throw new ValidationError(
      'Компания закреплена за другим аккаунт-менеджером: связать может руководитель',
    );
  }
  const assignee = app.assignee;
  core = core.map((one) => (one.id === companyId ? { ...one, owner: assignee } : one));
  const linked = replace({
    ...app,
    status: 'linked',
    companyId,
    company: { id: companyId, name: company.name },
  });
  return { ...linked, ...flags(linked), movedTickets: 0 };
}

/** Связанные заявки компании для её карточки — только видимые. */
export function linkedApplications(companyId: string): { id: string; number: number }[] {
  return visible()
    .filter((app) => app.companyId === companyId)
    .map(({ id, number }) => ({ id, number }));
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
    innElsewhere: null,
    companyMatch: false,
    companyId: null,
    company: null,
    consent: null,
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

/** Событие «Создана сделка» в журнале заявки (#212); null — заявки нет. */
export function addDealEvent(
  id: string,
  dealNumber: number,
  staff: { id: string; fullName: string },
): ApplicationCard | null {
  const app = store.find((one) => one.id === id);
  if (app === undefined) {
    return null;
  }
  const event = {
    kind: 'deal',
    at: new Date().toISOString(),
    staff,
    channel: null,
    text: null,
    details: { deal: String(dealNumber) },
  };
  const changed = { ...app, events: [...app.events, event] };
  store = store.map((one) => (one === app ? changed : one));
  return changed;
}

/** Компания копии Core по id — для связи сделки (#218): в имитации копия Core у заявок своя. */
export function coreCompany(id: string): { id: string; name: string; inn: string } | null {
  const company = core.find((one) => one.id === id);
  return company === undefined ? null : { id: company.id, name: company.name, inn: company.inn };
}
