// Сделки в имитации сервера: те же правила, что в support/api/deals.py (#193, ADR-0018).
// Компании и люди придуманные.
import {
  type DealCard,
  type DealChanges,
  type DealContact,
  type DealEvent,
  type DealItem,
  type DealOwner,
  type DealsQuery,
  FINAL_STAGES,
  LOSS_REASONS,
  type NewDeal,
  STAGES,
  validInn,
  type DealCompanySummary,
  type DealTask,
  type AnalyticsQuery,
  type DealAnalytics,
  type Period,
  type MyDealTask,
  moscowToday,
} from '../../../entities/deal/model';
import { NO_DEAL_STATUSES } from '../../../entities/application/model';
import { addDealEvent, coreCompany, getApplication } from './applications';
import { COMPANIES } from './companies';
import { ConflictError, ForbiddenError, ValidationError } from './errors';
import { moduleState } from './modules';
import { CURRENT_OPERATOR_ID, operatorLevel } from './session';

interface StoredDeal extends Omit<DealItem, 'phone' | 'email'> {
  application?: { id: string; number: number } | null;
  contactName: string;
  contactPhone: string;
  contactEmail: string;
  source: string;
  utm: string;
  lossReason: string | null;
  lossText: string;
  anonymized: boolean;
  events: DealEvent[];
}

const OWNERS: DealOwner[] = [
  { id: 'sal1', fullName: 'Ветрова Ольга', active: true },
  { id: 'sal2', fullName: 'Мартынов Кирилл', active: true },
  { id: CURRENT_OPERATOR_ID, fullName: 'Оператор Анна', active: true },
];

function owner(id: string): DealOwner {
  return OWNERS.find((item) => item.id === id) ?? { id, fullName: 'Носов Дмитрий', active: false };
}

function seed(): StoredDeal[] {
  const base = {
    inn: '',
    amount: null,
    contactName: '',
    contactPhone: '',
    contactEmail: '',
    source: 'Форма сайта',
    utm: '',
    lossReason: null,
    lossText: '',
    anonymized: false,
    events: [],
    closedAt: null,
    company: null,
  };
  return [
    {
      ...base,
      id: 'd1',
      number: 101,
      pipeline: 'workspace',
      stage: 'onboarding',
      title: 'СтройМонтаж-Север',
      inn: '7801234567',
      amount: '12499.00',
      contactName: 'Пётр Иванов',
      contactPhone: '+7 911 482-30-17',
      contactEmail: 'p.ivanov@stroymontazh.example',
      owner: owner('sal1'),
      createdAt: '2026-12-04T07:02:00Z',
      company: { id: 'c1', name: 'СтройМонтаж-Север' },
    },
    {
      ...base,
      id: 'd2',
      number: 102,
      pipeline: 'workspace',
      stage: 'new',
      title: 'ООО «Северный проект»',
      inn: '7203445019',
      contactName: 'Елена Громова',
      contactPhone: '+7 812 640-22-19',
      contactEmail: 'gromova@sevproekt.example',
      owner: owner('sal1'),
      createdAt: '2026-12-15T06:58:00Z',
    },
    {
      ...base,
      id: 'd3',
      number: 103,
      pipeline: 'workspace',
      stage: 'won',
      title: 'Балтийская инженерная',
      inn: '3906780441',
      amount: '37497.00',
      contactName: 'Ирина Павлова',
      contactPhone: '+7 401 255-90-31',
      contactEmail: 'pavlova@bik.example',
      owner: owner('sal2'),
      createdAt: '2026-11-02T07:00:00Z',
      closedAt: '2026-12-01T09:40:00Z',
    },
    {
      ...base,
      id: 'd4',
      number: 104,
      pipeline: 'workspace',
      stage: 'qualification',
      title: 'ЛесСтрой-Комплект',
      inn: '1001223344',
      amount: '12499.00',
      contactName: 'Олег Карпов',
      contactPhone: '+7 814 270-33-08',
      owner: owner('gone'),
      createdAt: '2026-12-12T11:10:00Z',
    },
    {
      ...base,
      id: 'd5',
      number: 105,
      pipeline: 'sales',
      stage: 'demo',
      title: 'ДСК «Восток»',
      inn: '2536009871',
      amount: '1200000.00',
      contactName: 'Андрей Ким',
      contactEmail: 'kim@dsk-vostok.example',
      owner: owner('sal2'),
      source: 'Отраслевая выставка',
      createdAt: '2026-11-28T07:00:00Z',
    },
  ] satisfies StoredDeal[];
}

