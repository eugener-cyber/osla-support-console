/** Статьи базы знаний (#188, ADR-0017): только чтение. */
export interface KbListItem {
  id: string;
  title: string;
  type: string;
  module: string;
  path: string;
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
}

export interface KbQuery {
  query?: string | undefined;
  module?: string | undefined;
}

/** Номер статьи — тот же шаблон, что на сервере; иное в ссылки не попадает. */
export const KB_ID = /^OSLA-KB-\d{3,5}$/;
