import type { TicketQueue, TicketType } from '../ticket/model';

// Дашборд руководителя на пилоте: абсолютные числа и список случаев, без долей и рейтинга
// операторов — на 1–2 компаниях доли ничего не значат (ТЗ, «Дашборд руководителя»).

export interface ServiceSummary {
  openTickets: number;
  overdueTickets: number;
  companiesWithoutOwner: number;
  stuckCompanies: number;
  /** Открытые заявки без первого контакта — то же число, что на пункте меню «Заявки». */
  applicationsWithoutContact: number;
}

/** Строка оператора. «x из y» — именно абсолютные числа, без процентов. */
export interface OperatorRow {
  id: string;
  name: string;
  /** Нагрузка. */
  companies: number;
  openTickets: number;
  /** Скорость и норматив первого ответа; медиана в рабочих минутах, null — ответов не было. */
  firstResponseMedianMinutes: number | null;
  normMet: number;
  normTotal: number;
  /** Качество. */
  resolvedFirstTime: number;
  reopened: number;
  escalated: number;
  ratingCount: number;
  ratingSum: number;
  /** Результат для клиента. */
  companiesActivated: number;
  blockersRemoved: number;
  signalsReacted: number;
  signalsTotal: number;
  /** Заявки: получено, первый контакт в срок x из y, из них компании дошли до «Активирована». */
  applicationsReceived: number;
  contactOnTime: number;
  contactTotal: number;
  applicationsActivated: number;
}

export type AttentionKind =
  'overdue_ticket' | 'overdue_application' | 'stuck_company' | 'failed_attempt' | 'no_owner';

export const ATTENTION_LABELS: Record<AttentionKind, string> = {
  overdue_ticket: 'Просрочен ответ',
  overdue_application: 'Просрочен первый контакт',
  stuck_company: 'Компания застряла',
  failed_attempt: 'Пользователь не смог',
  no_owner: 'Нет ответственного',
};

/** Очередь внимания: что требует вмешательства сегодня. */
export interface AttentionItem {
  id: string;
  kind: AttentionKind;
  title: string;
  /** Путь внутри консоли: обращение, заявка или карточка компании. */
  link: string;
  operatorName: string | null;
}

/** Доля «x из y»; при y = 0 экран показывает «—». */
export interface Share {
  count: number;
  total: number;
}

/**
 * Показатели качества по истории обращений (#227, ADR-0013): по видимым сотруднику компаниям.
 * null — истории за период нет (история началась позже начала периода): экран показывает «—».
 */
export interface Quality {
  historySince: string | null;
  /** Медиана рабочих минут от создания до первого «Решено». */
  resolutionMedianMinutes: number | null;
  handedOver: Share | null;
  reopened: Share | null;
  backlogNow: number;
  backlogAtStart: number | null;
  /** Топ-5 разделов по обращениям периода; «Без раздела» — отдельно. */
  sections: { code: string; name: string; count: number }[];
  noSection: number;
  /** Время до первой ценности (#243): медиана минут по часам от «Пространство готово» до
   * «Первая ценность» у компаний, дошедших до неё за период. От истории обращений не зависит. */
  timeToFirstValue: { medianMinutes: number | null; companies: number };
}

/** Инженер или коммерческий специалист за период (#285, П6): абсолютные числа. */
export interface SpecialistRow {
  id: string;
  name: string;
  role: string;
  received: number;
  normMet: number;
  normTotal: number;
  resolved: number;
  /** Переведены от него в другую очередь. */
  movedAway: number;
}

/** Переведено в другую очередь до решения: мера точности тем в форме, а не работы людей. */
export interface Transfers extends Share {
  /** Начало счёта, если история переводов короче периода. */
  since: string | null;
  rows: { type: TicketType; from: TicketQueue; to: TicketQueue; count: number }[];
}

export interface Dashboard {
  /** Руководитель видит всю службу, оператор — только себя. */
  scope: 'service' | 'own';
  summary: ServiceSummary;
  operators: OperatorRow[];
  attention: AttentionItem[];
  quality: Quality;
  /** Только руководителю, остальным — null. */
  specialists: SpecialistRow[] | null;
  transfers: Transfers | null;
}
