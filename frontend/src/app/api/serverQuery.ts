import {
  type BaseQueryFn,
  type FetchArgs,
  type FetchBaseQueryError,
  fetchBaseQuery,
} from '@reduxjs/toolkit/query/react';

import type { ApiError } from './consoleApi';
import { LOGIN_PATH, goToLogin } from './navigation';

/** Токен CSRF Django из куки csrftoken (ADR-0002: SPA шлёт его в X-CSRFToken). */
export function csrfToken(cookie: string = document.cookie): string | null {
  const pair = cookie
    .split(';')
    .map((part) => part.trim())
    .find((part) => part.startsWith('csrftoken='));
  return pair === undefined ? null : decodeURIComponent(pair.slice('csrftoken='.length));
}

const raw = fetchBaseQuery({
  credentials: 'include',
  prepareHeaders: (headers, { type }) => {
    const token = csrfToken();
    if (type === 'mutation' && token !== null) {
      headers.set('X-CSRFToken', token);
    }
    return headers;
  },
});

/**
 * Адрес от origin страницы: «me/» → /api/v1/me/, «/auth/logout/» — как есть. Абсолютный
 * адрес нужен и fetch вне браузера (тесты), и чтобы /auth/ не ушёл под /api/v1/.
 */
function absolute(args: string | FetchArgs): FetchArgs {
  const request = typeof args === 'string' ? { url: args } : args;
  const path = request.url.startsWith('/') ? request.url : `/api/v1/${request.url}`;
  return { ...request, url: `${window.location.origin}${path}` };
}

function message(error: FetchBaseQueryError, mutation: boolean): string {
  if (typeof error.status !== 'number') {
    return 'Сервер консоли недоступен';
  }
  const data = error.data as { detail?: unknown } | null | undefined;
  if (data && typeof data.detail === 'string') {
    return data.detail;
  }
  if (error.status === 403) {
    // На изменении 403 без detail — чаще всего устаревший токен CSRF (ревью #78).
    return mutation ? 'Сессия устарела: обновите страницу и повторите' : 'Недостаточно прав';
  }
  return `Ошибка сервера (${String(error.status)})`;
}

/**
 * Запрос к API консоли с сессией сотрудника. 401 — сессии нет или она кончилась: переход на
 * страницу входа. На самой странице входа перехода нет, чтобы не было петли.
 */
export const serverQuery: BaseQueryFn<string | FetchArgs, unknown, ApiError> = async (
  args,
  api,
  extra,
) => {
  const result = await raw(absolute(args), api, extra);
  if (result.error === undefined) {
    return { data: result.data };
  }
  const status = typeof result.error.status === 'number' ? result.error.status : 503;
  if (status === 401 && window.location.pathname !== LOGIN_PATH) {
    goToLogin();
  }
  return { error: { status, message: message(result.error, api.type === 'mutation') } };
};
