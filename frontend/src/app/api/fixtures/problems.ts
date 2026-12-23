// Проблемы продукта в имитации сервера (#226, ADR-0020): те же права, переходы и видимость.
import {
  type LinkedTicket,
  type NotifyResult,
  type Problem,
  type ProblemChange,
  type ProblemDraft,
  type ProblemListItem,
  PROBLEM_SEARCH_LIMIT,
  type ProblemQuery,
  PROBLEM_TARGETS,
} from '../../../entities/problem/model';
import { FINAL_STATUSES, type Ticket } from '../../../entities/ticket/model';
import { visibleCompanies } from './companies';
import { ForbiddenError, ValidationError } from './errors';
import { sectionFor } from './sections';
import { CURRENT_OPERATOR_ID, operatorLevel } from './session';
import { TICKETS } from './tickets';

type StoredProblem = Omit<
  Problem,
  'tickets' | 'hiddenTickets' | 'hiddenCompanies' | 'ticketCount' | 'companyCount'
>;

const STAFF_NAME = 'Оператор Анна';
let problems: StoredProblem[] = [];
let nextNumber = 1;

/** Только для тестов: пустой реестр. */
export function resetProblems(): void {
  problems = [];
  nextNumber = 1;
}

function allowed(): void {
  if (!['L2', 'L3', 'lead'].includes(operatorLevel())) {
    throw new ForbiddenError('Проблемы доступны аккаунт-менеджерам, инженерам и руководителю');
  }
}

const isLead = () => operatorLevel() === 'lead';

/** Сотрудник имитации по роли — тот же, что в `getMe`: у инженера свой id, автором он не будет.
 * Общий с инцидентами (#249). */
const STAFF: Record<string, { id: string; name: string }> = {
  L3: { id: 'st3', name: 'Инженер Пётр' },
};
export const me = () => STAFF[operatorLevel()] ?? { id: CURRENT_OPERATOR_ID, name: STAFF_NAME };

function linked(id: string): Ticket[] {
  return TICKETS.filter((ticket) => ticket.problem?.id === id);
}

function counted(problem: StoredProblem): ProblemListItem {
  const tickets = linked(problem.id);
  return {
    id: problem.id,
    number: problem.number,
    title: problem.title,
    status: problem.status,
    section: problem.section,
    devTask: problem.devTask,
    authorName: problem.authorName,
    createdAt: problem.createdAt,
    ticketCount: tickets.length,
    companyCount: new Set(tickets.map((ticket) => ticket.companyId)).size,
  };
}

function card(problem: StoredProblem): Problem {
  const visibleIds = new Set(visibleCompanies().map((company) => company.id));
  const all = linked(problem.id);
  const visible = all.filter((ticket) => visibleIds.has(ticket.companyId));
  const tickets: LinkedTicket[] = visible.map((ticket) => ({
    id: ticket.id,
    number: ticket.number,
    subject: ticket.subject,
    status: ticket.status,
    companyName: ticket.companyName,
  }));
  const list = counted(problem);
  return {
    ...list,
    description: problem.description,
    authorId: problem.authorId,
    tickets,
    hiddenTickets: list.ticketCount - tickets.length,
    hiddenCompanies: list.companyCount - new Set(visible.map((ticket) => ticket.companyId)).size,
  };
}

/** Поиск как на сервере: заголовок без учёта регистра или номер в записи P-12, p12, 12. */
function matches(problem: StoredProblem, text: string): boolean {
  const number = /^p?-?\s*(\d{1,9})$/i.exec(text);
  return (
    problem.title.toLowerCase().includes(text.toLowerCase()) ||
    (number !== null && problem.number === Number(number[1]))
  );
}

export function getProblems(query: ProblemQuery): ProblemListItem[] {
  allowed();
  const text = query.search?.trim() ?? '';
  const rows = problems
    .filter(
      (problem) =>
        (query.status === undefined || problem.status === query.status) &&
        (query.section === undefined ||
          (query.section === 'none'
            ? problem.section === null
            : problem.section?.code === query.section)) &&
        (query.open !== true || problem.status !== 'closed') &&
        (text === '' || matches(problem, text)),
    )
    .sort((a, b) => b.number - a.number);
  return (text === '' ? rows : rows.slice(0, PROBLEM_SEARCH_LIMIT)).map(counted);
}

export function getProblem(id: string): Problem | null {
  allowed();
  const problem = problems.find((row) => row.id === id);
  return problem ? card(problem) : null;
}

function sectionRef(code: string | null, current: string | null) {
  if (code === null) {
    return null;
  }
  const section = sectionFor(code, current);
  return { code: section.code, name: section.name };
}

export function createProblem(draft: ProblemDraft): Problem {
  allowed();
  if (draft.title.trim() === '') {
    throw new ValidationError('Нужен заголовок');
  }
  const problem: StoredProblem = {
    id: `p${String(nextNumber)}`,
    number: nextNumber,
    title: draft.title.trim(),
    description: draft.description,
    section: sectionRef(draft.section, null),
    devTask: draft.devTask,
    status: 'open',
    authorId: me().id,
    authorName: me().name,
    createdAt: new Date().toISOString(),
  };
  nextNumber += 1;
  problems = [...problems, problem];
  return card(problem);
}

