import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createMemoryRouter } from 'react-router';

import { App } from '../../app/App';
import * as backend from '../../app/api/fixtures/backend';
import { createProblem, getProblems, updateProblem } from '../../app/api/fixtures/problems';
import { type OperatorLevel, setOperatorLevel } from '../../app/api/fixtures/session';
import { resetTickets } from '../../app/api/fixtures/tickets';
import { routes } from '../../app/router/routes.config';
import { createStore } from '../../app/store/store';

function renderAt(path: string, level: OperatorLevel = 'L2') {
  setOperatorLevel(level);
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  render(<App store={createStore()} router={router} />);
}

const draft = (title: string) => ({ title, description: '', section: null, devTask: '' });

afterEach(() => {
  resetTickets();
  setOperatorLevel('L2');
});

describe('проблема в карточке обращения (#226)', () => {
  it('находит открытую проблему, привязывает и отвязывает', async () => {
    createProblem(draft('Не грузятся большие файлы'));
    createProblem(draft('Падает поиск'));
    const user = userEvent.setup();
    renderAt('/tickets/t1');
    const block = await screen.findByRole('region', { name: 'Проблема продукта' });
    await user.type(within(block).getByRole('searchbox', { name: 'Найти проблему' }), 'файл');
    const list = await within(block).findByRole('list', { name: 'Найденные проблемы' });
    expect(within(list).getAllByRole('listitem')).toHaveLength(1);
    await user.click(within(list).getByRole('button', { name: 'Привязать' }));
    expect(
      await within(block).findByRole('link', { name: 'P-1 · Не грузятся большие файлы' }),
    ).toBeInTheDocument();
    const history = screen.getByRole('region', { name: 'История' });
    expect(within(history).getByText(/Проблема: — → P-1/)).toBeInTheDocument();
    expect(within(history).getByText(/Статус: В работе → Ждём специалиста/)).toBeInTheDocument();
    expect(within(history).getByText('Проблема P-1')).toBeInTheDocument();

    await user.click(within(block).getByRole('button', { name: 'Отвязать' }));
    expect(await within(history).findByText(/Проблема: P-1 → —/)).toBeInTheDocument();
    expect(within(history).getByText(/Статус: Ждём специалиста → В работе/)).toBeInTheDocument();
  });

  it('новая проблема заводится пустой и сразу привязывается', async () => {
    const user = userEvent.setup();
    renderAt('/tickets/t3');
    const block = await screen.findByRole('region', { name: 'Проблема продукта' });
    expect(
      within(block).getByText('Начните вводить название или номер проблемы.'),
    ).toBeInTheDocument();
    await user.type(within(block).getByRole('searchbox', { name: 'Найти проблему' }), 'вход');
    expect(await within(block).findByText('Подходящих открытых проблем нет.')).toBeInTheDocument();
    await user.click(within(block).getByRole('button', { name: 'Новая проблема' }));
    const form = within(block).getByRole('form', { name: 'Новая проблема' });
    expect(within(form).getByRole('textbox', { name: 'Заголовок' })).toHaveValue('');
    await user.type(within(form).getByRole('textbox', { name: 'Заголовок' }), 'Ошибка входа');
    await user.click(within(form).getByRole('button', { name: 'Завести проблему' }));
    expect(
      await within(block).findByRole('link', { name: 'P-1 · Ошибка входа' }),
    ).toBeInTheDocument();
  });

  it('у решённого обращения привязки нет', async () => {
    renderAt('/tickets/t2');
    expect(
      await screen.findByText('Решённое или закрытое обращение к проблеме не привязывается.'),
    ).toBeInTheDocument();
  });
});

describe('поиск проблемы на сервере (#245)', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('пока поле пустое — запроса нет; после ввода — поиск без закрытых', async () => {
    const search = vi.spyOn(backend, 'getProblems');
    const user = userEvent.setup();
    renderAt('/tickets/t1');
    const block = await screen.findByRole('region', { name: 'Проблема продукта' });
    expect(search).not.toHaveBeenCalled();
    await user.type(within(block).getByRole('searchbox', { name: 'Найти проблему' }), 'p-1');
    await within(block).findByText('Подходящих открытых проблем нет.');
    expect(search).toHaveBeenLastCalledWith({ search: 'p-1', open: true });
  });

  it('при ограничении — подсказка уточнить запрос', async () => {
    for (let n = 0; n < 21; n += 1) {
      createProblem(draft(`Ошибка отчёта ${String(n)}`));
    }
    const user = userEvent.setup();
    renderAt('/tickets/t1');
    const block = await screen.findByRole('region', { name: 'Проблема продукта' });
    await user.type(within(block).getByRole('searchbox', { name: 'Найти проблему' }), 'отчёта');
    expect(
      await within(block).findByText('Показаны первые 20 — уточните запрос.'),
    ).toBeInTheDocument();
  });

  it('имитация ищет по номеру и заголовку, как сервер', () => {
    setOperatorLevel('lead');
    const first = createProblem(draft('Не грузится Диск'));
    const old = createProblem(draft('Старый ДИСК'));
    updateProblem({ id: old.id, status: 'closed' });
    expect(getProblems({ search: 'диск' }).map((row) => row.title)).toEqual([
      'Старый ДИСК',
      'Не грузится Диск',
    ]);
    expect(getProblems({ search: 'диск', open: true })).toHaveLength(1);
    for (const text of [`P-${String(first.number)}`, `p${String(first.number)}`, ' 1 ']) {
      expect(getProblems({ search: text }).map((row) => row.title)).toContain('Не грузится Диск');
    }
  });
});
