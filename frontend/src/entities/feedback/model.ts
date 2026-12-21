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
