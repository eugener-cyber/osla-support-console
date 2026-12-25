import type { IncidentRef } from '../incident/model';
import type { Tone } from '../../shared/ui/StatusChip';
import type { FeedEvent } from '../feed/model';

// Статусы обращения на пилоте (решение Архитектора 16.12.2026).
export const TICKET_STATUSES = [
  'new',
  'in_progress',
  'waiting_user',
  'waiting_staff',
  'resolved',
  'closed',
] as const;
export type TicketStatus = (typeof TICKET_STATUSES)[number];

export const TICKET_STATUS_LABELS: Record<TicketStatus, string> = {
  new: 'Новое',
  in_progress: 'В работе',
  waiting_user: 'Ждёт пользователя',
  waiting_staff: 'Ждём специалиста',
  resolved: 'Решено',
  closed: 'Закрыто',
};

/** Тон плашки статуса обращения (#176). */
export const TICKET_STATUS_TONES: Record<TicketStatus, Tone> = {
  new: 'new',
  in_progress: 'work',
  waiting_user: 'wait',
  waiting_staff: 'wait',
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
/**
 * Норматив первого ответа. Рабочие минуты (#265) считает сервер по графику и календарю:
 * null — календарь не знает нужных дат, тогда показывается только срок.
 */
export type FirstResponse =
  | { state: 'unknown'; dueAt: null }
  | {
      state: 'running' | 'overdue';
      dueAt: string;
      /** Рабочих минут до срока; после срока — отрицательное или 0 (ночь не тикает). */
      workMinutesLeft: number | null;
      /** Рабочих минут от создания до срока. */
      workMinutesTotal: number | null;
    }
  | {
      state: 'met';
      dueAt: string | null;
      respondedAt: string;
      /** За сколько рабочих минут дан первый ответ. */
      workMinutesSpent: number | null;
    };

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
  /** Раздел продукта (#224); null — ещё не определён. */
  section: { code: string; name: string } | null;
}

/** Раздел продукта из справочника (#224): скрытый не выбирается, но у старых обращений остаётся. */
export interface ProductSection {
  code: string;
  name: string;
  position: number;
  active: boolean;
}

/**
 * Событие истории обращения (#224): коды «было/стало»; сотрудник null — клиент или система.
 * У проблемы (#226) значение — номер «P-N», у инцидента SEV (#249) — «INC-N».
 */
export interface TicketEvent {
  at: string;
  kind:
    | 'status'
    | 'type'
    | 'section'
    | 'problem'
    | 'incident'
    | 'merge'
    /** Исполнитель: в `before` и `after` — имена (#285, П4). */
    | 'assignee'
    | 'queue';
  before: string;
  after: string;
  staffName: string | null;
  note: string;
}

/** Очередь обращения (#285, ADR-0025). `commercial` разбирают коммерческие специалисты. */
export type TicketQueue = (typeof TICKET_QUEUES)[number];

export const TICKET_QUEUES = ['owner', 'technical', 'commercial'] as const;
export const TICKET_QUEUE_LABELS: Record<TicketQueue, string> = {
  owner: 'Аккаунт-менеджер компании',
  technical: 'Техническая',
  commercial: 'Коммерческая',
};

/** Куда уйдёт обращение при смене типа (GET tickets/{id}/transfer/, П4). */
export interface TicketTransfer {
  /** Очередь другая: нужна заметка. */
  moves: boolean;
  queue: TicketQueue;
  /** null — назначить некому: обращение увидит руководитель. */
  assigneeName: string | null;
}

/** Кому может быть назначено обращение (GET tickets/assignees/, #285); `role` — код роли. */
export interface TicketAssignee {
  id: string;
  fullName: string;
  role: string;
  /** false — заблокирован или сменил роль, но незакрытые обращения ещё за ним (#326). */
  active: boolean;
}

/** Смена исполнителя руководителем (PUT tickets/{id}/assignee/, П5). */
export interface TicketReassign {
  id: string;
  assignee: string;
  assigneeNote: string;
}

/** Краткая карточка компании в обращении (#285): её видит и роль без доступа к компаниям. */
export interface TicketCompanyCard {
  name: string;
  /** Пустая строка — ИНН неизвестен. */
  inn: string;
  stage: number | null;
  operatorName: string | null;
}

export interface Ticket extends TicketQueueItem {
  queue: TicketQueue;
  companyCard: TicketCompanyCard;
  authorId: string;
  /** Контекст, прикреплённый при создании: роль, устройство и действия за 30 минут. */
  context: { role: string; device: string; events: FeedEvent[] };
  messages: TicketMessage[];
  /** Оценка помощи 1–5 ставит пользователь; оператор её только видит. */
  rating: 1 | 2 | 3 | 4 | 5 | null;
  closeReason: string | null;
  history: TicketEvent[];
  /** Проблема продукта, к которой относится обращение (#226). */
  problem: { id: string; number: number; title: string } | null;
  /** Инцидент SEV (#249): обращение привязано либо к проблеме, либо к инциденту. */
  incident: IncidentRef | null;
  /** Основное обращение, если это объединённый дубль (#277, ADR-0024). */
  mergedInto: MergedRef | null;
  /** Присоединённые дубли основного; их сообщения остаются в них. */
  merged: (MergedRef & { subject: string })[];
}

/** Ссылка на обращение при объединении дублей (#277). */
export interface MergedRef {
  id: string;
  number: number;
}

/**
 * Событие объединения (#277) по-русски. Сервер пишет у дубля «#N» (основное), у основного
 * «+#N» (дубль); при отмене то же значение уходит в «было», «стало» пустое.
 */
