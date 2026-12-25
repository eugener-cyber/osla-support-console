import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createMemoryRouter } from 'react-router';

import { App } from '../../app/App';
import * as backend from '../../app/api/fixtures/backend';
import { bulkTickets } from '../../app/api/fixtures/backend';
import { type OperatorLevel, setOperatorLevel } from '../../app/api/fixtures/session';
import { TICKETS } from '../../app/api/fixtures/tickets';
import { routes } from '../../app/router/routes.config';
import { createStore } from '../../app/store/store';
import { mergeEventText } from '../../entities/ticket/model';

function renderAt(path: string, level: OperatorLevel = 'L2') {
  setOperatorLevel(level);
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  render(<App store={createStore()} router={router} />);
  return router;
}

function id(number: number): string {
  const ticket = TICKETS.find((row) => row.number === number);
  if (!ticket) {
    throw new Error(`нет № ${String(number)}`);
  }
  return ticket.id;
}

/** 1045 присоединено к 1039: один автор, одна компания. */
function mergeFixture() {
  bulkTickets({ action: 'merge', main: id(1039), ids: [id(1045)] });
}

afterEach(() => {
  setOperatorLevel('L2');
  vi.restoreAllMocks();
});

describe('объединение в карточке обращения (#277)', () => {
  it('у дубля — ссылка на основное; у основного — присоединённые и системное сообщение', async () => {
    mergeFixture();
    renderAt(`/tickets/${id(1045)}`);
    const block = await screen.findByRole('region', { name: 'Объединение' });
    expect(within(block).getByRole('link', { name: '№ 1039' })).toHaveAttribute(
      'href',
      `/tickets/${id(1039)}`,
    );
    // Оператору отсоединять нельзя.
    expect(within(block).queryByRole('button', { name: 'Отсоединить' })).toBeNull();
    expect(screen.getByRole('region', { name: 'История' })).toHaveTextContent(
      'Объединение: Объединено с № 1039',
    );
  });

  it('у основного — список присоединённых со ссылками', async () => {
    mergeFixture();
    renderAt(`/tickets/${id(1039)}`);
    const block = await screen.findByRole('region', { name: 'Объединение' });
    const list = within(block).getByRole('list', { name: 'Присоединённые обращения' });
    expect(within(list).getByRole('link', { name: '№ 1045' })).toHaveAttribute(
      'href',
      `/tickets/${id(1045)}`,
    );
    expect(screen.getByRole('region', { name: 'Переписка' })).toHaveTextContent(
      'К обращению присоединены №1045',
    );
    expect(screen.getByRole('region', { name: 'История' })).toHaveTextContent(
      'Объединение: Присоединено № 1045',
    );
  });

  it('без объединения блока нет', async () => {
    renderAt(`/tickets/${id(1039)}`);
    await screen.findByRole('region', { name: 'Переписка' });
    expect(screen.queryByRole('region', { name: 'Объединение' })).toBeNull();
  });

  it('руководитель отсоединяет дубль после подтверждения', async () => {
    mergeFixture();
    const user = userEvent.setup();
    renderAt(`/tickets/${id(1045)}`, 'lead');
    const block = await screen.findByRole('region', { name: 'Объединение' });
    await user.click(within(block).getByRole('button', { name: 'Отсоединить' }));
    const confirm = within(block).getByRole('alertdialog', { name: 'Подтверждение' });
    expect(confirm).toHaveTextContent(
      'Отсоединить № 1045 от № 1039? Обращение вернётся «В работе»',
    );
    await user.click(within(confirm).getByRole('button', { name: 'Да, отсоединить' }));
    expect(await screen.findByText(/Объединение: Отсоединено от № 1039/)).toBeInTheDocument();
    expect(screen.queryByRole('region', { name: 'Объединение' })).toBeNull();
    const ticket = TICKETS.find((row) => row.number === 1045);
    expect(ticket).toMatchObject({ status: 'in_progress', closeReason: null, mergedInto: null });
    expect(TICKETS.find((row) => row.number === 1039)?.merged).toEqual([]);
  });

  it('«Отмена» в подтверждении ничего не меняет', async () => {
    mergeFixture();
    const user = userEvent.setup();
    renderAt(`/tickets/${id(1045)}`, 'lead');
    const block = await screen.findByRole('region', { name: 'Объединение' });
    await user.click(within(block).getByRole('button', { name: 'Отсоединить' }));
    await user.click(within(block).getByRole('button', { name: 'Отмена' }));
    expect(within(block).getByRole('button', { name: 'Отсоединить' })).toBeInTheDocument();
    expect(TICKETS.find((row) => row.number === 1045)?.mergedInto?.number).toBe(1039);
    // Фокус вернулся на «Отсоединить» (#302).
    expect(within(block).getByRole('button', { name: 'Отсоединить' })).toHaveFocus();
  });

  it('при ошибке окно остаётся, фокус на кнопке, повтор той же кнопкой (#302)', async () => {
    mergeFixture();
    const unmerge = vi.spyOn(backend, 'unmergeTicket').mockImplementationOnce(() => {
      throw new backend.ConflictError('Обращение изменилось, обновите страницу');
    });
    const user = userEvent.setup();
    renderAt(`/tickets/${id(1045)}`, 'lead');
    const block = await screen.findByRole('region', { name: 'Объединение' });
    await user.click(within(block).getByRole('button', { name: 'Отсоединить' }));
    const confirm = within(block).getByRole('alertdialog', { name: 'Подтверждение' });
    const yes = within(confirm).getByRole('button', { name: 'Да, отсоединить' });
    await user.click(yes);
    expect(await within(confirm).findByRole('alert')).toHaveTextContent(
      'Обращение изменилось, обновите страницу',
    );
    expect(yes).toHaveFocus();
    expect(yes).toHaveAttribute('aria-disabled', 'false');
    // Повтор: старое сообщение убрано до ответа, второй запрос проходит, окно закрывается.
    await user.click(yes);
    expect(await screen.findByText(/Объединение: Отсоединено от № 1039/)).toBeInTheDocument();
    expect(screen.queryByRole('alert')).toBeNull();
    expect(unmerge).toHaveBeenCalledTimes(2);
  });

  it('«Отмена» после ошибки убирает окно и сообщение (#302)', async () => {
    mergeFixture();
    vi.spyOn(backend, 'unmergeTicket').mockImplementationOnce(() => {
      throw new backend.ConflictError('Обращение изменилось, обновите страницу');
    });
    const user = userEvent.setup();
    renderAt(`/tickets/${id(1045)}`, 'lead');
    const block = await screen.findByRole('region', { name: 'Объединение' });
    await user.click(within(block).getByRole('button', { name: 'Отсоединить' }));
    await user.click(within(block).getByRole('button', { name: 'Да, отсоединить' }));
    await within(block).findByRole('alert');
    await user.click(within(block).getByRole('button', { name: 'Отмена' }));
    expect(within(block).queryByRole('alertdialog')).toBeNull();
    expect(within(block).queryByRole('alert')).toBeNull();
    expect(within(block).getByRole('button', { name: 'Отсоединить' })).toHaveFocus();
  });
});

describe('подписи событий объединения (#277)', () => {
  it.each([
    [{ before: '', after: '#1039' }, 'Объединено с № 1039'],
    [{ before: '', after: '+#1045' }, 'Присоединено № 1045'],
    [{ before: '#1039', after: '' }, 'Отсоединено от № 1039'],
    [{ before: '+#1045', after: '' }, 'Отсоединено № 1045'],
  ])('%o → %s', (event, text) => {
    expect(mergeEventText(event)).toBe(text);
  });
});
