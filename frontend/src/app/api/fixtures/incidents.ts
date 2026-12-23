// Инциденты SEV в имитации сервера (#249, ADR-0021): те же права, переходы и видимость.
import {
  type ActiveIncident,
  type Incident,
  type IncidentChange,
  type IncidentDraft,
  INCIDENT_ENDED,
  type IncidentListItem,
  type IncidentQuery,
  type IncidentRef,
  INCIDENT_TARGETS,
  type IncidentUpdate,
  NOTICE_MAX,
  SEVERITIES,
} from '../../../entities/incident/model';
import type { LinkedTicket } from '../../../entities/problem/model';
import { FINAL_STATUSES, type Ticket } from '../../../entities/ticket/model';
import { visibleCompanies } from './companies';
import { ForbiddenError, ValidationError } from './errors';
import { getProblem, me } from './problems';
import { sectionFor } from './sections';
import { operatorLevel } from './session';
import { TICKETS } from './tickets';

type StoredIncident = Omit<
  Incident,
  'tickets' | 'hiddenTickets' | 'hiddenCompanies' | 'ticketCount' | 'companyCount'
>;

let incidents: StoredIncident[] = [];
let nextNumber = 1;

/** Только для тестов: пустой реестр. */
export function resetIncidents(): void {
  incidents = [];
  nextNumber = 1;
}

function readable(): void {
  if (!['L2', 'L3', 'lead'].includes(operatorLevel())) {
    throw new ForbiddenError('Нет доступа к обращениям клиентов');
  }
}

function manager(): void {
  readable();
  if (!['L3', 'lead'].includes(operatorLevel())) {
    throw new ForbiddenError('Инцидентами управляют руководитель и инженер L3');
  }
}

const linked = (id: string): Ticket[] => TICKETS.filter((ticket) => ticket.incident?.id === id);
const visibleIds = () => new Set(visibleCompanies().map((company) => company.id));

function counted(incident: StoredIncident): IncidentListItem {
  const tickets = linked(incident.id);
  return {
    id: incident.id,
    number: incident.number,
    severity: incident.severity,
    title: incident.title,
    status: incident.status,
    section: incident.section,
    notice: incident.notice,
    // Проблема читается заново, как сервер по FK: заголовок после правки проблемы свежий.
    problem: incident.problem && problemRef(incident.problem.id),
    declaredByName: incident.declaredByName,
    createdAt: incident.createdAt,
    endedAt: incident.endedAt,
    ticketCount: tickets.length,
    companyCount: new Set(tickets.map((ticket) => ticket.companyId)).size,
  };
}

/** Обращение читает инцидент заново, как сервер по FK: статус и шаблон всегда свежие. */
function ref({ id, number, title, severity, status, template }: StoredIncident): IncidentRef {
  return { id, number, title, severity, status, template };
}

function sync(incident: StoredIncident): void {
  for (const ticket of linked(incident.id)) {
    ticket.incident = ref(incident);
  }
}

function card(incident: StoredIncident): Incident {
  sync(incident);
  const ids = visibleIds();
  const visible = linked(incident.id).filter((ticket) => ids.has(ticket.companyId));
  const tickets: LinkedTicket[] = visible.map((ticket) => ({
    id: ticket.id,
    number: ticket.number,
    subject: ticket.subject,
    status: ticket.status,
    companyName: ticket.companyName,
  }));
  const list = counted(incident);
  return {
    ...list,
    description: incident.description,
    template: incident.template,
    updates: structuredClone(incident.updates),
    tickets,
    hiddenTickets: list.ticketCount - tickets.length,
    hiddenCompanies: list.companyCount - new Set(visible.map((ticket) => ticket.companyId)).size,
  };
}

function find(id: string): StoredIncident | undefined {
  return incidents.find((row) => row.id === id);
}

function sectionRef(code: string | null, current: string | null) {
  if (code === null) {
    return null;
  }
  const section = sectionFor(code, current);
  return { code: section.code, name: section.name };
}

function problemRef(id: string | null) {
  if (id === null) {
    return null;
  }
  const problem = getProblem(id);
  if (!problem) {
    throw new ValidationError('Такой проблемы нет');
  }
  return { id: problem.id, number: problem.number, title: problem.title };
}

