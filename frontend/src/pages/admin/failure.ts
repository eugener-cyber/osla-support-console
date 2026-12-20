import type { ApiError } from '../../app/api/consoleApi';

export const SERVER_DOWN = 'Сервер недоступен, попробуйте ещё раз.';

/** Объяснение сервера на 400 и 403 (правила и права), иначе общий текст (ревью #127). */
export function failure(error: unknown, fallback: string): string {
  const api = error as Partial<ApiError> | undefined;
  if (api?.status === 400 || api?.status === 403) {
    return api.message ?? 'Недостаточно прав';
  }
  return fallback;
}