let deals = seed();

function seedTasks(): DealTask[] {
  return [
    {
      id: 't1',
      dealId: 'd1',
      text: 'Созвон: какой тариф нужен',
      dueDate: '2026-12-16',
      doneAt: null,
    },
    { id: 't2', dealId: 'd2', text: 'Первый звонок', dueDate: '2026-12-14', doneAt: null },
    { id: 't3', dealId: 'd5', text: 'Демо для отдела ПТО', dueDate: '2026-12-19', doneAt: null },
  ];
}

let tasks = seedTasks();

/** Только для тестов: вернуть сделки имитации в исходное состояние. */
export function resetDeals(): void {
  deals = seed();
  tasks = seedTasks();
}

/** Как IsSalesStaff: модуль выключен — 404 (null), чужая роль — 403. */
function me(): DealOwner | null {
  if (moduleState().crm !== true) {
    return null;
  }
  const level = operatorLevel();
  if (level === 'sales') {
    return owner('sal1');
  }
  if (level === 'lead') {
    return owner(CURRENT_OPERATOR_ID);
  }
  throw new ForbiddenError('Сделки ведут менеджеры продаж и руководитель');
}

function maskPhone(phone: string): string {
  const digits = phone.replace(/\D/g, '');
  if (phone === '') {
    return '';
  }
  return digits.length < 2 ? '***' : `*** **-${digits.slice(-2)}`;
}

function maskEmail(email: string): string {
  const at = email.indexOf('@');
  if (at < 0) {
    return email === '' ? '' : '***';
  }
  return `${email.slice(0, Math.min(at, 1))}***@${email.slice(at + 1)}`;
}

function phoneDigits(value: string): string {
  const digits = value.replace(/\D/g, '');
  return digits.length === 11 && digits.startsWith('8') ? `7${digits.slice(1)}` : digits;
}

function item(deal: StoredDeal): DealItem {
  return {
    id: deal.id,
    number: deal.number,
    pipeline: deal.pipeline,
    stage: deal.stage,
    title: deal.title,
    inn: deal.inn,
    amount: deal.amount,
    phone: maskPhone(deal.contactPhone),
    email: maskEmail(deal.contactEmail),
    owner: deal.owner,
    closedAt: deal.closedAt,
    createdAt: deal.createdAt,
    company: deal.company,
  };
}

/** Почта и телефон — только точно; название и ИНН — по подстроке, как на сервере. */
function matches(deal: StoredDeal, query: string): boolean {
  if (query.includes('@')) {
    return deal.contactEmail.toLowerCase() === query.toLowerCase();
  }
  const digits = phoneDigits(query);
  if (digits.length >= 10) {
    return phoneDigits(deal.contactPhone) === digits;
  }
  return deal.title.toLowerCase().includes(query.toLowerCase()) || deal.inn.includes(query);
}

export function getDeals(query: DealsQuery): DealItem[] | null {
  const current = me();
  if (current === null) {
    return null;
  }
  const text = (query.query ?? '').trim();
  return deals
    .filter((deal) => query.pipeline === undefined || deal.pipeline === query.pipeline)
    .filter((deal) => query.mine !== true || deal.owner.id === current.id)
    .filter((deal) => query.ownerless !== true || (!deal.owner.active && deal.closedAt === null))
    .filter((deal) => text === '' || matches(deal, text))
    .sort((a, b) => b.createdAt.localeCompare(a.createdAt))
    .map(item);
}

export function getDealOwners(): Omit<DealOwner, 'active'>[] | null {
  if (me() === null) {
    return null;
  }
  return OWNERS.map(({ id, fullName }) => ({ id, fullName }));
}

function card(deal: StoredDeal): DealCard {
  return {
    ...item(deal),
    contactName: deal.contactName,
    source: deal.source,
    utm: deal.utm,
    lossReason: deal.lossReason,
    lossText: deal.lossText,
    anonymized: deal.anonymized,
    application: deal.application ?? null,
    events: deal.events,
  };
}

