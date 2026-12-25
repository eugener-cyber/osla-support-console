import { act, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createMemoryRouter } from 'react-router';

import { App } from '../../app/App';
import * as backend from '../../app/api/fixtures/backend';
import { setOperatorLevel } from '../../app/api/fixtures/session';
import { resetTickets, TICKETS } from '../../app/api/fixtures/tickets';
import { routes } from '../../app/router/routes.config';
import { createStore } from '../../app/store/store';

// Экран коммерческого специалиста (#285, П3б, ADR-0025): своё обращение — t4, № 1039.

function open(path: string) {
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  render(<App store={createStore()} router={router} />);
  return router;
}

function own() {
  const ticket = TICKETS.find((row) => row.id === 't4');
  if (ticket === undefined) {
    throw new Error('нет обращения t4');
  }
  return ticket;
}

async function save(status: string, extra?: { label: string; value: string }) {
  const user = userEvent.setup();
  await user.selectOptions(await screen.findByLabelText('Статус'), status);
  if (extra) {
    const field = screen.getByLabelText(extra.label);
    await (field instanceof HTMLSelectElement
      ? user.selectOptions(field, extra.value)
      : user.type(field, extra.value));
  }
  await user.click(screen.getByRole('button', { name: 'Сохранить' }));
}

beforeEach(() => {
  setOperatorLevel('commercial');
});

afterEach(() => {
  vi.restoreAllMocks();
  resetTickets();
  setOperatorLevel('L2');
});

describe('меню и разделы', () => {
  it('после входа — «Обращения»; в меню только они, макросы и база знаний', async () => {
    const router = open('/');
    await screen.findByRole('heading', { level: 1, name: 'Обращения' });
    expect(router.state.location.pathname).toBe('/tickets');
    const menu = screen.getByRole('navigation');
    for (const name of ['Портфель', 'Заявки', 'Проблемы', 'Инциденты', 'Дашборд']) {
      expect(within(menu).queryByRole('link', { name: new RegExp(name) })).toBeNull();
    }
    expect(within(menu).getByRole('link', { name: 'Макросы' })).toBeInTheDocument();
    expect(within(menu).getByRole('link', { name: 'База знаний' })).toBeInTheDocument();
  });

  it.each([
    '/portfolio', '/applications', '/dashboard', '/problems', '/incidents',
    '/companies/c3', '/companies/c3/users/u9',
  ])('прямая ссылка %s закрыта', async (path) => {
    const company = vi.spyOn(backend, 'getCompany');
    open(path);
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'недоступен для роли «коммерческий специалист»',
    );
    expect(company).not.toHaveBeenCalled();
  }); // prettier-ignore
});

