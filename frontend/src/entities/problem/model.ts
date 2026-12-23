import type { Tone } from '../../shared/ui/StatusChip';
import type { TicketStatus } from '../ticket/model';

/** Проблема продукта (#226, ADR-0020): дефект, к которому относятся несколько обращений. */
export const PROBLEM_STATUSES = ['open', 'in_development', 'fixed', 'closed'] as const;
export type ProblemStatus = (typeof PROBLEM_STATUSES)[number];

export const PROBLEM_STATUS_LABELS: Record<ProblemStatus, string> = {
  open: 'Открыта',
  in_development: 'Передана в разработку',
  fixed: 'Исправлена',
  closed: 'Закрыта',
};

export const PROBLEM_STATUS_TONES: Record<ProblemStatus, Tone> = {
  open: 'new',
  in_development: 'work',
  fixed: 'done',
  closed: 'muted',
};

/** Переходы по положительному списку сервера (support/services/tickets.py, PROBLEM_TARGETS). */
export const PROBLEM_TARGETS: Record<ProblemStatus, readonly ProblemStatus[]> = {
  open: ['in_development', 'fixed', 'closed'],
  in_development: ['fixed', 'closed'],
  fixed: ['in_development', 'closed'],
  closed: [],
};

/** Подсказка у полей: текст проблемы видят сотрудники всех компаний. */
export const PROBLEM_TEXT_HINT =
  'Без названий компаний, имён и контактов: текст видят все сотрудники.';

export interface ProblemListItem {
  id: string;
  number: number;
  title: string;
  status: ProblemStatus;
  section: { code: string; name: string } | null;
  devTask: string;
  authorName: string;
  createdAt: string;
  ticketCount: number;
  companyCount: number;
}

export interface LinkedTicket {
  id: string;
  number: number;
  subject: string;
  status: TicketStatus;
  companyName: string;
}

export interface Problem extends ProblemListItem {
  description: string;
  authorId: string;
  /** Связанные обращения, видимые сотруднику; остальные — только числами. */
  tickets: LinkedTicket[];
  hiddenTickets: number;
  hiddenCompanies: number;
}

export interface ProblemQuery {
  status?: ProblemStatus | undefined;
  /** none — без раздела. */
  section?: string | undefined;
  /** Часть заголовка или номер (P-12, p12, 12); сервер отдаёт не больше PROBLEM_SEARCH_LIMIT. */
  search?: string | undefined;
  /** true — без закрытых. */
  open?: boolean | undefined;
}

/** Сколько строк сервер отдаёт на поиск (#245). */
export const PROBLEM_SEARCH_LIMIT = 20;

export interface ProblemDraft {
  title: string;
  description: string;
  section: string | null;
  devTask: string;
}

export interface ProblemChange {
  id: string;
  title?: string | undefined;
  description?: string | undefined;
  section?: string | null | undefined;
  devTask?: string | undefined;
  status?: ProblemStatus | undefined;
}

export interface NotifyResult {
  notified: number;
  skipped: number;
}