function checkTexts(change: Partial<IncidentDraft>): void {
  if (change.title?.trim() === '') {
    throw new ValidationError('Нужен заголовок');
  }
  if (change.notice !== undefined) {
    if (change.notice.trim() === '') {
      throw new ValidationError('Нужен текст плашки');
    }
    if (change.notice.length > NOTICE_MAX) {
      throw new ValidationError(`Текст плашки — не длиннее ${String(NOTICE_MAX)} символов`);
    }
  }
  if (change.severity !== undefined && !SEVERITIES.includes(change.severity)) {
    throw new ValidationError('Класс — от 1 до 4');
  }
}

export function getIncidents(query: IncidentQuery): IncidentListItem[] {
  readable();
  return incidents
    .filter(
      (row) =>
        (query.status === undefined || row.status === query.status) &&
        (query.active !== true || !INCIDENT_ENDED.has(row.status)),
    )
    .sort((a, b) => b.number - a.number)
    .map(counted);
}

export function getIncident(id: string): Incident | null {
  readable();
  const incident = find(id);
  return incident ? card(incident) : null;
}

/** Баннер у сотрудников: активные, сначала серьёзнее, внутри класса — новее. */
export function getActiveIncidents(): ActiveIncident[] {
  readable();
  return incidents
    .filter((row) => !INCIDENT_ENDED.has(row.status))
    .sort((a, b) => a.severity - b.severity || b.number - a.number)
    .map(({ id, number, severity, title }) => ({ id, number, severity, title }));
}

export function createIncident(draft: IncidentDraft): Incident {
  manager();
  checkTexts(draft);
  const at = new Date().toISOString();
  const incident: StoredIncident = {
    id: `inc${String(nextNumber)}`,
    number: nextNumber,
    severity: draft.severity,
    title: draft.title.trim(),
    notice: draft.notice.trim(),
    description: draft.description,
    template: draft.template,
    section: sectionRef(draft.section, null),
    problem: problemRef(draft.problem),
    status: 'investigating',
    declaredByName: me().name,
    createdAt: at,
    endedAt: null,
    updates: [],
  };
  nextNumber += 1;
  incidents = [...incidents, incident];
  return card(incident);
}

export function updateIncident(change: IncidentChange): Incident | null {
  manager();
  const incident = find(change.id);
  if (!incident) {
    return null;
  }
  if (INCIDENT_ENDED.has(incident.status)) {
    throw new ValidationError('Инцидент завершён: правок нет');
  }
  // Сначала все проверки, потом изменения: как на сервере, отказ ничего не меняет.
  checkTexts(change);
  if (
    change.status !== undefined &&
    change.status !== incident.status &&
    !INCIDENT_TARGETS[incident.status].includes(change.status)
  ) {
    throw new ValidationError('Нельзя перевести инцидент в этот статус');
  }
  const section =
    change.section === undefined
      ? incident.section
      : sectionRef(change.section, incident.section?.code ?? null);
  const problem = change.problem === undefined ? incident.problem : problemRef(change.problem);
  incident.status = change.status ?? incident.status;
  incident.severity = change.severity ?? incident.severity;
  incident.title = change.title?.trim() ?? incident.title;
  incident.notice = change.notice?.trim() ?? incident.notice;
  incident.description = change.description ?? incident.description;
  incident.template = change.template ?? incident.template;
  incident.section = section;
  incident.problem = problem;
  return card(incident);
}

function feed(incident: StoredIncident, kind: IncidentUpdate['kind'], text: string, sent: number) {
  incident.updates = [
    ...incident.updates,
    { kind, text, authorName: me().name, sent, skipped: 0, createdAt: new Date().toISOString() },
  ];
}

/**
 * Ход работ или итог во все открытые привязанные обращения. Упрощение имитации: удалённых
 * компаний и заблокированных авторов в ней нет, поэтому `skipped` всегда 0.
 */
