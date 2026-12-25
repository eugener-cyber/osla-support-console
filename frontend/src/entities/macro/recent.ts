import type { Macro } from './model';

/**
 * Недавно вставленные макросы: только id, новые первыми.
 * shortcut: хранятся в браузере, на другом компьютере список свой; понадобится общий — на сервер.
 */
const LIMIT = 10;
const key = (staffId: string) => `supdesk.macros.recent.${staffId}`;

export function readRecent(staffId: string): string[] {
  try {
    const stored: unknown = JSON.parse(localStorage.getItem(key(staffId)) ?? '[]');
    return Array.isArray(stored) ? stored.filter((id) => typeof id === 'string') : [];
  } catch {
    return []; // хранилище закрыто или испорчено: просто без недавних
  }
}

export function rememberRecent(staffId: string, id: string): void {
  const ids = [id, ...readRecent(staffId).filter((other) => other !== id)].slice(0, LIMIT);
  try {
    localStorage.setItem(key(staffId), JSON.stringify(ids));
  } catch {
    // Без недавних вставка всё равно работает.
  }
}

export function recentFirst(macros: Macro[], recent: string[]): Macro[] {
  const place = (macro: Macro) => {
    const at = recent.indexOf(macro.id);
    return at === -1 ? LIMIT : at;
  };
  return [...macros].sort((a, b) => place(a) - place(b));
}
