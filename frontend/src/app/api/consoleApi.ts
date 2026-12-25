import type { Escalation, NewEscalation } from '../../entities/escalation/model';
import type {
  ActiveIncident,
  Incident,
  IncidentChange,
  IncidentDraft,
  IncidentListItem,
  IncidentQuery,
} from '../../entities/incident/model';
import type { KbArticle, KbListItem, KbQuery } from '../../entities/kb/model';
import type { Macro, MacroEdit, MacroFields, MacroVersion } from '../../entities/macro/model';
import type {
  NotifyResult,
  Problem,
  ProblemChange,
  ProblemDraft,
  ProblemListItem,
  ProblemQuery,
} from '../../entities/problem/model';
import {
  type BaseQueryApi,
  type FetchArgs,
  type QueryReturnValue,
  createApi,
} from '@reduxjs/toolkit/query/react';

import type {
  CompanyCard,
  CompanyContacts,
  CompanyPermissions,
  CompanyPermissionsQuery,
  ContactEntry,
  OperatorContact,
  PortfolioQuery,
  PortfolioRow,
  StageMark,
} from '../../entities/company/model';
import type {
  ApplicationCard,
  ApplicationClose,
  ApplicationContact,
  ApplicationItem,
  ApplicationLinked,
  ApplicationsFilter,
  AssigneeOption,
  CompanyOption,
  NewApplication,
} from '../../entities/application/model';
import type { Dashboard } from '../../entities/dashboard/model';
import type {
  FeedbackAttention,
  FeedbackCard,
  FeedbackChange,
  FeedbackItem,
  FeedbackList,
  FeedbackStatus,
  NewFeedback,
} from '../../entities/feedback/model';
import type { UserFeed, UserFeedQuery } from '../../entities/feed/model';
import type { AuditFilter, AuditPage, ChainState } from '../../entities/audit/model';
import type { NewStaff, StaffMember, StaffUpdate } from '../../entities/staff/model';
import type {
  AssignRequest,
  AssignResult,
  CompanyAssignment,
  NewSubstitution,
  Person,
  Substitution,
} from '../../entities/staffing/model';
import type { ConsoleModule, ModuleKey, ModuleState } from '../../entities/modules/model';
import type {
  DealCard,
  DealCompanySummary,
  DealTask,
  DealAnalytics,
  AnalyticsQuery,
  MyDealTask,
  DealChanges,
  DealContact,
  DealItem,
  DealsQuery,
  NewDeal,
} from '../../entities/deal/model';
import type { TicketRouting, TicketRoutingChange } from '../../entities/routing/model';
import type { WorkHours, WorkHoursChange, WorkHoursNow } from '../../entities/workHours/model';
import type {
  ProductSection,
  Ticket,
  TicketQueuePage,
  TicketQueueQuery,
  TicketUpdate,
  BulkRequest,
  BulkResult,
  TicketAssignee,
  TicketReassign,
  TicketTransfer,
  TicketType,
} from '../../entities/ticket/model';
import { serverQuery } from './serverQuery';

export interface ApiError {
  status: number;
  message: string;
}

export interface Me {
  id: string;
  fullName: string;
  role: 'operator' | 'engineer' | 'lead' | 'admin' | 'auditor' | 'sales' | 'commercial';
  sessionUntil: string;
  /** Включены замечания о консоли (#172): показывать кнопку «Сообщить о находке». */
  feedback?: boolean;
  /** Включённые модули (#193): «Продажи (CRM)» видна в меню, только если включена. */
  modules?: ModuleState;
}

export const NOT_CONNECTED = 'Раздел ещё не подключён к серверу';

/**
 * Имитация сервера — только в разработке и тестах, и только пока не выбран настоящий сервер
 * (VITE_CONSOLE_API=server). В production-сборке import.meta.env.DEV — константа false, и
 * сборщик вырезает импорт фикстур целиком (ревью #76, п. 4).
 */
function useFixtures(): boolean {
  return import.meta.env.DEV && import.meta.env.VITE_CONSOLE_API !== 'server';
}

async function fixtureBackend() {
  if (!import.meta.env.DEV) {
    throw new Error(NOT_CONNECTED);
  }
  return import('./fixtures/backend');
}

type Backend = Awaited<ReturnType<typeof fixtureBackend>>;

/** Вызов имитации сервера: null — 404 «не найдено», ошибка проверки — 400, прочее — 503. */
async function call<T>(
  run: (backend: Backend) => T | null,
): Promise<{ data: T } | { error: ApiError }> {
  try {
    const backend = await fixtureBackend();
    try {
      const result = run(backend);
      return result === null ? { error: { status: 404, message: 'Не найдено' } } : { data: result };
    } catch (error) {
      if (error instanceof backend.ValidationError) {
        return { error: { status: 400, message: error.message } };
      }
      if (error instanceof backend.ForbiddenError) {
        return { error: { status: 403, message: error.message } };
      }
      if (error instanceof backend.ConflictError) {
        return { error: { status: 409, message: error.message } };
      }
      throw error;
    }
  } catch (error) {
    return { error: { status: 503, message: (error as Error).message } };
  }
}

type QueryFn<T, A> = (
  arg: A,
  api: BaseQueryApi,
  extra: object,
  baseQuery: (
    args: string | FetchArgs,
  ) => QueryReturnValue<unknown, ApiError> | PromiseLike<QueryReturnValue<unknown, ApiError>>,
) => Promise<{ data: T } | { error: ApiError }>;

/**
 * Эндпоинт консоли: в разработке — имитация, иначе настоящий API. request = null — у сервера
 * этого раздела ещё нет (часть 3): честная ошибка вместо выдуманных данных.
 */
function endpoint<T, A>(
  fixture: (backend: Backend, arg: A) => T | null,
  request: ((arg: A) => string | FetchArgs) | null,
): QueryFn<T, A> {
  return async (arg, _api, _extra, baseQuery) => {
    if (useFixtures()) {
      return call((backend) => fixture(backend, arg));
    }
    if (request === null) {
      return { error: { status: 501, message: NOT_CONNECTED } };
    }
    const result = await baseQuery(request(arg));
    return result.error === undefined ? { data: result.data as T } : { error: result.error };
  };
}