/** Сделка для чтения или правки; null — модуль выключен или сделки нет (404). */
function found(id: string, open = false): { deal: StoredDeal; current: DealOwner } | null {
  const current = me();
  const deal = deals.find((item) => item.id === id);
  if (current === null || deal === undefined) {
    return null;
  }
  if (open && FINAL_STAGES.includes(deal.stage)) {
    throw new ConflictError('Сделка закрыта');
  }
  return { deal, current };
}

/** Изменение сделки с записью в историю, как ``_log`` на сервере. */
function change(
  deal: StoredDeal,
  current: DealOwner,
  next: Partial<StoredDeal>,
  event: Pick<DealEvent, 'kind' | 'details'>,
): DealCard {
  const at = new Date().toISOString();
  const updated: StoredDeal = {
    ...deal,
    ...next,
    events: [...deal.events, { ...event, at, staff: current.fullName }],
  };
  deals = deals.map((item) => (item === deal ? updated : item));
  return card(updated);
}

export function getDeal(id: string): DealCard | null {
  const hit = found(id);
  return hit && card(hit.deal);
}

/** Контакт полностью: на сервере каждый такой запрос пишется в журнал. */
export function getDealContact(id: string): DealContact | null {
  const hit = found(id);
  if (hit === null) {
    return null;
  }
  const { contactName, contactPhone, contactEmail } = hit.deal;
  return { contactName, contactPhone, contactEmail };
}

const API_FIELDS: Record<keyof DealChanges, string> = {
  title: 'title',
  inn: 'inn',
  contactName: 'contact_name',
  contactPhone: 'contact_phone',
  contactEmail: 'contact_email',
  amount: 'amount',
  source: 'source',
  utm: 'utm',
};

export function updateDeal({ id, changes }: { id: string; changes: DealChanges }): DealCard | null {
  const hit = found(id, true);
  if (hit === null) {
    return null;
  }
  const { deal, current } = hit;
  if (changes.title?.trim() === '') {
    throw new ValidationError('Нужно название сделки');
  }
  if (changes.inn !== undefined && changes.inn !== '' && !validInn(changes.inn)) {
    throw new ValidationError('ИНН — 10 или 12 цифр');
  }
  const next = {
    ...changes,
    amount:
      changes.amount === undefined
        ? deal.amount
        : changes.amount === null || changes.amount === ''
          ? null
          : Number(changes.amount).toFixed(2),
  };
  const changed = (Object.keys(changes) as (keyof DealChanges)[])
    .filter((key) => next[key] !== deal[key])
    .map((key) => API_FIELDS[key])
    .sort();
  if (changed.length === 0) {
    return card(deal);
  }
  const edited = change(deal, current, next, { kind: 'fields', details: { fields: changed } });
  // Связь держится на совпадении ИНН: новый ИНН снимает её, как на сервере.
  const linked = deal.company;
  if (linked === null || !changed.includes('inn')) {
    return edited;
  }
  const saved = deals.find((item) => item.id === id) ?? deal;
  return change(
    saved,
    current,
    { company: null },
    {
      kind: 'company',
      details: { from: linked.id, to: '' },
    },
  );
}

/** Только вперёд; «выиграно» — с любой открытой стадии; отказ — только через loseDeal. */
export function moveDeal({ id, stage }: { id: string; stage: string }): DealCard | null {
  const hit = found(id, true);
  if (hit === null) {
    return null;
  }
  const { deal, current } = hit;
  const keys = STAGES[deal.pipeline].map(([key]) => key);
  if (stage === 'lost') {
    throw new ValidationError('Отказ оформляется с причиной и пояснением');
  }
  if (!keys.includes(stage)) {
    throw new ValidationError('Нет такой стадии в воронке');
  }
  if (stage !== 'won' && keys.indexOf(stage) <= keys.indexOf(deal.stage)) {
    throw new ValidationError('Назад по воронке нельзя: сделку двигают только вперёд');
  }
  const closedAt = stage === 'won' ? new Date().toISOString() : null;
  return change(
    deal,
    current,
    { stage, closedAt },
    {
      kind: 'stage',
      details: { from: deal.stage, to: stage },
    },
  );
}

