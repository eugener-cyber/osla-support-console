import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createMemoryRouter } from 'react-router';

import { App } from '../../app/App';
import * as backend from '../../app/api/fixtures/backend';
import { setOperatorLevel } from '../../app/api/fixtures/session';
import { resetTickets, TICKETS } from '../../app/api/fixtures/tickets';
import { routes } from '../../app/router/routes.config';
import { createStore } from '../../app/store/store';
import type { TicketQueue } from '../../entities/ticket/model';

function renderAt(path: string) {
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  render(<App store={createStore()} router={router} />);
  return router;
}

const LEFT = 'Инженер Семён (не работает с обращениями)';
const GONE = 'Сотрудник без открытых обращений';

function ticketLinks(): string[] {
  return within(screen.getByRole('table'))
    .getAllByRole('link')
    .map((link) => link.textContent);
}

describe('очередь обращений', () => {
  it('ночные без ответа первыми, затем просроченные, решённые в конце; чужих нет', async () => {
    renderAt('/tickets');
    await screen.findByRole('table');
    expect(ticketLinks()).toEqual([
      '№ 1045 · Не приходит приглашение сотруднику',
      '№ 1039 · Как настроить маршрут согласования',
      '№ 1042 · Не загружается файл на Диск',
      '№ 1017 · Как пригласить субподрядчика',
    ]);
    expect(screen.getByText('пришло ночью, отправлен автоответ')).toBeInTheDocument();
    expect(screen.queryByText(/Обращение чужой компании/)).toBeNull();
    // Всё поместилось на одну страницу.
    expect(screen.queryByRole('button', { name: /Показать ещё/ })).toBeNull();
  });

  it('показывает тип и состояние норматива', async () => {
    renderAt('/tickets');
    const row = (await screen.findByRole('link', { name: /№ 1039/ })).closest('tr') as HTMLElement;
    expect(within(row).getByText('Консультация')).toBeInTheDocument();
    expect(within(row).getByTitle(/Срок был 15\.12/)).toHaveTextContent(/Просрочено на 40м/);
    const night = screen.getByRole('link', { name: /№ 1045/ }).closest('tr') as HTMLElement;
    expect(within(night).getByTitle(/Ответить до 16\.12/)).toHaveTextContent(/осталось/);
  });

  it('подсвечивает строки по нормативу и не снимает подсветку у решённых (#266)', async () => {
    renderAt('/tickets');
    const row = (no: number) =>
      screen.getByRole('link', { name: new RegExp(`№ ${String(no)}`) }).closest('tr');
    await screen.findByRole('table');
    expect(row(1039)).toHaveAttribute('data-norm', 'danger'); // просрочено на 40м
    expect(row(1045)).toHaveAttribute('data-norm', 'warning'); // осталось 83 из 240
    expect(row(1042)).not.toHaveAttribute('data-norm'); // ответ дан
  });

  it('фильтр по статусу — параметр запроса к серверу', async () => {
    const router = renderAt('/tickets');
    await userEvent.selectOptions(await screen.findByLabelText('Статус'), 'Новое');
    expect(router.state.location.search).toBe('?status=new');
    await waitFor(() => {
      expect(ticketLinks()).toHaveLength(2);
    });
    await userEvent.selectOptions(screen.getByLabelText('Статус'), 'Закрыто');
    expect(await screen.findByText('Обращений нет.')).toBeInTheDocument();
    await userEvent.selectOptions(screen.getByLabelText('Статус'), 'Все');
    expect(router.state.location.search).toBe('');
    await screen.findByRole('table');
  });

  it('ведёт в карточку обращения', async () => {
    const router = renderAt('/tickets');
    await userEvent.click(await screen.findByRole('link', { name: /№ 1042/ }));
    expect(router.state.location.pathname).toBe('/tickets/t1');
  });
});

