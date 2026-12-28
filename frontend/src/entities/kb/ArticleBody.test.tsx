import { fireEvent, render, screen, within } from '@testing-library/react';

import { ArticleBody, IMAGE_LINE, parseBlocks } from './ArticleBody';

function renderBody(text: string, skipTitle?: string) {
  const { container } = render(<ArticleBody text={text} skipTitle={skipTitle} />);
  return container;
}

describe('тело статьи (#188)', () => {
  it('заголовки, цитата с переносом, списки, абзацы и жирный', () => {
    const body = renderBody(
      [
        '# Заголовок',
        '',
        '> **Где:** Раздел  ',
        '> **Роли:** Прораб',
        '',
        '## Шаги',
        '',
        '1. Открыть **карточку**',
        '2. Сохранить',
        '',
        '- пункт',
        '',
        'Первая строка',
        'продолжение абзаца',
      ].join('\n'),
      'Заголовок',
    );
    expect(screen.queryByRole('heading', { name: 'Заголовок' })).toBeNull();
    expect(screen.getByRole('heading', { level: 2, name: 'Шаги' })).toBeInTheDocument();
    const quote = body.querySelector('blockquote');
    expect(quote?.querySelectorAll('br')).toHaveLength(1);
    // <br> текста не даёт: строки цитаты идут подряд.
    expect(quote).toHaveTextContent('Где: РазделРоли: Прораб');
    const [ordered, plain] = screen.getAllByRole('list');
    expect(ordered?.tagName).toBe('OL');
    expect(within(ordered as HTMLElement).getByText('карточку').tagName).toBe('STRONG');
    expect(plain?.tagName).toBe('UL');
    expect(screen.getByText('Первая строка продолжение абзаца')).toBeInTheDocument();
  });

  it('заголовок в теле, не совпадающий с названием, остаётся', () => {
    renderBody('# Другое');
    expect(screen.getByRole('heading', { name: 'Другое' })).toBeInTheDocument();
  });

  it('незакрытые и лишние звёздочки — текст', () => {
    renderBody('**жирный** и **хвост\n\n- **в списке** и *одна*');
    expect(screen.getByText('жирный').tagName).toBe('STRONG');
    expect(screen.getByText(/и \*\*хвост/)).toBeInTheDocument();
    expect(screen.getByText('в списке').tagName).toBe('STRONG');
    expect(screen.getByText(/и \*одна\*/)).toBeInTheDocument();
  });

  it('HTML и адреса остаются текстом', () => {
    const body = renderBody(
      '<script>alert(1)</script>\n\n[ссылка](javascript:alert(1)) <img src=x onerror=alert(1)>',
    );
    expect(body.querySelector('script, img, a, [style], [href], [src]')).toBeNull();
    expect(body).toHaveTextContent('<script>alert(1)</script>');
    expect(body).toHaveTextContent('[ссылка](javascript:alert(1))');
  });

  it('таблицы и блоки кода справочного центра остаются текстом (#255)', () => {
    const body = renderBody('| a | b |\n|---|---|\n| 1 | 2 |\n\n```\nconst x = 1;\n```');
    expect(body.querySelector('table, pre, code')).toBeNull();
    expect(body).toHaveTextContent('| a | b |');
    expect(body).toHaveTextContent('const x = 1;');
    expect(body).toHaveTextContent('```');
  });

  it('пустые строки не дают пустых абзацев', () => {
    expect(parseBlocks('\n\nтекст\n\n\n')).toEqual([{ kind: 'p', lines: ['текст'] }]);
  });
});

// Общий набор с src/tests/integration/test_kb_images.py.
const IMAGE_LINES_OK = [
  '![](img/a.png)',
  '![Окно](img/x_05-b.jpeg)',
  `![${'😀'.repeat(300)}](img/a.png)`,
];
const IMAGE_LINES_TEXT = [
  '![](https://e/a.png)',
  '![](img/../a.png)',
  '![](img/A.png)',
  '![](img/sub/a.png)',
  ' ![](img/a.png)',
  '![](img/a.png) текст',
  '![](img/a.gif)',
  `![${'😀'.repeat(301)}](img/a.png)`,
];