function withoutUndefined(query: object): Record<string, unknown> {
  return Object.fromEntries(Object.entries(query).filter(([, value]) => value !== undefined));
}

/** Замечание как multipart: снимок — файлом, остальное — полями формы. */
function feedbackForm(draft: NewFeedback): FormData {
  const form = new FormData();
  form.append('kind', draft.kind);
  form.append('text', draft.text);
  form.append('route', draft.route);
  form.append('appVersion', draft.appVersion);
  form.append('platform', draft.platform);
  form.append('clientLog', draft.clientLog);
  if (draft.screenshot !== null) {
    form.append('screenshot', draft.screenshot, 'screenshot.jpg');
  }
  return form;
}

export const consoleApi = createApi({
  reducerPath: 'consoleApi',
  baseQuery: serverQuery,
  tagTypes: [
    'Application',
    'Applications',
    'Assignments',
    'Company',
    'Contacts',
    'Feedback',
    'Portfolio',
    'Staff',
    'Substitutions',
    'Ticket',
    'TicketTransfer',
    'Sections',
    'TicketQueue',
    'WorkHours',
    'TicketRouting',
    'Me',
    'Modules',
    'Deals',
    'Deal',
    'DealTasks',
    'Escalations',
    'Problems',
    'Incidents',
    'Macros',
  ],
  endpoints: (build) => ({
    getMe: build.query<Me, undefined>({
      queryFn: endpoint(
        (backend) => backend.getMe(),
        () => 'me/',
      ),
      providesTags: ['Me'],
    }),
    createFeedback: build.mutation<FeedbackItem, NewFeedback>({
      queryFn: endpoint(
        (backend, draft) => backend.createFeedback(draft),
        (draft) => ({ url: 'feedback/', method: 'POST', body: feedbackForm(draft) }),
      ),
      invalidatesTags: ['Feedback'],
    }),
    getFeedbackList: build.query<FeedbackList, FeedbackStatus | undefined>({
      queryFn: endpoint(
        (backend, status) => backend.getFeedbackList(status),
        (status) => ({ url: 'feedback/', params: withoutUndefined({ status }) }),
      ),
      providesTags: ['Feedback'],
    }),
    getFeedback: build.query<FeedbackCard, string>({
      queryFn: endpoint(
        (backend, id) => backend.getFeedback(id),
        (id) => `feedback/${id}/`,
      ),
      providesTags: ['Feedback'],
    }),
    changeFeedback: build.mutation<FeedbackCard, FeedbackChange>({
      queryFn: endpoint(
        (backend, change) => backend.changeFeedback(change),
        ({ id, ...body }) => ({ url: `feedback/${id}/`, method: 'PATCH', body }),
      ),
      invalidatesTags: ['Feedback'],
    }),
    commentFeedback: build.mutation<FeedbackCard, { id: string; text: string }>({
      queryFn: endpoint(
        (backend, { id, text }) => backend.commentFeedback(id, text),
        ({ id, text }) => ({ url: `feedback/${id}/comments/`, method: 'POST', body: { text } }),
      ),
      invalidatesTags: ['Feedback'],
    }),
    getFeedbackAttention: build.query<FeedbackAttention, undefined>({
      queryFn: endpoint(
        (backend) => backend.getFeedbackAttention(),
        () => 'feedback/attention/',
      ),
      providesTags: ['Feedback'],
    }),
    logout: build.mutation<null, undefined>({
      queryFn: endpoint(
        () => null,
        () => ({ url: '/auth/logout/', method: 'POST' }),
      ),
    }),
    getPortfolio: build.query<PortfolioRow[], PortfolioQuery>({
      queryFn: endpoint(
        (backend, params) => backend.getPortfolio(params),
        (params) => ({
          url: 'portfolio/',
          // Пустой поиск не отправляется.
          params: withoutUndefined({ ...params, query: params.query?.trim() || undefined }),
        }),
      ),
      providesTags: ['Portfolio'],
    }),
    getCompany: build.query<CompanyCard, string>({
      queryFn: endpoint(
        (backend, id) => backend.getCompany(id),
        (id) => `companies/${id}/`,
      ),
      providesTags: (_result, _error, id) => [{ type: 'Company', id }],
    }),
    markStage: build.mutation<StageMark, StageMark>({
      queryFn: endpoint(
        (backend, mark) => backend.markStage(mark),
        ({ companyId, stage, reachedAt }) =>
          reachedAt === null
            ? { url: `companies/${companyId}/stages/${String(stage)}/`, method: 'DELETE' }
            : {
                url: `companies/${companyId}/stages/${String(stage)}/`,
                method: 'PUT',
                body: { reachedAt },
              },
      ),
      invalidatesTags: (_result, _error, { companyId }) => [
        { type: 'Company', id: companyId },
        'Portfolio',
      ],
    }),
    // Страницы по 20 копятся в одной записи кеша: «Показать ещё» дописывает следующую (#166).
    getCompanyPermissions: build.query<CompanyPermissions, CompanyPermissionsQuery>({
      queryFn: endpoint(
        (backend, { companyId }) => backend.getCompanyPermissions(companyId),
        ({ companyId, offset }) => ({
          url: `companies/${companyId}/permissions/`,
          params: offset ? { offset } : undefined,
        }),
      ),
      serializeQueryArgs: ({ queryArgs }) => queryArgs.companyId,
      merge: (cached, page, { arg }) =>
        arg.offset === 0 ? page : { ...page, users: [...cached.users, ...page.users] },
      forceRefetch: ({ currentArg, previousArg }) => currentArg?.offset !== previousArg?.offset,
    }),
    getCompanyContacts: build.query<CompanyContacts, string>({
      queryFn: endpoint(
        (backend, id) => backend.getCompanyContacts(id),
        (id) => `companies/${id}/contacts/`,
      ),
      providesTags: (_result, _error, id) => [{ type: 'Contacts', id }],
    }),
    getUserFeed: build.query<UserFeed, UserFeedQuery>({
      queryFn: endpoint(
        (backend, query) => backend.getUserFeed(query),
        ({ companyId, userId, failuresOnly }) => ({
          url: `companies/${companyId}/users/${userId}/feed/`,
          params: failuresOnly ? { failuresOnly: 'true' } : {},
        }),
      ),
    }),
    getTicketQueue: build.query<TicketQueuePage, TicketQueueQuery>({
      queryFn: endpoint(
        (backend, query) => backend.getTicketQueue(query),
        (query) => ({ url: 'tickets/', params: withoutUndefined(query) }),
      ),
      providesTags: ['TicketQueue'],
    }),
    getKbArticles: build.query<KbListItem[], KbQuery>({
      queryFn: endpoint(
        (backend, params) => backend.getKbArticles(params),
        (params) => ({
          url: 'kb/',
          // Пустой поиск не отправляется.
          params: withoutUndefined({ ...params, query: params.query?.trim() || undefined }),
        }),
      ),
    }),
    getKbSuggestions: build.query<KbListItem[], string>({
      queryFn: endpoint(
        (backend, ticketId) => backend.getKbSuggestions(ticketId),
        (ticketId) => `tickets/${ticketId}/kb-suggestions/`,
      ),
    }),
    getKbArticle: build.query<KbArticle, string>({
      queryFn: endpoint(
        (backend, id) => backend.getKbArticle(id),
        (id) => `kb/${encodeURIComponent(id)}/`,
      ),
    }),
    getCompanyOptions: build.query<{ id: string; name: string }[], undefined>({
      queryFn: endpoint(
        (backend) => backend.getCompanyOptions(),
        () => 'companies/',
      ),
    }),
    /** С id обращения — только те, кому можно передать именно его (#285, П5). */
    getTicketAssignees: build.query<TicketAssignee[], string | undefined>({
      queryFn: endpoint(
        (backend, ticket) => backend.getTicketAssignees(ticket),
        (ticket) => ({ url: 'tickets/assignees/', params: withoutUndefined({ ticket }) }),
      ),
      providesTags: (_result, _error, id) =>
        id === undefined ? ['TicketQueue'] : [{ type: 'Ticket', id }],
    }),
    reassignTicket: build.mutation<Ticket, TicketReassign>({
      queryFn: endpoint(
        (backend, change) => backend.reassignTicket(change),
        ({ id, ...body }) => ({ url: `tickets/${id}/assignee/`, method: 'PUT', body }),
      ),
      // И при отказе: список сотрудников мог устареть.
      invalidatesTags: (_result, _error, { id }) => [{ type: 'Ticket', id }, 'TicketQueue'],
    }),
    getTicket: build.query<Ticket, string>({
      queryFn: endpoint(
        (backend, id) => backend.getTicket(id),
        (id) => `tickets/${id}/`,
      ),
      providesTags: (_result, _error, id) => [{ type: 'Ticket', id }],
    }),
    /** Предпросмотр смены типа (#285, П4): куда уйдёт обращение. */
    getTicketTransfer: build.query<TicketTransfer, { id: string; type: TicketType }>({
      queryFn: endpoint(
        (backend, { id, type }) => backend.getTicketTransfer(id, type),
        ({ id, type }) => ({ url: `tickets/${id}/transfer/`, params: { type } }),
      ),
      providesTags: ['TicketTransfer'],
    }),
    replyTicket: build.mutation<Ticket, { id: string; text: string }>({
      queryFn: endpoint(
        (backend, { id, text }) => backend.replyTicket(id, text),
        ({ id, text }) => ({ url: `tickets/${id}/reply/`, method: 'POST', body: { text } }),
      ),
      invalidatesTags: (_result, _error, { id }) => [{ type: 'Ticket', id }, 'TicketQueue'],
    }),
    updateTicket: build.mutation<Ticket, TicketUpdate>({
      queryFn: endpoint(
        (backend, update) => backend.updateTicket(update),
        ({ id, ...change }) => ({
          url: `tickets/${id}/`,
          method: 'PATCH',
          body: withoutUndefined(change),
        }),
      ),
      invalidatesTags: (_result, error, { id }) => [
        { type: 'Ticket', id },
        'TicketQueue',
        // Отказ мог быть из-за сменившихся правил: показать, куда обращение уйдёт теперь.
        ...(error ? (['TicketTransfer'] as const) : []),
      ],
    }),
    setTicketSection: build.mutation<Ticket, { id: string; section: string | null }>({
      queryFn: endpoint(
        (backend, change) => backend.setTicketSection(change),
        ({ id, section }) => ({ url: `tickets/${id}/section/`, method: 'PUT', body: { section } }),
      ),
      invalidatesTags: (_result, _error, { id }) => [{ type: 'Ticket', id }, 'TicketQueue'],
    }),
    bulkTickets: build.mutation<BulkResult, BulkRequest>({
      queryFn: endpoint(
        (backend, request) => backend.bulkTickets(request),
        (request) => ({ url: 'tickets/bulk/', method: 'POST', body: request }),
      ),
      // Затронутые карточки, очередь, счётчики инцидентов и проблем.
      invalidatesTags: (result, _error, request) => [
        'TicketQueue',
        'Incidents',
        'Problems',
        ...(result?.done ?? []).map(({ id }) => ({ type: 'Ticket' as const, id })),
        // Объединение (#277) меняет и основное: системное сообщение и список дублей.
        ...(request.action === 'merge' ? [{ type: 'Ticket' as const, id: request.main }] : []),
      ],
    }),
    /** Отсоединить дубль от основного (#277): только руководитель. */
    unmergeTicket: build.mutation<Ticket, { id: string; mainId: string }>({
      queryFn: endpoint(
        (backend, { id }) => backend.unmergeTicket(id),
        ({ id }) => ({ url: `tickets/${id}/unmerge/`, method: 'POST' }),
      ),
      invalidatesTags: (_result, _error, { id, mainId }) => [
        { type: 'Ticket', id },
        { type: 'Ticket', id: mainId },
        'TicketQueue',
        'Problems',
        'Incidents',
      ],
    }),
    setTicketProblem: build.mutation<Ticket, { id: string; problem: string | null }>({
      queryFn: endpoint(
        (backend, change) => backend.setTicketProblem(change),
        ({ id, problem }) => ({ url: `tickets/${id}/problem/`, method: 'PUT', body: { problem } }),
      ),
      invalidatesTags: (_result, _error, { id }) => [
        { type: 'Ticket', id },
        'TicketQueue',
        'Problems',
      ],
    }),
    getProblems: build.query<ProblemListItem[], ProblemQuery>({
      queryFn: endpoint(
        (backend, query) => backend.getProblems(query),
        (query) => ({ url: 'problems/', params: withoutUndefined(query) }),
      ),
      providesTags: ['Problems'],
    }),
    getProblem: build.query<Problem, string>({
      queryFn: endpoint(
        (backend, id) => backend.getProblem(id),
        (id) => `problems/${id}/`,
      ),
      providesTags: ['Problems'],
    }),
    createProblem: build.mutation<Problem, ProblemDraft>({
      queryFn: endpoint(
        (backend, draft) => backend.createProblem(draft),
        (draft) => ({ url: 'problems/', method: 'POST', body: draft }),
      ),
      invalidatesTags: ['Problems'],
    }),
    updateProblem: build.mutation<Problem, ProblemChange>({
      queryFn: endpoint(
        (backend, change) => backend.updateProblem(change),
        ({ id, ...change }) => ({
          url: `problems/${id}/`,
          method: 'PATCH',
          body: withoutUndefined(change),
        }),
      ),
      // Заголовок проблемы виден в карточке инцидента (#249).
      invalidatesTags: ['Problems', 'Incidents'],
    }),
    notifyProblem: build.mutation<NotifyResult, { id: string; text: string }>({
      queryFn: endpoint(
        (backend, arg) => backend.notifyProblem(arg),
        ({ id, text }) => ({ url: `problems/${id}/notify/`, method: 'POST', body: { text } }),
      ),
      invalidatesTags: ['Problems', 'TicketQueue', 'Ticket'],
    }),
    setTicketIncident: build.mutation<Ticket, { id: string; incident: string | null }>({
      queryFn: endpoint(
        (backend, change) => backend.setTicketIncident(change),
        ({ id, incident }) => ({
          url: `tickets/${id}/incident/`,
          method: 'PUT',
          body: { incident },
        }),
      ),
      invalidatesTags: (_result, _error, { id }) => [
        { type: 'Ticket', id },
        'TicketQueue',
        'Incidents',
      ],
    }),
    getIncidents: build.query<IncidentListItem[], IncidentQuery>({
      queryFn: endpoint(
        (backend, query) => backend.getIncidents(query),
        (query) => ({ url: 'incidents/', params: withoutUndefined(query) }),
      ),
      providesTags: ['Incidents'],
    }),
    getIncident: build.query<Incident, string>({
      queryFn: endpoint(
        (backend, id) => backend.getIncident(id),
        (id) => `incidents/${id}/`,
      ),
      providesTags: ['Incidents'],
    }),
    /** Баннер у сотрудников (#249): опрашивается раз в минуту, в журнал не пишет. */
    getActiveIncidents: build.query<ActiveIncident[], undefined>({
      queryFn: endpoint(
        (backend) => backend.getActiveIncidents(),
        () => 'incidents/active/',
      ),
      providesTags: ['Incidents'],
    }),
    createIncident: build.mutation<Incident, IncidentDraft>({
      queryFn: endpoint(
        (backend, draft) => backend.createIncident(draft),
        (draft) => ({ url: 'incidents/', method: 'POST', body: draft }),
      ),
      invalidatesTags: ['Incidents'],
    }),
    updateIncident: build.mutation<Incident, IncidentChange>({
      queryFn: endpoint(
        (backend, change) => backend.updateIncident(change),
        ({ id, ...change }) => ({
          url: `incidents/${id}/`,
          method: 'PATCH',
          body: withoutUndefined(change),
        }),
      ),
      // Статус и шаблон инцидента видны в карточке обращения.
      invalidatesTags: ['Incidents', 'Ticket'],
    }),
    postIncidentUpdate: build.mutation<Incident, { id: string; message: string }>({
      queryFn: endpoint(
        (backend, arg) => backend.postIncidentUpdate(arg),
        ({ id, message }) => ({
          url: `incidents/${id}/updates/`,
          method: 'POST',
          body: { message },
        }),
      ),
      invalidatesTags: ['Incidents', 'TicketQueue', 'Ticket'],
    }),
    resolveIncident: build.mutation<Incident, { id: string; message: string; verified: boolean }>({
      queryFn: endpoint(
        (backend, arg) => backend.resolveIncident(arg),
        ({ id, ...body }) => ({ url: `incidents/${id}/resolve/`, method: 'POST', body }),
      ),
      invalidatesTags: ['Incidents', 'TicketQueue', 'Ticket'],
    }),
    cancelIncident: build.mutation<Incident, { id: string; reason: string }>({
      queryFn: endpoint(
        (backend, arg) => backend.cancelIncident(arg),
        ({ id, reason }) => ({ url: `incidents/${id}/cancel/`, method: 'POST', body: { reason } }),
      ),
      invalidatesTags: ['Incidents', 'Ticket'],
    }),
    getSections: build.query<ProductSection[], undefined>({
      queryFn: endpoint(
        (backend) => backend.getSections(),
        () => 'product-sections/',
      ),
      providesTags: ['Sections'],
    }),
    createSection: build.mutation<ProductSection, ProductSection>({
      queryFn: endpoint(
        (backend, draft) => backend.createSection(draft),
        (draft) => ({ url: 'product-sections/', method: 'POST', body: draft }),
      ),
      invalidatesTags: ['Sections'],
    }),
    updateSection: build.mutation<ProductSection, Partial<ProductSection> & { code: string }>({
      queryFn: endpoint(
        (backend, change) => backend.updateSection(change),
        ({ code, ...change }) => ({
          url: `product-sections/${code}/`,
          method: 'PATCH',
          body: withoutUndefined(change),
        }),
      ),
      invalidatesTags: ['Sections', 'TicketQueue', 'Ticket'],
    }),
    contactUser: build.mutation<ContactEntry, OperatorContact>({
      queryFn: endpoint(
        (backend, contact) => backend.contactUser(contact),
        ({ companyId, ...body }) => ({
          url: `companies/${companyId}/contacts/`,
          method: 'POST',
          body,
        }),
      ),
      invalidatesTags: (_result, _error, { companyId }) => [{ type: 'Contacts', id: companyId }],
    }),
    getDashboard: build.query<Dashboard, undefined>({
      queryFn: endpoint(
        (backend) => backend.getDashboard(),
        () => 'dashboard/',
      ),
    }),
    addNote: build.mutation<ContactEntry, { companyId: string; text: string }>({
      queryFn: endpoint(
        (backend, { companyId, text }) => backend.addNote(companyId, text),
        ({ companyId, text }) => ({
          url: `companies/${companyId}/notes/`,
          method: 'POST',
          body: { text },
        }),
      ),
      invalidatesTags: (_result, _error, { companyId }) => [{ type: 'Contacts', id: companyId }],
    }),
    getStaff: build.query<StaffMember[], undefined>({
      queryFn: endpoint(
        (backend) => backend.getStaff(),
        () => 'staff/',
      ),
      providesTags: ['Staff'],
    }),
    createStaff: build.mutation<StaffMember, NewStaff>({
      queryFn: endpoint(
        (backend, data) => backend.createStaff(data),
        (body) => ({ url: 'staff/', method: 'POST', body }),
      ),
      invalidatesTags: ['Staff'],
    }),
    updateStaff: build.mutation<StaffMember, StaffUpdate>({
      queryFn: endpoint(
        (backend, data) => backend.updateStaff(data),
        ({ id, ...body }) => ({
          url: `staff/${id}/`,
          method: 'PATCH',
          body: withoutUndefined(body),
        }),
      ),
      invalidatesTags: ['Staff'],
    }),
    setStaffBlocked: build.mutation<StaffMember, { id: string; blocked: boolean }>({
      queryFn: endpoint(
        (backend, { id, blocked }) => backend.setStaffBlocked(id, blocked),
        ({ id, blocked }) => ({
          url: `staff/${id}/${blocked ? 'block' : 'unblock'}/`,
          method: 'POST',
        }),
      ),
      invalidatesTags: ['Staff'],
    }),
    // Каждый просмотр журнала пишется в журнал (#136): кэш не переиспользуется.
    getAuditView: build.query<AuditPage, AuditFilter>({
      queryFn: endpoint(
        (backend, filter) => backend.getAuditView(filter),
        (filter) => ({ url: 'audit/view/', params: withoutUndefined(filter) }),
      ),
      keepUnusedDataFor: 0,
    }),
    checkAuditChain: build.query<ChainState, undefined>({
      queryFn: endpoint(
        (backend) => backend.checkAuditChain(),
        () => 'audit/chain/',
      ),
      keepUnusedDataFor: 0,
    }),
    getEngineers: build.query<Person[], undefined>({
      queryFn: endpoint(
        (backend) => backend.getEngineers(),
        () => 'staffing/engineers/',
      ),
    }),
    /** Коммерческие специалисты для замещений (#285): только руководителю. */
    getSpecialists: build.query<Person[], undefined>({
      queryFn: endpoint(
        (backend) => backend.getSpecialists(),
        () => 'staffing/specialists/',
      ),
    }),
    getCompanyEscalations: build.query<Escalation[], string>({
      queryFn: endpoint(
        (backend, companyId) => backend.getCompanyEscalations(companyId),
        (companyId) => `companies/${companyId}/escalations/`,
      ),
      providesTags: ['Escalations'],
    }),
    openEscalation: build.mutation<Escalation, NewEscalation>({
      queryFn: endpoint(
        (backend, draft) => backend.openEscalation(draft),
        ({ companyId, engineerId, dueAt }) => ({
          url: `companies/${companyId}/escalations/`,
          method: 'POST',
          body: { engineerId, dueAt },
        }),
      ),
      invalidatesTags: ['Escalations'],
    }),
    extendEscalation: build.mutation<Escalation, { id: string; dueAt: string }>({
      queryFn: endpoint(
        (backend, change) => backend.extendEscalation(change),
        ({ id, dueAt }) => ({ url: `escalations/${id}/extend/`, method: 'POST', body: { dueAt } }),
      ),
      invalidatesTags: ['Escalations'],
    }),
    closeEscalation: build.mutation<Escalation, string>({
      queryFn: endpoint(
        (backend, id) => backend.closeEscalation(id),
        (id) => ({ url: `escalations/${id}/close/`, method: 'POST' }),
      ),
      invalidatesTags: ['Escalations'],
    }),
    getManagers: build.query<Person[], undefined>({
      queryFn: endpoint(
        (backend) => backend.getManagers(),
        () => 'staffing/managers/',
      ),
    }),
    getAssignments: build.query<CompanyAssignment[], undefined>({
      queryFn: endpoint(
        (backend) => backend.getAssignments(),
        () => 'assignments/',
      ),
      providesTags: ['Assignments'],
    }),
    // Передача переносит открытые обращения: портфель и очереди тоже обновляются (#128).
    assignCompany: build.mutation<AssignResult, AssignRequest>({
      queryFn: endpoint(
        (backend, data) => backend.assignCompany(data),
        (body) => ({ url: 'assignments/', method: 'POST', body }),
      ),
      invalidatesTags: ['Assignments', 'Portfolio', 'Company', 'Ticket', 'TicketQueue'],
    }),
    getModules: build.query<ConsoleModule[], undefined>({
      queryFn: endpoint(
        (backend) => backend.getModules(),
        () => 'modules/',
      ),
      providesTags: ['Modules'],
    }),
    getDeals: build.query<DealItem[], DealsQuery>({
      queryFn: endpoint(
        (backend, query) => backend.getDeals(query),
        (query) => ({
          url: 'deals/',
          params: withoutUndefined({
            pipeline: query.pipeline,
            mine: query.mine === true ? 'true' : undefined,
            ownerless: query.ownerless === true ? 'true' : undefined,
            query: query.query === '' ? undefined : query.query,
          }),
        }),
      ),
      providesTags: ['Deals'],
    }),
    getDeal: build.query<DealCard, string>({
      queryFn: endpoint(
        (backend, id) => backend.getDeal(id),
        (id) => `deals/${id}/`,
      ),
      // Каждый показ карточки — запись deal_viewed в журнале: без кеша после ухода со страницы.
      keepUnusedDataFor: 0,
      providesTags: (_result, _error, id) => [{ type: 'Deal', id }],
    }),
    // Каждый запрос контакта на сервере пишется в журнал: только по кнопке, без кеша.
    getDealContact: build.query<DealContact, string>({
      queryFn: endpoint(
        (backend, id) => backend.getDealContact(id),
        (id) => `deals/${id}/contact/`,
      ),
      keepUnusedDataFor: 0,
    }),
    // Подсказка на сервере ограничена 30 в час и пишется в журнал: только по кнопке, без кеша.
    getDealCompanyMatch: build.query<{ match: { id: string; name: string } | null }, string>({
      queryFn: endpoint(
        (backend, id) => backend.getDealCompanyMatch(id),
        (id) => `deals/${id}/company-match/`,
      ),
      keepUnusedDataFor: 0,
    }),
    // Каждый показ сводки — company_viewed в журнале.
    getDealCompanySummary: build.query<DealCompanySummary, string>({
      queryFn: endpoint(
        (backend, id) => backend.getDealCompanySummary(id),
        (id) => `deals/${id}/company-summary/`,
      ),
      // Без тегов: действия в карточке не перезапрашивают сводку и не пишут лишний просмотр.
      keepUnusedDataFor: 0,
    }),
    linkDealCompany: build.mutation<DealCard, { id: string; companyId: string | null }>({
      queryFn: endpoint(
        (backend, link) => backend.linkDealCompany(link),
        ({ id, companyId }) => ({
          url: `deals/${id}/company/`,
          method: 'POST',
          body: { companyId },
        }),
      ),
      invalidatesTags: (_result, _error, { id }) => ['Deals', { type: 'Deal', id }],
    }),
    getDealTasks: build.query<DealTask[], string>({
      queryFn: endpoint(
        (backend, id) => backend.getDealTasks(id),
        (id) => `deals/${id}/tasks/`,
      ),
      // Показ пишется в журнал: без кеша, каждый раз с сервера.
      keepUnusedDataFor: 0,
      providesTags: ['DealTasks'],
    }),
    getDealAnalytics: build.query<DealAnalytics, AnalyticsQuery>({
      queryFn: endpoint(
        (backend, query) => backend.getDealAnalytics(query),
        ({ pipeline, period, date }) => ({
          url: 'deals/analytics/',
          params: { pipeline, period, ...(date ? { date } : {}) },
        }),
      ),
      providesTags: ['Deal'],
    }),
    getMyDealTasks: build.query<MyDealTask[], undefined>({
      queryFn: endpoint(
        (backend) => backend.getMyDealTasks(),
        () => 'deals/tasks/',
      ),
      // Показ пишется в журнал: без кеша, каждый раз с сервера.
      keepUnusedDataFor: 0,
      providesTags: ['DealTasks'],
    }),
    addDealTask: build.mutation<DealTask, { id: string; text: string; dueDate: string }>({
      queryFn: endpoint(
        (backend, draft) => backend.addDealTask(draft),
        ({ id, text, dueDate }) => ({
          url: `deals/${id}/tasks/`,
          method: 'POST',
          body: { text, dueDate },
        }),
      ),
      invalidatesTags: (_result, _error, { id }) => ['DealTasks', { type: 'Deal', id }],
    }),
    setDealTaskDone: build.mutation<DealTask, { taskId: string; done: boolean }>({
      queryFn: endpoint(
        (backend, change) => backend.setDealTaskDone(change),
        ({ taskId, done }) => ({
          url: `deals/tasks/${taskId}/done/`,
          method: 'POST',
          body: { done },
        }),
      ),
      invalidatesTags: (result) => [
        'DealTasks',
        ...(result ? [{ type: 'Deal' as const, id: result.dealId }] : []),
      ],
    }),
    getDealOwners: build.query<{ id: string; fullName: string }[], undefined>({
      queryFn: endpoint(
        (backend) => backend.getDealOwners(),
        () => 'deals/owners/',
      ),
    }),
    createDeal: build.mutation<DealCard, NewDeal>({
      queryFn: endpoint(
        (backend, draft) => backend.createDeal(draft),
        (draft) => ({
          url: 'deals/',
          method: 'POST',
          body: withoutUndefined({ ...draft, amount: draft.amount === '' ? null : draft.amount }),
        }),
      ),
      invalidatesTags: ['Deals'],
    }),
    createDealFromApplication: build.mutation<
      DealCard,
      { applicationId: string; ownerId?: string }
    >({
      queryFn: endpoint(
        (backend, request) => backend.createDealFromApplication(request),
        ({ applicationId, ownerId }) => ({
          url: `applications/${applicationId}/deal/`,
          method: 'POST',
          body: ownerId ? { ownerId } : {},
        }),
      ),
      invalidatesTags: (_result, _error, { applicationId }) => [
        'Deals',
        { type: 'Application', id: applicationId },
      ],
    }),
    updateDeal: build.mutation<DealCard, { id: string; changes: DealChanges }>({
      queryFn: endpoint(
        (backend, change) => backend.updateDeal(change),
        ({ id, changes }) => ({ url: `deals/${id}/`, method: 'PATCH', body: changes }),
      ),
      invalidatesTags: (_result, _error, { id }) => ['Deals', { type: 'Deal', id }],
    }),
    moveDeal: build.mutation<DealCard, { id: string; stage: string }>({
      queryFn: endpoint(
        (backend, move) => backend.moveDeal(move),
        ({ id, stage }) => ({ url: `deals/${id}/stage/`, method: 'POST', body: { stage } }),
      ),
      invalidatesTags: (_result, _error, { id }) => ['Deals', { type: 'Deal', id }],
    }),
    loseDeal: build.mutation<DealCard, { id: string; reason: string; text: string }>({
      queryFn: endpoint(
        (backend, loss) => backend.loseDeal(loss),
        ({ id, reason, text }) => ({
          url: `deals/${id}/lose/`,
          method: 'POST',
          body: { reason, text },
        }),
      ),
      invalidatesTags: (_result, _error, { id }) => ['Deals', { type: 'Deal', id }],
    }),
    reassignDeal: build.mutation<DealCard, { id: string; ownerId: string }>({
      queryFn: endpoint(
        (backend, change) => backend.reassignDeal(change),
        ({ id, ownerId }) => ({ url: `deals/${id}/owner/`, method: 'POST', body: { ownerId } }),
      ),
      invalidatesTags: (_result, _error, { id }) => ['Deals', { type: 'Deal', id }],
    }),
    toggleModule: build.mutation<ConsoleModule, { key: ModuleKey; enabled: boolean }>({
      queryFn: endpoint(
        (backend, change) => backend.toggleModule(change),
        ({ key, enabled }) => ({ url: `modules/${key}/`, method: 'PUT', body: { enabled } }),
      ),
      // Меню берёт модули из /me: после переключения перечитываем и его.
      invalidatesTags: ['Modules', 'Me'],
    }),
    getWorkHours: build.query<WorkHours, undefined>({
      queryFn: endpoint(
        (backend) => backend.getWorkHours(),
        () => 'work-hours/',
      ),
      providesTags: ['WorkHours'],
    }),
    getWorkHoursNow: build.query<WorkHoursNow, undefined>({
      queryFn: endpoint(
        (backend) => backend.getWorkHoursNow(),
        () => 'work-hours/now/',
      ),
      providesTags: ['WorkHours'],
    }),
    changeWorkHours: build.mutation<WorkHours, WorkHoursChange>({
      queryFn: endpoint(
        (backend, change) => backend.changeWorkHours(change),
        (body) => ({ url: 'work-hours/', method: 'PUT', body }),
      ),
      invalidatesTags: ['WorkHours'],
    }),
    getTicketRouting: build.query<TicketRouting, undefined>({
      queryFn: endpoint(
        (backend) => backend.getTicketRouting(),
        () => 'ticket-routing/',
      ),
      providesTags: ['TicketRouting'],
    }),
    changeTicketRouting: build.mutation<TicketRouting, TicketRoutingChange>({
      queryFn: endpoint(
        (backend, change) => backend.changeTicketRouting(change),
        (body) => ({ url: 'ticket-routing/', method: 'PUT', body }),
      ),
      invalidatesTags: ['TicketRouting'],
    }),
    getMacros: build.query<Macro[], undefined>({
      queryFn: endpoint(
        (backend) => backend.getMacros(),
        () => 'macros/',
      ),
      providesTags: ['Macros'],
    }),
    createMacro: build.mutation<Macro, MacroFields>({
      queryFn: endpoint(
        (backend, fields) => backend.createMacro(fields),
        (body) => ({ url: 'macros/', method: 'POST', body }),
      ),
      invalidatesTags: ['Macros'],
    }),
    // Отказ 409 тоже перечитывает список: форма показывает новый текст коллеги (#331).
    editMacro: build.mutation<Macro, MacroEdit>({
      queryFn: endpoint(
        (backend, edit) => backend.editMacro(edit),
        ({ id, ...body }) => ({ url: `macros/${id}/`, method: 'PUT', body }),
      ),
      invalidatesTags: ['Macros'],
    }),
    archiveMacro: build.mutation<Macro, { id: string; archived: boolean; version: number }>({
      queryFn: endpoint(
        (backend, arg) => backend.archiveMacro(arg),
        ({ id, ...body }) => ({ url: `macros/${id}/archive/`, method: 'POST', body }),
      ),
      invalidatesTags: ['Macros'],
    }),
    getMacroHistory: build.query<MacroVersion[], string>({
      queryFn: endpoint(
        (backend, id) => backend.getMacroHistory(id),
        (id) => `macros/${id}/history/`,
      ),
      providesTags: ['Macros'],
    }),
    restoreMacro: build.mutation<Macro, { id: string; to: number; version: number }>({
      queryFn: endpoint(
        (backend, arg) => backend.restoreMacro(arg),
        ({ id, ...body }) => ({ url: `macros/${id}/restore/`, method: 'POST', body }),
      ),
      invalidatesTags: ['Macros'],
    }),
    getSubstitutions: build.query<Substitution[], undefined>({
      queryFn: endpoint(
        (backend) => backend.getSubstitutions(),
        () => 'substitutions/',
      ),
      providesTags: ['Substitutions'],
    }),
    createSubstitution: build.mutation<Substitution, NewSubstitution>({
      queryFn: endpoint(
        (backend, data) => backend.createSubstitution(data),
        (body) => ({ url: 'substitutions/', method: 'POST', body }),
      ),
      invalidatesTags: ['Substitutions'],
    }),
    endSubstitution: build.mutation<Substitution, string>({
      queryFn: endpoint(
        (backend, id) => backend.endSubstitution(id),
        (id) => ({ url: `substitutions/${id}/end/`, method: 'POST' }),
      ),
      invalidatesTags: ['Substitutions'],
    }),
    getApplications: build.query<ApplicationItem[], ApplicationsFilter>({
      queryFn: endpoint(
        (backend, status) => backend.getApplications(status),
        (status) => ({ url: 'applications/', params: { status } }),
      ),
      providesTags: ['Applications'],
    }),
    getApplicationsCounter: build.query<{ waiting: number }, undefined>({
      queryFn: endpoint(
        (backend) => backend.getApplicationsCounter(),
        () => 'applications/counter/',
      ),
      providesTags: ['Applications'],
    }),
    getApplication: build.query<ApplicationCard, string>({
      queryFn: endpoint(
        (backend, id) => backend.getApplication(id),
        (id) => `applications/${id}/`,
      ),
      providesTags: (_result, _error, id) => [{ type: 'Application', id }],
    }),
    createApplication: build.mutation<ApplicationCard, NewApplication>({
      queryFn: endpoint(
        (backend, data) => backend.createApplication(data),
        (data) => ({ url: 'applications/', method: 'POST', body: withoutUndefined(data) }),
      ),
      invalidatesTags: ['Applications'],
    }),
    contactApplication: build.mutation<ApplicationCard, ApplicationContact>({
      queryFn: endpoint(
        (backend, contact) => backend.contactApplication(contact),
        ({ id, ...body }) => ({ url: `applications/${id}/contacts/`, method: 'POST', body }),
      ),
      invalidatesTags: (_result, _error, { id }) => [{ type: 'Application', id }, 'Applications'],
    }),
    closeApplication: build.mutation<ApplicationCard, ApplicationClose>({
      queryFn: endpoint(
        (backend, close) => backend.closeApplication(close),
        ({ id, ...body }) => ({
          url: `applications/${id}/status/`,
          method: 'POST',
          body: withoutUndefined(body),
        }),
      ),
      invalidatesTags: (_result, _error, { id }) => [{ type: 'Application', id }, 'Applications'],
    }),
    getApplicationCompanies: build.query<CompanyOption[], { id: string; q?: string }>({
      queryFn: endpoint(
        (backend, { id, q }) => backend.getApplicationCompanies(id, q),
        ({ id, q }) => ({
          url: `applications/${id}/companies/`,
          params: q === undefined ? undefined : { q },
        }),
      ),
      providesTags: (_result, _error, { id }) => [{ type: 'Application', id }],
    }),
    linkApplication: build.mutation<ApplicationLinked, { id: string; company: string }>({
      queryFn: endpoint(
        (backend, { id, company }) => backend.linkApplication(id, company),
        ({ id, company }) => ({
          url: `applications/${id}/link/`,
          method: 'POST',
          body: { company },
        }),
      ),
      invalidatesTags: (_result, _error, { id }) => [
        { type: 'Application', id },
        'Applications',
        'Company',
        'Portfolio',
        'TicketQueue',
      ],
    }),
    getAssignees: build.query<AssigneeOption[], undefined>({
      queryFn: endpoint(
        (backend) => backend.getAssignees(),
        () => 'applications/assignees/',
      ),
      providesTags: ['Applications'],
    }),
    reassignApplication: build.mutation<ApplicationCard, { id: string; assignee: string }>({
      queryFn: endpoint(
        (backend, { id, assignee }) => backend.reassignApplication(id, assignee),
        ({ id, assignee }) => ({
          url: `applications/${id}/assignee/`,
          method: 'POST',
          body: { assignee },
        }),
      ),
      invalidatesTags: (_result, _error, { id }) => [{ type: 'Application', id }, 'Applications'],
    }),
  }),
});

