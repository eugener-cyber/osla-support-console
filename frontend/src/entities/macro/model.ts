/** Макросы — заготовленные ответы (#331, ADR-0026). */
export interface MacroFields {
  title: string;
  category: string;
  text: string;
  /** Общий видят все, личный — только автор. */
  shared: boolean;
}

export interface MacroAuthor {
  id: string;
  fullName: string;
}

export interface Macro extends MacroFields {
  id: string;
  archived: boolean;
  /** Отправляется с каждым изменением: не совпала — 409, чужая правка не затирается. */
  version: number;
  author: MacroAuthor;
  updatedAt: string;
  canEdit: boolean;
}

export type MacroOp = 'created' | 'edited' | 'shared' | 'archived' | 'unarchived' | 'restored';

export interface MacroVersion {
  version: number;
  op: MacroOp;
  restoredFrom: number | null;
  title: string;
  category: string;
  text: string;
  archived: boolean;
  changedAt: string;
  changedBy: MacroAuthor;
}

export interface MacroEdit extends MacroFields {
  id: string;
  version: number;
}

export const MACRO_TEXT_MAX = 10_000;
export const MACRO_HINT =
  'Без имён, контактов и названий компаний клиентов: история макроса не стирается.';

export const MACRO_OP_LABELS: Record<MacroOp, string> = {
  created: 'Создание',
  edited: 'Правка',
  shared: 'Макрос стал общим',
  archived: 'Убран в архив',
  unarchived: 'Возвращён из архива',
  restored: 'Возврат прежней версии',
};

/** Категории списка по алфавиту, без пустой. */
export function categoriesOf(macros: Macro[]): string[] {
  return [...new Set(macros.map((macro) => macro.category))]
    .filter((category) => category !== '')
    .sort((a, b) => a.localeCompare(b, 'ru'));
}

/** Поиск по названию, категории и тексту: каждое слово запроса должно встретиться. */
export function findMacros(macros: Macro[], query: string): Macro[] {
  const words = plain(query).split(/\s+/).filter(Boolean);
  return macros.filter((macro) => {
    const where = plain(`${macro.title}\n${macro.category}\n${macro.text}`);
    return words.every((word) => where.includes(word));
  });
}

function plain(text: string): string {
  return text.toLowerCase().replaceAll('ё', 'е');
}

export interface Change {
  start: string;
  before: string;
  after: string;
  end: string;
}

/** Что изменилось: общее начало и конец по словам, между ними — было и стало. */
export function changeOf(before: string, after: string): Change {
  const a = before.split(/(\s+)/);
  const b = after.split(/(\s+)/);
  const shortest = Math.min(a.length, b.length);
  let head = 0;
  while (head < shortest && a[head] === b[head]) {
    head += 1;
  }
  let tail = 0;
  while (tail < shortest - head && a[a.length - 1 - tail] === b[b.length - 1 - tail]) {
    tail += 1;
  }
  return {
    start: a.slice(0, head).join(''),
    before: a.slice(head, a.length - tail).join(''),
    after: b.slice(head, b.length - tail).join(''),
    end: a.slice(a.length - tail).join(''),
  };
}
