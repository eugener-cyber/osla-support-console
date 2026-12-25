import type { Person } from '../../../entities/staffing/model';
import { ENGINEERS } from './escalations';
import { queueOf } from './routing';
import {
  type CompanyCard,
  type CompanyContacts,
  type CompanyPermissions,
  type ContactEntry,
  type OperatorContact,
  type PortfolioQuery,
  type PortfolioRow,
  type StageMark,
  SIGNALS,
  STAGES,
} from '../../../entities/company/model';
import { visibleCompanies } from './companies';
import { DETAILS } from './companyDetails';
import { FAILURE_KINDS, type UserFeed, type UserFeedQuery } from '../../../entities/feed/model';
import type { Dashboard } from '../../../entities/dashboard/model';
import {
  CLOSE_REASONS,
  FINAL_STATUSES,
  type Ticket,
  type TicketQueueItem,
  type TicketQueuePage,
  type TicketQueueQuery,
  QUEUE_MAX_LIMIT,
  QUEUE_PAGE,
  QUEUE_VIEWS,
  type QueueView,
  OPERATOR_TARGETS,
  type TicketStatus,
  type TicketUpdate,
  type BulkRequest,
  type BulkResult,
  type TicketQueue,
  type TicketAssignee,
  type TicketReassign,
  type TicketTransfer,
  type TicketType,
} from '../../../entities/ticket/model';
import { CONTACTS, PERMISSIONS, TECHNICAL } from './companyExtras';
import { FEEDS } from './feeds';
import { sectionFor } from './sections';
import { ownerOf, TICKETS } from './tickets';
import {
  ATTENTION,
  OPERATORS,
  OWN_QUALITY,
  OWN_SUMMARY,
  SERVICE_QUALITY,
  SPECIALISTS,
  TRANSFERS,
  SERVICE_SUMMARY,
} from './dashboard';
import { CURRENT_OPERATOR_ID, type OperatorLevel, operatorLevel } from './session';
import { CURRENT_ADMIN_ID } from './staff';
import type { Me } from '../consoleApi';
import { linkedApplications } from './applications';
import { ConflictError, ForbiddenError, ValidationError } from './errors';
import { setTicketIncident as linkIncident } from './incidents';
import { setTicketProblem as linkProblem } from './problems';
import type { KbListItem } from '../../../entities/kb/model';
import { suggestKb } from './kb';
import { moduleState } from './modules';

export { ConflictError, ForbiddenError, ValidationError };
export {
  changeFeedback,
  commentFeedback,
  createFeedback,
  getFeedback,
  getFeedbackAttention,
  getFeedbackList,
} from './feedback';
export {
  closeApplication,
  contactApplication,
  createApplication,
  getApplication,
  getApplicationCompanies,
  getApplications,
  getApplicationsCounter,
  getAssignees,
  linkApplication,
  reassignApplication,
} from './applications';
export { createStaff, getStaff, setStaffBlocked, updateStaff } from './staff';
export { checkAuditChain, getAuditView } from './audit';
export {
  assignCompany,
  createSubstitution,
  endSubstitution,
  getAssignments,
  getManagers,
  getSpecialists,
  getSubstitutions,
} from './staffing';
export {
  archiveMacro,
  createMacro,
  editMacro,
  getMacroHistory,
  getMacros,
  restoreMacro,
} from './macros';
export { changeTicketRouting, getTicketRouting } from './routing';
export { changeWorkHours, getWorkHours, getWorkHoursNow } from './workHours';
export { getKbArticle, getKbArticles } from './kb';
export { getModules, toggleModule } from './modules';
export {
  createDeal,
  getDeal,
  getDealCompanyMatch,
  getDealCompanySummary,
  getDealContact,
  getDealTasks,
  getMyDealTasks,
  getDealAnalytics,
  createDealFromApplication,
  addDealTask,
  setDealTaskDone,
  linkDealCompany,
  getDealOwners,
  getDeals,
  loseDeal,
  moveDeal,
  reassignDeal,
  updateDeal,
} from './deals';
export { createSection, getSections, updateSection } from './sections';
export {
  createProblem,
  getProblem,
  getProblems,
  notifyProblem,
  setTicketProblem,
  updateProblem,
} from './problems';
export {
  cancelIncident,
  createIncident,
  getActiveIncidents,
  getIncident,
  getIncidents,
  postIncidentUpdate,
  resolveIncident,
  setTicketIncident,
  updateIncident,
} from './incidents';
export {
  closeEscalation,
  extendEscalation,
  getCompanyEscalations,
  getEngineers,
  openEscalation,
} from './escalations';

// Имитация сервера для разработки: фильтр, поиск и порядок портфеля делает «сервер»,
// по тем же правилам, что support.services.funnel.portfolio_sort_key.
const URGENT = new Set(['failed', 'permission', 'stuck']);

