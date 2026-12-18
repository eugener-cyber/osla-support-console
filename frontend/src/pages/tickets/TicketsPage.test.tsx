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
    expect(within(row).getByText(/Просрочено: срок был 15\.12/)).toBeInTheDocument();
    const night = screen.getByRole('link', { name: /№ 1045/ }).closest('tr') as HTMLElement;
    expect(within(night).getByText(/Ответить до 16\.12/)).toBeInTheDocument();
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