describe('снимки в статье (#263)', () => {
  it.each(IMAGE_LINES_OK)('%s — снимок', (line) => {
    expect(IMAGE_LINE.test(line)).toBe(true);
  });

  it.each(IMAGE_LINES_TEXT)('%s — текст', (line) => {
    const body = renderBody(line);
    expect(body.querySelector('img')).toBeNull();
    expect(body).toHaveTextContent(line.trim());
  });

  it('адрес из имени, подпись, ссылка в новой вкладке', () => {
    const body = renderBody('![Окно входа](img/01_auth.png)');
    const image = screen.getByRole('img', { name: 'Окно входа' });
    expect(image).toHaveAttribute('src', '/api/v1/kb/images/01_auth.png');
    expect(image).toHaveAttribute('loading', 'lazy');
    const link = image.closest('a');
    expect(link).toHaveAttribute('href', '/api/v1/kb/images/01_auth.png');
    expect(link).toHaveAttribute('target', '_blank');
    expect(link).toHaveAttribute('rel', 'noopener noreferrer');
    expect(body.querySelector('figcaption')).toHaveTextContent('Окно входа');
  });

  it('без подписи — alt по умолчанию и без figcaption', () => {
    const body = renderBody('![](img/a.png)');
    expect(screen.getByRole('img', { name: 'Снимок экрана' })).toBeInTheDocument();
    expect(body.querySelector('figcaption')).toBeNull();
  });

  it('снимок не загрузился — текст на его месте', () => {
    renderBody('![Окно](img/a.png)');
    fireEvent.error(screen.getByRole('img', { name: 'Окно' }));
    expect(screen.queryByRole('img')).toBeNull();
    expect(screen.getByText('Снимок недоступен')).toBeInTheDocument();
  });

  it('другой снимок на том же месте не наследует ошибку загрузки', () => {
    const { rerender } = render(<ArticleBody text="![Окно](img/a.png)" />);
    fireEvent.error(screen.getByRole('img', { name: 'Окно' }));
    expect(screen.getByText('Снимок недоступен')).toBeInTheDocument();
    rerender(<ArticleBody text="![Окно](img/b.png)" />);
    expect(screen.getByRole('img', { name: 'Окно' })).toHaveAttribute(
      'src',
      '/api/v1/kb/images/b.png',
    );
  });

  it('снимок между шагами: второй список продолжает счёт', () => {
    const body = renderBody('1. Открыть\n![](img/a.png)\n2. Войти\n3. Готово');
    const lists = body.querySelectorAll('ol');
    expect(lists).toHaveLength(2);
    expect(lists[0]).not.toHaveAttribute('start');
    expect(lists[1]).toHaveAttribute('start', '2');
    expect(lists[1]?.querySelectorAll('li')).toHaveLength(2);
  });

  it('снимок разрывает абзац и цитату; CRLF', () => {
    const blocks = parseBlocks('> цитата\r\n![](img/a.png)\r\nабзац\r\n![](img/b.png)\r\nхвост');
    expect(blocks.map((block) => block.kind)).toEqual(['quote', 'image', 'p', 'image', 'p']);
  });

  it('номер списка — до 4 цифр, иначе с 1', () => {
    const [first] = parseBlocks('12345. длинный номер');
    expect(first).toMatchObject({ kind: 'ol', start: 1 });
    const [ordered] = parseBlocks('7. седьмой');
    expect(ordered).toMatchObject({ kind: 'ol', start: 7 });
  });
});

