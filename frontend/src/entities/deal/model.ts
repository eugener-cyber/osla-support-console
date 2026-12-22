import type { Signal } from '../company/model';

/**
 * Сделки раздела «Продажи (CRM)» (#193, ADR-0018). Воронки, стадии и причины отказа — как в
 * support/services/deals.py; сервер проверяет переходы сам, здесь только подписи.
 */
export const PIPELINES = ['workspace', 'sales'] as const;
export type Pipeline = (typeof PIPELINES)[number];

export const PIPELINE_LABELS: Record<Pipeline, string> = {
  workspace: 'Workspace',
  sales: 'Управляемые продажи',
};

export const STAGES: Record<Pipeline, readonly (readonly [string, string])[]> = {
  workspace: [
    ['new', 'Новая заявка'],
    ['qualification', 'Квалификация'],
    ['verification', 'Проверка компании (ИНН)'],
    ['onboarding', 'Подключение'],
    ['activated', 'Активирована'],
    ['purchase', 'Выбор тарифа / счёт'],
    ['won', 'Оплачено'],
    ['lost', 'Отказ'],
  ],
  sales: [
    ['new', 'Новая возможность'],
    ['qualification', 'Квалификация'],
    ['demo', 'Демо / пилот'],
    ['proposal', 'КП / расчёт'],
    ['approval', 'Согласование'],
    ['contract', 'Договор и счёт'],
    ['won', 'Договор подписан'],
    ['lost', 'Отказ'],
  ],
};

export const FINAL_STAGES: readonly string[] = ['won', 'lost'];

export function stageLabel(pipeline: Pipeline, stage: string): string {
  return STAGES[pipeline].find(([key]) => key === stage)?.[1] ?? stage;
}

export function isPipeline(value: string): value is Pipeline {
  return PIPELINES.some((item) => item === value);
}

export interface DealOwner {
  id: string;
  fullName: string;
  /** false — ответственный заблокирован или сменил роль: сделку передаёт руководитель. */
  active: boolean;
}

/** Строка списка: телефон и почта — маской, полностью — только в карточке по запросу. */
export interface DealItem {
  id: string;
  number: number;
  pipeline: Pipeline;
  stage: string;
  title: string;
  inn: string;
  /** Сумма строкой с копейками («12499.00»), null — не указана. */
  amount: string | null;
  phone: string;
  email: string;
  owner: DealOwner;
  closedAt: string | null;
  createdAt: string;
  company: { id: string; name: string } | null;
}

export interface DealsQuery {
  pipeline?: Pipeline;
  mine?: boolean;
  ownerless?: boolean;
  query?: string;
}

/** «12 499 ₽» — без копеек, если их нет; «сумма не указана» для null. */
export function formatAmount(amount: string | null): string {
  if (amount === null) {
    return 'сумма не указана';
  }
  const value = Number(amount);
  return `${value.toLocaleString('ru-RU', { maximumFractionDigits: 2 })} ₽`;
}

export interface NewDeal {
  pipeline: Pipeline;
  title: string;
  inn: string;
  contactName: string;
  contactPhone: string;
  contactEmail: string;
  amount: string;
  source: string;
  ownerId?: string;
}

export function validInn(value: string): boolean {
  return /^(\d{10}|\d{12})$/.test(value);
}

export const LOSS_REASONS: readonly (readonly [string, string])[] = [
  ['product', 'Продукт'],
  ['ux', 'Удобство (UX)'],
  ['technical', 'Техническая'],
  ['commercial', 'Коммерческая (цена, условия)'],
  ['organizational', 'Организационная'],
  ['migration', 'Миграция'],
  ['timing', 'Сроки'],
  ['trust', 'Доверие'],
  ['verification', 'Не прошла проверку'],
  ['no_need', 'Нет потребности'],
  ['duplicate', 'Дубль'],
  ['unknown', 'Не установлена'],
];

/** Запись истории: только вид, стадии, имена полей и id — без контакта (ADR-0018). */
export interface DealEvent {
  kind: 'created' | 'stage' | 'owner' | 'fields' | 'lost' | 'anonymized' | 'company' | 'task';
  at: string;
  details: Record<string, string | string[]>;
  staff: string | null;
}

export interface DealTask {
  id: string;
  dealId: string;
  text: string;
  /** Срок, «2026-12-16». */
  dueDate: string;
  doneAt: string | null;
}

export interface MyDealTask extends DealTask {
  deal: { number: number; title: string; pipeline: Pipeline; stage: string };
}

/** Сегодня по Москве, «2026-12-16»: срок задачи сравнивается с ним, как на сервере. */
export function moscowToday(now: Date = new Date()): string {
  return new Intl.DateTimeFormat('en-CA', { timeZone: 'Europe/Moscow' }).format(now);
}

