import type { Tone } from '../../shared/ui/StatusChip';
import type { LinkedTicket } from '../problem/model';

/** Инцидент SEV (#249, ADR-0021): сбой, затронувший многих клиентов; плашка в продукте. */
export const INCIDENT_STATUSES = [
  'investigating',
  'identified',
  'monitoring',
  'resolved',
  'cancelled',
] as const;
export type IncidentStatus = (typeof INCIDENT_STATUSES)[number];

export const INCIDENT_STATUS_LABELS: Record<IncidentStatus, string> = {
  investigating: 'Расследуем',
  identified: 'Причина найдена',
  monitoring: 'Восстановлено, проверяем',
  resolved: 'Закрыт',
  cancelled: 'Отменён',
};

export const INCIDENT_STATUS_TONES: Record<IncidentStatus, Tone> = {
  investigating: 'new',
  identified: 'work',
  monitoring: 'work',
  resolved: 'done',
  cancelled: 'muted',
};

export const INCIDENT_ENDED: ReadonlySet<IncidentStatus> = new Set(['resolved', 'cancelled']);

/**
 * Переходы правкой — положительный список сервера (support/services/tickets.py,
 * INCIDENT_TARGETS). Закрыть и отменить — отдельными действиями.
 */
export const INCIDENT_TARGETS: Record<IncidentStatus, readonly IncidentStatus[]> = {
  investigating: ['identified', 'monitoring'],
  identified: ['monitoring'],
  monitoring: ['identified'],
  resolved: [],
  cancelled: [],
};

export const SEVERITIES = [1, 2, 3, 4] as const;
export type Severity = (typeof SEVERITIES)[number];

/** Подсказки у полей: тексты инцидента видят сотрудники всех компаний, плашку — их клиенты. */
export const INCIDENT_TEXT_HINT =
  'Без названий компаний, имён и контактов: текст видят все сотрудники.';
export const INCIDENT_NOTICE_HINT =
  'Текст плашки для пользователей продукта всех компаний: без названий компаний, имён и контактов.';
export const NOTICE_MAX = 500;

export interface IncidentUpdate {
  kind: 'update' | 'resolution' | 'cancel';
  text: string;
  authorName: string;
  sent: number;
  skipped: number;
  createdAt: string;
}

export interface IncidentListItem {
  id: string;
  number: number;
  severity: Severity;
  title: string;
  status: IncidentStatus;
  section: { code: string; name: string } | null;
  notice: string;
  problem: { id: string; number: number; title: string } | null;
  declaredByName: string;
  createdAt: string;
  endedAt: string | null;
  ticketCount: number;
  companyCount: number;
}

export interface Incident extends IncidentListItem {
  description: string;
  template: string;
  updates: IncidentUpdate[];
  /** Связанные обращения, видимые сотруднику; остальные — только числами (ADR-0021). */
  tickets: LinkedTicket[];
  hiddenTickets: number;
  hiddenCompanies: number;
}

/** Строка баннера у сотрудников: активные инциденты. */
export interface ActiveIncident {
  id: string;
  number: number;
  severity: Severity;
  title: string;
}

export interface IncidentQuery {
  status?: IncidentStatus | undefined;
  /** true — без завершённых. */
  active?: boolean | undefined;
}

export interface IncidentDraft {
  severity: Severity;
  title: string;
  notice: string;
  description: string;
  template: string;
  section: string | null;
  problem: string | null;
}

export interface IncidentChange {
  id: string;
  severity?: Severity | undefined;
  title?: string | undefined;
  notice?: string | undefined;
  description?: string | undefined;
  template?: string | undefined;
  section?: string | null | undefined;
  problem?: string | null | undefined;
  status?: Exclude<IncidentStatus, 'resolved' | 'cancelled'> | undefined;
}

/** Инцидент в карточке обращения: шаблон — для «Вставить шаблон в ответ». */
export interface IncidentRef {
  id: string;
  number: number;
  title: string;
  severity: Severity;
  status: IncidentStatus;
  template: string;
}