describe('очередь: сбой', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    resetTickets();
  });

  it('сервер недоступен — сообщение', async () => {
    const backend = await import('../../app/api/fixtures/backend');
    vi.spyOn(backend, 'getTicketQueue').mockImplementation(() => {
      throw new Error('нет связи');
    });
    renderAt('/tickets');
    expect(await screen.findByRole('alert')).toHaveTextContent('Не удалось загрузить обращения.');
  });
});

describe('отборы очереди (#180)', () => {
  afterEach(() => {
    setOperatorLevel('L2');
    vi.restoreAllMocks();
  });

  it('быстрые отборы со счётчиками и в адресе страницы', async () => {
    const router = renderAt('/tickets');
    const night = await screen.findByRole('button', { name: 'Ночные (1)' });
    expect(screen.getByRole('button', { name: 'Все' })).toHaveAttribute('aria-pressed', 'true');
    await userEvent.click(night);
    expect(router.state.location.search).toBe('?view=night');
    expect(night).toHaveAttribute('aria-pressed', 'true');
    await waitFor(() => {
      expect(ticketLinks()).toEqual(['№ 1045 · Не приходит приглашение сотруднику']);
    });
    await userEvent.click(screen.getByRole('button', { name: /^Просрочен норматив/ }));
    await waitFor(() => {
      expect(ticketLinks()).toEqual(['№ 1039 · Как настроить маршрут согласования']);
    });
    await userEvent.selectOptions(screen.getByLabelText('Статус'), 'Новое');
    expect(router.state.location.search).toBe('?view=overdue&status=new');
    await userEvent.click(screen.getByRole('button', { name: 'Все' }));
    expect(router.state.location.search).toBe('?status=new');
  });

  it('отбор по компании — из портфеля; колонка «Исполнитель»', async () => {
    const router = renderAt('/tickets');
    const select = await screen.findByLabelText('Компания');
    await waitFor(() => {
      expect(within(select).getAllByRole('option').length).toBeGreaterThan(1);
    });
    const option = within(select).getByRole<HTMLOptionElement>('option', {
      name: 'Монолит-Инвест',
    });
    await userEvent.selectOptions(select, option);
    expect(router.state.location.search).toBe(`?company=${option.value}`);
    await waitFor(() => {
      expect(ticketLinks()).toHaveLength(2);
    });
    expect(screen.getByRole('columnheader', { name: 'Исполнитель' })).toBeInTheDocument();
    expect(screen.getAllByText('Оператор Анна').length).toBeGreaterThan(0);
  });

  it('отбор «Создано» — в адресе и в запросе к серверу (#244)', async () => {
    const queue = vi.spyOn(backend, 'getTicketQueue');
    const router = renderAt('/tickets');
    await screen.findByRole('table');
    await userEvent.selectOptions(screen.getByLabelText('Создано'), 'За 7 дней');
    expect(router.state.location.search).toBe('?created=7');
    await waitFor(() => {
      expect(queue).toHaveBeenLastCalledWith(expect.objectContaining({ created: '7' }));
    });
    await userEvent.selectOptions(screen.getByLabelText('Создано'), 'За всё время');
    expect(router.state.location.search).toBe('');
  });

  it('имитация: «Создано» сужает и очередь, и счётчики', () => {
    vi.useFakeTimers({ toFake: ['Date'] });
    vi.setSystemTime(new Date('2026-12-17T12:00:00+03:00'));
    try {
      const all = backend.getTicketQueue({});
      const week = backend.getTicketQueue({ created: '7' });
      expect(week.count).toBeLessThan(all.count);
      expect(week.results.every((row) => row.createdAt > '2026-12-10T12:00:00+03:00')).toBe(true);
    } finally {
      vi.useRealTimers();
    }
  });

  it.each(['L2', 'L3', 'lead'] as const)(
    'отбор «Очередь» — в адресе и запросе, роль %s',
    async (level) => {
      setOperatorLevel(level);
      const queue = vi.spyOn(backend, 'getTicketQueue');
      const router = renderAt('/tickets?queue=owner');
      const select = await screen.findByLabelText('Очередь');
      expect(select).toHaveValue('owner');
      await userEvent.selectOptions(select, 'Техническая');
      expect(router.state.location.search).toBe('?queue=technical');
      await waitFor(() => {
        expect(queue).toHaveBeenLastCalledWith(expect.objectContaining({ queue: 'technical' }));
      });
      await userEvent.selectOptions(select, 'Все');
      expect(router.state.location.search).toBe('');
    },
  );

  it('имитация отбирает по очереди и список, и счётчики', () => {
    setOperatorLevel('lead');
    const rows = (queue: TicketQueue) =>
      backend.getTicketQueue({ queue }).results.map((r) => r.number);
    expect(rows('owner')).toEqual([1039, 1017]);
    expect(rows('technical')).toEqual([1045, 1042]);
    expect(rows('commercial')).toEqual([]);
    expect(backend.getTicketQueue({ queue: 'commercial' }).counts.mine).toBe(0);
  });

  it('неизвестная очередь из ссылки не отправляется', async () => {
    const queue = vi.spyOn(backend, 'getTicketQueue');
    renderAt('/tickets?queue=other');
    await screen.findByRole('table');
    expect(queue.mock.calls.every(([query]) => query.queue === undefined)).toBe(true);
    expect(screen.getByLabelText('Очередь')).toHaveValue('');
  });

  it('имитация, как сервер: чужая просроченная тема не входит в счётчик менеджера', () => {
    setOperatorLevel('lead');
    const before = backend.getTicketQueue({}).counts.overdue;
    backend.updateTicket({ id: 't4', type: 'technical', transferNote: 'Сбой' });
    expect(backend.getTicketQueue({}).counts.overdue).toBe(before);
    setOperatorLevel('L2');
    expect(backend.getTicketQueue({}).counts.overdue).toBe(before - 1);
    expect(backend.getTicketQueue({ queue: 'technical' }).counts.overdue).toBe(1);
  });

  it('«Исполнитель» — только у руководителя', async () => {
    renderAt('/tickets');
    await screen.findByRole('table');
    expect(screen.queryByLabelText('Исполнитель')).toBeNull();
  });

  it('руководитель отбирает по исполнителю и «не назначен»', async () => {
    setOperatorLevel('lead');
    const router = renderAt('/tickets');
    const select = await screen.findByLabelText('Исполнитель');
    await within(select).findByRole('option', { name: 'Оператор Борис' });
    await userEvent.selectOptions(select, 'Оператор Борис');
    expect(router.state.location.search).toBe('?assignee=op2');
    await userEvent.selectOptions(select, 'Не назначен');
    expect(await screen.findByText('Обращений нет.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Мои (0)' })).toBeInTheDocument();
  });

  it('ушедший — в конце отбора с пометкой; после передачи отбор не выглядит как «Все» (#326)', async () => {
    setOperatorLevel('lead');
    const ticket = TICKETS.find((row) => row.id === 't4');
    Object.assign(ticket ?? {}, {
      assigneeId: backend.LEFT_ENGINEER.id,
      assigneeName: backend.LEFT_ENGINEER.fullName,
    });
    const router = renderAt('/tickets');
    const select = await screen.findByLabelText('Исполнитель');
    await within(select).findByRole('option', { name: LEFT });
    expect(within(select).getAllByRole('option').at(-1)).toHaveTextContent(LEFT);
    await userEvent.selectOptions(select, LEFT);
    expect(router.state.location.search).toBe('?assignee=st9');
    await waitFor(() => {
      expect(ticketLinks()).toHaveLength(1);
    });

    await userEvent.click(screen.getByLabelText(/^Выбрать №/));
    const bar = screen.getByRole('region', { name: 'Групповое действие' });
    await userEvent.selectOptions(within(bar).getByLabelText('Действие'), 'Назначить исполнителя');
    await within(bar).findByRole('option', { name: 'Инженер Пётр (инженер)' });
    await userEvent.selectOptions(within(bar).getByLabelText('Новый исполнитель'), 'st3');
    await userEvent.click(within(bar).getByRole('button', { name: /^Применить/ }));
    await userEvent.click(within(bar).getByRole('button', { name: 'Да, применить' }));
    await within(select).findByRole('option', { name: GONE });
    expect(select).toHaveDisplayValue(GONE);
    expect(router.state.location.search).toBe('?assignee=st9');
    await userEvent.selectOptions(select, 'Все');
    expect(within(select).queryByRole('option', { name: GONE })).toBeNull();
  });

  it('сервер отдаёт по имени, а ушедший на экране последний и один раз (#326)', async () => {
    setOperatorLevel('lead');
    const all = backend.getTicketAssignees() ?? [];
    vi.spyOn(backend, 'getTicketAssignees').mockReturnValue([
      { ...backend.LEFT_ENGINEER, role: 'engineer', active: false },
      ...all,
    ]);
    renderAt('/tickets');
    const select = await screen.findByLabelText('Исполнитель');
    await within(select).findByRole('option', { name: LEFT });
    expect(
      within(select)
        .getAllByRole('option')
        .map((option) => option.textContent),
    ).toEqual(['Все', 'Не назначен', ...all.map((person) => person.fullName), LEFT]);
  });

  it('старая ссылка: вариант появляется, когда список загружен (#326)', async () => {
    setOperatorLevel('lead');
    const failing = vi.spyOn(backend, 'getTicketAssignees').mockImplementation(() => {
      throw new Error('нет связи');
    });
    const router = renderAt('/tickets?assignee=st9');
    const select = await screen.findByLabelText('Исполнитель');
    await waitFor(() => {
      expect(failing).toHaveBeenCalled();
    });
    await screen.findByText('Обращений нет.');
    expect(within(select).queryByRole('option', { name: GONE })).toBeNull();
    failing.mockRestore();
    await act(() => router.navigate('/kb'));
    await act(() => router.navigate('/tickets?assignee=st9'));
    await screen.findByRole('option', { name: GONE });
    expect(screen.getByLabelText('Исполнитель')).toHaveDisplayValue(GONE);
  });

  it.each([
    ['none', 'Не назначен'],
    ['op2', 'Оператор Борис'],
  ])('при отборе %s лишнего варианта нет (#326)', async (value, shown) => {
    setOperatorLevel('lead');
    renderAt(`/tickets?assignee=${value}`);
    const select = await screen.findByLabelText('Исполнитель');
    await within(select).findByRole('option', { name: 'Оператор Борис' });
    expect(select).toHaveDisplayValue(shown);
    expect(within(select).queryByRole('option', { name: GONE })).toBeNull();
  });

  it('список исполнителей перечитывается при каждом открытии очереди (#326)', async () => {
    setOperatorLevel('lead');
    const asked = vi.spyOn(backend, 'getTicketAssignees');
    const router = renderAt('/tickets');
    await screen.findByRole('option', { name: 'Оператор Борис' });
    expect(asked).toHaveBeenCalledTimes(1);
    await act(() => router.navigate('/kb'));
    expect(screen.queryByLabelText('Исполнитель')).toBeNull();
    await act(() => router.navigate('/tickets'));
    await screen.findByLabelText('Исполнитель');
    await waitFor(() => {
      expect(asked).toHaveBeenCalledTimes(2);
    });
  });

  it('исполнитель не назначен — пометка в колонке', async () => {
    const queue = backend.getTicketQueue({});
    vi.spyOn(backend, 'getTicketQueue').mockReturnValue({
      ...queue,
      results: queue.results.map((row) => ({ ...row, assigneeId: null, assigneeName: null })),
    });
    renderAt('/tickets');
    await screen.findByRole('table');
    expect(screen.getAllByText('не назначен').length).toBe(queue.results.length);
  });
});
