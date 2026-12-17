export const LOGIN_PATH = '/login';

/** Полный переход на страницу входа: сбрасывает состояние SPA после 401 или выхода. */
export function goToLogin(): void {
  window.location.assign(LOGIN_PATH);
}