function sortKey(row: PortfolioRow): [number, number, number] {
  const group = (row.signal !== null && URGENT.has(row.signal)) || row.hasBlockingTicket ? 0 : 1;
  const rank = row.signal === null ? SIGNALS.length : SIGNALS.indexOf(row.signal);
  return [group, rank, -(row.daysOnStage ?? 0)];
}

function compare(a: PortfolioRow, b: PortfolioRow): number {
  const [ka, kb] = [sortKey(a), sortKey(b)];
  return ka[0] - kb[0] || ka[1] - kb[1] || ka[2] - kb[2];
}

function matches(row: PortfolioRow, query: string): boolean {
  const text = query.trim().toLowerCase();
  const digits = text.replace(/\D/g, '');
  return row.name.toLowerCase().includes(text) || (digits !== '' && row.inn.includes(digits));
}

export function getPortfolio(params: PortfolioQuery): PortfolioRow[] {
  return visibleCompanies()
    .filter(
      (row) =>
        (params.signal === undefined || row.signal === params.signal) &&
        (params.stage === undefined || row.stage === params.stage) &&
        (!params.query || matches(row, params.query)),
    )
    .sort(compare);
}

const EMPTY_DETAILS: Pick<CompanyCard, 'stageDates' | 'threshold' | 'users' | 'activity'> = {
  stageDates: Array<null>(STAGES.length).fill(null),
  threshold: { kind: 'none' },
  users: [],
  activity: [],
};

/**
 * Карточка компании из портфеля оператора. Чужая компания (не закреплена за оператором) и
 * несуществующая неразличимы: обе — null, сервер отвечает 404 «не найдено».
 */
export function getCompany(id: string): CompanyCard | null {
  const row = visibleCompanies().find((company) => company.id === id);
  if (!row) {
    return null;
  }
  const details = DETAILS[id] ?? EMPTY_DETAILS;
  const users =
    operatorLevel() === 'L3'
      ? details.users.map((user) => {
          const technical = TECHNICAL[user.id];
          return technical ? { ...user, technical } : user;
        })
      : details.users;
  return { ...row, ...details, users, applications: linkedApplications(id) };
}

/** Отметка руководителя об этапе 1–2 в имитации; null — компании нет (404). */
export function markStage(mark: StageMark): StageMark | null {
  if (!isVisible(mark.companyId)) {
    return null;
  }
  // Новые объекты, а не правка на месте: кэш RTK Query замораживает прежние ответы.
  const details = DETAILS[mark.companyId] ?? EMPTY_DETAILS;
  const stageDates = details.stageDates.map((value, index) =>
    index === mark.stage - 1 ? mark.reachedAt : value,
  );
  DETAILS[mark.companyId] = { ...details, stageDates };
  return mark;
}

function isVisible(id: string): boolean {
  return visibleCompanies().some((company) => company.id === id);
}

const EMPTY_PERMISSIONS: CompanyPermissions = { users: [], denials: [] };

/** Права и отказы компании — только из портфеля оператора, иначе null (404). */
export function getCompanyPermissions(id: string): CompanyPermissions | null {
  return isVisible(id) ? (PERMISSIONS[id] ?? EMPTY_PERMISSIONS) : null;
}

/** Обращения, заметки и контакты компании — только из портфеля оператора, иначе null (404). */
export function getCompanyContacts(id: string): CompanyContacts | null {
  if (!isVisible(id)) {
    return null;
  }
  const contacts = CONTACTS[id] ?? { tickets: [], entries: [] };
  CONTACTS[id] = contacts;
  return { tickets: [...contacts.tickets], entries: [...contacts.entries] };
}

let nextNoteId = 1;

/** Заметка оператора: пустая — ошибка проверки (400), автор — текущий оператор. */
export function addNote(id: string, text: string, at: Date = new Date()): ContactEntry | null {
  const contacts = getCompanyContacts(id);
  const trimmed = text.trim();
  if (!contacts) {
    return null;
  }
  if (trimmed === '') {
    throw new ValidationError('Пустая заметка');
  }
  const entry: ContactEntry = {
    id: `note-${String(nextNoteId++)}`,
    at: at.toISOString(),
    author: 'Вы',
    channel: 'note',
    text: trimmed,
    followUp: null,
  };
  CONTACTS[id]?.entries.unshift(entry);
  return entry;
}

/** Лента пользователя компании из портфеля оператора; чужая компания или пользователь — null (404). */
export function getUserFeed(query: UserFeedQuery): UserFeed | null {
  const company = visibleCompanies().find((row) => row.id === query.companyId);
  const user = DETAILS[query.companyId]?.users.find((row) => row.id === query.userId);
  if (!company || !user) {
    return null;
  }
  const sessions = (FEEDS[`${query.companyId}/${query.userId}`] ?? [])
    .map((session) => ({
      ...session,
      events: query.failuresOnly
        ? session.events.filter((event) => FAILURE_KINDS.has(event.kind))
        : session.events,
    }))
    .filter((session) => session.events.length > 0);
  return {
    companyId: company.id,
    userId: user.id,
    userName: user.name,
    companyName: company.name,
    truncated: false,
    sessions,
  };
}

