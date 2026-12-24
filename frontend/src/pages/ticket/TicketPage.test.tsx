import { render, screen, within } from '@testing-library/react';
import { createMemoryRouter } from 'react-router';

import { App } from '../../app/App';
import { routes } from '../../app/router/routes.config';
import { createStore } from '../../app/store/store';

function renderTicket(id: string) {
  const router = createMemoryRouter(routes, { initialEntries: [`/tickets/${id}`] });
  render(<App store={createStore()} router={router} />);
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe('карточка обращения', () => {
  it('заголовок, тип, статус, норматив и оценка', async () => {
    renderTicket('t1');
    expect(
      await screen.findByRole('heading', {
        level: 1,
        name: '№ 1042 · Не загружается файл на Диск',
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Блокирующая проблема · В работе · норматив 1 рабочий час/),
    ).toBeInTheDocument();
    expect(screen.getByTitle(/Ответ дан 16\.12, 10:40, срок 16\.12, 11:12/)).toHaveTextContent(
      'Ответ дан за 28м',
    );
    expect(screen.getByText(/Оценка пользователя: ещё нет/)).toBeInTheDocument();
  });

  it('слева переписка и контекст за 30 минут', async () => {
    renderTicket('t1');
    const conversation = await screen.findByRole('region', { name: 'Переписка' });
    expect(within(conversation).getAllByRole('listitem')).toHaveLength(2);
    const context = screen.getByRole('region', { name: 'Контекст обращения' });
    expect(within(context).getByText('Роль: Администратор')).toBeInTheDocument();
    expect(within(context).getByText(/Файл № 5531 — код server/)).toBeInTheDocument();
  });

  it('справа карточка компании и лента автора', async () => {
    renderTicket('t1');
    const company = await screen.findByRole('region', { name: 'СтройМонтаж-Север' });
    expect(within(company).getByText('Этап: Первая ценность')).toBeInTheDocument();
    const feed = screen.getByRole('region', { name: 'Лента автора' });
    expect(
      await within(feed).findByRole('link', { name: 'Открыть ленту целиком' }),
    ).toHaveAttribute('href', '/companies/c1/users/u1');
    expect(within(feed).getAllByRole('region')).toHaveLength(2);
    expect(within(feed).getAllByRole('heading', { level: 3 })).toHaveLength(2);
  });

  it('решённое: оценка пользователя и причина закрытия; оценку оператор не меняет', async () => {
    renderTicket('t2');
    expect(
      await screen.findByText(/Оценка пользователя: 5 из 5 · причина закрытия: Дана инструкция/),
    ).toBeInTheDocument();
    expect(screen.queryByLabelText(/Оценка/)).toBeNull();
  });

  it('ночное: автоответ в переписке; автора нет в данных ленты — «недоступна»', async () => {
    renderTicket('t3');
    expect(await screen.findByText(/Автоответ: оператор ответит после 10:00/)).toBeInTheDocument();
    expect(await screen.findByText('Лента автора недоступна.')).toBeInTheDocument();
    expect(screen.getByText('Действий за 30 минут нет.')).toBeInTheDocument();
  });

  it('карточка компании не загрузилась — сообщение, а не вечная загрузка', async () => {
    const backend = await import('../../app/api/fixtures/backend');
    vi.spyOn(backend, 'getCompany').mockImplementation(() => {
      throw new Error('нет связи');
    });
    renderTicket('t1');
    expect(await screen.findByText('Не удалось загрузить карточку компании.')).toBeInTheDocument();
    expect(screen.queryByText('Загрузка карточки компании…')).toBeNull();
  });

  it.each(['tx', 'nope'])('чужое или несуществующее %s — «не найдено»', async (id) => {
    renderTicket(id);
    expect(
      await screen.findByRole('heading', { level: 1, name: 'Страница не найдена' }),
    ).toBeInTheDocument();
  });
});

describe('карточка обращения: особые случаи', () => {
  it('обращение не загрузилось — сообщение', async () => {
    const backend = await import('../../app/api/fixtures/backend');
    vi.spyOn(backend, 'getTicket').mockImplementation(() => {
      throw new Error('нет связи');
    });
    renderTicket('t1');
    expect(await screen.findByRole('alert')).toHaveTextContent('Не удалось загрузить обращение.');
  });

  it('этап компании не определён, у автора нет событий', async () => {
    const backend = await import('../../app/api/fixtures/backend');
    const card = backend.getCompany('c1');
    const feed = backend.getUserFeed({ companyId: 'c1', userId: 'u1' });
    if (!card || !feed) throw new Error('нет данных c1/u1');
    vi.spyOn(backend, 'getCompany').mockReturnValue({ ...card, stage: null });
    vi.spyOn(backend, 'getUserFeed').mockReturnValue({ ...feed, sessions: [] });
    renderTicket('t1');
    const company = await screen.findByRole('region', { name: card.name });
    expect(await within(company).findByText('Этап: не определён')).toBeInTheDocument();
    const author = screen.getByRole('region', { name: 'Лента автора' });
    expect(await within(author).findByText('Событий нет.')).toBeInTheDocument();
  });
});