/** «просрочена», «сегодня» или null — для открытой задачи. */
export function dueMark(task: Pick<DealTask, 'dueDate' | 'doneAt'>, today: string): string | null {
  if (task.doneAt !== null) {
    return null;
  }
  if (task.dueDate < today) {
    return 'просрочена';
  }
  return task.dueDate === today ? 'сегодня' : null;
}

/** «16.12.2026» из «2026-12-16». */
export function dueLabel(dueDate: string): string {
  const [year = '', month = '', day = ''] = dueDate.split('-');
  return `${day}.${month}.${year}`;
}

/** Сводка связанной компании: ровно эти поля, без ленты действий и пользователей (ADR-0018). */
export const PERIODS = ['week', 'month', 'quarter'] as const;
export type Period = (typeof PERIODS)[number];
export const PERIOD_LABELS: Record<Period, string> = {
  week: 'Неделя',
  month: 'Месяц',
  quarter: 'Квартал',
};

export interface AnalyticsQuery {
  pipeline: Pipeline;
  period: Period;
  /** Любой день периода, «2026-12-16»; без него — текущий период по Москве. */
  date?: string;
}

/** Аналитика продаж по когорте сделок, созданных за период; null — выборка пуста («—»). */
export interface DealAnalytics {
  period: { start: string; end: string };
  total: {
    deals: number;
    won: number;
    wonAmount: string;
    conversion: number | null;
    medianCycleDays: number | null;
  };
  stages: {
    stage: string;
    entered: number;
    advanced: number;
    lost: number;
    conversion: number | null;
    medianDays: number | null;
    open: number;
  }[];
  lossReasons: { reason: string; count: number }[];
  managers: {
    id: string;
    name: string;
    deals: number;
    won: number;
    lost: number;
    open: number;
    stale: number;
  }[];
}

/** «—» вместо пустого значения; проценты и дни — с одним знаком. */
export function metric(value: number | null, unit = ''): string {
  return value === null ? '—' : `${value.toLocaleString('ru-RU')}${unit}`;
}

export interface DealCompanySummary {
  id: string;
  name: string;
  /** Этап пути 0–8, null — нет данных. */
  stage: number | null;
  activated: boolean;
  signal: Signal | null;
  openTickets: number;
  accountManager: string | null;
}

/** Карточка: имя контакта полностью, телефон и почта — маской, как в списке. */
export interface DealCard extends DealItem {
  contactName: string;
  source: string;
  utm: string;
  lossReason: string | null;
  lossText: string;
  anonymized: boolean;
  /** Заявка на подключение, из которой создана сделка (#212); только номер и id. */
  application: { id: string; number: number } | null;
  events: DealEvent[];
}

export interface DealContact {
  contactName: string;
  contactPhone: string;
  contactEmail: string;
}

/** Поля правки: имена — как в API. */
export type DealChanges = Partial<
  Pick<NewDeal, 'title' | 'inn' | 'contactName' | 'contactPhone' | 'contactEmail' | 'source'> & {
    amount: string | null;
    utm: string;
  }
>;

const TASK_ACTIONS: Record<string, string> = {
  added: 'Поставлена задача',
  done: 'Задача выполнена',
  reopened: 'Задача снова в работе',
};

const FIELD_LABELS: Record<string, string> = {
  title: 'название',
  inn: 'ИНН',
  contact_name: 'контакт',
  contact_phone: 'телефон',
  contact_email: 'почта',
  amount: 'сумма',
  source: 'источник',
  utm: 'UTM',
};

export function lossLabel(reason: string): string {
  return LOSS_REASONS.find(([key]) => key === reason)?.[1] ?? reason;
}

function detail(event: DealEvent, name: string): string {
  const value = event.details[name];
  return typeof value === 'string' ? value : '';
}

/** Текст записи истории для карточки. */
export function eventText(pipeline: Pipeline, event: DealEvent): string {
  switch (event.kind) {
    case 'created':
      return 'Сделка создана';
    case 'stage': {
      const moved = `${stageLabel(pipeline, detail(event, 'from'))} → ${stageLabel(pipeline, detail(event, 'to'))}`;
      // Перевод системой (#211): сотрудника в событии нет.
      return detail(event, 'auto') === 'company_activated'
        ? `${moved} · автоматически: компания активирована`
        : moved;
    }
    case 'owner':
      return 'Сменился ответственный';
    case 'fields': {
      const fields = event.details.fields;
      const names = Array.isArray(fields) ? fields : [];
      return `Изменены поля: ${names.map((name) => FIELD_LABELS[name] ?? name).join(', ')}`;
    }
    case 'lost':
      return `Закрыта отказом: ${lossLabel(detail(event, 'reason'))}`;
    case 'anonymized':
      return 'Контакт и пояснение стёрты по сроку хранения';
    case 'company':
      return detail(event, 'to') === '' ? 'Связь с компанией снята' : 'Связана с компанией';
    case 'task':
      return TASK_ACTIONS[detail(event, 'action')] ?? 'Задача';
  }
}
