import type { KbListItem } from './model';

/** Разделитель уровней в `path` статьи пакета; он же — в ключе подраздела. */
export const KB_LEVEL = ' › ';

/** Раздел для статей без модуля и без категории. */
export const KB_OTHER = 'Прочее';

export interface KbTreeSub {
  /** «раздел › подраздел» — ключ списка. */
  key: string;
  title: string;
  items: KbListItem[];
}

export interface KbTreeSection {
  title: string;
  /** Статьи без подраздела — показываются над подразделами. */
  items: KbListItem[];
  subs: KbTreeSub[];
  /** Все статьи раздела, с подразделами. */
  count: number;
}

/** Раздел статьи: `module` у статей пакета, `category` у статей HELP, без них — «Прочее». */
export function kbSection(item: Pick<KbListItem, 'module' | 'category'>): string {
  return item.module || item.category || KB_OTHER;
}

/** Адрес страницы раздела (#360). Название кодируется: в категории HELP бывают `&` и `#`. */
export function kbSectionUrl(title: string): string {
  return `/kb?module=${encodeURIComponent(title)}`;
}

/** Второй уровень `path`, если он есть и не совпадает с названием статьи. */
function subOf(item: KbListItem): string | undefined {
  const second = item.path.split(KB_LEVEL)[1]?.trim();
  return second && second !== item.title ? second : undefined;
}

/**
 * Разделы базы знаний со статьями (#295, #360); раздел статьи — `kbSection`, «Прочее» последним.
 * Разделы, подразделы и статьи — в порядке первого появления в ответе API. Подраздел — второй уровень `path`, только если в нём две статьи и больше;
 * одиночные статьи второго уровня остаются в самом разделе.
 */
export function buildKbTree(items: readonly KbListItem[]): KbTreeSection[] {
  const groups = new Map<string, KbListItem[]>();
  for (const item of items) {
    const title = kbSection(item);
    const group = groups.get(title);
    if (group) {
      group.push(item);
    } else {
      groups.set(title, [item]);
    }
  }
  const other = groups.get(KB_OTHER);
  if (other) {
    // Map держит порядок вставки: перестановка ставит «Прочее» в конец.
    groups.delete(KB_OTHER);
    groups.set(KB_OTHER, other);
  }
  return [...groups].map(([title, all]) => {
    const bySub = new Map<string, KbListItem[]>();
    for (const item of all) {
      const sub = subOf(item);
      if (sub !== undefined) {
        const list = bySub.get(sub);
        if (list) {
          list.push(item);
        } else {
          bySub.set(sub, [item]);
        }
      }
    }
    const subs = [...bySub]
      .filter(([, list]) => list.length >= 2)
      .map(([sub, list]) => ({ key: title + KB_LEVEL + sub, title: sub, items: list }));
    const inSub = new Set(subs.flatMap((sub) => sub.items));
    return {
      title,
      items: all.filter((item) => !inSub.has(item)),
      subs,
      count: all.length,
    };
  });
}

/** «1 статья», «3 статьи», «5 статей». */
export function articlesCount(count: number): string {
  const tens = count % 100;
  const ones = count % 10;
  const word =
    tens >= 11 && tens <= 14
      ? 'статей'
      : ones === 1
        ? 'статья'
        : ones >= 2 && ones <= 4
          ? 'статьи'
          : 'статей';
  return `${String(count)} ${word}`;
}
