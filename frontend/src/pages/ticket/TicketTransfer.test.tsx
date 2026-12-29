import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createMemoryRouter } from 'react-router';

import { App } from '../../app/App';
import * as backend from '../../app/api/fixtures/backend';
import {
  changeTicketRouting,
  getTicketRouting,
  resetRouting,
} from '../../app/api/fixtures/routing';
import { setOperatorLevel } from '../../app/api/fixtures/session';
import { resetTickets, TICKETS } from '../../app/api/fixtures/tickets';
import { routes } from '../../app/router/routes.config';
import { createStore } from '../../app/store/store';

// Передача обращения при смене типа (#285, П4, ADR-0025). t4 — консультация у «Анны».

function open(path: string) {
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  render(<App store={createStore()} router={router} />);
  return router;
}

function t4() {
  const ticket = TICKETS.find((row) => row.id === 't4');
  if (ticket === undefined) {
    throw new Error('нет обращения t4');
  }
  return ticket;
}

async function pickType(label: string) {
  await userEvent.selectOptions(await screen.findByLabelText('Тип'), label);
}

async function send(note = 'Ошибка при загрузке') {
  await userEvent.type(await screen.findByLabelText('Почему передаёте'), note);
  await userEvent.click(screen.getByRole('button', { name: 'Сохранить и передать' }));
}

/** Правило очереди поменял руководитель, пока открыта карточка. */
function reroute(type: string, queue: 'owner' | 'technical') {
  setOperatorLevel('lead');
  changeTicketRouting({
    routes: getTicketRouting().routes.map((r) => (r.type === type ? { ...r, queue } : r)),
  });
  setOperatorLevel('L2');
}

afterEach(() => {
  vi.restoreAllMocks();
  resetTickets();
  resetRouting();
  setOperatorLevel('L2');
});

describe('подтверждение передачи', () => {
  it('показывает очередь и исполнителя, без заметки не отправляет', async () => {
    open('/tickets/t4');
    await pickType('Технический вопрос');
    expect(
      await screen.findByText('Обращение уйдёт: Техническая, исполнитель Инженер Пётр.'),
    ).toBeInTheDocument();
    const save = screen.getByRole('button', { name: 'Сохранить и передать' });
    expect(save).toBeDisabled();
    await userEvent.type(screen.getByLabelText('Почему передаёте'), '   ');
    expect(save).toBeDisabled();
    await pickType('Консультация'); // передумали: подтверждать нечего
    expect(screen.queryByLabelText('Почему передаёте')).toBeNull();
    expect(screen.getByRole('button', { name: 'Сохранить' })).toBeDisabled();
  });

  it('после передачи доступ остался: в истории очередь, исполнитель и заметка', async () => {
    const router = open('/tickets/t4');
    await pickType('Технический вопрос');
    await send();
    expect(await screen.findByText(/Технический вопрос · Новое/)).toBeInTheDocument();
    const history = screen.getByRole('region', { name: 'История' });
    expect(history).toHaveTextContent('Очередь: Аккаунт-менеджер компании → Техническая');
    expect(history).toHaveTextContent('Исполнитель: Оператор Анна → Инженер Пётр');
    expect(history).toHaveTextContent('Ошибка при загрузке');
    expect(router.state.location.pathname).toBe('/tickets/t4');
  });

  it('отказ виден до заметки: обращение привязано к проблеме', async () => {
    t4().problem = { id: 'p1', number: 1, title: 'Сбой', status: 'open' } as never;
    open('/tickets/t4');
    await pickType('Коммерческий вопрос');
    expect(await screen.findByText(/Сначала отвяжите обращение/)).toBeInTheDocument();
    expect(screen.queryByLabelText('Почему передаёте')).toBeNull();
    expect(screen.getByRole('button', { name: 'Сохранить' })).toBeDisabled();
  });

  it('предпросмотр не загрузился — сохранить нельзя', async () => {
    vi.spyOn(backend, 'getTicketTransfer').mockImplementation(() => {
      throw new Error('нет связи');
    });
    open('/tickets/t4');
    await pickType('Технический вопрос');
    expect(await screen.findByText(/Не удалось узнать, куда уйдёт/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Сохранить' })).toBeDisabled();
  });

  it('правила сменились после показа: отказ, затем новая очередь', async () => {
    open('/tickets/t4');
    await pickType('Технический вопрос');
    await userEvent.type(await screen.findByLabelText('Почему передаёте'), 'Сбой');
    act(() => {
      reroute('technical', 'owner');
    });
    await userEvent.click(screen.getByRole('button', { name: 'Сохранить и передать' }));
    expect(await screen.findByText(/Правила очередей изменились/)).toBeInTheDocument();
    // Теперь очередь та же: передачи и заметки нет.
    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Сохранить' })).toBeEnabled();
    });
    expect(t4().type).toBe('consultation');
  });
});