const DONE: ReadonlySet<TicketStatus> = new Set(['resolved', 'closed']);

/**
 * Порядок очереди: открытые раньше решённых; среди открытых — сначала ночные без ответа
 * (пользователь ждёт с ночи), затем просроченные, затем по сроку норматива.
 */
function queueKey(ticket: Ticket): [number, number, number, number] {
  const waiting = ticket.firstResponse.state !== 'met';
  return [
    DONE.has(ticket.status) ? 1 : 0,
    ticket.arrivedAfterHours && waiting ? 0 : 1,
    ticket.firstResponse.state === 'overdue' ? 0 : 1,
    // Сравниваем моменты времени, а не строки: смещения у дат могут различаться.
    // Срок не рассчитан — в конце, как на сервере.
    ticket.firstResponse.dueAt === null ? Infinity : Date.parse(ticket.firstResponse.dueAt),
  ];
}

function compareQueue(a: Ticket, b: Ticket): number {
  const [ka, kb] = [queueKey(a), queueKey(b)];
  return ka[0] - kb[0] || ka[1] - kb[1] || ka[2] - kb[2] || ka[3] - kb[3];
}

/** В очередь уходит только сводка: переписка и контекст — в карточке обращения. */
function toQueueItem(ticket: Ticket): TicketQueueItem {
  return {
    id: ticket.id,
    number: ticket.number,
    subject: ticket.subject,
    status: ticket.status,
    blocking: ticket.blocking,
    createdAt: ticket.createdAt,
    type: ticket.type,
    companyId: ticket.companyId,
    companyName: ticket.companyName,
    authorName: ticket.authorName,
    arrivedAfterHours: ticket.arrivedAfterHours,
    firstResponse: { ...ticket.firstResponse },
    ...assigneeOf(ticket),
    section: ticket.section && { ...ticket.section },
  };
}

/** Обращение коммерческого специалиста (#285). Упрощение: другим ролям исполнитель прежний. */
const SPECIALIST_TICKET = 't4';

/** Исполнители переданных обращений (П4); новые данные после сброса начинают с пустого. */
const transferred = new WeakMap<Ticket, Person | null>();

/** Как `own_tickets` на сервере: своё и незакрытое, сверх области компаний. */
function isSpecialistOwn(ticket: Ticket): boolean {
  return (
    operatorLevel() === 'commercial' &&
    (transferred.has(ticket)
      ? transferred.get(ticket)?.id === ME.commercial.id
      : ticket.id === SPECIALIST_TICKET) &&
    !FINAL_STATUSES.has(ticket.status)
  );
}

function canSee(ticket: Ticket): boolean {
  return isVisible(ticket.companyId) || isSpecialistOwn(ticket);
}

/** Ответ сервера: копия, а специалисту — без контекста, привязок и дублей (ADR-0025). */
function present(ticket: Ticket): Ticket {
  const copy = { ...structuredClone(ticket), ...assigneeOf(ticket) };
  if (operatorLevel() !== 'commercial') {
    return copy;
  }
  return {
    ...copy,
    context: { role: '', device: '', events: [] },
    problem: null,
    incident: null,
    mergedInto: null,
    merged: [],
    // Привязка пишет номер и в заметку статуса: событие остаётся, номер — нет (`is_link_note`).
    history: copy.history
      .filter(({ kind }) => !['problem', 'incident', 'merge'].includes(kind))
      .map((event) =>
        /^(Проблема P|Инцидент INC)-\d+$/.test(event.note) ? { ...event, note: '' } : event,
      ),
  };
}

/** Очередь обращений компаний из портфеля оператора; фильтр по статусу — на сервере. */
/** Очередь страницей, как у сервера. Правило «старые закрытые — по фильтру» имитация не повторяет: в фикстурах нет времени решения. */
/** Исполнитель в имитации: переданному — новый, остальным — аккаунт-менеджер компании. */
function assigneeOf(ticket: Ticket): {
  assigneeId: string | null;
  assigneeName: string | null;
} {
  const moved = transferred.get(ticket);
  if (moved !== undefined) {
    return { assigneeId: moved?.id ?? null, assigneeName: moved?.fullName ?? null };
  }
  if (isSpecialistOwn(ticket)) {
    return { assigneeId: ME.commercial.id, assigneeName: ME.commercial.fullName };
  }
  return { assigneeId: ticket.assigneeId, assigneeName: ticket.assigneeName };
}

/** Автор событий истории в имитации: сервер отдаёт ФИО сотрудника. */
const STAFF_NAME = 'Оператор Анна';

