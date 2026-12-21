export const LOGIN_PATH = '/login';

/**
 * Полный переход на страницу входа: сбрасывает состояние SPA после 401 или выхода. ``reason`` —
 * причина для текста на странице входа (``/login?error=…``).
 */
export function goToLogin(reason?: string): void {
  window.location.assign(
    reason === undefined ? LOGIN_PATH : `${LOGIN_PATH}?${new URLSearchParams({ error: reason })}`,
  );
}
