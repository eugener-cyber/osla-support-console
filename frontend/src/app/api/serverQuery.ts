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

/** Первая ошибка поля из ответа DRF 400 ({"inn": ["…"]}) — чтобы форма показала причину. */
function firstFieldError(data: unknown): string | null {
  if (data === null || typeof data !== 'object') {
    return null;
  }
  for (const value of Object.values(data)) {
    if (Array.isArray(value) && typeof value[0] === 'string') {
      return value[0];
    }
  }
  return null;
}

function message(error: FetchBaseQueryError): string {
  if (typeof error.status !== 'number') {
    return 'Сервер SupDesk недоступен';
  }
  const data = error.data as { detail?: unknown } | null | undefined;
  const detail = data && typeof data.detail === 'string' ? data.detail : null;
  // Отказ CSRF сервер присылает как 403 {"detail": "CSRF: …"} (StaffSessionAuthentication):
  // чаще всего это устаревший токен в долго открытой вкладке (ревью #78, #79).
  if (error.status === 403 && detail?.startsWith('CSRF') === true) {
    return 'Сессия устарела: обновите страницу и повторите';
  }
  if (detail !== null) {
    return detail;
  }
  const field = error.status === 400 ? firstFieldError(error.data) : null;
  if (field !== null) {
    return field;
  }
  return error.status === 403 ? 'Недостаточно прав' : `Ошибка сервера (${String(error.status)})`;
}

/**
 * Запрос к API консоли с сессией сотрудника. 401 — сессии нет или она кончилась: переход на
 * страницу входа; 403 с кодом ``outside_network`` — туда же, с причиной «не из сети». На самой
 * странице входа перехода нет, чтобы не было петли.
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
  // Сотрудник вышел из сети OSLA или VPN (#73): на страницу входа с объяснением.
  const data = result.error.data as { code?: unknown } | null | undefined;
  if (
    status === 403 &&
    data?.code === 'outside_network' &&
    window.location.pathname !== LOGIN_PATH
  ) {
    goToLogin('network');
  }
  return { error: { status, message: message(result.error) } };
};
