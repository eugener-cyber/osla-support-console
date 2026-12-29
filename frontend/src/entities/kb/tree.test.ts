import type { KbListItem } from './model';
import { articlesCount, buildKbTree, kbSectionUrl } from './tree';

function item(id: string, module: string, path: string, category = '', title = id): KbListItem {
  return { id, title, type: '', module, path, category, tags: [], flagged: false };
}

describe('дерево разделов базы знаний (#295)', () => {
  it('раздел — модуль, подраздел — второй уровень пути из двух статей и больше', () => {
    const tree = buildKbTree([
      item('a', 'Управление', 'Управление › Проекты › Смета'),
      item('b', 'Управление', 'Управление › Диск'),
      item('c', 'Управление', 'Управление › Проекты'),
      item('d', 'Управление', 'Управление'),
    ]);
    expect(tree).toHaveLength(1);
    const [section] = tree;
    expect(section?.title).toBe('Управление');
    expect(section?.count).toBe(4);
    // «Диск» из одной статьи подразделом не становится; обзор без второго уровня — в корне.
    expect(section?.items.map((x) => x.id)).toEqual(['b', 'd']);
    expect(section?.subs).toEqual([
      {
        key: 'Управление › Проекты',
        title: 'Проекты',
        items: [expect.objectContaining({ id: 'a' }), expect.objectContaining({ id: 'c' })],
      },
    ]);
  });

  it('второй уровень, равный названию статьи, — не подраздел', () => {
    const [section] = buildKbTree([
      item('a', 'Задачи', 'Задачи › Канбан', '', 'Канбан'),
      item('b', 'Задачи', 'Задачи › Канбан', '', 'Канбан'),
    ]);
    expect(section?.subs).toEqual([]);
    expect(section?.items).toHaveLength(2);
  });

  it('порядок разделов и подразделов — первого появления, «Прочее» последним', () => {
    const tree = buildKbTree([
      item('1', 'Управление', 'Управление › Б'),
      item('2', '', ''),
      item('3', 'Закупки', 'Закупки'),
      item('4', 'Управление', 'Управление › А'),
      item('5', 'Управление', 'Управление › Б'),
      item('6', 'Управление', 'Управление › А'),
      item('7', 'Аналитика', 'Аналитика'),
    ]);
    expect(tree.map((section) => section.title)).toEqual([
      'Управление',
      'Закупки',
      'Аналитика',
      'Прочее',
    ]);
    expect(tree[0]?.subs.map((sub) => sub.title)).toEqual(['Б', 'А']);
  });

  it('статьи HELP — по категории; без модуля и категории — «Прочее»', () => {
    const tree = buildKbTree([
      item('h1', '', '', 'Компания и сотрудники'),
      item('x', '', ''),
      item('h2', '', '', 'Компания и сотрудники'),
    ]);
    expect(tree.map((section) => [section.title, section.count])).toEqual([
      ['Компания и сотрудники', 2],
      ['Прочее', 1],
    ]);
  });

  it('адрес раздела кодирует «&» и «#» (#360)', () => {
    const url = new URL(kbSectionUrl('Акты & счета #1'), 'https://example.test');
    expect(url.searchParams.get('module')).toBe('Акты & счета #1');
    expect(url.hash).toBe('');
  });

  it('пустой список — пустое дерево', () => {
    expect(buildKbTree([])).toEqual([]);
  });

  it.each([
    [1, '1 статья'],
    [3, '3 статьи'],
    [5, '5 статей'],
    [11, '11 статей'],
    [21, '21 статья'],
    [108, '108 статей'],
    [112, '112 статей'],
  ])('%i — «%s»', (count, text) => {
    expect(articlesCount(count)).toBe(text);
  });
});
