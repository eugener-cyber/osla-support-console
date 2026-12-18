import { act, cleanup, render, screen, within } from '@testing-library/react';
import { createMemoryRouter } from 'react-router';

import { App } from '../../app/App';
import { routes } from '../../app/router/routes.config';
import { createStore } from '../../app/store/store';
import { setOperatorLevel } from '../../app/api/fixtures/session';
import userEvent from '@testing-library/user-event';

function renderCompany(id: string) {
  const router = createMemoryRouter(routes, { initialEntries: [`/companies/${id}`] });
  render(<App store={createStore()} router={router} />);
  return router;
}

describe('карточка компании', () => {
  it('показывает загрузку, затем заголовок и сигнал', async () => {
    renderCompany('c1');
    expect(screen.getByRole('status')).toHaveTextContent('Загрузка…');
    expect(
      await screen.findByRole('heading', { level: 1, name: 'СтройМонтаж-Север' }),
    ).toBeInTheDocument();
    expect(screen.getAllByText('Попытка не удалась').length).toBeGreaterThan(0);
  });

  it('при смене компании — загрузка, а не ошибка и не прежняя карточка', async () => {
    const router = renderCompany('c1');
    await screen.findByRole('heading', { level: 1, name: 'СтройМонтаж-Север' });
    await act(() => router.navigate('/companies/c4'));
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'СтройМонтаж-Север' })).not.toBeInTheDocument();
    expect(
      await screen.findByRole('heading', { level: 1, name: 'Балтийская инженерная компания' }),
    ).toBeInTheDocument();
  });

  it('воронка отмечает текущий этап и превышенный порог', async () => {
    renderCompany('c1');
    const funnel = await screen.findByRole('region', { name: 'Воронка подключения' });
    const current = within(funnel)
      .getAllByRole('listitem')
      .find((item) => item.getAttribute('aria-current') === 'step');
    expect(current).toHaveTextContent('Первая ценность');
    expect(within(funnel).getByText(/Порог превышен/)).toBeInTheDocument();
  });

  it('различает «порог не рассчитан» и «порога нет»', async () => {
    renderCompany('c6');
    expect(await screen.findByText(/Порог не рассчитан/)).toBeInTheDocument();
  });

  it('у каждого пользователя шаг и причина с событиями', async () => {
    renderCompany('c1');
    const users = await screen.findByRole('region', { name: 'Пользователи' });
    const row = within(users).getByText('Ольга Смирнова').closest('tr');
    expect(row).not.toBeNull();
    const cells = within(row as HTMLElement);
    expect(cells.getByText(/CDE: Запуск согласования/)).toBeInTheDocument();
    expect(cells.getByText('Нет прав')).toBeInTheDocument();
    expect(cells.getByText(/событие 14\.12, 16:31/)).toBeInTheDocument();
    expect(within(users).getByText('Ждёт другого участника')).toBeInTheDocument();
    const guest = within(users).getByText('Гость субподрядчика').closest('tr');
    expect(within(guest as HTMLElement).getByText(/приглашение: Истекло/)).toBeInTheDocument();
    expect(within(guest as HTMLElement).getByText('не входил')).toBeInTheDocument();
  });

  it('активность — только счётчики по модулям', async () => {
    renderCompany('c1');
    const activity = await screen.findByRole('region', { name: 'Активность' });
    const rows = within(activity).getAllByRole('row');
    expect(rows.map((r) => r.textContent)).toEqual([
      'Модуль7 дней30 дней',
      'Задачник312',
      'Диск19',
      'CDE02',
      'Мессенджер00',
    ]);
  });

  it('пустые разделы у компании без данных', async () => {
    renderCompany('c7');
    expect(await screen.findByText('Пользователей пока нет.')).toBeInTheDocument();
    expect(screen.getByText('Данных об активности пока нет.')).toBeInTheDocument();
    expect(screen.getByText(/Этап не определён/)).toBeInTheDocument();
  });

  it('у последнего этапа порога нет', async () => {
    renderCompany('c8');
    expect(await screen.findByText(/Порога «застрял» у этапа нет/)).toBeInTheDocument();
  });

  it.each(['x1', 'nope'])('чужая или несуществующая компания %s — «не найдено»', async (id) => {
    renderCompany(id);
    expect(
      await screen.findByRole('heading', { level: 1, name: 'Страница не найдена' }),
    ).toBeInTheDocument();
  });
});

describe('карточка компании: сбои', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('сервер недоступен — сообщение, а не вечная загрузка', async () => {
    const backend = await import('../../app/api/fixtures/backend');
    vi.spyOn(backend, 'getCompany').mockImplementation(() => {
      throw new Error('нет связи');
    });
    renderCompany('c1');
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Не удалось загрузить карточку компании.',
    );
  });

  it('руководитель отмечает этап 1 в имитации, аккаунт-менеджер тоже видит отметки', async () => {
    setOperatorLevel('lead');
    try {
      renderCompany('c1');
      const marks = await screen.findByRole('region', { name: 'Ручные отметки этапов' });
      const [day] = within(marks).getAllByLabelText(/Заявка подана/);
      await userEvent.type(day as HTMLElement, '2026-11-20');
      await userEvent.click(
        within(marks).getAllByRole('button', { name: 'Отметить' })[0] as HTMLElement,
      );
      expect(await within(marks).findByText(/Заявка подана: 20\.11/)).toBeInTheDocument();
    } finally {
      setOperatorLevel('L2');
    }
    cleanup();
    renderCompany('c4');
    await screen.findByRole('heading', { level: 1, name: 'Балтийская инженерная компания' });
    expect(screen.getByRole('region', { name: 'Ручные отметки этапов' })).toBeInTheDocument();
  });
});
