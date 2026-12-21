import type { TicketSummary } from '../ticket/model';
import type { StepRef, UserProgress } from '../user-progress/model';

// Значения совпадают с бэкендом: support.services.funnel (Stage, Signal).
export const STAGES = [
  'Заявка подана',
  'Организация проверена',
  'Пространство готово',
  'Администратор вошёл',
  'Первая ценность',
  'Приглашения отправлены',
  'Команда подключена',
  'Активирована',
  'Регулярная работа',
] as const;

export type StageIndex = 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8;

export const SIGNALS = ['failed', 'permission', 'stuck', 'ok'] as const;
export type Signal = (typeof SIGNALS)[number];

export const SIGNAL_LABELS: Record<Signal, string> = {
  failed: 'Попытка не удалась',
  permission: 'Нет прав',
  stuck: 'Застрял',
  ok: 'В норме',
};

export const NO_DATA_LABEL = 'Нет данных';

export interface PortfolioRow {
  id: string;
  name: string;
  inn: string;
  stage: StageIndex | null;
  daysOnStage: number | null;
  /** null — у компании нет данных для оценки. */
  signal: Signal | null;
  signalHint: string;
  actions7d: number;
  openTickets: number;
  hasBlockingTicket: boolean;
  lastContact: string | null;
  /** Видна, потому что сотрудник замещает её аккаунт-менеджера (#180). */
  onSubstitution: boolean;
}

/** Требует внимания: тот же признак, что поднимает компанию вверх портфеля (#180). */
export function needsAttention(row: Pick<PortfolioRow, 'signal' | 'hasBlockingTicket'>): boolean {
  return row.hasBlockingTicket || (row.signal !== null && row.signal !== 'ok');
}

export type Platform = 'web' | 'mobile';
// Статусы UserInvite в ASU-S-CORE (NEW, ACCEPTED, REJECTED, EXPIRED, REVOKED) и «без приглашения».
export type InviteStatus = 'new' | 'accepted' | 'rejected' | 'expired' | 'revoked' | 'none';

export const INVITE_LABELS: Record<InviteStatus, string> = {
  new: 'Отправлено',
  accepted: 'Принято',
  rejected: 'Отклонено',
  expired: 'Истекло',
  revoked: 'Отозвано',
  none: 'без приглашения',
};

export interface CompanyUser {
  id: string;
  name: string;
  role: string;
  invite: InviteStatus;
  lastLoginAt: string | null;
  platform: Platform | null;
  progress: UserProgress | null;
  /** Есть только в ответе для L3. */
  technical?: UserTechnical;
}

export interface ActivityCounter {
  module: string;
  days7: number;
  days30: number;
}

/** Порог «застрял» текущего этапа: нет порога, не рассчитан или срок. */
export type StageThreshold =
  { kind: 'none' } | { kind: 'not_calculated' } | { kind: 'due'; dueAt: string; isStuck: boolean };

export interface CompanyCard extends PortfolioRow {
  stageDates: (string | null)[];
  threshold: StageThreshold;
  users: CompanyUser[];
  activity: ActivityCounter[];
  /** Связанные заявки, видимые сотруднику (ADR-0015). */
  applications: { id: string; number: number }[];
}

/** Отметка руководителя об этапе 1 или 2; ``reachedAt: null`` — снять отметку. */
export interface StageMark {
  companyId: string;
  stage: 1 | 2;
  reachedAt: string | null;
}

/** Номера этапов, которые отмечает руководитель (как в ТЗ: 1 — «Заявка подана»). */
export const MANUAL_STAGES = [1, 2] as const;

export interface PortfolioQuery {
  signal?: Signal | undefined;
  stage?: StageIndex | undefined;
  query?: string | undefined;
}

/** Технические поля пользователя: сервер отдаёт их только специалисту L3. */
export interface UserTechnical {
  lastError: string | null;
  appVersion: string;
  device: string;
}

export interface UserPermissions {
  userId: string;
  name: string;
  /** null — роли ещё не приходят из ASU (#61). */
  roles: string[] | null;
  /** Права из ASU-S-CORE: модуль → включённые действия; с сервера — ещё название и область. */
  granted: { module: string; name?: string; scope?: string | null; actions: string[] }[];
}

/** «Почему отказано»: право, которого не хватило, и последняя смена прав пользователя. */
export interface Denial {
  userId: string;
  userName: string;
  at: string;
  action: string;
  missingPermission: string;
  lastChange: { at: string; by: string } | null;
  /** Права сменили меньше чем за 2 минуты до отказа: новые могли ещё не примениться. */
  mayNotBeApplied: boolean;
}

export interface CompanyPermissions {
  users: UserPermissions[];
  /** null — источника отказов ещё нет (#61). */
  denials: Denial[] | null;
  /** С сервера: всего пользователей и откуда читать следующую страницу (null — это последняя). */
  total?: number;
  nextOffset?: number | null;
}

export interface CompanyPermissionsQuery {
  companyId: string;
  offset: number;
}

export type ContactChannel = 'note' | 'call' | 'email' | 'in_app' | 'operator_message';

export const CONTACT_CHANNEL_LABELS: Record<ContactChannel, string> = {
  note: 'Заметка',
  call: 'Звонок',
  email: 'Письмо',
  in_app: 'Уведомление в приложении',
  operator_message: 'Сообщение аккаунт-менеджера: уведомление в приложении и письмо',
};

export interface ContactEntry {
  id: string;
  at: string;
  author: string;
  channel: ContactChannel;
  /** Кому адресован контакт; у заметки — нет. */
  recipient?: string;
  text: string;
  /** Контакт был о шаге; консоль сама отмечает, когда пользователь его сделал. */
  followUp: { step: string; doneAt: string | null } | null;
}

export interface CompanyContacts {
  tickets: TicketSummary[];
  entries: ContactEntry[];
}

/** Контакт по инициативе оператора: ответить пользователь может через обращение. */
export interface OperatorContact {
  companyId: string;
  userId: string;
  text: string;
  /** Шаг, ради которого контакт: сервер сам отметит, когда придёт событие этого шага. */
  followUp?: StepRef | undefined;
}
