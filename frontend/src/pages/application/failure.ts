import type { ApiError } from '../../app/api/consoleApi';

/** Текст ошибки сервера (400 — его объяснение), иначе общий. */
export function failure(error: unknown, fallback: string): string {
  const api = error as Partial<ApiError> | undefined;
  return api?.status === 400 && api.message ? api.message : fallback;
}
