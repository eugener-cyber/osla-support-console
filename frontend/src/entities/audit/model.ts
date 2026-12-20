/** Запись журнала доступа на экране аудитора (GET /api/v1/audit/view/, ADR-0003, #136). */
export interface AuditRow {
  seq: number;
  occurred_at: string;
  /** null — запись системы. */
  actor_id: string | null;
  actor_role: string;
  action: string;
  /** Только номер: аудитор не видит данных компаний (ADR-0002). */
  company_id: string | null;
  object_type: string;
  object_id: string;
  details: Record<string, unknown>;
  actionLabel: string;
  actorName: string;
}

export interface AuditAction {
  value: string;
  label: string;
}

export interface AuditPage {
  count: number;
  results: AuditRow[];
  actions: AuditAction[];
}

/** Фильтры экрана; actor — UUID сотрудника или «system». */
export interface AuditFilter {
  from?: string;
  to?: string;
  action?: string;
  actor?: string;
  company?: string;
  offset: number;
}

/** Итог проверки цепочки (GET /api/v1/audit/chain/). */
export interface ChainState {
  ok: boolean;
  entries: number;
  last_seq: number | null;
  last_hash: string | null;
  broken_seq: number | null;
  reason: string | null;
}

export const AUDIT_PAGE = 50;
export const SYSTEM_ACTOR = 'system';
