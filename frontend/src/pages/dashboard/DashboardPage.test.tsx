import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createMemoryRouter } from 'react-router';

import { setOperatorLevel } from '../../app/api/fixtures/session';
import { App } from '../../app/App';
import { routes } from '../../app/router/routes.config';
import { createStore } from '../../app/store/store';

function renderDashboard() {
  const router = createMemoryRouter(routes, { initialEntries: ['/dashboard'] });
  render(<App store={createStore()} router={router} />);
  return router;
}

afterEach(() => {
  setOperatorLevel('L2');
  vi.restoreAllMocks();
});

describe('дашборд руководителя', () => {
  beforeEach(() => {
    setOperatorLevel('lead');
  });

  it('итог службы — абсолютные числа', async () => {
    renderDashboard();
    expect(
      await screen.findByRole('heading', { level: 1, name: 'Дашборд службы' }),
    ).toBeInTheDocument();
    const summary = screen.getByRole('region', { name: 'Итог службы' });
    expect(within(summary).getByText('Компании без ответственного').nextSibling).toHaveTextContent(
      '1',
    );
    expect(within(summary).getByText('Застрявшие компании').nextSibling).toHaveTextContent('2');
    expect(within(summary).getByText('Заявки без первого контакта').nextSibling).toHaveTextContent(
      '2',
    );
  });

  it('таблица всех операторов без процентов и рейтинга', async () => {
    renderDashboard();
    const table = within(await screen.findByRole('region', { name: 'Аккаунт-менеджеры' }));
    expect(table.getAllByRole('rowheader').map((cell) => cell.textContent)).toEqual([
      'Оператор Анна',
      'Оператор Борис',
    ]);
    const anna = table
      .getByRole('rowheader', { name: 'Оператор Анна' })
      .closest('tr') as HTMLElement;
    expect(anna).toHaveTextContent('медиана: 38 мин');
    expect(anna).toHaveTextContent('в норматив: 5 из 6');
    expect(anna).toHaveTextContent('оценка клиента: 4,5 (оценок: 2)');
    expect(anna).toHaveTextContent('реакция на сигнал: 3 из 4');
    expect(anna).toHaveTextContent('получено: 4');
    expect(anna).toHaveTextContent('первый контакт в срок: 2 из 3');
    expect(anna).toHaveTextContent('дошли до «Активирована»: 1');
    const boris = table
      .getByRole('rowheader', { name: 'Оператор Борис' })
      .closest('tr') as HTMLElement;
    expect(boris).toHaveTextContent('ответов не было');
    expect(boris).toHaveTextContent('оценок нет');
    expect(screen.queryByText(/%/)).toBeNull();
  });

  it('очередь внимания ведёт к случаю и показывает ответственного', async () => {
    const router = renderDashboard();
    const attention = within(await screen.findByRole('region', { name: 'Очередь внимания' }));
    expect(attention.getAllByRole('listitem')).toHaveLength(5);
    expect(attention.getByText(/никто не закреплён/)).toBeInTheDocument();
    expect(attention.getByText('Просрочен первый контакт:')).toBeInTheDocument();
    expect(attention.getByRole('link', { name: 'Заявка №101' })).toHaveAttribute(
      'href',
      '/applications/a1',
    );
    await userEvent.click(attention.getByRole('link', { name: /№ 1039/ }));
    expect(router.state.location.pathname).toBe('/tickets/t4');
  });
});

describe('дашборд оператора', () => {
  it('оператор видит только свою строку и свои случаи', async () => {
    renderDashboard();
    expect(
      await screen.findByRole('heading', { level: 1, name: 'Мои показатели' }),
    ).toBeInTheDocument();
    const own = within(screen.getByRole('region', { name: 'Моя строка' }));
    expect(own.getAllByRole('rowheader').map((cell) => cell.textContent)).toEqual([
      'Оператор Анна',
    ]);
    expect(screen.queryByText('Оператор Борис')).toBeNull();
    const attention = within(screen.getByRole('region', { name: 'Очередь внимания' }));
    expect(attention.getAllByRole('listitem')).toHaveLength(4); // с её просроченной заявкой
    expect(attention.queryByText(/без ответственного/)).toBeNull();
    expect(screen.getByRole('region', { name: 'Итог по моему портфелю' })).toBeInTheDocument();
  });

  it('сервер недоступен — сообщение об ошибке', async () => {
    const backend = await import('../../app/api/fixtures/backend');
    vi.spyOn(backend, 'getDashboard').mockImplementation(() => {
      throw new Error('нет связи');
    });
    renderDashboard();
    expect(await screen.findByRole('alert')).toHaveTextContent('Не удалось загрузить дашборд.');
  });
});

describe('время первого ответа', () => {
  it('больше часа показывается в часах и минутах', async () => {
    const backend = await import('../../app/api/fixtures/backend');
    const real = backend.getDashboard();
    const first = real.operators[0];
    if (!first) {
      throw new Error('нет оператора в фикстуре');
    }
    vi.spyOn(backend, 'getDashboard').mockReturnValue({
      ...real,
      operators: [{ ...first, firstResponseMedianMinutes: 135 }],
      attention: [],
    });
    renderDashboard();
    expect(await screen.findByText('медиана: 2 ч 15 мин')).toBeInTheDocument();
    expect(screen.getByText('Сегодня вмешательства не требуется.')).toBeInTheDocument();
  });
});
