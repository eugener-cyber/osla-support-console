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

export interface MacroEdit extends MacroFields {
  id: string;
  version: number;
}

export const MACRO_TEXT_MAX = 10_000;
export const MACRO_HINT =
  'Без имён, контактов и названий компаний клиентов: история макроса не стирается.';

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
