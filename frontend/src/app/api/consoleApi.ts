import { createApi, fakeBaseQuery } from '@reduxjs/toolkit/query/react';

import type {
  CompanyCard,
  CompanyContacts,
  CompanyPermissions,
  ContactEntry,
  PortfolioQuery,
  PortfolioRow,
} from '../../entities/company/model';
import type { UserFeed, UserFeedQuery } from '../../entities/feed/model';
import type { Ticket, TicketQueueItem, TicketQueueQuery } from '../../entities/ticket/model';

export interface ApiError {
  status: number;
  message: string;
}

// До подключения API ASU (#10) данные отдаёт имитация сервера, только в разработке и тестах.
// В production-сборке её нет: условие на import.meta.env.DEV вырезает импорт при сборке.
async function fixtureBackend() {
  if (!import.meta.env.DEV) {
    throw new Error('API консоли ещё не подключено');
  }
  return import('./fixtures/backend');
}

type Backend = Awaited<ReturnType<typeof fixtureBackend>>;

/** Вызов имитации сервера: null — 404 «не найдено», исключение — 503. */
async function call<T>(
  run: (backend: Backend) => T | null,
): Promise<{ data: T } | { error: ApiError }> {
  try {
    const result = run(await fixtureBackend());
    return result === null ? { error: { status: 404, message: 'Не найдено' } } : { data: result };
  } catch (error) {
    return { error: { status: 503, message: (error as Error).message } };
  }
}

export const consoleApi = createApi({
  reducerPath: 'consoleApi',
  baseQuery: fakeBaseQuery<ApiError>(),
  tagTypes: ['Contacts'],
  endpoints: (build) => ({
    getPortfolio: build.query<PortfolioRow[], PortfolioQuery>({
      queryFn: (params) => call((backend) => backend.getPortfolio(params)),
    }),
    getCompany: build.query<CompanyCard, string>({
      queryFn: (id) => call((backend) => backend.getCompany(id)),
    }),
    getCompanyPermissions: build.query<CompanyPermissions, string>({
      queryFn: (id) => call((backend) => backend.getCompanyPermissions(id)),
    }),
    getCompanyContacts: build.query<CompanyContacts, string>({
      queryFn: (id) => call((backend) => backend.getCompanyContacts(id)),
      providesTags: (_result, _error, id) => [{ type: 'Contacts', id }],
    }),
    getUserFeed: build.query<UserFeed, UserFeedQuery>({
      queryFn: (query) => call((backend) => backend.getUserFeed(query)),
    }),
    getTicketQueue: build.query<TicketQueueItem[], TicketQueueQuery>({
      queryFn: (query) => call((backend) => backend.getTicketQueue(query)),
    }),
    getTicket: build.query<Ticket, string>({
      queryFn: (id) => call((backend) => backend.getTicket(id)),
    }),
    addNote: build.mutation<ContactEntry, { companyId: string; text: string }>({
      queryFn: ({ companyId, text }) => call((backend) => backend.addNote(companyId, text)),
      invalidatesTags: (_result, _error, { companyId }) => [{ type: 'Contacts', id: companyId }],
    }),
  }),
});

export const {
  useAddNoteMutation,
  useGetCompanyContactsQuery,
  useGetCompanyPermissionsQuery,
  useGetCompanyQuery,
  useGetPortfolioQuery,
  useGetTicketQuery,
  useGetTicketQueueQuery,
  useGetUserFeedQuery,
} = consoleApi;