function deliver(id: string, text: string, resolve: boolean): Incident | null {
  manager();
  const incident = find(id);
  if (!incident) {
    return null;
  }
  if (INCIDENT_ENDED.has(incident.status)) {
    throw new ValidationError('Инцидент завершён: сообщений больше нет');
  }
  if (resolve && incident.status !== 'monitoring') {
    throw new ValidationError(
      'Закрыть можно после проверки восстановления: статус «Восстановлено, проверяем»',
    );
  }
  if (text.trim() === '') {
    throw new ValidationError('Нужен текст сообщения');
  }
  const at = new Date().toISOString();
  const open = linked(id).filter((ticket) => !FINAL_STATUSES.has(ticket.status));
  for (const ticket of open) {
    ticket.messages = [
      ...ticket.messages,
      {
        id: `m-${ticket.id}-${String(ticket.messages.length + 1)}`,
        at,
        from: 'operator',
        author: me().name,
        text,
      },
    ];
    if (resolve) {
      ticket.history = [
        ...ticket.history,
        {
          at,
          kind: 'status',
          before: ticket.status,
          after: 'resolved',
          staffName: me().name,
          note: '',
        },
      ];
      ticket.status = 'resolved';
      ticket.closeReason = 'Исправлено';
    }
  }
  feed(incident, resolve ? 'resolution' : 'update', text, open.length);
  if (resolve) {
    incident.status = 'resolved';
    incident.endedAt = at;
  }
  return card(incident);
}

export function postIncidentUpdate({ id, message }: { id: string; message: string }) {
  return deliver(id, message, false);
}

export function resolveIncident({
  id,
  message,
  verified,
}: {
  id: string;
  message: string;
  verified: boolean;
}): Incident | null {
  if (!verified) {
    manager();
    throw new ValidationError('Закрыть можно, только проверив восстановление');
  }
  return deliver(id, message, true);
}

export function cancelIncident({ id, reason }: { id: string; reason: string }): Incident | null {
  manager();
  const incident = find(id);
  if (!incident) {
    return null;
  }
  if (INCIDENT_ENDED.has(incident.status)) {
    throw new ValidationError('Инцидент уже завершён');
  }
  if (reason.trim() === '') {
    throw new ValidationError('Нужна причина отмены');
  }
  if (linked(id).some((ticket) => !FINAL_STATUSES.has(ticket.status))) {
    throw new ValidationError('Сначала отвяжите открытые обращения');
  }
  feed(incident, 'cancel', reason, 0);
  incident.status = 'cancelled';
  incident.endedAt = new Date().toISOString();
  return card(incident);
}

/** Привязка обращения к инциденту (#249): правила и события истории — как на сервере. */
export function setTicketIncident({
  id,
  incident: incidentId,
}: {
  id: string;
  incident: string | null;
}): Ticket | null {
  readable();
  const ticket = TICKETS.find((row) => row.id === id && visibleIds().has(row.companyId));
  if (!ticket) {
    return null;
  }
  const at = new Date().toISOString();
  const event = (kind: 'incident' | 'status', before: string, after: string, note = '') => {
    ticket.history = [...ticket.history, { at, kind, before, after, staffName: me().name, note }];
  };
  if (incidentId === null) {
    if (ticket.incident !== null) {
      event('incident', `INC-${String(ticket.incident.number)}`, '');
      if (ticket.status === 'waiting_staff') {
        event('status', ticket.status, 'in_progress');
        ticket.status = 'in_progress';
      }
      ticket.incident = null;
    }
    return structuredClone(ticket);
  }
  const incident = find(incidentId);
  if (!incident) {
    return null;
  }
  if (ticket.incident?.id === incident.id) {
    return structuredClone(ticket);
  }
  if (ticket.incident !== null) {
    throw new ValidationError('Обращение уже относится к другому инциденту: сначала отвяжите');
  }
  if (ticket.problem !== null) {
    throw new ValidationError('Обращение привязано к проблеме: сначала отвяжите');
  }
  if (INCIDENT_ENDED.has(incident.status)) {
    throw new ValidationError('Инцидент завершён: привязать нельзя');
  }
  if (FINAL_STATUSES.has(ticket.status)) {
    throw new ValidationError('Решённое или закрытое обращение к инциденту не привязывается');
  }
  const number = `INC-${String(incident.number)}`;
  event('incident', '', number);
  if (ticket.status !== 'waiting_staff') {
    event('status', ticket.status, 'waiting_staff', `Инцидент ${number}`);
    ticket.status = 'waiting_staff';
  }
  ticket.incident = ref(incident);
  return structuredClone(ticket);
}
