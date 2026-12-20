import type { ApiError } from '../../app/api/consoleApi';

export const SERVER_DOWN = 'Сервер недоступен, попробуйте ещё раз.';

/**
 * Текст отказа для экрана (#155). На 400 и 403 — объяснение сервера: правило или права.
 * Если текста нет или код другой — переданный запасной текст экрана.
 */
export function failure(error: unknown, fallback: string): string {
  const api = error as Partial<ApiError> | undefined;
  if ((api?.status === 400 || api?.status === 403) && api.message) {
    return api.message;
  }
  return fallback;
}
