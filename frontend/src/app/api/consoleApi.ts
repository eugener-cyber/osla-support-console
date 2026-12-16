import { createApi, fakeBaseQuery } from '@reduxjs/toolkit/query/react';

import type { CompanyCard, PortfolioQuery, PortfolioRow } from '../../entities/company/model';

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

export const consoleApi = createApi({
  reducerPath: 'consoleApi',
  baseQuery: fakeBaseQuery<ApiError>(),
  endpoints: (build) => ({
    getPortfolio: build.query<PortfolioRow[], PortfolioQuery>({
      async queryFn(params) {
        try {
          const backend = await fixtureBackend();
          return { data: backend.getPortfolio(params) };
        } catch (error) {
          return { error: { status: 503, message: (error as Error).message } };
        }
      },
    }),
    getCompany: build.query<CompanyCard, string>({
      async queryFn(id) {
        try {
          const backend = await fixtureBackend();
          const card = backend.getCompany(id);
          return card ? { data: card } : { error: { status: 404, message: 'Не найдено' } };
        } catch (error) {
          return { error: { status: 503, message: (error as Error).message } };
        }
      },
    }),
  }),
});

export const { useGetCompanyQuery, useGetPortfolioQuery } = consoleApi;
