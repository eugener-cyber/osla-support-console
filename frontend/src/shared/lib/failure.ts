import type { ApiError } from '../../app/api/consoleApi';

export const SERVER_DOWN = 'Сервер недоступен, попробуйте ещё раз.';

/**
 * Текст отказа для экрана (#155). На 400, 403 и 409 — объяснение сервера: правило, права или
 * конфликт с текущим состоянием (#210: «уже эскалирована»).
 * Если текста нет или код другой — переданный запасной текст экрана.
 */
export function failure(error: unknown, fallback: string): string {
  const api = error as Partial<ApiError> | undefined;
  if ((api?.status === 400 || api?.status === 403 || api?.status === 409) && api.message) {
    return api.message;
  }
  return fallback;
}
