import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createMemoryRouter } from 'react-router';

import { App } from '../../app/App';
import * as backend from '../../app/api/fixtures/backend';
import { type OperatorLevel, setOperatorLevel } from '../../app/api/fixtures/session';
import { resetTickets, TICKETS } from '../../app/api/fixtures/tickets';
import { routes } from '../../app/router/routes.config';
import { createStore } from '../../app/store/store';

// Исполнителя меняет руководитель (#285, П5, ADR-0025). t4 — консультация у «Анны».

const OPTIONS = ['Инженер Пётр (инженер)', 'Инженер Ольга (инженер)'];
const KIRA = 'Кира Лебедева (коммерческий специалист)';

function open(level: OperatorLevel = 'lead') {
  setOperatorLevel(level);
  const router = createMemoryRouter(routes, { initialEntries: ['/tickets/t4'] });
  render(<App store={createStore()} router={router} />);
}

function t4() {
  const ticket = TICKETS.find((row) => row.id === 't4');
  if (ticket === undefined) {
    throw new Error('нет обращения t4');
  }
  return ticket;
}

const field = () => screen.findByLabelText('Новый исполнитель');
const button = () => screen.getByRole('button', { name: 'Назначить' });

async function pick(name: string) {
  const select = await field();
  await within(select).findByRole('option', { name });
  await userEvent.selectOptions(select, name);
}

afterEach(() => {
  vi.restoreAllMocks();
  resetTickets();
  setOperatorLevel('L2');
});

describe('исполнитель в карточке', () => {
  it('руководитель назначает: исполнитель, история с заметкой, форма очищена', async () => {
    open();
    await pick(OPTIONS[0] ?? '');
    await userEvent.type(screen.getByLabelText('Заметка исполнителю'), ' Нужен разбор логов ');
    await userEvent.click(button());
    expect(await screen.findByText('Исполнитель: Инженер Пётр')).toHaveRole('status');
    const history = screen.getByRole('region', { name: 'История' });
    expect(history).toHaveTextContent('Исполнитель: Оператор Анна → Инженер Пётр');
    expect(history).toHaveTextContent('Нужен разбор логов');
    expect(await field()).toHaveValue('');
    expect(screen.queryByLabelText('Заметка исполнителю')).toBeNull();
    expect(button()).toBeDisabled();
    // Следующему назначению прежняя заметка не достаётся.
    await pick(OPTIONS[1] ?? '');
    expect(screen.getByLabelText('Заметка исполнителю')).toHaveValue('');
  });

  it('в списке те, кому можно передать; нынешнего исполнителя и руководителей нет', async () => {
    open();
    const select = await field();
    await within(select).findByRole('option', { name: KIRA });
    const names = within(select)
      .getAllByRole('option')
      .map((option) => option.textContent);
    expect(names).toEqual(['Выберите…', ...OPTIONS, KIRA]);
  });

  it.each(['L2', 'L3', 'commercial'] as const)('роли %s форма не видна', async (level) => {
    open(level);
    await screen.findByLabelText('Статус');
    expect(screen.queryByLabelText('Новый исполнитель')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Назначить' })).toBeNull();
  });

  it.each(['L2', 'L3'] as const)('роль %s видит, кто ведёт обращение (#326)', async (level) => {
    open(level);
    expect(await screen.findByText('Исполнитель: Оператор Анна')).toBeInTheDocument();
  });

  it('строка есть у закрытого и у обращения без исполнителя', async () => {
    Object.assign(t4(), { status: 'closed', assigneeId: null, assigneeName: null });
    open('L2');
    expect(await screen.findByText('Исполнитель: не назначен')).toBeInTheDocument();
  });

  it('коммерческому специалисту строка не нужна: обращения только его', async () => {
    open('commercial');
    await screen.findByLabelText('Статус');
    expect(screen.queryByText(/^Исполнитель:/)).toBeNull();
  });

  it('у закрытого — пояснение вместо списка, запроса нет', async () => {
    const asked = vi.spyOn(backend, 'getTicketAssignees');
    t4().status = 'closed';
    open();
    expect(
      await screen.findByText('Обращение закрыто: исполнитель не меняется.'),
    ).toBeInTheDocument();
    expect(screen.queryByLabelText('Новый исполнитель')).toBeNull();
    expect(asked).not.toHaveBeenCalledWith('t4');
  });

  it('отказ сервера виден, список обновляется', async () => {
    open();
    await pick(KIRA);
    t4().problem = { id: 'p1', number: 1, title: 'Сбой', status: 'open' } as never;
    await userEvent.click(button());
    expect(await screen.findByText(/Сначала отвяжите обращение/)).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.queryByRole('option', { name: KIRA })).toBeNull();
    });
    expect(button()).toBeDisabled();
  });

  it('список не загрузился: сообщение и повтор', async () => {
    const failing = vi.spyOn(backend, 'getTicketAssignees').mockImplementation(() => {
      throw new Error('нет связи');
    });
    open();
    expect(await screen.findByText('Не удалось загрузить список сотрудников.')).toBeVisible();
    failing.mockRestore();
    await userEvent.click(screen.getByRole('button', { name: 'Загрузить ещё раз' }));
    await within(await field()).findByRole('option', { name: KIRA });
  });
});

describe('имитация, как сервер', () => {
  it('отказы', () => {
    const change = { id: 't4', assignee: 'st3', assigneeNote: '' };
    expect(() => backend.reassignTicket(change)).toThrow('Исполнителя меняет руководитель');
    setOperatorLevel('lead');
    expect(() => backend.reassignTicket({ ...change, assignee: 'lead1' })).toThrow('Нужен');
    expect(() => backend.reassignTicket({ ...change, assignee: 'op2' })).toThrow('не закреплена');
    expect(() =>
      backend.reassignTicket({ ...change, assignee: 'op1', assigneeNote: 'Вам' }),
    ).toThrow('уже у этого');
    expect(backend.reassignTicket({ ...change, id: 'nope' })).toBeNull();
    expect(backend.getTicketAssignees('nope')).toBeNull();
  });
});