export function mergeEventText(event: Pick<TicketEvent, 'before' | 'after'>): string {
  const ref = event.after === '' ? event.before : event.after;
  const joined = ref.startsWith('+#');
  const number = ref.replace(/^\+?#/, '');
  if (event.after === '') {
    return joined ? `Отсоединено № ${number}` : `Отсоединено от № ${number}`;
  }
  return joined ? `Присоединено № ${number}` : `Объединено с № ${number}`;
}

/** Быстрые отборы очереди (#180): исполнитель я; срок первого ответа прошёл; пришли ночью. */
export const QUEUE_VIEWS = ['mine', 'overdue', 'night', 'specialist'] as const;
export type QueueView = (typeof QUEUE_VIEWS)[number];

export const QUEUE_VIEW_LABELS: Record<QueueView, string> = {
  mine: 'Мои',
  overdue: 'Просрочен норматив',
  night: 'Ночные',
  specialist: 'Ждём специалиста',
};

/** Отбор очереди по дате создания: 30 — период дашборда. */
export const QUEUE_CREATED = ['7', '30'] as const;
export type QueueCreated = (typeof QUEUE_CREATED)[number];

export interface TicketQueueQuery {
  status?: TicketStatus | undefined;
  view?: QueueView | undefined;
  company?: string | undefined;
  /** none — без исполнителя; иначе id сотрудника. */
  assignee?: string | undefined;
  /** none — без раздела; иначе код раздела продукта. */
  section?: string | undefined;
  /** Созданные за последние N дней (#244); решённые и закрытые среди них не скрываются. */
  created?: QueueCreated | undefined;
  /** Очередь обращения (#285, П6): с ней счётчики по сроку показывают и чужие темы. */
  queue?: TicketQueue | undefined;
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

/** Заметка «кого ждём» (#225): обязательна для waiting_staff, предел сервера. */
export const WAITING_NOTE_MAX = 300;

export const CLOSE_REASONS = [
  'Дана инструкция',
  'Исправлено',
  'Дефект передан в разработку',
  'Не воспроизводится',
  'Пользователь не ответил',
  'Дубликат',
] as const;

/**
 * Куда оператор может перевести обращение — зеркало `_OPERATOR_TARGETS` сервера
 * (support/services/tickets.py). В тот же статус перевода нет: сервер отвечает отказом. Из
 * «Решено» — только в «Закрыто»: заново открывает пользователь своим ответом.
 */
export const OPERATOR_TARGETS: Record<TicketStatus, readonly TicketStatus[]> = {
  new: ['in_progress', 'waiting_user', 'waiting_staff', 'resolved', 'closed'],
  in_progress: ['waiting_user', 'waiting_staff', 'resolved', 'closed'],
  waiting_user: ['in_progress', 'waiting_staff', 'resolved', 'closed'],
  waiting_staff: ['in_progress', 'resolved', 'closed'],
  resolved: ['closed'],
  closed: [],
};

export interface TicketUpdate {
  id: string;
  status?: TicketStatus | undefined;
  type?: TicketType | undefined;
  closeReason?: string | undefined;
  /** Кого или чего ждём — только для «Ждём специалиста» (#225); видят только сотрудники. */
  waitingNote?: string | undefined;
  /** Почему передаём — если новый тип другой очереди (#285, П4); видят только сотрудники. */
  transferNote?: string | undefined;
  /** Очередь из предпросмотра: правила успели смениться — сервер откажет. */
  transferQueue?: TicketQueue | undefined;
}

export const TRANSFER_NOTE_MAX = 300;
export const ASSIGNEE_NOTE_MAX = 300;

/** Сообщение списку обращений: переданное больше не видно (состояние перехода). */
export interface TransferNotice {
  transferredTo: TicketQueue;
}

/** Значение события истории по-русски: статус и тип — по подписям, раздел — по справочнику. */
export function eventValue(
  event: Pick<TicketEvent, 'kind'>,
  code: string,
  sections: readonly Pick<ProductSection, 'code' | 'name'>[],
): string {
  if (code === '') {
    return '—';
  }
  // Коды от сервера: неизвестный (новый статус раньше фронта) показывается как есть.
  const labels: Partial<Record<string, string>> =
    event.kind === 'status'
      ? TICKET_STATUS_LABELS
      : event.kind === 'type'
        ? TICKET_TYPE_LABELS
        : event.kind === 'queue'
          ? TICKET_QUEUE_LABELS
          : {};
  if (event.kind !== 'section') {
    return labels[code] ?? code;
  }
  return sections.find((row) => row.code === code)?.name ?? code;
}

/** Сколько обращений можно выбрать для одного группового действия (#267, ADR-0023). */
export const BULK_LIMIT = 100;

/** Групповое действие: статус, привязка, объединение дублей, исполнитель. */
export type BulkRequest =
  | {
      action: 'status';
      ids: string[];
      status: TicketStatus;
      closeReason?: string | undefined;
      waitingNote?: string | undefined;
    }
  | { action: 'incident'; ids: string[]; incident: string }
  | { action: 'problem'; ids: string[]; problem: string }
  /** Объединение дублей одного клиента (#277): `main` — основное, в `ids` не входит. */
  | { action: 'merge'; ids: string[]; main: string }
  /** Смена исполнителя (#285, П5): только руководитель. */
  | { action: 'assignee'; ids: string[]; assignee: string; assigneeNote: string };

/** Итог: что сделано и что отказало; у невидимого обращения номера нет. */
export interface BulkResult {
  operation: string;
  done: { id: string; number: number; unchanged: boolean }[];
  failed: { id: string; number: number | null; reason: string }[];
}
