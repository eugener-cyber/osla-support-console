import type { KbArticle, KbListItem, KbQuery } from '../../../entities/kb/model';

/** Статьи имитации придуманы для режима без сервера; настоящий пакет грузится на сервер. */
const ARTICLES: KbArticle[] = [
  {
    id: 'OSLA-KB-001',
    title: 'Как добавить запись в журнал работ',
    type: 'Инструкция',
    module: 'Производство',
    path: 'Производство › Журнал работ',
    flagged: false,
    roles: ['Прораб'],
    keywords: ['журнал работ'],
    questions: ['Где заполнить журнал за день?'],
    reviewFlags: [],
    body: [
      '# Как добавить запись в журнал работ',
      '',
      '> **Где в системе:** Производство › Журнал работ  ',
      '> **Роли:** Прораб',
      '',
      '## Инструкция',
      '',
      '1. Откройте объект',
      '2. Нажмите **«Добавить запись»**',
      '3. Сохраните',
    ].join('\n'),
    related: [{ id: 'OSLA-KB-002', title: 'Обзор раздела «Сметы»' }],
  },
  {
    id: 'OSLA-KB-002',
    title: 'Обзор раздела «Сметы»',
    type: 'Обзор раздела',
    module: 'Управление',
    path: 'Управление › Сметы',
    flagged: true,
    roles: ['Сметчик'],
    keywords: ['смета'],
    questions: ['Где лежат сметы объекта?'],
    reviewFlags: ['Нет описания фильтров'],
    body: '# Обзор раздела «Сметы»\n\nВ разделе собраны сметы по объектам:\n\n- загрузка\n- проверка',
    related: [],
  },
];

function normalize(text: string): string {
  return text.toLowerCase().replaceAll('ё', 'е');
}

function listItem({ id, title, type, module, path, flagged }: KbArticle): KbListItem {
  return { id, title, type, module, path, flagged };
}

export function getKbArticles(params: KbQuery): KbListItem[] {
  const query = normalize(params.query?.trim() ?? '');
  return ARTICLES.filter(
    (item) =>
      (params.module === undefined || item.module === params.module) &&
      normalize([item.title, item.path, ...item.keywords, ...item.questions].join(' ')).includes(
        query,
      ),
  ).map(listItem);
}

export function getKbArticle(id: string): KbArticle | null {
  return ARTICLES.find((item) => item.id === id) ?? null;
}