export const {
  useCloseApplicationMutation,
  useContactApplicationMutation,
  useCreateApplicationMutation,
  useGetApplicationCompaniesQuery,
  useGetApplicationQuery,
  useGetApplicationsCounterQuery,
  useGetApplicationsQuery,
  useGetAssigneesQuery,
  useLinkApplicationMutation,
  useReassignApplicationMutation,
  useAddNoteMutation,
  useContactUserMutation,
  useGetCompanyContactsQuery,
  useGetCompanyPermissionsQuery,
  useGetCompanyQuery,
  useGetDashboardQuery,
  useGetMeQuery,
  useLogoutMutation,
  useCreateFeedbackMutation,
  useGetFeedbackListQuery,
  useGetFeedbackQuery,
  useChangeFeedbackMutation,
  useCommentFeedbackMutation,
  useGetFeedbackAttentionQuery,
  useMarkStageMutation,
  useGetPortfolioQuery,
  useGetTicketQuery,
  useGetTicketTransferQuery,
  useReassignTicketMutation,
  useGetTicketQueueQuery,
  useGetTicketAssigneesQuery,
  useGetCompanyOptionsQuery,
  useGetKbArticlesQuery,
  useGetKbSuggestionsQuery,
  useGetKbArticleQuery,
  useGetUserFeedQuery,
  useReplyTicketMutation,
  useUpdateTicketMutation,
  useSetTicketSectionMutation,
  useGetSectionsQuery,
  useSetTicketProblemMutation,
  useUnmergeTicketMutation,
  useBulkTicketsMutation,
  useGetProblemsQuery,
  useGetProblemQuery,
  useCreateProblemMutation,
  useUpdateProblemMutation,
  useNotifyProblemMutation,
  useSetTicketIncidentMutation,
  useGetIncidentsQuery,
  useGetIncidentQuery,
  useGetActiveIncidentsQuery,
  useCreateIncidentMutation,
  useUpdateIncidentMutation,
  usePostIncidentUpdateMutation,
  useResolveIncidentMutation,
  useCancelIncidentMutation,
  useCreateSectionMutation,
  useUpdateSectionMutation,
  useCreateStaffMutation,
  useGetStaffQuery,
  useSetStaffBlockedMutation,
  useUpdateStaffMutation,
  useAssignCompanyMutation,
  useCreateSubstitutionMutation,
  useEndSubstitutionMutation,
  useGetModulesQuery,
  useGetDealsQuery,
  useGetDealQuery,
  useLazyGetDealContactQuery,
  useGetDealOwnersQuery,
  useGetDealTasksQuery,
  useGetMyDealTasksQuery,
  useGetDealAnalyticsQuery,
  useCreateDealFromApplicationMutation,
  useAddDealTaskMutation,
  useSetDealTaskDoneMutation,
  useLazyGetDealCompanyMatchQuery,
  useGetDealCompanySummaryQuery,
  useLinkDealCompanyMutation,
  useCreateDealMutation,
  useUpdateDealMutation,
  useMoveDealMutation,
  useLoseDealMutation,
  useReassignDealMutation,
  useGetWorkHoursQuery,
  useToggleModuleMutation,
  useGetWorkHoursNowQuery,
  useChangeWorkHoursMutation,
  useGetTicketRoutingQuery,
  useChangeTicketRoutingMutation,
  useGetAssignmentsQuery,
  useGetManagersQuery,
  useGetEngineersQuery,
  useGetSpecialistsQuery,
  useGetCompanyEscalationsQuery,
  useOpenEscalationMutation,
  useExtendEscalationMutation,
  useCloseEscalationMutation,
  useGetSubstitutionsQuery,
  useGetAuditViewQuery,
  useLazyCheckAuditChainQuery,
  useArchiveMacroMutation,
  useCreateMacroMutation,
  useEditMacroMutation,
  useGetMacroHistoryQuery,
  useGetMacrosQuery,
  useRestoreMacroMutation,
} = consoleApi;