export function updateProblem(change: ProblemChange): Problem | null {
  allowed();
  const problem = problems.find((row) => row.id === change.id);
  if (!problem) {
    return null;
  }
  if (problem.status === 'closed') {
    throw new ValidationError('Проблема закрыта: правок нет');
  }
  const text = ['title', 'description', 'section', 'devTask'].some(
    (key) => change[key as keyof ProblemChange] !== undefined,
  );
  if (text && !isLead() && problem.authorId !== me().id) {
    throw new ForbiddenError('Текст проблемы правят автор и руководитель');
  }
  // Сначала все проверки, потом изменения: как на сервере, отказ ничего не меняет.
  if (change.title?.trim() === '') {
    throw new ValidationError('Нужен заголовок');
  }
  const section =
    change.section === undefined
      ? problem.section
      : sectionRef(change.section, problem.section?.code ?? null);
  if (change.status !== undefined && change.status !== problem.status) {
    if (!isLead()) {
      throw new ForbiddenError('Статус проблемы меняет руководитель');
    }
    if (!PROBLEM_TARGETS[problem.status].includes(change.status)) {
      throw new ValidationError('Нельзя перевести проблему в этот статус');
    }
  }
  problem.status = change.status ?? problem.status;
  problem.title = change.title?.trim() ?? problem.title;
  problem.description = change.description ?? problem.description;
  problem.devTask = change.devTask ?? problem.devTask;
  problem.section = section;
  return card(problem);
}

/**
 * «Сообщить всем затронутым»: ответ и «Решено» во все открытые связанные обращения.
 * Упрощение имитации: удалённых компаний и заблокированных авторов в ней нет, поэтому
 * `skipped` всегда 0; сервер такие обращения пропускает и считает.
 */
export function notifyProblem({ id, text }: { id: string; text: string }): NotifyResult | null {
  allowed();
  const problem = problems.find((row) => row.id === id);
  if (!problem) {
    return null;
  }
  if (!isLead()) {
    throw new ForbiddenError('Сообщить всем затронутым может руководитель');
  }
  if (problem.status !== 'fixed') {
    throw new ValidationError('Сообщить затронутым можно, когда проблема исправлена');
  }
  if (text.trim() === '') {
    throw new ValidationError('Нужен текст ответа');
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
        author: STAFF_NAME,
        text,
      },
    ];
    ticket.history = [
      ...ticket.history,
      {
        at,
        kind: 'status',
        before: ticket.status,
        after: 'resolved',
        staffName: STAFF_NAME,
        note: '',
      },
    ];
    ticket.status = 'resolved';
    ticket.closeReason = 'Исправлено';
  }
  return { notified: open.length, skipped: 0 };
}

/** Привязка обращения к проблеме (#226): правила и события истории — как на сервере. */
export function setTicketProblem({
  id,
  problem: problemId,
}: {
  id: string;
  problem: string | null;
}): Ticket | null {
  allowed();
  const visibleIds = new Set(visibleCompanies().map((company) => company.id));
  const ticket = TICKETS.find((row) => row.id === id && visibleIds.has(row.companyId));
  if (!ticket) {
    return null;
  }
  const at = new Date().toISOString();
  const event = (kind: 'problem' | 'status', before: string, after: string, note = '') => {
    ticket.history = [...ticket.history, { at, kind, before, after, staffName: STAFF_NAME, note }];
  };
  if (problemId === null) {
    if (ticket.problem !== null) {
      event('problem', `P-${String(ticket.problem.number)}`, '');
      if (ticket.status === 'waiting_staff') {
        event('status', ticket.status, 'in_progress');
        ticket.status = 'in_progress';
      }
      ticket.problem = null;
    }
    return structuredClone(ticket);
  }
  const problem = problems.find((row) => row.id === problemId);
  if (!problem) {
    return null;
  }
  if (ticket.problem?.id === problem.id) {
    return structuredClone(ticket);
  }
  if (ticket.problem !== null) {
    throw new ValidationError('Обращение уже относится к другой проблеме: сначала отвяжите');
  }
  if (ticket.incident !== null) {
    throw new ValidationError('Обращение привязано к инциденту: сначала отвяжите');
  }
  if (problem.status === 'closed') {
    throw new ValidationError('Проблема закрыта: привязать нельзя');
  }
  if (FINAL_STATUSES.has(ticket.status)) {
    throw new ValidationError('Решённое или закрытое обращение к проблеме не привязывается');
  }
  const number = `P-${String(problem.number)}`;
  event('problem', '', number);
  if (ticket.status !== 'waiting_staff') {
    event('status', ticket.status, 'waiting_staff', `Проблема ${number}`);
    ticket.status = 'waiting_staff';
  }
  ticket.problem = { id: problem.id, number: problem.number, title: problem.title };
  return structuredClone(ticket);
}
