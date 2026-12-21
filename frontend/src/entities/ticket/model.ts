import type { Tone } from '../../shared/ui/StatusChip';
import type { FeedEvent } from '../feed/model';

// Статусы обращения на пилоте (решение Архитектора 16.12.2026).
export const TICKET_STATUSES = [
  'new',
  'in_progress',
  'waiting_user',
  'resolved',
  'closed',
] as const;
export type TicketStatus = (typeof TICKET_STATUSES)[number];

export const TICKET_STATUS_LABELS: Record<TicketStatus, string> = {
  new: 'Новое',
  in_progress: 'В работе',
  waiting_user: 'Ждёт пользователя',
  resolved: 'Решено',
  closed: 'Закрыто',
};

/** Тон плашки статуса обращения (#176). */
export const TICKET_STATUS_TONES: Record<TicketStatus, Tone> = {
  new: 'new',
  in_progress: 'work',
  waiting_user: 'wait',
  resolved: 'done',
  closed: 'muted',
};

export interface TicketSummary {
  id: string;
  number: number;
  subject: string;
  status: TicketStatus;
  blocking: boolean;
  createdAt: string;
}

// Типы обращения и норматив первого ответа — по документу поддержки OSLA (05A, раздел нормативов).
export const TICKET_TYPES = [
  'blocking',
  'technical',
  'consultation',
  'commercial',
  'proposal',
] as const;
export type TicketType = (typeof TICKET_TYPES)[number];

export const TICKET_TYPE_LABELS: Record<TicketType, string> = {
  blocking: 'Блокирующая проблема',
  technical: 'Технический вопрос',
  consultation: 'Консультация',
  commercial: 'Коммерческий вопрос',
  proposal: 'Предложение по развитию',
};

export const FIRST_RESPONSE_NORM: Record<TicketType, string> = {
  blocking: '1 рабочий час',
  technical: '4 рабочих часа',
  consultation: '4 рабочих часа',
  commercial: '4 рабочих часа',
  proposal: '2 рабочих дня',
};

/**
 * Норматив первого ответа: срок считает сервер по графику службы и производственному календарю.
 * unknown — в календаре нет нужных дат, срок не рассчитан (ADR-0009).
 */
export type FirstResponse =
  | { state: 'unknown'; dueAt: null }
  | { state: 'running'; dueAt: string }
  | { state: 'overdue'; dueAt: string }
  | { state: 'met'; dueAt: string | null; respondedAt: string };

export interface TicketMessage {
  id: string;
  at: string;
  from: 'user' | 'operator' | 'system';
  author: string;
  text: string;
}

export interface TicketQueueItem extends TicketSummary {
  type: TicketType;
  companyId: string;
  companyName: string;
  authorName: string;
  /** Пришло вне рабочего времени: пользователь получил автоответ, утром такие стоят первыми. */
  arrivedAfterHours: boolean;
  firstResponse: FirstResponse;
  /** Исполнитель; null — не назначен. */
  assigneeId: string | null;
  assigneeName: string | null;
}

export interface Ticket extends Omit<TicketQueueItem, 'assigneeId' | 'assigneeName'> {
  authorId: string;
  /** Контекст, прикреплённый при создании: роль, устройство и действия за 30 минут. */
  context: { role: string; device: string; events: FeedEvent[] };
  messages: TicketMessage[];
  /** Оценка помощи 1–5 ставит пользователь; оператор её только видит. */
  rating: 1 | 2 | 3 | 4 | 5 | null;
  closeReason: string | null;
}

/** Быстрые отборы очереди (#180): исполнитель я; срок первого ответа прошёл; пришли ночью. */
export const QUEUE_VIEWS = ['mine', 'overdue', 'night'] as const;
export type QueueView = (typeof QUEUE_VIEWS)[number];

export const QUEUE_VIEW_LABELS: Record<QueueView, string> = {
  mine: 'Мои',
  overdue: 'Просрочен норматив',
  night: 'Ночные',
};

export interface TicketQueueQuery {
  status?: TicketStatus | undefined;
  view?: QueueView | undefined;
  company?: string | undefined;
  /** none — без исполнителя; иначе id сотрудника. */
  assignee?: string | undefined;
  /** Сколько первых обращений очереди отдать: по умолчанию 50, не больше QUEUE_MAX_LIMIT. */
  limit?: number | undefined;
}

/** Страница очереди: первые обращения и сколько всего подходит под фильтр. */
export interface TicketQueuePage {
  count: number;
  /** Незакрытые по быстрым отборам; учитывают компанию и исполнителя, но не статус. */
  counts: Record<QueueView, number>;
  results: TicketQueueItem[];
}

/** Размер страницы и потолок сервера (support/api/tickets.py, QueuePagination). */
export const QUEUE_PAGE = 50;
export const QUEUE_MAX_LIMIT = 200;

/** Статусы, которые завершают работу с обращением: для них причина обязательна. */
export const FINAL_STATUSES: ReadonlySet<TicketStatus> = new Set(['resolved', 'closed']);

export const CLOSE_REASONS = [
  'Дана инструкция',
  'Исправлено',
  'Дефект передан в разработку',
  'Не воспроизводится',
  'Пользователь не ответил',
  'Дубликат',
] as const;

export interface TicketUpdate {
  id: string;
  status?: TicketStatus | undefined;
  type?: TicketType | undefined;
  closeReason?: string | undefined;
}
