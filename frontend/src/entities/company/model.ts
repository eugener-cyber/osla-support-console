import type { UserProgress } from '../user-progress/model';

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
}

export interface PortfolioQuery {
  signal?: Signal | undefined;
  stage?: StageIndex | undefined;
  query?: string | undefined;
}
