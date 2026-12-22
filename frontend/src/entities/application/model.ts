import type { Tone } from '../../shared/ui/StatusChip';
// Заявка на подключение (ADR-0015, #105). Правила проверяет сервер; здесь — подписи и проверка
// ИНН до отправки, чтобы ошибка была видна сразу.

export const APPLICATION_STATUSES = [
  'new',
  'in_work',
  'linked',
  'rejected',
  'duplicate',
  'spam',
] as const;
export type ApplicationStatus = (typeof APPLICATION_STATUSES)[number];

export const APPLICATION_STATUS_LABELS: Record<ApplicationStatus, string> = {
  new: 'Новая',
  in_work: 'В работе',
  linked: 'Связана с компанией',
  rejected: 'Отказ',
  duplicate: 'Дубль',
  spam: 'Спам',
};

/** Тон плашки статуса заявки (#176). */
export const APPLICATION_STATUS_TONES: Record<ApplicationStatus, Tone> = {
  new: 'new',
  in_work: 'work',
  linked: 'done',
  rejected: 'muted',
  duplicate: 'muted',
  spam: 'muted',
};

export const OPEN_STATUSES: ReadonlySet<ApplicationStatus> = new Set(['new', 'in_work']);

export const CLOSE_STATUSES = ['rejected', 'duplicate', 'spam'] as const;
export type CloseStatus = (typeof CLOSE_STATUSES)[number];

export const REJECT_REASONS = ['not_target', 'changed_mind', 'no_answer'] as const;
export type RejectReason = (typeof REJECT_REASONS)[number];

export const REJECT_REASON_LABELS: Record<RejectReason, string> = {
  not_target: 'Не целевой клиент',
  changed_mind: 'Передумал',
  no_answer: 'Не отвечает',
};

/** Каналы ручного ввода и контакта; «site» — только у заявок с сайта. */
export const MANUAL_CHANNELS = ['phone', 'email', 'other'] as const;
export type ManualChannel = (typeof MANUAL_CHANNELS)[number];
export type Channel = ManualChannel | 'site';

export const CHANNEL_LABELS: Record<Channel, string> = {
  site: 'Сайт',
  phone: 'Звонок',
  email: 'Письмо',
  other: 'Другое',
};

export const EVENT_LABELS: Record<string, string> = {
  created: 'Заявка создана',
  assigned: 'Назначена',
  reassigned: 'Переназначена',
  contact: 'Контакт',
  status: 'Смена статуса',
  deal: 'Создана сделка',
};

export interface Person {
  id: string;
  fullName: string;
}

/** Строка списка: без контактных данных клиента. */
export interface ApplicationItem {
  id: string;
  number: number;
  receivedAt: string;
  organization: string;
  inn: string;
  status: ApplicationStatus;
  assignee: Person | null;
  firstContactDueAt: string | null;
  firstContactAt: string | null;
  overdue: boolean;
  /** Имя другого АМ, у которого уже есть этот ИНН. */
  innElsewhere: string | null;
  /** В копии Core есть компания с этим ИНН — пора подтвердить связь. */
  companyMatch: boolean;
  companyId: string | null;
}

export interface ApplicationEvent {
  kind: string;
  at: string;
  staff: Person | null;
  channel: Channel | null;
  text: string | null;
  details: Record<string, unknown>;
}

export interface ApplicationCard extends ApplicationItem {
  channel: Channel;
  contactName: string;
  contactPhone: string;
  contactEmail: string;
  services: string;
  rejectReason: RejectReason | null;
  duplicateOf: number | null;
  closedAt: string | null;
  company: { id: string; name: string } | null;
  /** Согласие на обработку данных, переданное сервером сайта; у ручной заявки — null. */
  consent: { version: string; at: string } | null;
  events: ApplicationEvent[];
}

/**
 * Компания для связи. По компании другого АМ аккаунт-менеджер получает только ``owner``:
 * id, название и ИНН — ``null`` (ADR-0015).
 */
export interface CompanyOption {
  id: string | null;
  name: string | null;
  inn: string | null;
  owner: string | null;
  mine: boolean;
}

export interface ApplicationLinked extends ApplicationCard {
  movedTickets: number;
}

export type ApplicationsFilter = 'open' | 'all' | ApplicationStatus;

export interface NewApplication {
  channel: ManualChannel;
  receivedAt?: string;
  organization: string;
  inn: string;
  contactName: string;
  contactPhone: string;
  contactEmail: string;
  services: string;
}

export interface ApplicationContact {
  id: string;
  channel: ManualChannel;
  text: string;
}

export interface ApplicationClose {
  id: string;
  status: CloseStatus;
  rejectReason?: RejectReason;
  duplicateOf?: number;
}

export interface AssigneeOption extends Person {
  load: number;
}

const INN10 = [2, 4, 10, 3, 5, 9, 4, 6, 8];
const INN11 = [7, 2, 4, 10, 3, 5, 9, 4, 6, 8];
const INN12 = [3, 7, 2, 4, 10, 3, 5, 9, 4, 6, 8];

function checkDigit(digits: number[], weights: number[]): number {
  return (weights.reduce((sum, weight, i) => sum + weight * (digits[i] ?? 0), 0) % 11) % 10;
}

/** ИНН юрлица (10 цифр) или ИП (12 цифр) с верными контрольными цифрами — как на сервере. */
export function validInn(value: string): boolean {
  const compact = value.replace(/\s/g, '');
  if (!/^(\d{10}|\d{12})$/.test(compact)) {
    return false;
  }
  const d = Array.from(compact, Number);
  if (d.length === 10) {
    return checkDigit(d, INN10) === d[9];
  }
  return checkDigit(d, INN11) === d[10] && checkDigit(d, INN12) === d[11];
}

/** Из спама, дубля и отклонённой заявки сделку не создают (#212, как на сервере). */
export const NO_DEAL_STATUSES: ReadonlySet<ApplicationStatus> = new Set([
  'spam',
  'duplicate',
  'rejected',
]);

/** Номер сделки, созданной из заявки, по её журналу; null — сделки нет. */
export function dealNumberOf(app: Pick<ApplicationCard, 'events'>): string | null {
  const event = app.events.find((item) => item.kind === 'deal');
  const number = event?.details.deal;
  return typeof number === 'string' ? number : null;
}