describe('снимок под текстом шага (#345)', () => {
  const shot = (name: string) => `![${name}](img/${name}.png)`;
  const tags = (text: string, skipTitle?: string) =>
    [...(renderBody(text, skipTitle).firstElementChild?.children ?? [])].map(
      (child) => child.tagName,
    );

  it('блоки идут подряд в порядке текста, без обёрток', () => {
    expect(
      tags(['## Шаги', 'Нажмите', shot('a'), '> Подсказка', shot('b'), '- пункт'].join('\n')),
    ).toEqual(['H2', 'P', 'FIGURE', 'BLOCKQUOTE', 'FIGURE', 'UL']);
  });

  it('три снимка у шага — друг под другом, без уменьшения', () => {
    const body = renderBody(['Шаг', '', shot('a'), shot('b'), shot('c')].join('\n'));
    expect([...(body.firstElementChild?.children ?? [])].map((child) => child.tagName)).toEqual([
      'P',
      'FIGURE',
      'FIGURE',
      'FIGURE',
    ]);
    expect(body.querySelector('[data-many]')).toBeNull();
  });

  it('снимок первой строкой и после удалённой копии заголовка', () => {
    expect(tags(['# Заголовок', shot('a'), 'Текст'].join('\n'), 'Заголовок')).toEqual([
      'FIGURE',
      'P',
    ]);
  });
});

describe('вложенные списки и экранирование (#281)', () => {
  const liText = (li: Element) => li.firstChild?.textContent;

  it('- под 2. и затем 3. — один внешний ol, во втором пункте вложенный ul', () => {
    const body = renderBody(
      ['1. Первый', '2. Вкладка:', '   - поле а', '   - поле б', '3. Третий'].join('\n'),
    );
    const outer = body.querySelectorAll(':scope > div > ol');
    expect(outer).toHaveLength(1);
    const items = outer[0]?.querySelectorAll(':scope > li') ?? [];
    expect([...items].map(liText)).toEqual(['Первый', 'Вкладка:', 'Третий']);
    expect(outer[0]?.getAttribute('start')).toBeNull();
    const nested = items[1]?.querySelector(':scope > ul');
    expect([...(nested?.querySelectorAll('li') ?? [])].map((li) => li.textContent)).toEqual([
      'поле а',
      'поле б',
    ]);
    expect(body.textContent).not.toMatch(/- поле/);
  });

  it('1. под - ; смешанные маркеры и отступ 4 — пункты того же вложенного списка', () => {
    const [block] = parseBlocks(
      ['- Шахматка:', '  1. Разметить', '    2. Задать', '  - Сохранить'].join('\n'),
    );
    expect(block).toEqual({
      kind: 'ul',
      items: [
        {
          text: 'Шахматка:',
          children: { kind: 'ol', items: ['Разметить', 'Задать', 'Сохранить'], start: 1 },
        },
      ],
    });
  });

  it('отступ без пункта сверху, табуляция и снимок с отступом — как раньше', () => {
    expect(parseBlocks('Абзац\n  - не вложенный').map((b) => b.kind)).toEqual(['p']);
    expect(parseBlocks('- пункт\n\t- табуляция')).toEqual([
      { kind: 'ul', items: [{ text: 'пункт' }] },
      { kind: 'p', lines: ['\t- табуляция'] },
    ]);
    expect(parseBlocks('- пункт\n  ![](img/a.png)').map((b) => b.kind)).toEqual(['ul', 'p']);
  });

  it('снимок после списка с вложенным — отдельный блок под ним', () => {
    const blocks = parseBlocks(['1. Шаг:', '   - деталь', '![](img/a.png)'].join('\n'));
    expect(blocks.map((block) => block.kind)).toEqual(['ol', 'image']);
  });

  it('\\* — буквальная звёздочка, не открывает жирный; другие косые — как есть', () => {
    renderBody(
      [
        '- **Наименование**\\* и описание',
        '',
        '\\*\\*не жирный\\*\\*',
        '',
        'путь \\\\сервер и \\_',
      ].join('\n'),
    );
    expect(screen.getByText('Наименование').tagName).toBe('STRONG');
    expect(screen.getByText(/^\* и описание$/)).toBeInTheDocument();
    expect(screen.getByText('**не жирный**').tagName).toBe('P');
    expect(screen.getByText('путь \\\\сервер и \\_')).toBeInTheDocument();
  });

  it('во вложенных пунктах HTML и ссылки остаются текстом', () => {
    const body = renderBody(['- пункт', '  - <b>жир</b> [ссылка](https://example.com)'].join('\n'));
    expect(body.querySelector('b')).toBeNull();
    expect(body.querySelector('a')).toBeNull();
    expect(screen.getByText('<b>жир</b> [ссылка](https://example.com)').tagName).toBe('LI');
  });
});
