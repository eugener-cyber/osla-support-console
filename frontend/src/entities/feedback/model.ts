import type { Tone } from '../../shared/ui/StatusChip';
/** Замечания сотрудников о консоли (#172, ADR-0016). */

export type FeedbackKind = 'bug' | 'net' | 'mesh' | 'idea' | 'feat';
export type FeedbackStatus = 'new' | 'work' | 'testing' | 'done' | 'reject';
export type FeedbackPriority = 'low' | 'normal' | 'high' | 'critical';

export const KIND_LABEL: Record<FeedbackKind, string> = {
  bug: 'Ошибка',
  net: 'Не хватает',
  mesh: 'Мешает',
  idea: 'Идея',
  feat: 'Функция',
};

export const KINDS = Object.keys(KIND_LABEL) as FeedbackKind[];

export const STATUS_LABEL: Record<FeedbackStatus, string> = {
  new: 'Запрос на исправление',
  work: 'В работе',
  testing: 'Исправлено',
  done: 'Принято',
  reject: 'Отклонено',
};

/** Тон плашки статуса замечания (#176). */
export const STATUS_TONE: Record<FeedbackStatus, Tone> = {
  new: 'new',
  work: 'work',
  testing: 'wait',
  done: 'done',
  reject: 'muted',
};

export const PRIORITY_LABEL: Record<FeedbackPriority, string> = {
  low: 'Низкий',
  normal: 'Обычный',
  high: 'Высокий',
  critical: 'Критичный',
};

export const TEXT_MIN = 3;
export const TEXT_MAX = 4000;

export interface NewFeedback {
  kind: FeedbackKind;
  text: string;
  route: string;
  appVersion: string;
  platform: string;
  clientLog: string;
  /** JPEG, уже ужатый до лимита сервера; null — без снимка. */
  screenshot: Blob | null;
}

export interface FeedbackItem {
  id: string;
  number: number;
  kind: FeedbackKind;
  status: FeedbackStatus;
  priority: FeedbackPriority;
  text: string;
  author: { id: string; fullName: string };
  route: string;
  hasScreenshot: boolean;
  createdAt: string;
  updatedAt: string;
}

export interface FeedbackEvent {
  kind: 'status' | 'priority' | 'comment';
  at: string;
  staff: { id: string; fullName: string };
  from: string | null;
  to: string | null;
  text: string | null;
}

export interface FeedbackCard extends FeedbackItem {
  note: string;
  appVersion: string;
  platform: string;
  clientLog: string;
  events: FeedbackEvent[];
  /** Сотрудник разбирает все замечания: руководитель или администратор. */
  manage: boolean;
  mine: boolean;
}

export interface FeedbackList {
  items: FeedbackItem[];
  total: number;
  counts: Record<FeedbackStatus, number>;
  manage: boolean;
}

export interface FeedbackChange {
  id: string;
  status?: FeedbackStatus;
  priority?: FeedbackPriority;
  note?: string;
  comment?: string;
}

export interface FeedbackAttention {
  items: { id: string; number: number; kind: 'fixed' | 'question' | 'new'; text: string }[];
  badge: number;
}

export const STATUSES = Object.keys(STATUS_LABEL) as FeedbackStatus[];
export const PRIORITIES = Object.keys(PRIORITY_LABEL) as FeedbackPriority[];

/** Адрес снимка: картинка с того же origin, CSP пускает ('self'). */
export function screenshotUrl(id: string): string {
  return `/api/v1/feedback/${id}/screenshot/`;
}
