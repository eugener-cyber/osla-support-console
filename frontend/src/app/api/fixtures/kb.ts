import type { KbArticle, KbListItem, KbQuery } from '../../../entities/kb/model';

/** Статьи имитации придуманы для режима без сервера; настоящий пакет грузится на сервер. */
const ARTICLES: KbArticle[] = [
  {
    id: 'OSLA-KB-001',
    title: 'Как добавить запись в журнал работ',
    type: 'Инструкция',
    module: 'Производство',
    path: 'Производство › Журнал работ',
    category: '',
    tags: [],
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
    replacedFrom: null,
  },
  {
    id: 'OSLA-KB-002',
    title: 'Обзор раздела «Сметы»',
    type: 'Обзор раздела',
    module: 'Управление',
    path: 'Управление › Сметы',
    category: '',
    tags: [],
    flagged: true,
    roles: ['Сметчик'],
    keywords: ['смета'],
    questions: ['Где лежат сметы объекта?'],
    reviewFlags: ['Нет описания фильтров'],
    body: '# Обзор раздела «Сметы»\n\nВ разделе собраны сметы по объектам:\n\n- загрузка\n- проверка',
    related: [],
    replacedFrom: null,
  },
  {
    id: 'OSLA-KB-003',
    title: 'Как загрузить файл на Диск',
    type: 'Инструкция',
    module: 'Управление',
    path: 'Управление › Диск',
    category: '',
    tags: [],
    flagged: false,
    roles: ['Прораб'],
    keywords: ['загрузка файлов'],
    questions: ['Почему не загружается файл?'],
    reviewFlags: [],
    body: '# Как загрузить файл на Диск\n\n1. Откройте Диск\n2. Нажмите **«Загрузить»**',
    related: [],
    replacedFrom: null,
  },
  // Дерево разделов (#295): подраздел «Проекты» из двух статей, обзор модуля без второго
  // уровня и статья без модуля и категории — в «Прочее».
  {
    id: 'OSLA-KB-004',
    title: 'Как создать проект',
    type: 'Инструкция',
    module: 'Управление',
    path: 'Управление › Проекты',
    category: '',
    tags: [],
    flagged: false,
    roles: [],
    keywords: [],
    questions: [],
    reviewFlags: [],
    body: '# Как создать проект\n\n1. Нажмите **«Создать»**',
    related: [],
    replacedFrom: null,
  },
  {
    id: 'OSLA-KB-005',
    title: 'Как архивировать проект',
    type: 'Инструкция',
    module: 'Управление',
    path: 'Управление › Проекты › Архив',
    category: '',
    tags: [],
    flagged: false,
    roles: [],
    keywords: [],
    questions: [],
    reviewFlags: [],
    body: '# Как архивировать проект\n\n1. Нажмите **«В архив»**',
    related: [],
    replacedFrom: null,
  },
  {
    id: 'OSLA-KB-006',
    title: 'Обзор модуля «Управление»',
    type: 'Обзор раздела',
    module: 'Управление',
    path: 'Управление',
    category: '',
    tags: [],
    flagged: false,
    roles: [],
    keywords: [],
    questions: [],
    reviewFlags: [],
    body: '# Обзор модуля «Управление»\n\nОбъекты, проекты и Диск.',
    related: [],
    replacedFrom: null,
  },
  {
    id: 'OSLA-KB-007',
    title: 'Горячие клавиши',
    type: 'Справка',
    module: '',
    path: '',
    category: '',
    tags: [],
    flagged: false,
    roles: [],
    keywords: [],
    questions: [],
    reviewFlags: [],
    body: '# Горячие клавиши\n\nСочетания клавиш консоли.',
    related: [],
    replacedFrom: null,
  },
  {
    // Статья справочного центра (#255): UUID, категория и теги; полей пакета нет.
    id: '3f1c2b9e-6a4d-4c8e-9b7a-2d5e8f0a1c34',
    title: 'Как пригласить сотрудника',
    type: '',
    module: '',
    path: '',
    category: 'Компания и сотрудники',
    tags: ['приглашение', 'сотрудники'],
    flagged: false,
    roles: [],
    keywords: [],
    questions: [],
    reviewFlags: [],
    body: '1. Откройте «Сотрудники»\n2. Нажмите **«Пригласить»**',
    related: [{ id: 'OSLA-KB-003', title: 'Как загрузить файл на Диск' }],
    replacedFrom: null,
  },
];

function normalize(text: string): string {
  return text.toLowerCase().replaceAll('ё', 'е');
}

function listItem({
  id,
  title,
  type,
  module,
  path,
  category,
  tags,
  flagged,
}: KbArticle): KbListItem {
  return { id, title, type, module, path, category, tags, flagged };
}

export function getKbArticles(params: KbQuery): KbListItem[] {
  const query = normalize(params.query?.trim() ?? '');
  return ARTICLES.filter(
    (item) =>
      (params.module === undefined || item.module === params.module) &&
      normalize(
        [
          item.title,
          item.path,
          item.category,
          ...item.tags,
          ...item.keywords,
          ...item.questions,
        ].join(' '),
      ).includes(query),
  ).map(listItem);
}

/** Заменённые дубли (#290): адрес дубля открывает основную статью, как на сервере. */
const REPLACED: Record<string, string> = { 'OSLA-KB-009': 'OSLA-KB-002' };

export function getKbArticle(id: string): KbArticle | null {
  const main = REPLACED[id];
  const article = ARTICLES.find((item) => item.id === (main ?? id));
  return article ? { ...article, replacedFrom: main === undefined ? null : id } : null;
}

// Подбор к обращению — тот же алгоритм, что в support/kb_suggest.py (#196).
const TEXT_MAX = 2000;
const STEMS_MAX = 50;
const STOP = new Set([
  'добрый',
  'здравствуйте',
  'пожалуйста',
  'спасибо',
  'подскажите',
  'почему',
  'когда',
  'который',
  'которые',
  'можно',
  'нужно',
  'через',
  'после',
  'сейчас',
  'этот',
  'этой',
  'этом',
  'есть',
  'было',
  'были',
  'будет',
  'очень',
  'тоже',
  'также',
  'если',
  'чтобы',
  'только',
  'ошибка',
  'проблема',
  'вопрос',
]);

export function stem(word: string): string {
  return word.slice(0, Math.max(4, Math.min(6, word.length - 1)));
}

export function stems(text: string): Set<string> {
  const found = new Set<string>();
  for (const word of normalize(text.slice(0, TEXT_MAX)).match(/[а-яa-z0-9]+/g) ?? []) {
    if (word.length >= 4 && !STOP.has(word)) {
      found.add(stem(word));
      if (found.size === STEMS_MAX) {
        break;
      }
    }
  }
  return found;
}

function score(article: KbArticle, wanted: Set<string>): number {
  const left = new Set(wanted);
  let total = 0;
  const fields: [string, number][] = [
    [article.title, 3],
    [article.keywords.join(' '), 2],
    [article.questions.join(' '), 2],
    [article.tags.join(' '), 2],
    [article.path, 1],
    [article.category, 1],
  ];
  for (const [text, weight] of fields) {
    for (const found of stems(text)) {
      if (left.delete(found)) {
        total += weight;
      }
    }
  }
  return total;
}

export function suggestKb(text: string): KbListItem[] {
  const wanted = stems(text);
  return ARTICLES.map((article) => ({ article, weight: score(article, wanted) }))
    .filter(({ weight }) => weight > 0)
    .sort((a, b) => b.weight - a.weight || a.article.id.localeCompare(b.article.id))
    .slice(0, 5)
    .map(({ article }) => listItem(article));
}