describe('очередь', () => {
  it('только своё незакрытое; без группового выбора и отбора «Компания»', async () => {
    const options = vi.spyOn(backend, 'getCompanyOptions');
    open('/tickets');
    const table = await screen.findByRole('table');
    expect(within(table).getAllByRole('row')).toHaveLength(2); // шапка и одно обращение
    expect(within(table).getByRole('link', { name: /маршрут согласования/ })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Мои (1)' })).toBeInTheDocument();
    expect(screen.queryAllByRole('checkbox')).toHaveLength(0);
    expect(screen.queryByLabelText('Компания')).toBeNull();
    expect(options).not.toHaveBeenCalled();
  });

  it('параметры company и queue из чужой ссылки не применяются', async () => {
    const queue = vi.spyOn(backend, 'getTicketQueue');
    open('/tickets?company=c1&queue=owner');
    expect(await screen.findByRole('link', { name: /маршрут согласования/ })).toBeInTheDocument();
    expect(
      queue.mock.calls.every(([query]) => query.company === undefined && query.queue === undefined),
    ).toBe(true);
    expect(screen.queryByLabelText('Очередь')).toBeNull();
  });

  it('имитация, как сервер, отказывает в групповом действии', () => {
    expect(() =>
      backend.bulkTickets({ ids: ['t4'], action: 'merge', main: 't1' }),
    ).toThrow('Групповые действия доступны'); // prettier-ignore
  });
});

describe('карточка обращения', () => {
  it('краткая карточка компании; ленты, контекста, проблем и инцидентов нет', async () => {
    own().context = { role: 'Администратор', device: 'Web', events: [] };
    const company = vi.spyOn(backend, 'getCompany');
    const feed = vi.spyOn(backend, 'getUserFeed');
    open('/tickets/t4');

    const card = await screen.findByRole('region', { name: 'Монолит-Инвест' });
    expect(card).toHaveTextContent('ИНН: 7');
    expect(card).toHaveTextContent('Этап:');
    expect(card).toHaveTextContent('Аккаунт-менеджер: Оператор Анна');
    expect(within(card).queryByRole('link')).toBeNull();
    for (const name of ['Лента автора', 'Контекст обращения', 'Проблема продукта', 'Инцидент']) {
      expect(screen.queryByRole('region', { name })).toBeNull();
    }
    expect(screen.getByLabelText('Ответ пользователю')).toBeInTheDocument();
    expect(company).not.toHaveBeenCalled();
    expect(feed).not.toHaveBeenCalled();
  });

  it('без ИНН, этапа и аккаунт-менеджера — словами', async () => {
    own().companyCard = { name: 'Бета', inn: '', stage: null, operatorName: null };
    open('/tickets/t4');
    const card = await screen.findByRole('region', { name: 'Бета' });
    expect(card).toHaveTextContent('ИНН: не указан');
    expect(card).toHaveTextContent('Этап: не определён');
    expect(card).toHaveTextContent('Аккаунт-менеджер: не назначен');
  });

  it('чужое обращение — «не найдено»', async () => {
    open('/tickets/t1');
    expect(await screen.findByText(/не найден/i)).toBeInTheDocument();
    expect(screen.queryByText(/доступ к нему закончился/)).toBeNull();
  });

  it.each([
    [
      'resolved',
      'Обращение решено, доступ к нему закончился. Если клиент ответит, оно вернётся в список.',
    ],
    // В закрытое клиент ответить не может: возврата не обещаем.
    ['closed', 'Обращение закрыто, доступ к нему закончился.'],
  ])('после «%s» — объяснение и ссылка на список', async (status, text) => {
    open('/tickets/t4');
    await save(status, { label: 'Причина закрытия', value: 'Дана инструкция' });
    await screen.findByText(/доступ к нему закончился/);
    expect(screen.getByRole('status').textContent.trim()).toBe(text);
    expect(screen.getByRole('link', { name: '← Обращения' })).toHaveAttribute('href', '/tickets');
  });

  it('объяснение — только про это обращение: переход к чужому даёт «не найдено»', async () => {
    const router = open('/tickets/t4');
    await save('resolved', { label: 'Причина закрытия', value: 'Дана инструкция' });
    await screen.findByText(/доступ к нему закончился/);
    await act(() => router.navigate('/tickets/t1'));
    expect(await screen.findByText(/не найден/i)).toBeInTheDocument();
    expect(screen.queryByText(/доступ к нему закончился/)).toBeNull();
  });

  it('неитоговый статус, а обращение забрали — обычное «не найдено»', async () => {
    open('/tickets/t4');
    await screen.findByLabelText('Статус');
    vi.spyOn(backend, 'getTicket').mockReturnValue(null);
    await save('waiting_staff', { label: /Кого или чего ждём/.source, value: 'Бухгалтерия' });
    expect(await screen.findByText(/не найден/i)).toBeInTheDocument();
    expect(screen.queryByText(/доступ к нему закончился/)).toBeNull();
  });

  it('решённое вернулось в работу: старое объяснение не всплывает после неитогового', async () => {
    const router = open('/tickets/t4');
    await save('resolved', { label: 'Причина закрытия', value: 'Дана инструкция' });
    await screen.findByText(/доступ к нему закончился/);
    await act(() => router.navigate('/tickets/t1'));
    await screen.findByText(/не найден/i);
    own().status = 'in_progress';
    await act(() => router.navigate('/tickets/t4'));
    await screen.findByLabelText('Статус');
    vi.spyOn(backend, 'getTicket').mockReturnValue(null);
    await save('waiting_staff', { label: /Кого или чего ждём/.source, value: 'Бухгалтерия' });
    expect(await screen.findByText(/не найден/i)).toBeInTheDocument();
    expect(screen.queryByText(/доступ к нему закончился/)).toBeNull();
  });

  it('имитация, как сервер, не отдаёт привязки, дубли и номера в истории', () => {
    const event = { at: '2026-12-15T12:00:00+03:00', before: '', staffName: 'Оператор Анна' };
    own().merged = [{ id: 't1', number: 1042, subject: 'Дубль' }];
    own().history = [
      { ...event, kind: 'problem', after: 'P-1', note: '' },
      { ...event, kind: 'incident', after: 'INC-1', note: '' },
      { ...event, kind: 'merge', after: '+#1042', note: '' },
      { ...event, kind: 'status', after: 'waiting_staff', note: 'Проблема P-1' },
      { ...event, kind: 'status', after: 'waiting_staff', note: 'Ждём бухгалтерию' },
    ];
    const ticket = backend.getTicket('t4');
    expect(ticket?.merged).toEqual([]);
    expect(ticket?.history.map(({ kind, note }) => [kind, note])).toEqual([
      ['status', ''],
      ['status', 'Ждём бухгалтерию'],
    ]);
  });
});