export function loseDeal({
  id,
  reason,
  text,
}: {
  id: string;
  reason: string;
  text: string;
}): DealCard | null {
  const hit = found(id, true);
  if (hit === null) {
    return null;
  }
  if (!LOSS_REASONS.some(([key]) => key === reason)) {
    throw new ValidationError('Причина — из справочника');
  }
  if (text.trim() === '') {
    throw new ValidationError('Нужно пояснение к отказу');
  }
  const { deal, current } = hit;
  const next = { stage: 'lost', lossReason: reason, lossText: text.trim() };
  return change(
    deal,
    current,
    { ...next, closedAt: new Date().toISOString() },
    {
      kind: 'lost',
      details: { from: deal.stage, reason },
    },
  );
}

/** Руководитель — любую сделку кому угодно; менеджер продаж — себе или свою другому. */
function mayAssign(current: DealOwner, ownerNow: string | null, ownerId: string): void {
  if (operatorLevel() === 'lead' || ownerId === current.id || ownerNow === current.id) {
    return;
  }
  throw new ForbiddenError('Поручить чужую сделку другому может руководитель');
}

function liveOwner(ownerId: string): DealOwner {
  const next = OWNERS.find((item) => item.id === ownerId);
  if (next === undefined) {
    throw new ValidationError('Ответственный — действующий менеджер продаж или руководитель');
  }
  return next;
}

export function reassignDeal({ id, ownerId }: { id: string; ownerId: string }): DealCard | null {
  const hit = found(id, true);
  if (hit === null) {
    return null;
  }
  const { deal, current } = hit;
  const next = liveOwner(ownerId);
  mayAssign(current, deal.owner.id, next.id);
  if (next.id === deal.owner.id) {
    return card(deal);
  }
  return change(
    deal,
    current,
    { owner: next },
    {
      kind: 'owner',
      details: { from: deal.owner.id, to: next.id },
    },
  );
}

export function createDeal(draft: NewDeal): DealCard | null {
  const current = me();
  if (current === null) {
    return null;
  }
  if (draft.title.trim() === '') {
    throw new ValidationError('Нужно название сделки');
  }
  if (draft.inn !== '' && !validInn(draft.inn)) {
    throw new ValidationError('ИНН — 10 или 12 цифр');
  }
  const next = liveOwner(draft.ownerId ?? current.id);
  mayAssign(current, null, next.id);
  const createdAt = new Date().toISOString();
  const deal: StoredDeal = {
    id: `d${String(deals.length + 1)}`,
    number: 101 + deals.length,
    pipeline: draft.pipeline,
    stage: 'new',
    title: draft.title.trim(),
    inn: draft.inn,
    amount: draft.amount === '' ? null : Number(draft.amount).toFixed(2),
    contactName: draft.contactName.trim(),
    contactPhone: draft.contactPhone.trim(),
    contactEmail: draft.contactEmail.trim(),
    source: draft.source.trim(),
    utm: '',
    lossReason: null,
    lossText: '',
    anonymized: false,
    events: [
      {
        kind: 'created',
        at: createdAt,
        details: { pipeline: draft.pipeline, owner: next.id },
        staff: current.fullName,
      },
    ],
    owner: next,
    closedAt: null,
    createdAt,
    company: null,
  };
  deals = [deal, ...deals];
  return card(deal);
}

/** Подсказка: компания с тем же ИНН, что у сделки, только точно (на сервере — с лимитом). */
export function getDealCompanyMatch(
  id: string,
): { match: { id: string; name: string } | null } | null {
  const hit = found(id);
  if (hit === null) {
    return null;
  }
  const company = hit.deal.inn === '' ? undefined : COMPANIES.find((c) => c.inn === hit.deal.inn);
  return { match: company ? { id: company.id, name: company.name } : null };
}

export function linkDealCompany({
  id,
  companyId,
}: {
  id: string;
  companyId: string | null;
}): DealCard | null {
  const hit = found(id, true);
  if (hit === null) {
    return null;
  }
  const { deal, current } = hit;
  // Одна копия Core: карточки компаний и компании, с которыми связывают заявки (#218).
  const company =
    COMPANIES.find((c) => c.id === companyId) ?? (companyId ? coreCompany(companyId) : null);
  if (companyId !== null) {
    if (deal.inn === '') {
      throw new ValidationError('Сначала укажите ИНН сделки');
    }
    if (company?.inn !== deal.inn) {
      throw new ValidationError('Нет компании с ИНН этой сделки');
    }
  }
  if ((deal.company?.id ?? null) === companyId) {
    return card(deal);
  }
  return change(
    deal,
    current,
    { company: company ? { id: company.id, name: company.name } : null },
    { kind: 'company', details: { from: deal.company?.id ?? '', to: companyId ?? '' } },
  );
}