describe('доступ после передачи пропал', () => {
  beforeEach(() => {
    setOperatorLevel('commercial');
  });

  it('переход в список с сообщением', async () => {
    const router = open('/tickets/t4');
    await pickType('Технический вопрос');
    await send();
    expect(await screen.findByText('Обращение передано: Техническая.')).toBeInTheDocument();
    expect(router.state.location.pathname).toBe('/tickets');
    expect(screen.queryByRole('link', { name: /маршрут согласования/ })).toBeNull();
  });

  it('тип и «Решено» вместе: сообщение о передаче, возврата не обещаем', async () => {
    open('/tickets/t4');
    await pickType('Технический вопрос');
    await userEvent.selectOptions(screen.getByLabelText('Статус'), 'Решено');
    await userEvent.selectOptions(screen.getByLabelText('Причина закрытия'), 'Дана инструкция');
    await send();
    expect(await screen.findByText('Обращение передано: Техническая.')).toBeInTheDocument();
    expect(screen.queryByText(/вернётся в список/)).toBeNull();
  });

  it('сообщение — один раз: после ухода и «назад» его нет, карточки в истории тоже', async () => {
    const router = createMemoryRouter(routes, {
      initialEntries: ['/tickets?view=mine', '/tickets/t4'],
      initialIndex: 1,
    });
    render(<App store={createStore()} router={router} />);
    await pickType('Технический вопрос');
    await send();
    await screen.findByText('Обращение передано: Техническая.');
    await act(() => router.navigate('/tickets/t4'));
    await act(() => router.navigate(-1));
    await screen.findByRole('heading', { name: 'Обращения' });
    expect(screen.queryByText(/Обращение передано/)).toBeNull();
    await act(() => router.navigate(-1));
    expect(router.state.location.search).toBe('?view=mine');
  });

  it('ушли в момент показа: «назад» сообщения не вернёт, карточку никто не заменит (#362)', async () => {
    const router = open('/tickets/t4');
    await pickType('Технический вопрос');
    let left: Promise<void> | undefined;
    const observer = new MutationObserver(() => {
      if (left === undefined && screen.queryByText(/Обращение передано/) !== null) {
        left = router.navigate('/tickets/t4');
      }
    });
    observer.observe(document.body, { childList: true, subtree: true });
    try {
      await send();
      await waitFor(() => {
        expect(left).toBeDefined();
      });
      await act(async () => {
        await left;
      });
    } finally {
      observer.disconnect();
    }
    expect(router.state.location.pathname).toBe('/tickets/t4');
    expect(router.state.historyAction).toBe('PUSH');
    await act(() => router.navigate(-1));
    await screen.findByRole('heading', { name: 'Обращения' });
    expect(screen.queryByText(/Обращение передано/)).toBeNull();
  });

  it('сменили отбор и вернули: сообщения больше нет', async () => {
    open('/tickets/t4');
    await pickType('Технический вопрос');
    await send();
    await screen.findByText('Обращение передано: Техническая.');
    const mine = screen.getByRole('button', { name: /^Мои/ });
    await userEvent.click(mine);
    expect(screen.queryByText(/Обращение передано/)).toBeNull();
    await userEvent.click(screen.getByRole('button', { name: 'Все' }));
    expect(screen.getByRole('button', { name: 'Все' })).toHaveAttribute('aria-pressed', 'true');
    expect(screen.queryByText(/Обращение передано/)).toBeNull();
  });

  it('обычный вход в список сообщения не показывает', async () => {
    open('/tickets');
    await screen.findByRole('table');
    expect(screen.queryByText(/Обращение передано/)).toBeNull();
  });
});

describe('имитация, как сервер', () => {
  it('отказы: нет заметки, тот же тип, чужое обращение', () => {
    expect(() => backend.updateTicket({ id: 't4', type: 'technical' })).toThrow(
      'Укажите, почему обращение передаётся',
    );
    expect(() =>
      backend.updateTicket({ id: 't4', type: 'consultation', transferNote: 'Сбой' }),
    ).toThrow('Обращение уже этого типа');
    expect(() => backend.updateTicket({ id: 't4', transferNote: 'Сбой' })).toThrow(
      'вместе с типом',
    );
    setOperatorLevel('commercial');
    expect(backend.getTicketTransfer('t1', 'technical')).toBeNull();
  });

  it('переданное уходит из «Мои» и попадает специалисту', async () => {
    backend.updateTicket({ id: 't4', type: 'commercial', transferNote: 'Счёт' });
    open('/tickets?view=mine');
    const table = await screen.findByRole('table');
    expect(within(table).queryByRole('link', { name: /маршрут согласования/ })).toBeNull();
    setOperatorLevel('commercial');
    expect(backend.getTicket('t4')?.queue).toBe('commercial');
  });
});
