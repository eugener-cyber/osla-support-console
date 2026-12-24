import { fireEvent, render, screen, within } from '@testing-library/react';

import { ArticleBody, IMAGE_LINE, groupBlocks, parseBlocks } from './ArticleBody';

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

describe('снимок справа от шага (#268)', () => {
  const shot = (name: string) => `![${name}](img/${name}.png)`;
  const steps = (body: Element) => [...body.querySelectorAll('.step')];
  const need = <T,>(value: T | null | undefined): T => {
    if (value == null) throw new Error('нет элемента');
    return value;
  };
  const tags = (element: Element) => [...element.children].map((child) => child.tagName);

  it('абзац и снимок — один шаг: сначала текст, потом снимок', () => {
    const body = renderBody(['Нажмите **Войти**', shot('a')].join('\n'));
    const [step] = steps(body);
    expect(step).toBeDefined();
    expect(tags(need(step))).toEqual(['DIV', 'DIV']);
    const [text, images] = [...need(step).children];
    expect(text).toHaveClass('stepText');
    expect(need(text).querySelector('p')).toHaveTextContent('Нажмите Войти');
    expect(images).toHaveClass('stepImages');
    expect(need(images).querySelectorAll('figure')).toHaveLength(1);
  });

  it('цитата и снимок — шаг', () => {
    const [step] = steps(renderBody(['> Подсказка', shot('a')].join('\n')));
    expect(need(step).querySelector('.stepText blockquote')).toHaveTextContent('Подсказка');
    expect(need(step).querySelector('.stepImages figure')).not.toBeNull();
  });

  it('пустая строка между абзацем и снимком не мешает', () => {
    const body = renderBody(['Текст шага', '', shot('a')].join('\n'));
    expect(steps(body)).toHaveLength(1);
  });

  it('два снимка после списка из двух пунктов — справа от всего списка', () => {
    const body = renderBody(['- первый', '- второй', shot('a'), shot('b')].join('\n'));
    const [step] = steps(body);
    expect(steps(body)).toHaveLength(1);
    expect(need(step).querySelectorAll('.stepText li')).toHaveLength(2);
    expect(need(step).querySelectorAll('.stepImages figure')).toHaveLength(2);
  });

  it('шаги по снимкам: второй список продолжает счёт', () => {
    const body = renderBody(['1. Откройте', shot('a'), '2. Сохраните', shot('b')].join('\n'));
    const found = steps(body);
    expect(found).toHaveLength(2);
    expect(need(found[0]).querySelector('ol')).not.toHaveAttribute('start');
    expect(need(found[1]).querySelector('ol')).toHaveAttribute('start', '2');
  });

  it('снимок первой строкой и после заголовка — отдельно, вне шага', () => {
    const body = renderBody([shot('a'), '## Раздел', shot('b')].join('\n'));
    expect(steps(body)).toHaveLength(0);
    expect(tags(need(body.firstElementChild))).toEqual(['FIGURE', 'H2', 'FIGURE']);
  });

  it('снимок после удалённой копии заголовка — отдельно', () => {
    const body = renderBody(['# Заголовок', shot('a')].join('\n'), 'Заголовок');
    expect(steps(body)).toHaveLength(0);
    expect(tags(need(body.firstElementChild))).toEqual(['FIGURE']);
  });

  it('снимок после одиночного снимка без текста — тоже отдельно', () => {
    const items = groupBlocks(parseBlocks(['## Раздел', shot('a'), shot('b')].join('\n')));
    expect(items.map((item) => item.kind)).toEqual(['block', 'block', 'block']);
  });

  it('статья без снимков — те же элементы, что и раньше, без шагов', () => {
    const body = renderBody(['## Шаги', '1. Откройте', '- пункт', '> цитата', 'абзац'].join('\n'));
    const root = need(body.firstElementChild);
    expect(root).toHaveClass('body');
    expect(tags(body)).toEqual(['DIV']);
    expect(tags(root)).toEqual(['H2', 'OL', 'UL', 'BLOCKQUOTE', 'P']);
    expect(steps(body)).toHaveLength(0);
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

  it('снимок после списка с вложенным — справа от этого списка', () => {
    const items = groupBlocks(parseBlocks(['1. Шаг:', '   - деталь', '![](img/a.png)'].join('\n')));
    expect(items.map((item) => item.kind)).toEqual(['step']);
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

describe('несколько снимков у шага (#283)', () => {
  const shot = (name: string) => `![](img/${name}.png)`;
  const images = (body: Element) => [...body.querySelectorAll('.step > div:last-child')];

  it('data-many — только у шага с тремя и более снимками', () => {
    const body = renderBody(
      [
        'Один:',
        shot('a'),
        '',
        'Два:',
        shot('b'),
        shot('c'),
        '',
        'Три:',
        shot('d'),
        '',
        shot('e'),
        shot('f'),
      ].join('\n'),
    );
    expect(images(body).map((el) => el.hasAttribute('data-many'))).toEqual([false, false, true]);
  });
});