const QUEUE_VIEW_TEST: Record<QueueView, (ticket: Ticket) => boolean> = {
  mine: (ticket) => assigneeOf(ticket).assigneeId === ME[operatorLevel()].id,
  overdue: (ticket) => ticket.firstResponse.state === 'overdue',
  night: (ticket) =>
    ticket.arrivedAfterHours && ['running', 'overdue'].includes(ticket.firstResponse.state),
  specialist: (ticket) => ticket.status === 'waiting_staff',
};

/** Очередь по правилам сервера (#180): компания и исполнитель сужают и счётчики. */
export function getTicketQueue(query: TicketQueueQuery): TicketQueuePage {
  const scoped = TICKETS.filter(
    (ticket) =>
      canSee(ticket) &&
      (query.company === undefined || ticket.companyId === query.company) &&
      (query.assignee === undefined ||
        (query.assignee !== 'none' && assigneeOf(ticket).assigneeId === query.assignee)) &&
      (query.section === undefined ||
        (query.section === 'none'
          ? ticket.section === null
          : ticket.section?.code === query.section)) &&
      (query.queue === undefined || ticket.queue === query.queue) &&
      (query.created === undefined ||
        Date.parse(ticket.createdAt) > Date.now() - Number(query.created) * 86_400_000),
  );
  // Аккаунт-менеджеру отборы по сроку — без чужих тем, если очередь не выбрана явно (#285, П6).
  // Замещений в имитации нет.
  const narrowed = operatorLevel() === 'L2' && query.queue === undefined;
  const fits = (view: QueueView, ticket: Ticket) =>
    !FINAL_STATUSES.has(ticket.status) &&
    QUEUE_VIEW_TEST[view](ticket) &&
    (!narrowed ||
      !['overdue', 'night'].includes(view) ||
      ticket.queue === 'owner' ||
      assigneeOf(ticket).assigneeId === ME.L2.id);
  const counts = Object.fromEntries(
    QUEUE_VIEWS.map((view) => [view, scoped.filter((ticket) => fits(view, ticket)).length]),
  ) as Record<QueueView, number>;
  const matching = scoped
    .filter(
      (ticket) =>
        (query.status === undefined || ticket.status === query.status) &&
        (query.view === undefined || fits(query.view, ticket)),
    )
    .sort(compareQueue);
  const limit = Math.min(query.limit ?? QUEUE_PAGE, QUEUE_MAX_LIMIT);
  return { count: matching.length, counts, results: matching.slice(0, limit).map(toQueueItem) };
}

/** Видимые компании для отборов: только id и название, по имени (#184). */
export function getCompanyOptions(): { id: string; name: string }[] {
  return visibleCompanies()
    .map(({ id, name }) => ({ id, name }))
    .sort((a, b) => a.name.localeCompare(b.name, 'ru'));
}

/** Почему обращение нельзя передать сотруднику — как `reassign.refusal` на сервере. */
function reassignRefusal(ticket: Ticket, person: TicketAssignee): string | null {
  if (ticket.status === 'closed') {
    return 'Обращение закрыто: исполнитель не меняется';
  }
  if (person.role === 'commercial' && (ticket.problem !== null || ticket.incident !== null)) {
    return 'Сначала отвяжите обращение от проблемы или инцидента';
  }
  return person.role === 'operator' && person.id !== ownerOf(ticket.companyName).id
    ? 'Компания за этим сотрудником не закреплена: передайте компанию'
    : null;
}

/** Сотрудник, которому можно передавать обращения, или отказ на весь запрос. */
function assignablePerson(id: string): TicketAssignee {
  const person = getTicketAssignees()?.find((row) => row.id === id);
  if (!person?.active || person.role === 'lead') {
    throw new ValidationError(
      'Нужен действующий аккаунт-менеджер, инженер или коммерческий специалист',
    );
  }
  return person;
}

/** Сменить исполнителя (#285, П5); null — обращение не видно (404). */
export function reassignTicket(change: TicketReassign): Ticket | null {
  if (operatorLevel() !== 'lead') {
    throw new ForbiddenError('Исполнителя меняет руководитель');
  }
  const ticket = findTicket(change.id);
  if (!ticket) {
    return null;
  }
  const person = assignablePerson(change.assignee);
  const refusal = reassignRefusal(ticket, person);
  if (refusal !== null) {
    throw new ValidationError(refusal);
  }
  const was = assigneeOf(ticket);
  const note = change.assigneeNote.trim();
  if (was.assigneeId === person.id) {
    if (note !== '') {
      throw new ValidationError('Обращение уже у этого сотрудника');
    }
    return present(ticket);
  }
  ticket.history = [
    ...ticket.history,
    {
      at: new Date().toISOString(),
      kind: 'assignee',
      before: was.assigneeName ?? '',
      after: person.fullName,
      staffName: STAFF_NAME,
      note,
    },
  ];
  transferred.set(ticket, { id: person.id, fullName: person.fullName });
  return present(ticket);
}

