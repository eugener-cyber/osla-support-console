/** Статьи базы знаний (#188, ADR-0017): только чтение. */
export interface KbListItem {
  id: string;
  title: string;
  type: string;
  module: string;
  path: string;
  /** Категория справочного центра (#255); у статей пакета пусто. */
  category: string;
  /** Теги справочного центра; у статей пакета пусто. */
  tags: string[];
  /** Есть пометки на доработку. */
  flagged: boolean;
}

export interface KbArticle extends KbListItem {
  roles: string[];
  keywords: string[];
  questions: string[];
  reviewFlags: string[];
  body: string;
  related: { id: string; title: string }[];
  /** Номер статьи-дубля, по адресу которой открыта эта (#290); иначе null. */
  replacedFrom: string | null;
}

export interface KbQuery {
  query?: string | undefined;
  module?: string | undefined;
}

/**
 * id статьи — те же шаблоны, что на сервере: номер пакета или UUID статьи справочного центра
 * в нижнем регистре (#255). Иное в ссылки и запросы не попадает.
 */
export const KB_ID =
  /^(?:OSLA-KB-\d{3,5}|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})$/;

/** Номер пакета показывается сотруднику; UUID справочного центра — нет. */
export function kbNumber(id: string): string | undefined {
  return id.startsWith('OSLA-KB-') ? id : undefined;
}

/** Где статья: путь в системе у пакета, категория у справочного центра. */
export function kbPlace(item: Pick<KbListItem, 'path' | 'category'>): string {
  return item.path || item.category;
}

/** Подпись статьи без пустых частей: номер, место, тип. */
export function kbCaption(item: Pick<KbListItem, 'id' | 'path' | 'category' | 'type'>): string {
  return [kbNumber(item.id), kbPlace(item), item.type].filter(Boolean).join(' · ');
}