/** Сводка связанной компании; null — связи нет или ИНН разошёлся (на сервере 404). */
export function getDealCompanySummary(id: string): DealCompanySummary | null {
  const hit = found(id);
  const company = COMPANIES.find((c) => c.id === hit?.deal.company?.id);
  if (hit === null || company === undefined || company.inn !== hit.deal.inn) {
    return null;
  }
  return {
    id: company.id,
    name: company.name,
    stage: company.stage,
    activated: company.stage !== null && company.stage >= 7,
    signal: company.signal,
    openTickets: company.openTickets,
    accountManager: 'Оператор Анна',
  };
}

export function getDealTasks(id: string): DealTask[] | null {
  if (found(id) === null) {
    return null;
  }
  return tasks
    .filter((task) => task.dealId === id)
    .sort((a, b) => a.dueDate.localeCompare(b.dueDate));
}

/** Невыполненные задачи по моим открытым сделкам, по сроку. */
export function getMyDealTasks(): MyDealTask[] | null {
  const current = me();
  if (current === null) {
    return null;
  }
  return tasks
    .filter((task) => task.doneAt === null)
    .flatMap((task) => {
      const deal = deals.find((item) => item.id === task.dealId);
      if (deal?.owner.id !== current.id || FINAL_STAGES.includes(deal.stage)) {
        return [];
      }
      const { number, title, pipeline, stage } = deal;
      return [{ ...task, deal: { number, title, pipeline, stage } }];
    })
    .sort((a, b) => a.dueDate.localeCompare(b.dueDate));
}

export function addDealTask({
  id,
  text,
  dueDate,
}: {
  id: string;
  text: string;
  dueDate: string;
}): DealTask | null {
  const hit = found(id, true);
  if (hit === null) {
    return null;
  }
  if (text.trim() === '' || text.trim().length > 500) {
    throw new ValidationError('Текст задачи — от 1 до 500 символов');
  }
  if (dueDate < moscowToday()) {
    throw new ValidationError('Срок задачи не может быть в прошлом');
  }
  const task: DealTask = {
    id: `t${String(tasks.length + 1)}`,
    dealId: id,
    text: text.trim(),
    dueDate,
    doneAt: null,
  };
  tasks = [...tasks, task];
  change(
    hit.deal,
    hit.current,
    {},
    {
      kind: 'task',
      details: { task: task.id, action: 'added', due: dueDate },
    },
  );
  return task;
}

export function setDealTaskDone({
  taskId,
  done,
}: {
  taskId: string;
  done: boolean;
}): DealTask | null {
  const task = tasks.find((item) => item.id === taskId);
  const hit = task && found(task.dealId, true);
  if (!task || !hit) {
    return null;
  }
  if ((task.doneAt !== null) === done) {
    return task;
  }
  const next = { ...task, doneAt: done ? new Date().toISOString() : null };
  tasks = tasks.map((item) => (item === task ? next : item));
  change(
    hit.deal,
    hit.current,
    {},
    {
      kind: 'task',
      details: { task: task.id, action: done ? 'done' : 'reopened' },
    },
  );
  return next;
}

/**
 * Аналитика в имитации — приблизительная: истории переходов здесь нет. Сервер считает по
 * истории (ADR-0018); имитация нужна только для вида страницы. Упрощения:
 * - когорта — все сделки воронки по снимку, без учёта периода; границы периода — демонстрационные;
 * - «вошло» — сделки на этой стадии или дальше, пропущенные стадии не отличаются;
 * - отказ относится только к первой стадии;
 * - медианы — константы (цикл 6 дн., стадия 2,5 дн.), «простаивают» всегда 0.
 */
/** Границы периода в имитации — периоды, в которые попадает 16.12.2026. */
const PERIOD_DEMO: Record<Period, DealAnalytics['period']> = {
  week: { start: '2026-12-14', end: '2026-12-20' },
  month: { start: '2026-12-01', end: '2026-12-31' },
  quarter: { start: '2026-10-01', end: '2026-12-31' },
};

