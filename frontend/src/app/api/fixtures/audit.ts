// Журнал доступа в имитации сервера: те же фильтры и порядок, что в support/api/audit.py (#136).
import {
  AUDIT_PAGE,
  type AuditAction,
  type AuditFilter,
  type AuditPage,
  type AuditRow,
  type ChainState,
  SYSTEM_ACTOR,
} from '../../../entities/audit/model';
import { ForbiddenError } from './errors';
import { operatorLevel } from './session';

const ACTIONS: AuditAction[] = [
  { value: 'company_viewed', label: 'Просмотр данных компании' },
  { value: 'dashboard_viewed', label: 'Просмотр дашборда' },
  { value: 'staff_login', label: 'Вход сотрудника' },
  { value: 'event_retried', label: 'Повторная обработка события' },
  { value: 'audit_viewed', label: 'Просмотр журнала доступа' },
];

const ANNA = 'op-anna';
const BORIS = 'op-boris';
const COMPANY = '5b1c2d3e-0000-4000-8000-000000000001';

function entry(
  seq: number,
  action: string,
  actor: [string, string, string] | null,
  company: string | null = null,
): AuditRow {
  return {
    seq,
    occurred_at: `2026-12-20T0${String(seq)}:00:00Z`,
    actor_id: actor?.[0] ?? null,
    actor_role: actor?.[1] ?? 'system',
    action,
    company_id: company,
    object_type: company ? 'support.clientcompany' : '',
    object_id: company ?? '',
    details: {},
    actionLabel: ACTIONS.find((item) => item.value === action)?.label ?? action,
    actorName: actor?.[2] ?? 'Система',
  };
}

function seed(): AuditRow[] {
  return [
    entry(1, 'staff_login', [ANNA, 'operator', 'Анна Смирнова']),
    entry(2, 'company_viewed', [ANNA, 'operator', 'Анна Смирнова'], COMPANY),
    entry(3, 'event_retried', null),
    entry(4, 'company_viewed', [BORIS, 'operator', 'Борис Петров'], COMPANY),
    entry(5, 'dashboard_viewed', [BORIS, 'operator', 'Борис Петров']),
  ];
}

let rows = seed();

/** Только для тестов: вернуть журнал имитации в исходное состояние. */
export function resetAudit(): void {
  rows = seed();
}

/** Как IsAuditor на сервере. */
function onlyAuditor(): void {
  if (operatorLevel() !== 'auditor') {
    throw new ForbiddenError('Журнал доступа доступен только аудитору ИБ');
  }
}

function matches(row: AuditRow, filter: AuditFilter): boolean {
  const at = Date.parse(row.occurred_at);
  const actor = filter.actor === SYSTEM_ACTOR ? null : filter.actor;
  return (
    (filter.from === undefined || at >= Date.parse(filter.from)) &&
    (filter.to === undefined || at < Date.parse(filter.to)) &&
    (filter.action === undefined || row.action === filter.action) &&
    (filter.actor === undefined || row.actor_id === actor) &&
    (filter.company === undefined || row.company_id === filter.company)
  );
}

export function getAuditView(filter: AuditFilter): AuditPage {
  onlyAuditor();
  const found = rows.filter((row) => matches(row, filter)).sort((a, b) => b.seq - a.seq);
  return {
    count: found.length,
    results: found.slice(filter.offset, filter.offset + AUDIT_PAGE),
    actions: ACTIONS,
  };
}

export function checkAuditChain(): ChainState {
  onlyAuditor();
  return {
    ok: true,
    entries: rows.length,
    last_seq: rows.length,
    last_hash: 'a'.repeat(64),
    broken_seq: null,
    reason: null,
  };
}