/** Заблокированный инженер: в общем списке он есть, пока за ним незакрытые обращения (#326). */
export const LEFT_ENGINEER: Person = { id: 'st9', fullName: 'Инженер Семён' };

/** Исполнители — только руководителю, как на сервере; с id обращения — кому его можно передать. */
export function getTicketAssignees(ticketId?: string): TicketAssignee[] | null {
  if (operatorLevel() !== 'lead') {
    throw new ForbiddenError('Список исполнителей видит руководитель');
  }
  const working = [
    ...ENGINEERS.map((person) => ({ ...person, role: 'engineer' })),
    { ...ME.commercial, role: 'commercial' },
    { id: 'op2', fullName: 'Оператор Борис', role: 'operator' },
    { id: CURRENT_OPERATOR_ID, fullName: 'Оператор Анна', role: 'operator' },
    { id: 'lead1', fullName: 'Руководитель Лидия', role: 'lead' },
  ];
  const people = working.map((person) => ({ ...person, active: true }));
  if (ticketId === undefined) {
    const busy = TICKETS.some(
      (row) => !FINAL_STATUSES.has(row.status) && assigneeOf(row).assigneeId === LEFT_ENGINEER.id,
    );
    return busy ? [...people, { ...LEFT_ENGINEER, role: 'engineer', active: false }] : people;
  }
  const ticket = findTicket(ticketId);
  return (
    ticket &&
    people.filter((person) => person.role !== 'lead' && reassignRefusal(ticket, person) === null)
  );
}

/** Обращение компании из портфеля оператора; чужое или несуществующее — null (404). */
export function getTicket(id: string): Ticket | null {
  const ticket = findTicket(id);
  // Копия: хранилище RTK замораживает ответы, а имитация сервера дальше меняет свои данные.
  return ticket ? present(ticket) : null;
}

/** Подсказки базы знаний к обращению (#196); `null` — обращения нет или оно чужое (404). */
export function getKbSuggestions(ticketId: string): KbListItem[] | null {
  const ticket = findTicket(ticketId);
  if (ticket === null) {
    return null;
  }
  const first = ticket.messages.find((message) => message.from === 'user');
  return suggestKb(`${ticket.subject} ${first?.text ?? ''}`);
}

function findTicket(id: string): Ticket | null {
  const ticket = TICKETS.find((row) => row.id === id);
  return ticket && canSee(ticket) ? ticket : null;
}

/** Ответ оператора. Первый ответ закрывает норматив: срок соблюдён или нет, решает сервер. */
export function replyTicket(id: string, text: string, at: Date = new Date()): Ticket | null {
  const ticket = findTicket(id);
  if (!ticket) {
    return null;
  }
  const trimmed = text.trim();
  if (trimmed === '') {
    throw new ValidationError('Пустой ответ');
  }
  ticket.messages = [
    ...ticket.messages,
    {
      id: `reply-${String(ticket.messages.length + 1)}`,
      at: at.toISOString(),
      from: 'operator',
      author: 'Вы',
      text: trimmed,
    },
  ];
  if (ticket.firstResponse.state !== 'met') {
    ticket.firstResponse = {
      state: 'met',
      dueAt: ticket.firstResponse.dueAt,
      respondedAt: at.toISOString(),
      workMinutesSpent: null,
    };
  }
  if (ticket.status === 'new') {
    ticket.status = 'in_progress';
  }
  return present(ticket);
}

/** Кому очередь отдаёт обращение: упрощение — первый сотрудник роли, без нагрузки. */
function candidateOf(ticket: Ticket, queue: TicketQueue): Person {
  if (queue === 'technical') {
    return ENGINEERS[0] ?? ME.L3;
  }
  if (queue === 'commercial') {
    return ME.commercial;
  }
  return ownerOf(ticket.companyName);
}

/** Очередь после смены типа или отказ — как `_queue_for` на сервере. */
function queueAfter(ticket: Ticket, type: TicketType): TicketQueue {
  if (ticket.status === 'closed') {
    throw new ValidationError('Обращение закрыто: тип не меняется');
  }
  if (type === ticket.type) {
    return ticket.queue;
  }
  const queue = queueOf(type);
  const linked = ticket.problem !== null || ticket.incident !== null;
  if (queue === 'commercial' && ticket.queue !== queue && linked) {
    throw new ValidationError('Сначала отвяжите обращение от проблемы или инцидента');
  }
  return queue;
}

/** Предпросмотр перевода (#285, П4); null — обращение не видно (404). */
export function getTicketTransfer(id: string, type: TicketType): TicketTransfer | null {
  const ticket = findTicket(id);
  if (!ticket) {
    return null;
  }
  const queue = queueAfter(ticket, type);
  const moves = queue !== ticket.queue;
  return {
    moves,
    queue,
    assigneeName: moves
      ? candidateOf(ticket, queue).fullName
      : (assigneeOf(ticket).assigneeName ?? null),
  };
}

