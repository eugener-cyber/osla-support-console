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

describe('база знаний (#188)', () => {
  it('список, пометка, поиск с ё и модуль в адресе', async () => {
    const router = renderAt('/kb');
    await screen.findByRole('table', { name: 'Статьи' });
    expect(titles()).toEqual([
      'Как добавить запись в журнал работ',
      'Обзор раздела «Сметы»',
      'Как загрузить файл на Диск',
      'Как пригласить сотрудника',
    ]);
    expect(screen.getByText('на доработке')).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText('Поиск'), 'СМЁТЫ');
    await waitFor(() => {
      expect(router.state.location.search).toBe(`?query=${encodeURIComponent('СМЁТЫ')}`);
    });
    await waitFor(() => {
      expect(titles()).toEqual(['Обзор раздела «Сметы»']);
    });
    await userEvent.selectOptions(screen.getByLabelText('Модуль'), 'Производство');
    expect(await screen.findByText('Статей не найдено.')).toBeInTheDocument();
  });

  it('модули — только из статей; выбранный по адресу остаётся в списке (#191)', async () => {
    renderAt('/kb?module=' + encodeURIComponent('Склад'));
    const select = await screen.findByLabelText('Модуль');
    await waitFor(() => {
      expect(
        within(select)
          .getAllByRole('option')
          .map((option) => option.textContent),
      ).toEqual(['Все', 'Производство', 'Склад', 'Управление']);
    });
    expect(select).toHaveValue('Склад');
  });

  it('смена модуля во время задержки поиска не теряет ни модуль, ни текст (#191)', async () => {
    const router = renderAt('/kb');
    await screen.findByRole('table', { name: 'Статьи' });
    await userEvent.type(screen.getByLabelText('Поиск'), 'смет');
    await userEvent.selectOptions(screen.getByLabelText('Модуль'), 'Управление');
    await waitFor(() => {
      const search = new URLSearchParams(router.state.location.search);
      expect([search.get('module'), search.get('query')]).toEqual(['Управление', 'смет']);
    });
    expect(screen.getByLabelText('Поиск')).toHaveValue('смет');
  });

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

  it('статья справочного центра: категория и теги, без UUID и пустых полей пакета (#255)', async () => {
    renderAt('/kb');
    const table = await screen.findByRole('table', { name: 'Статьи' });
    const row = within(table)
      .getByRole('link', { name: 'Как пригласить сотрудника' })
      .closest('tr');
    expect(row).not.toBeNull();
    expect(row).toHaveTextContent('Компания и сотрудники');
    expect(row).toHaveTextContent('приглашение, сотрудники');
    expect(row).not.toHaveTextContent('3f1c2b9e');
    await userEvent.type(screen.getByLabelText('Поиск'), 'приглашение');
    await waitFor(() => {
      expect(titles()).toEqual(['Как пригласить сотрудника']);
    });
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

  it('модули без пустого значения статей справочного центра', async () => {
    renderAt('/kb');
    const select = await screen.findByLabelText('Модуль');
    await waitFor(() => {
      expect(
        within(select)
          .getAllByRole('option')
          .map((option) => option.textContent),
      ).toEqual(['Все', 'Производство', 'Управление']);
    });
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
