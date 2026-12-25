import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createMemoryRouter } from 'react-router';

import { App } from '../../app/App';
import { createProblem, getProblem, updateProblem } from '../../app/api/fixtures/problems';
import { type OperatorLevel, setOperatorLevel } from '../../app/api/fixtures/session';
import { resetTickets, TICKETS } from '../../app/api/fixtures/tickets';
import { routes } from '../../app/router/routes.config';
import { createStore } from '../../app/store/store';

function renderAt(path: string, level: OperatorLevel = 'L2') {
  setOperatorLevel(level);
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  render(<App store={createStore()} router={router} />);
  return router;
}

function draft(title = 'Не загружаются файлы больше 2 ГБ') {
  return { title, description: '', section: 'disk', devTask: '' };
}

function attach(ticketId: string, problemId: string) {
  const ticket = TICKETS.find((row) => row.id === ticketId);
  const problem = getProblem(problemId);
  if (ticket && problem) {
    ticket.problem = { id: problem.id, number: problem.number, title: problem.title };
    ticket.status = 'waiting_staff';
  }
}

afterEach(() => {
  resetTickets();
  setOperatorLevel('L2');
});

describe('проблемы продукта (#226)', () => {
  it('аккаунт-менеджер заводит проблему и попадает в карточку', async () => {
    const user = userEvent.setup();
    const router = renderAt('/problems');
    expect(await screen.findByText('Проблем нет.')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Новая проблема' }));
    const form = screen.getByRole('form', { name: 'Новая проблема' });
    expect(within(form).getByText(/видят все сотрудники/)).toBeInTheDocument();
    await user.type(within(form).getByRole('textbox', { name: 'Заголовок' }), 'Не грузится файл');
    await user.selectOptions(
      await within(form).findByRole('combobox', { name: 'Раздел продукта' }),
      'disk',
    );
    await user.click(within(form).getByRole('button', { name: 'Завести проблему' }));
    expect(
      await screen.findByRole('heading', { level: 1, name: 'P-1 · Не грузится файл' }),
    ).toBeInTheDocument();
    expect(router.state.location.pathname).toBe('/problems/p1');
    expect(screen.getByText(/Диск · задача разработки —/)).toBeInTheDocument();
    expect(screen.queryByRole('form', { name: 'Статус проблемы' })).toBeNull();
  });

  it('список: отборы по статусу и разделу, числа затронутых', async () => {
    setOperatorLevel('lead');
    const first = createProblem(draft());
    createProblem({ ...draft('Падает поиск'), section: null });
    updateProblem({ id: first.id, status: 'fixed' });
    attach('t1', first.id);
    attach('t3', first.id);
    const user = userEvent.setup();
    renderAt('/problems', 'lead');
    expect(await screen.findByText('2 обр. · 2 комп.')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Исправлена' }));
    await waitFor(() => {
      expect(screen.queryByText('Падает поиск')).toBeNull();
    });
    expect(screen.getAllByRole('row')).toHaveLength(2);
    await user.click(screen.getByRole('button', { name: 'Все' }));
    await user.selectOptions(screen.getByRole('combobox', { name: 'Раздел' }), 'none');
    await waitFor(() => {
      expect(screen.queryByText('Не загружаются файлы больше 2 ГБ')).toBeNull();
    });
    expect(screen.getByText('Падает поиск')).toBeInTheDocument();
  });

  it('чужие обращения — только числами; руководитель меняет статус и сообщает всем', async () => {
    setOperatorLevel('lead');
    const problem = createProblem(draft());
    attach('t1', problem.id);
    attach('tx', problem.id);
    const user = userEvent.setup();
    renderAt(`/problems/${problem.id}`, 'lead');
    const status = await screen.findByRole('form', { name: 'Статус проблемы' });
    await user.selectOptions(within(status).getByRole('combobox'), 'fixed');
    await user.click(within(status).getByRole('button', { name: 'Сменить статус' }));
    const notify = await screen.findByRole('form', { name: 'Сообщить всем затронутым' });
    await user.type(within(notify).getByRole('textbox', { name: 'Текст ответа' }), 'Исправили');
    await user.click(within(notify).getByRole('button', { name: 'Отправить ответ' }));
    const confirm = within(notify).getByRole('group', { name: 'Подтверждение' });
    expect(confirm).toHaveTextContent(
      'Ответ уйдёт клиентам, обращений: до 2. Отменить это нельзя.',
    );
    // На время вопроса отправки нет; правка текста снимает вопрос и возвращает её.
    const send = { name: 'Отправить ответ' };
    expect(within(notify).queryByRole('button', send)).toBeNull();
    const text = within(notify).getByRole('textbox', { name: 'Текст ответа' });
    await user.type(text, '.');
    expect(text).toHaveFocus();
    expect(within(notify).queryByRole('group', { name: 'Подтверждение' })).toBeNull();
    await user.click(within(notify).getByRole('button', send));
    await user.click(within(notify).getByRole('button', { name: 'Отмена' }));
    expect(TICKETS.find((row) => row.id === 't1')?.status).toBe('waiting_staff');
    await user.click(within(notify).getByRole('button', { name: 'Отправить ответ' }));
    await user.click(within(notify).getByRole('button', { name: 'Подтвердить отправку' }));
    expect(await within(notify).findByRole('status')).toHaveTextContent('Ответ ушёл в 2 обращ.');
    expect(TICKETS.find((row) => row.id === 't1')?.status).toBe('resolved');
  });

  it('инженер, который не заводил проблему, текст не правит', async () => {
    const problem = createProblem(draft());
    renderAt(`/problems/${problem.id}`, 'L3');
    expect(await screen.findByRole('heading', { level: 1 })).toHaveTextContent('P-1');
    expect(screen.queryByRole('form', { name: 'Текст проблемы' })).toBeNull();
    expect(screen.queryByRole('form', { name: 'Статус проблемы' })).toBeNull();
  });

  it('аккаунт-менеджер видит чужие обращения числом и не может сообщить всем', async () => {
    setOperatorLevel('L2');
    const problem = createProblem(draft());
    attach('t1', problem.id);
    attach('tx', problem.id);
    renderAt(`/problems/${problem.id}`);
    expect(await screen.findByRole('link', { name: /№ 1042/ })).toBeInTheDocument();
    expect(screen.getByText(/И ещё 1 обращ\. в 1 комп\./)).toBeInTheDocument();
    expect(screen.queryByRole('form', { name: 'Сообщить всем затронутым' })).toBeNull();
    expect(screen.getByRole('form', { name: 'Текст проблемы' })).toBeInTheDocument();
  });
});