export function getDealAnalytics({ pipeline, period }: AnalyticsQuery): DealAnalytics {
  const cohort = deals.filter((deal) => deal.pipeline === pipeline);
  const keys = STAGES[pipeline].map(([key]) => key).filter((key) => !FINAL_STAGES.includes(key));
  const reached = (deal: StoredDeal, index: number) =>
    deal.stage === 'won' ||
    keys.indexOf(deal.stage) >= index ||
    (deal.stage === 'lost' && index === 0);
  const won = cohort.filter((deal) => deal.stage === 'won');
  const share = (part: number, whole: number) =>
    whole === 0 ? null : Math.round((1000 * part) / whole) / 10;
  const reasons = new Map<string, number>();
  const managers = new Map<string, DealAnalytics['managers'][number]>();
  for (const deal of cohort) {
    if (deal.stage === 'lost' && deal.lossReason) {
      reasons.set(deal.lossReason, (reasons.get(deal.lossReason) ?? 0) + 1);
    }
    const row = managers.get(deal.owner.id) ?? {
      id: deal.owner.id,
      name: deal.owner.fullName,
      deals: 0,
      won: 0,
      lost: 0,
      open: 0,
      stale: 0,
    };
    row.deals += 1;
    row.won += deal.stage === 'won' ? 1 : 0;
    row.lost += deal.stage === 'lost' ? 1 : 0;
    row.open += FINAL_STAGES.includes(deal.stage) ? 0 : 1;
    managers.set(deal.owner.id, row);
  }
  return {
    period: PERIOD_DEMO[period],
    total: {
      deals: cohort.length,
      won: won.length,
      wonAmount: won.reduce((sum, deal) => sum + Number(deal.amount ?? 0), 0).toFixed(2),
      conversion: share(won.length, cohort.length),
      medianCycleDays: won.length > 0 ? 6 : null,
    },
    stages: keys.map((stage, index) => {
      const entered = cohort.filter((deal) => reached(deal, index)).length;
      const open = cohort.filter((deal) => deal.stage === stage).length;
      const lost = index === 0 ? cohort.filter((deal) => deal.stage === 'lost').length : 0;
      const advanced = entered - open - lost;
      return {
        stage,
        entered,
        advanced,
        lost,
        conversion: share(advanced, entered),
        medianDays: entered > open ? 2.5 : null,
        open,
      };
    }),
    lossReasons: [...reasons].map(([reason, count]) => ({ reason, count })),
    managers: [...managers.values()].sort(
      (a, b) => b.deals - a.deals || a.name.localeCompare(b.name),
    ),
  };
}

/** Сделка из заявки (#212): только руководитель, одна на заявку, не из спама, дубля и отказа. */
export function createDealFromApplication({
  applicationId,
  ownerId,
}: {
  applicationId: string;
  ownerId?: string;
}): DealCard | null {
  if (me() === null) {
    return null;
  }
  if (operatorLevel() !== 'lead') {
    throw new ForbiddenError('Сделку из заявки создаёт руководитель');
  }
  const app = getApplication(applicationId);
  if (app === null) {
    return null;
  }
  if (NO_DEAL_STATUSES.has(app.status)) {
    throw new ConflictError('Из спама, дубля и отклонённой заявки сделку не создают');
  }
  const existing = deals.find((deal) => deal.application?.id === app.id);
  if (existing) {
    throw new ConflictError(`По заявке уже есть сделка D-${String(existing.number)}`);
  }
  const made = createDeal({
    pipeline: 'workspace',
    title: app.organization,
    inn: app.inn,
    contactName: app.contactName,
    contactPhone: app.contactPhone,
    contactEmail: app.contactEmail,
    amount: '',
    source: 'Заявка на подключение',
    ...(ownerId ? { ownerId } : {}),
  });
  const stored = made && deals.find((deal) => deal.id === made.id);
  if (!stored) {
    return null;
  }
  stored.application = { id: app.id, number: app.number };
  const created = stored.events[0];
  if (created) {
    created.details = { ...created.details, application: String(app.number) };
  }
  const author = me();
  if (author) {
    addDealEvent(app.id, stored.number, { id: author.id, fullName: author.fullName });
  }
  // Связанная заявка связывает и сделку — той же операцией, что ручная связь (#200, #218).
  // Как на сервере: только компания с тем же ИНН, иначе сделка остаётся без связи.
  if (app.company !== null && coreCompany(app.company.id)?.inn === app.inn) {
    return linkDealCompany({ id: stored.id, companyId: app.company.id }) ?? card(stored);
  }
  return card(stored);
}
