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
    // Доли — только в качестве службы (#227), в таблице аккаунт-менеджеров их нет.
    expect(table.queryByText(/%/)).toBeNull();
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

describe('очереди и специалисты (#285, П6)', () => {
  it('руководитель видит долю переводов с одним знаком, разбивку и начало счёта', async () => {
    setOperatorLevel('lead');
    renderDashboard();
    const block = within(await screen.findByRole('region', { name: 'Точность тем за 30 дней' }));
    const label = block.getByText('Переведено в другую очередь');
    expect(label.nextSibling).toHaveTextContent('5 из 52 (9,6 %)');
    expect(block.getByText('цель — меньше 10 % · считаем с 20.12')).toBeInTheDocument();
    expect(block.getByText(/а не о работе сотрудников/)).toBeInTheDocument();
    const cells = block
      .getAllByRole('row')
      .slice(1)
      .map((row) => within(row).getAllByRole('cell').map((cell) => cell.textContent)); // prettier-ignore
    expect(cells).toEqual([
      ['Консультация', 'Аккаунт-менеджер компании', 'Техническая', '3'],
      ['Технический вопрос', 'Техническая', 'Коммерческая', '2'],
    ]);
  });

  it.each([
    [249, 2500, '249 из 2500 (9,9 %)'],
    [1, 10, '1 из 10 (10 %)'],
    [0, 4, '0 из 4 (0 %)'],
  ])('доля %s из %s не округляется вверх до цели', async (count, total, text) => {
    setOperatorLevel('lead');
    const backend = await import('../../app/api/fixtures/backend');
    vi.spyOn(backend, 'getDashboard').mockReturnValue({
      ...backend.getDashboard(),
      transfers: { since: null, count, total, rows: [] },
    });
    renderDashboard();
    expect(await screen.findByText(text)).toBeInTheDocument();
  });

  it('строки специалистов — абсолютные числа с ролью', async () => {
    setOperatorLevel('lead');
    renderDashboard();
    const block = within(
      await screen.findByRole('region', { name: 'Инженеры и коммерческие специалисты' }),
    );
    const engineer = block.getByRole('rowheader', { name: /Инженер Пётр/ });
    expect(engineer).toHaveTextContent('инженер');
    const row = engineer.closest('tr') as HTMLElement;
    expect(within(row).getAllByRole('cell').map((cell) => cell.textContent)).toEqual([
      '12', '9 из 11', '8', '2',
    ]); // prettier-ignore
    expect(block.queryByText(/%/)).toBeNull();
  });

  it('обращений и специалистов нет: «—», без таблиц и без даты', async () => {
    setOperatorLevel('lead');
    const backend = await import('../../app/api/fixtures/backend');
    vi.spyOn(backend, 'getDashboard').mockReturnValue({
      ...backend.getDashboard(),
      specialists: [],
      transfers: { since: null, count: 0, total: 0, rows: [] },
    });
    renderDashboard();
    const block = await screen.findByRole('region', { name: 'Точность тем за 30 дней' });
    expect(within(block).getByText('—')).toBeInTheDocument();
    expect(within(block).getByText('новых обращений пока нет')).toBeInTheDocument();
    expect(within(block).queryByRole('table')).toBeNull();
    expect(screen.getByText('Таких сотрудников пока нет.')).toBeInTheDocument();
  });

  it('аккаунт-менеджеру этих блоков нет', async () => {
    renderDashboard();
    await screen.findByRole('heading', { level: 1, name: 'Мои показатели' });
    expect(screen.queryByRole('region', { name: /Точность тем/ })).toBeNull();
    expect(screen.queryByRole('region', { name: /коммерческие специалисты/ })).toBeNull();
  });
});

describe('качество за 30 дней (#227)', () => {
  it('руководитель видит доли, очередь и частые разделы со ссылкой в очередь', async () => {
    setOperatorLevel('lead');
    const router = renderDashboard();
    const quality = await screen.findByRole('region', { name: 'Качество за 30 дней' });
    const value = (label: string) => within(quality).getByText(label).nextSibling;
    expect(value('Время до решения, медиана')).toHaveTextContent('3 ч 5 мин');
    expect(value('Передано специалистам')).toHaveTextContent('2 из 9 (22 %)');
    expect(value('Повторные открытия')).toHaveTextContent('1 из 7 (14 %)');
    expect(value('Очередь: открыто сейчас')).toHaveTextContent('3');
    expect(within(quality).getByText('на начало периода: 5')).toBeInTheDocument();
    expect(value('Время до первой ценности, медиана')).toHaveTextContent('1 д 3 ч');
    expect(within(quality).getByText('компаний: 3')).toBeInTheDocument();
    const top = within(quality).getByRole('list', { name: 'Частые разделы' });
    expect(
      within(top)
        .getAllByRole('listitem')
        .map((li) => li.textContent),
    ).toEqual(['Диск: 4', 'Вход и доступ: 2', 'Задачник: 1']);
    const none = within(quality).getByRole('link', { name: 'Без раздела' });
    expect(none).toHaveAttribute('href', '/tickets?section=none&created=30');
    expect(none.parentElement).toHaveTextContent('Без раздела: 2');
    await userEvent.click(within(top).getByRole('link', { name: 'Диск' }));
    expect(router.state.location.search).toBe('?section=disk&created=30');
  });

  it('пока история не покрывает период — «—» с подсказкой, а не ноль', async () => {
    setOperatorLevel('L2');
    renderDashboard();
    const quality = await screen.findByRole('region', { name: 'Качество за 30 дней' });
    const value = (label: string) => within(quality).getByText(label).nextSibling;
    expect(value('Передано специалистам')).toHaveTextContent('—');
    expect(value('Повторные открытия')).toHaveTextContent('—');
    expect(value('Время до решения, медиана')).toHaveTextContent('—');
    expect(within(quality).getAllByText('нет истории за период')).toHaveLength(4);
    expect(value('Время до первой ценности, медиана')).toHaveTextContent('—');
    expect(within(quality).getByText('компаний за период нет')).toBeInTheDocument();
  });
});
