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
