import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createMemoryRouter } from 'react-router';

import { App } from '../../app/App';
import { routes } from '../../app/router/routes.config';
import { createStore } from '../../app/store/store';
import { KbSectionIcon } from './sectionIcons';

function renderAt(path: string) {
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  render(<App store={createStore()} router={router} />);
  return router;
}

function titles(): string[] {
  return within(screen.getByRole('table', { name: 'Статьи' }))
    .getAllByRole('link')
    .map((link) => link.textContent);
}

function blocks(): (string | null)[] {
  return within(screen.getByRole('list', { name: 'Разделы' }))
    .getAllByRole('link')
    .map((link) => link.getAttribute('aria-label'));
}

function links(list: string): string[] {
  return within(screen.getByRole('list', { name: list }))
    .getAllByRole('link')
    .map((link) => link.textContent);
}

function sectionPath(title: string, query?: string): string {
  return `/kb?module=${encodeURIComponent(title)}${query ? `&query=${encodeURIComponent(query)}` : ''}`;
}

function search(router: ReturnType<typeof renderAt>) {
  return new URLSearchParams(router.state.location.search);
}

describe('база знаний (#188)', () => {
  it('поиск с ё — плоский список «Найдено: N», блоки скрыты; запрос в адресе', async () => {
    const router = renderAt('/kb');
    await screen.findByRole('list', { name: 'Разделы' });
    await userEvent.type(screen.getByLabelText('Поиск'), 'СМЁТЫ');
    await waitFor(() => {
      expect(router.state.location.search).toBe(`?query=${encodeURIComponent('СМЁТЫ')}`);
    });
    await waitFor(() => {
      expect(titles()).toEqual(['Обзор раздела «Сметы»']);
    });
    expect(screen.getByText('Найдено: 1')).toBeInTheDocument();
    expect(screen.getByText('на доработке')).toBeInTheDocument();
    expect(screen.queryByRole('list', { name: 'Разделы' })).toBeNull();
    await userEvent.clear(screen.getByLabelText('Поиск'));
    expect(await screen.findByRole('list', { name: 'Разделы' })).toBeInTheDocument();
  });

  it('статья справочного центра в поиске: категория и теги, без UUID (#255)', async () => {
    renderAt('/kb?query=' + encodeURIComponent('приглашение'));
    await waitFor(() => {
      expect(titles()).toEqual(['Как пригласить сотрудника']);
    });
    const row = screen.getByRole('link', { name: 'Как пригласить сотрудника' }).closest('tr');
    expect(row).not.toBeNull();
    expect(row).toHaveTextContent('Компания и сотрудники');
    expect(row).toHaveTextContent('приглашение, сотрудники');
    expect(row).not.toHaveTextContent('3f1c2b9e');
  });
});

describe('пиктограммы разделов (#364)', () => {
  function drawing(title: string): string {
    const { container, unmount } = render(<KbSectionIcon title={title} />);
    const svg = container.querySelector('svg');
    expect(svg).toHaveAttribute('aria-hidden', 'true');
    const html = svg?.innerHTML ?? '';
    unmount();
    return html;
  }

  it('у пяти разделов свои рисунки, у остальных — общая книга', () => {
    const own = ['Управление', 'Производство', 'Закупки', 'Задачи', 'Диск'].map(drawing);
    const common = drawing('Прочее');
    expect(common).not.toBe('');
    expect(new Set([...own, common]).size).toBe(6);
    // Название приходит из данных: и такое не должно ломать страницу.
    expect(drawing('Компания и сотрудники')).toBe(common);
    expect(drawing('constructor')).toBe(common);
  });

  it('пиктограмма стоит в каждой карточке и не меняет имя ссылки', async () => {
    renderAt('/kb');
    const cards = within(await screen.findByRole('list', { name: 'Разделы' })).getAllByRole('link');
    expect(cards.map((card) => card.querySelectorAll('svg').length)).toEqual([1, 1, 1, 1]);
    expect(screen.getByRole('link', { name: 'Управление, 5 статей' })).toHaveTextContent(
      /^Управление5 статей$/,
    );
  });
});