/**
 * Смена статуса и типа. Перевод в «Решено» или «Закрыто» — только с причиной из списка.
 * Срок норматива при смене типа настоящий сервер пересчитает по business_time; имитация его не меняет.
 */
export function updateTicket(update: TicketUpdate): Ticket | null {
  const ticket = findTicket(update.id);
  if (!ticket) {
    return null;
  }
  // Переходы и отказы — по той же таблице и с теми же текстами, что на сервере (#236).
  if (update.status !== undefined && !OPERATOR_TARGETS[ticket.status].includes(update.status)) {
    throw new ValidationError('Нельзя перевести обращение в этот статус');
  }
  if (
    update.type === undefined &&
    (update.transferNote !== undefined || update.transferQueue !== undefined)
  ) {
    throw new ValidationError('Передача указывается вместе с типом');
  }
  const queue = update.type === undefined ? ticket.queue : queueAfter(ticket, update.type);
  const moves = queue !== ticket.queue;
  const reason = (update.transferNote ?? '').trim();
  if (update.type === ticket.type && reason !== '') {
    throw new ValidationError('Обращение уже этого типа');
  }
  if (update.transferQueue !== undefined && update.transferQueue !== queue) {
    throw new ValidationError('Правила очередей изменились: проверьте, куда уйдёт обращение');
  }
  if (moves && reason === '') {
    throw new ValidationError('Укажите, почему обращение передаётся');
  }
  if (update.status && FINAL_STATUSES.has(update.status)) {
    const reason = CLOSE_REASONS.find((value) => value === update.closeReason);
    if (!reason) {
      throw new ValidationError('Нужна причина закрытия');
    }
    ticket.closeReason = reason;
  } else if (update.status) {
    ticket.closeReason = null;
  }
  // Заметка «кого ждём» — по правилам сервера (#225): только у waiting_staff и там обязательна.
  const note = (update.waitingNote ?? '').trim();
  if (update.status === 'waiting_staff' && note === '') {
    throw new ValidationError('Укажите, кого или чего ждём');
  }
  if (update.waitingNote !== undefined && update.status !== 'waiting_staff') {
    throw new ValidationError('Заметка указывается только для «Ждём специалиста»');
  }
  const at = new Date().toISOString();
  for (const [kind, before, after] of [
    // Порядок — как на сервере: сначала тип.
    ['type', ticket.type, update.type ?? ticket.type],
    ['status', ticket.status, update.status ?? ticket.status],
  ] as const) {
    if (before !== after) {
      const remark = kind === 'status' ? note : moves ? '' : reason;
      ticket.history = [
        ...ticket.history,
        { at, kind, before, after, staffName: STAFF_NAME, note: remark },
      ];
    }
  }
  if (moves) {
    const next = candidateOf(ticket, queue);
    const was = assigneeOf(ticket).assigneeName ?? '';
    const event = { at, staffName: STAFF_NAME };
    ticket.history = [
      ...ticket.history,
      { ...event, kind: 'queue', before: ticket.queue, after: queue, note: '' },
      { ...event, kind: 'assignee', before: was, after: next.fullName, note: reason },
    ];
    ticket.queue = queue;
    transferred.set(ticket, next);
  }
  ticket.status = update.status ?? ticket.status;
  ticket.type = update.type ?? ticket.type;
  return present(ticket);
}

/**
 * Групповое действие (#267): каждое обращение — тем же одиночным действием, отказ одного не
 * отменяет остальные; чужое и несуществующее — одинаковый отказ без номера, как на сервере.
 */
export function bulkTickets(request: BulkRequest): BulkResult {
  if (!['L2', 'L3', 'lead'].includes(operatorLevel())) {
    throw new ForbiddenError(
      'Групповые действия доступны аккаунт-менеджерам, инженерам и руководителю',
    );
  }
  if (request.action === 'merge') {
    return mergeTickets(request.main, request.ids);
  }
  if (request.action === 'assignee') {
    if (operatorLevel() !== 'lead') {
      throw new ForbiddenError('Исполнителя меняет руководитель');
    }
    assignablePerson(request.assignee);
  }
  const result: BulkResult = { operation: crypto.randomUUID(), done: [], failed: [] };
  for (const id of request.ids) {
    const before = findTicket(id);
    if (!before) {
      result.failed.push({ id, number: null, reason: 'Обращение не найдено' });
      continue;
    }
    try {
      const unchanged =
        (request.action === 'incident' && before.incident?.id === request.incident) ||
        (request.action === 'problem' && before.problem?.id === request.problem) ||
        (request.action === 'assignee' && assigneeOf(before).assigneeId === request.assignee);
      const after =
        request.action === 'status'
          ? updateTicket({
              id,
              status: request.status,
              closeReason: request.closeReason,
              waitingNote: request.waitingNote,
            })
          : request.action === 'incident'
            ? linkIncident({ id, incident: request.incident })
            : request.action === 'problem'
              ? linkProblem({ id, problem: request.problem })
              : reassignTicket({
                  id,
                  assignee: request.assignee,
                  assigneeNote: unchanged ? '' : request.assigneeNote,
                });
      if (after === null) {
        result.failed.push({ id, number: null, reason: 'Обращение не найдено' });
      } else {
        result.done.push({ id, number: before.number, unchanged });
      }
    } catch (error) {
      if (!(error instanceof ValidationError)) {
        throw error;
      }
      result.failed.push({ id, number: before.number, reason: error.message });
    }
  }
  return result;
}

