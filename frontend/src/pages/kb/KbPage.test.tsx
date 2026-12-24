import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createMemoryRouter } from 'react-router';

import { App } from '../../app/App';
import { routes } from '../../app/router/routes.config';
import { createStore } from '../../app/store/store';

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

function section(name: string) {
  return screen.getByRole('button', { name: new RegExp(`^${name}, `) });
}

function sections(): string[] {
  const tree = screen.getByRole('list', { name: 'Разделы' });
  return [...tree.querySelectorAll(':scope > li > button')].map(
    (button) => button.getAttribute('aria-label') ?? '',
  );
}

function treeLinks() {
  return within(screen.getByRole('list', { name: 'Разделы' })).queryAllByRole('link');
}

function search(router: ReturnType<typeof renderAt>) {
  return new URLSearchParams(router.state.location.search);
}

describe('база знаний (#188)', () => {
  it('поиск с ё — плоский список «Найдено: N», дерево скрыто; запрос в адресе', async () => {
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

describe('дерево разделов (#295)', () => {
  it('без поиска — свёрнутые разделы с числом статей, «Прочее» последним', async () => {
    renderAt('/kb');
    await screen.findByRole('list', { name: 'Разделы' });
    expect(sections()).toEqual([
      'Производство, 1 статья',
      'Управление, 5 статей',
      'Компания и сотрудники, 1 статья',
      'Прочее, 1 статья',
    ]);
    for (const name of ['Производство', 'Управление', 'Прочее']) {
      expect(section(name)).toHaveAttribute('aria-expanded', 'false');
    }
    expect(treeLinks()).toEqual([]);
    expect(screen.queryByRole('table')).toBeNull();
    expect(screen.queryByLabelText('Модуль')).toBeNull();
  });

  it('раздел: статьи без подраздела над подразделами; подраздел раскрывается; адрес', async () => {
    const user = userEvent.setup();
    const router = renderAt('/kb');
    await screen.findByRole('list', { name: 'Разделы' });
    const row = section('Управление');
    await user.click(row);
    expect(row).toHaveAttribute('aria-expanded', 'true');
    const body = document.getElementById(row.getAttribute('aria-controls') ?? '');
    expect(body).not.toBeNull();
    expect(body).toBeVisible();
    // Одиночные «Сметы» и «Диск» и обзор модуля — в корне; «Проекты» из двух — подраздел.
    expect(
      within(body as HTMLElement)
        .getAllByRole('link')
        .map((link) => link.textContent),
    ).toEqual(['Обзор раздела «Сметы»', 'Как загрузить файл на Диск', 'Обзор модуля «Управление»']);
    expect(within(body as HTMLElement).getByText('на доработке')).toBeInTheDocument();
    expect(search(router).getAll('open')).toEqual(['Управление']);
    const sub = section('Проекты');
    expect(sub).toHaveAccessibleName('Проекты, 2 статьи');
    await user.click(sub);
    expect(sub).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByRole('link', { name: 'Как архивировать проект' })).toBeInTheDocument();
    expect(search(router).getAll('opensub')).toEqual(['Управление › Проекты']);
    await user.click(sub);
    expect(screen.queryByRole('link', { name: 'Как архивировать проект' })).toBeNull();
    expect(row).toHaveAttribute('aria-expanded', 'true');
    await user.click(row);
    expect(row).toHaveAttribute('aria-expanded', 'false');
    expect(body).not.toBeVisible();
    expect(search(router).getAll('open')).toEqual([]);
  });

  it('клавиатура: Tab до строки, Enter и пробел раскрывают и сворачивают', async () => {
    const user = userEvent.setup();
    renderAt('/kb');
    await screen.findByRole('list', { name: 'Разделы' });
    const row = section('Производство');
    row.focus();
    await user.keyboard('{Enter}');
    expect(row).toHaveAttribute('aria-expanded', 'true');
    await user.tab();
    expect(screen.getByRole('link', { name: 'Как добавить запись в журнал работ' })).toHaveFocus();
    row.focus();
    await user.keyboard(' ');
    expect(row).toHaveAttribute('aria-expanded', 'false');
  });

  it('«Развернуть все» и «Свернуть все»', async () => {
    const user = userEvent.setup();
    const router = renderAt('/kb');
    await screen.findByRole('list', { name: 'Разделы' });
    await user.click(screen.getByRole('button', { name: 'Развернуть все' }));
    expect(treeLinks()).toHaveLength(8);
    expect(search(router).getAll('open')).toEqual([
      'Производство',
      'Управление',
      'Компания и сотрудники',
      'Прочее',
    ]);
    expect(search(router).getAll('opensub')).toEqual(['Управление › Проекты']);
    await user.click(screen.getByRole('button', { name: 'Свернуть все' }));
    expect(treeLinks()).toEqual([]);
    expect(router.state.location.search).toBe('');
  });

  it('раскрытое восстанавливается по адресу; подраздел в opensub раскрывает и раздел', async () => {
    const user = userEvent.setup();
    const router = renderAt(
      '/kb?open=' +
        encodeURIComponent('Прочее') +
        '&opensub=' +
        encodeURIComponent('Управление › Проекты'),
    );
    await screen.findByRole('list', { name: 'Разделы' });
    expect(section('Прочее')).toHaveAttribute('aria-expanded', 'true');
    expect(section('Управление')).toHaveAttribute('aria-expanded', 'true');
    expect(section('Проекты')).toHaveAttribute('aria-expanded', 'true');
    expect(section('Производство')).toHaveAttribute('aria-expanded', 'false');
    // Свёрнутый раздел сворачивает и свой подраздел.
    await user.click(section('Управление'));
    expect(section('Управление')).toHaveAttribute('aria-expanded', 'false');
    expect(search(router).getAll('opensub')).toEqual([]);
    expect(search(router).getAll('open')).toEqual(['Прочее']);
  });

  it('возврат со статьи «Назад» — то же раскрытие', async () => {
    const user = userEvent.setup();
    const router = renderAt('/kb');
    await screen.findByRole('list', { name: 'Разделы' });
    await user.click(section('Производство'));
    await user.click(screen.getByRole('link', { name: 'Как добавить запись в журнал работ' }));
    expect(router.state.location.pathname).toBe('/kb/OSLA-KB-001');
    await router.navigate(-1);
    expect(
      await screen.findByRole('link', { name: 'Как добавить запись в журнал работ' }),
    ).toBeInTheDocument();
    expect(section('Производство')).toHaveAttribute('aria-expanded', 'true');
  });

  it('старый ?module= без поиска — дерево с раскрытым разделом, module убран (R5)', async () => {
    const router = renderAt('/kb?module=' + encodeURIComponent('Управление'));
    await screen.findByRole('list', { name: 'Разделы' });
    await waitFor(() => {
      expect(search(router).get('module')).toBeNull();
    });
    expect(search(router).getAll('open')).toEqual(['Управление']);
    await waitFor(() => {
      expect(section('Управление')).toHaveAttribute('aria-expanded', 'true');
    });
  });

  it('?module= с поиском — видимая строка «Только раздел», «Искать везде» её убирает', async () => {
    const user = userEvent.setup();
    const router = renderAt(
      '/kb?module=' + encodeURIComponent('Производство') + '&query=' + encodeURIComponent('смет'),
    );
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
    const caption = screen.getByText('Компания и сотрудники');
    expect(caption.textContent).toBe('Компания и сотрудники');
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

  it('основная по своему адресу — без строки «объединена»', async () => {
    renderAt('/kb/OSLA-KB-002');
    await screen.findByRole('heading', { level: 1, name: 'Обзор раздела «Сметы»' });
    expect(screen.queryByRole('note')).toBeNull();
  });
});