describe('блоки разделов (#360)', () => {
  it('на входе — только блоки с числом статей, «Прочее» последним', async () => {
    renderAt('/kb');
    await screen.findByRole('list', { name: 'Разделы' });
    expect(blocks()).toEqual([
      'Производство, 1 статья',
      'Управление, 5 статей',
      'Компания и сотрудники, 1 статья',
      'Прочее, 1 статья',
    ]);
    expect(screen.queryByRole('link', { name: 'Обзор раздела «Сметы»' })).toBeNull();
    expect(screen.queryByRole('table')).toBeNull();
  });

  it('блок открывает статьи раздела сразу, подразделы — с заголовками; «Назад» — к блокам', async () => {
    const user = userEvent.setup();
    const router = renderAt('/kb');
    await user.click(await screen.findByRole('link', { name: 'Управление, 5 статей' }));
    expect(screen.getByRole('heading', { level: 1, name: 'Управление' })).toBeInTheDocument();
    expect(search(router).get('module')).toBe('Управление');
    expect(screen.getByText('5 статей')).toBeInTheDocument();
    // Одиночные «Сметы» и «Диск» и обзор модуля — без подраздела; «Проекты» из двух — подраздел.
    expect(links('Управление')).toEqual([
      'Обзор раздела «Сметы»',
      'Как загрузить файл на Диск',
      'Обзор модуля «Управление»',
    ]);
    expect(screen.getByRole('heading', { level: 2, name: 'Проекты' })).toBeInTheDocument();
    expect(links('Проекты')).toHaveLength(2);
    expect(screen.getByText('на доработке')).toBeInTheDocument();
    expect(screen.queryByRole('list', { name: 'Разделы' })).toBeNull();
    await router.navigate(-1);
    expect(await screen.findByRole('list', { name: 'Разделы' })).toBeInTheDocument();
  });

  it('ссылка «← База знаний» ведёт к блокам и не возвращает запрос из раздела', async () => {
    const user = userEvent.setup();
    const router = renderAt(sectionPath('Управление', 'смет'));
    await waitFor(() => {
      expect(titles()).toEqual(['Обзор раздела «Сметы»']);
    });
    await user.click(screen.getByRole('link', { name: '← База знаний' }));
    expect(await screen.findByRole('list', { name: 'Разделы' })).toBeInTheDocument();
    await new Promise((resolve) => setTimeout(resolve, 400));
    expect(router.state.location.search).toBe('');
    expect(screen.getByLabelText('Поиск')).toHaveValue('');
  });

  it('щелчок по блоку до ухода запроса — раздел без запроса', async () => {
    const user = userEvent.setup();
    const router = renderAt('/kb');
    await screen.findByRole('list', { name: 'Разделы' });
    await user.type(screen.getByLabelText('Поиск'), 'диск');
    await user.click(screen.getByRole('link', { name: /^Производство, / }));
    await new Promise((resolve) => setTimeout(resolve, 400));
    expect(search(router).get('query')).toBeNull();
    expect(links('Производство')).toEqual(['Как добавить запись в журнал работ']);
  });

  it('пункт меню «База знаний» из поиска — блоки, запрос не возвращается', async () => {
    const user = userEvent.setup();
    const router = renderAt('/kb');
    await user.type(await screen.findByLabelText('Поиск'), 'смет');
    await screen.findByText('Найдено: 1');
    await user.click(screen.getByRole('link', { name: 'База знаний' }));
    expect(await screen.findByRole('list', { name: 'Разделы' })).toBeInTheDocument();
    await new Promise((resolve) => setTimeout(resolve, 400));
    expect(router.state.location.search).toBe('');
    expect(screen.getByLabelText('Поиск')).toHaveValue('');
  });

  it('поиск в разделе ищет только в нём, «Искать везде» убирает раздел', async () => {
    const user = userEvent.setup();
    const router = renderAt(sectionPath('Производство', 'смет'));
    expect(await screen.findByText('Статей не найдено.')).toBeInTheDocument();
    expect(screen.getByText(/Только раздел «Производство»/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Искать везде' }));
    await waitFor(() => {
      expect(titles()).toEqual(['Обзор раздела «Сметы»']);
    });
    expect(search(router).get('module')).toBeNull();
    expect(search(router).get('query')).toBe('смет');
    expect(screen.queryByText(/Только раздел/)).toBeNull();
  });

  it('поиск в категории справочного центра находит её статьи', async () => {
    renderAt(sectionPath('Компания и сотрудники', 'приглашение'));
    await waitFor(() => {
      expect(titles()).toEqual(['Как пригласить сотрудника']);
    });
  });

  it('«Прочее» открывается и ищет по своим статьям', async () => {
    const user = userEvent.setup();
    renderAt(sectionPath('Прочее'));
    const title = (await screen.findByRole('list', { name: 'Прочее' })).querySelector('a');
    expect(title).not.toBeNull();
    const text = title?.textContent ?? '';
    await user.type(screen.getByLabelText('Поиск в разделе'), text);
    await waitFor(() => {
      expect(titles()).toEqual([text]);
    });
  });

  it('раздела нет — сообщение и ссылка к блокам', async () => {
    renderAt(sectionPath('Нет такого'));
    expect(await screen.findByRole('alert')).toHaveTextContent('Раздел не найден.');
    expect(screen.getByRole('link', { name: 'К разделам базы знаний' })).toHaveAttribute(
      'href',
      '/kb',
    );
  });

  it('старый адрес дерева открывает блоки', async () => {
    renderAt('/kb?open=' + encodeURIComponent('Управление'));
    expect(await screen.findByRole('list', { name: 'Разделы' })).toBeInTheDocument();
  });

  it('из статьи — в её раздел; новая страница открывается сверху, «Назад» место не сбивает', async () => {
    const scroll = vi.spyOn(window, 'scrollTo');
    const user = userEvent.setup();
    const router = renderAt('/kb/OSLA-KB-001');
    await user.click(await screen.findByRole('link', { name: 'Производство' }));
    await screen.findByRole('list', { name: 'Производство' });
    expect(links('Производство')).toEqual(['Как добавить запись в журнал работ']);
    expect(scroll).toHaveBeenCalledWith(0, 0);
    scroll.mockClear();
    await router.navigate(-1);
    await screen.findByRole('heading', { level: 1, name: 'Как добавить запись в журнал работ' });
    expect(scroll).not.toHaveBeenCalled();
    scroll.mockRestore();
  });
});

describe('статья базы знаний (#188)', () => {
  it('статья: тело, пометки, похожие; заголовок не повторяется', async () => {
    renderAt('/kb/OSLA-KB-002');
    expect(await screen.findByRole('heading', { level: 1 })).toHaveTextContent(
      'Обзор раздела «Сметы»',
    );
    expect(screen.getAllByRole('heading', { name: 'Обзор раздела «Сметы»' })).toHaveLength(1);
    expect(screen.getByRole('region', { name: 'На доработке' })).toHaveTextContent(
      'Нет описания фильтров',
    );
    expect(screen.queryByRole('region', { name: 'Похожие статьи' })).toBeNull();
  });

  it('похожие статьи ведут на свои страницы', async () => {
    const user = userEvent.setup();
    const router = renderAt('/kb/OSLA-KB-001');
    const related = await screen.findByRole('region', { name: 'Похожие статьи' });
    await user.click(within(related).getByRole('link', { name: 'Обзор раздела «Сметы»' }));
    expect(router.state.location.pathname).toBe('/kb/OSLA-KB-002');
  });

  it('карточка статьи справочного центра открывается по UUID', async () => {
    const user = userEvent.setup();
    const router = renderAt('/kb/3f1c2b9e-6a4d-4c8e-9b7a-2d5e8f0a1c34');
    expect(await screen.findByRole('heading', { level: 1 })).toHaveTextContent(
      'Как пригласить сотрудника',
    );
    // Раздел — одна ссылка сверху, в подписи категория не повторяется.
    expect(screen.getAllByText('Компания и сотрудники')).toEqual([
      screen.getByRole('link', { name: 'Компания и сотрудники' }),
    ]);
    expect(screen.getByText('Теги: приглашение, сотрудники')).toBeInTheDocument();
    const related = screen.getByRole('region', { name: 'Похожие статьи' });
    await user.click(within(related).getByRole('link', { name: 'Как загрузить файл на Диск' }));
    expect(router.state.location.pathname).toBe('/kb/OSLA-KB-003');
  });

  it.each(['OSLA-KB-777', 'не-номер', '3F1C2B9E-6A4D-4C8E-9B7A-2D5E8F0A1C34'])(
    '%s — статья не найдена',
    async (id) => {
      renderAt(`/kb/${id}`);
      expect(await screen.findByRole('alert')).toHaveTextContent('Статья не найдена.');
    },
  );
});

describe('статья-дубль (#290)', () => {
  it('адрес дубля ведёт на основную; строка «объединена» видна после перехода', async () => {
    const router = renderAt('/kb/OSLA-KB-009');
    expect(
      await screen.findByRole('heading', { level: 1, name: 'Обзор раздела «Сметы»' }),
    ).toBeInTheDocument();
    await waitFor(() => {
      expect(router.state.location.pathname).toBe('/kb/OSLA-KB-002');
    });
    expect(screen.getByRole('note')).toHaveTextContent('Статья OSLA-KB-009 объединена с этой.');
    // Переход заменил запись истории: «назад» не вернёт на адрес дубля.
    expect(router.state.historyAction).toBe('REPLACE');
  });

  it('дубль из кэша, ушли в момент показа: замена адреса не возвращает на статью (#366)', async () => {
    const router = renderAt('/kb/OSLA-KB-009');
    await waitFor(() => {
      expect(router.state.location.pathname).toBe('/kb/OSLA-KB-002');
    });
    await act(() => router.navigate('/kb'));
    await screen.findByRole('list', { name: 'Разделы' });
    let left: Promise<void> | undefined;
    const observer = new MutationObserver(() => {
      if (left === undefined && screen.queryByRole('note') !== null) {
        left = router.navigate('/tickets');
      }
    });
    observer.observe(document.body, { childList: true, subtree: true });
    try {
      // Без act: внутри него эффект успел бы раньше ухода, и тест не поймал бы дефект.
      void router.navigate('/kb/OSLA-KB-009');
      await waitFor(() => {
        expect(left).toBeDefined();
      });
      await act(async () => {
        await left;
      });
    } finally {
      observer.disconnect();
    }
    await screen.findByRole('heading', { name: 'Обращения' });
    expect(router.state.location.pathname).toBe('/tickets');
  });

  it('основная по своему адресу — без строки «объединена»', async () => {
    renderAt('/kb/OSLA-KB-002');
    await screen.findByRole('heading', { level: 1, name: 'Обзор раздела «Сметы»' });
    expect(screen.queryByRole('note')).toBeNull();
  });
});