function mergeEvent(ticket: Ticket, before: string, after: string, at: string) {
  ticket.history = [
    ...ticket.history,
    { at, kind: 'merge', before, after, staffName: STAFF_NAME, note: '' },
  ];
}

function systemMessage(ticket: Ticket, text: string, at: string) {
  ticket.messages = [
    ...ticket.messages,
    {
      id: `system-${String(ticket.messages.length + 1)}`,
      at,
      from: 'system',
      author: 'SupDesk',
      text,
    },
  ];
}

/**
 * Объединение дублей (#277, ADR-0024) — по правилам и с текстами сервера: основное не найдено
 * или завершено — отказ на весь запрос; по дублю — отказ только ему. Дубль закрывается с
 * причиной «Дубликат», сообщения остаются в нём; в основное — одно системное сообщение.
 */
function mergeTickets(mainId: string, ids: string[]): BulkResult {
  const main = findTicket(mainId);
  if (!main) {
    throw new ValidationError('Основное обращение не найдено');
  }
  if (FINAL_STATUSES.has(main.status)) {
    throw new ValidationError(
      `Основное обращение №${String(main.number)} решено или закрыто: выберите другое`,
    );
  }
  const result: BulkResult = { operation: crypto.randomUUID(), done: [], failed: [] };
  const at = new Date().toISOString();
  for (const id of ids) {
    const ticket = findTicket(id);
    const reason = !ticket
      ? 'Обращение не найдено'
      : ticket.authorId !== main.authorId || ticket.companyId !== main.companyId
        ? 'Другой автор: объединяются только обращения одного клиента'
        : FINAL_STATUSES.has(ticket.status)
          ? 'Решённое или закрытое обращение не объединяется'
          : ticket.merged.length > 0
            ? 'К обращению уже присоединены другие: оно само не может быть дублем'
            : (ticket.incident !== null && ticket.incident.id !== main.incident?.id) ||
                (ticket.problem !== null && ticket.problem.id !== main.problem?.id)
              ? 'Обращение привязано к другому инциденту или проблеме: сначала отвяжите'
              : null;
    if (!ticket || reason !== null) {
      result.failed.push({ id, number: ticket?.number ?? null, reason: reason ?? '' });
      continue;
    }
    mergeEvent(ticket, '', `#${String(main.number)}`, at);
    ticket.history = [
      ...ticket.history,
      {
        at,
        kind: 'status',
        before: ticket.status,
        after: 'closed',
        staffName: STAFF_NAME,
        note: '',
      },
    ];
    ticket.status = 'closed';
    ticket.closeReason = 'Дубликат';
    ticket.mergedInto = { id: main.id, number: main.number };
    main.merged = [
      ...main.merged,
      { id: ticket.id, number: ticket.number, subject: ticket.subject },
    ];
    mergeEvent(main, '', `+#${String(ticket.number)}`, at);
    result.done.push({ id, number: ticket.number, unchanged: false });
  }
  if (result.done.length > 0) {
    const numbers = result.done.map((row) => `№${String(row.number)}`).join(', ');
    systemMessage(
      main,
      `К обращению присоединены ${numbers}: это тот же вопрос. Переписка по ним продолжается здесь.`,
      at,
    );
  }
  return result;
}

/** Отмена объединения (#277): только руководитель; дубль возвращается «В работе». */
export function unmergeTicket(id: string): Ticket | null {
  if (operatorLevel() !== 'lead') {
    throw new ForbiddenError('Отсоединить дубль может руководитель');
  }
  const ticket = findTicket(id);
  if (!ticket) {
    return null;
  }
  const main = ticket.mergedInto && findTicket(ticket.mergedInto.id);
  if (!main) {
    throw new ValidationError('Обращение не объединено с другим');
  }
  const at = new Date().toISOString();
  mergeEvent(ticket, `#${String(main.number)}`, '', at);
  ticket.history = [
    ...ticket.history,
    {
      at,
      kind: 'status',
      before: ticket.status,
      after: 'in_progress',
      staffName: STAFF_NAME,
      note: '',
    },
  ];
  ticket.status = 'in_progress';
  ticket.closeReason = null;
  ticket.rating = null;
  ticket.mergedInto = null;
  main.merged = main.merged.filter((row) => row.id !== ticket.id);
  mergeEvent(main, `+#${String(ticket.number)}`, '', at);
  systemMessage(
    main,
    `Обращение №${String(ticket.number)} отсоединено: по нему ответим отдельно.`,
    at,
  );
  return present(ticket);
}

/** Раздел продукта у обращения (#224); null — снять. Смена пишется в историю. */
export function setTicketSection({
  id,
  section,
}: {
  id: string;
  section: string | null;
}): Ticket | null {
  const ticket = findTicket(id);
  if (!ticket) {
    return null;
  }
  const before = ticket.section?.code ?? '';
  const chosen = section === null ? null : sectionFor(section, ticket.section?.code ?? null);
  if (before !== (section ?? '')) {
    ticket.history = [
      ...ticket.history,
      {
        at: new Date().toISOString(),
        kind: 'section',
        before,
        after: section ?? '',
        staffName: STAFF_NAME,
        note: '',
      },
    ];
  }
  ticket.section = chosen && { code: chosen.code, name: chosen.name };
  return present(ticket);
}

let nextContactId = 1;

/**
 * Контакт по инициативе оператора: уведомление в приложении OSLA и письмо на почту.
 * Отправку делает ASU-S-NOTIFICATION (#10); имитация только записывает контакт в ленту компании.
 */
export function contactUser(contact: OperatorContact, at: Date = new Date()): ContactEntry | null {
  const user = DETAILS[contact.companyId]?.users.find((row) => row.id === contact.userId);
  const contacts = getCompanyContacts(contact.companyId);
  if (!user || !contacts) {
    return null;
  }
  const text = contact.text.trim();
  if (text === '') {
    throw new ValidationError('Пустое сообщение');
  }
  // Подпись шага для ленты сервер берёт из прогресса пользователя; чужой шаг — ошибка проверки.
  const progress = user.progress;
  const expected = contact.followUp;
  if (
    expected &&
    (progress?.ref.scenario !== expected.scenario || progress.ref.step !== expected.step)
  ) {
    throw new ValidationError('Шаг не из прогресса пользователя');
  }
  const step = expected && progress ? `${progress.scenario}: ${progress.step}` : null;
  const entry: ContactEntry = {
    id: `contact-${String(nextContactId++)}`,
    at: at.toISOString(),
    author: 'Вы',
    channel: 'operator_message',
    recipient: user.name,
    text,
    followUp: step ? { step, doneAt: null } : null,
  };
  CONTACTS[contact.companyId]?.entries.unshift(entry);
  return entry;
}

/**
 * Дашборд: руководитель видит всю службу; оператор — только свою строку, свои случаи
 * и итог по своему портфелю (ТЗ, «Дашборд руководителя»).
 */
const ME: Record<OperatorLevel, Pick<Me, 'id' | 'fullName' | 'role'>> = {
  L2: { id: CURRENT_OPERATOR_ID, fullName: 'Оператор Анна', role: 'operator' },
  L3: { id: 'st3', fullName: 'Инженер Пётр', role: 'engineer' },
  lead: { id: CURRENT_OPERATOR_ID, fullName: 'Оператор Анна', role: 'lead' },
  admin: { id: CURRENT_ADMIN_ID, fullName: 'Администратор Ольга', role: 'admin' },
  auditor: { id: 'aud1', fullName: 'Аудитор Вера', role: 'auditor' },
  sales: { id: 'sal1', fullName: 'Ветрова Ольга', role: 'sales' },
  commercial: { id: 'cs1', fullName: 'Кира Лебедева', role: 'commercial' },
};

/** Сотрудник имитации по выбранной роли; настоящий сервер берёт его из сессии (ADR-0002). */
export function getMe(): Me {
  return {
    ...ME[operatorLevel()],
    sessionUntil: '2026-12-15T16:00:00Z',
    feedback: true,
    modules: moduleState(),
  };
}

export function getDashboard(): Dashboard {
  if (operatorLevel() === 'lead') {
    return {
      scope: 'service',
      summary: SERVICE_SUMMARY,
      operators: OPERATORS,
      attention: ATTENTION,
      quality: SERVICE_QUALITY,
      specialists: SPECIALISTS,
      transfers: TRANSFERS,
    };
  }
  const own = OPERATORS.filter((row) => row.id === CURRENT_OPERATOR_ID);
  const name = own[0]?.name;
  return {
    scope: 'own',
    summary: OWN_SUMMARY,
    operators: own,
    attention: ATTENTION.filter((item) => item.operatorName === name),
    quality: OWN_QUALITY,
    specialists: null,
    transfers: null,
  };
}
