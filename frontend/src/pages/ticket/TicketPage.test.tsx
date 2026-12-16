import { render, screen, within } from '@testing-library/react';
import { createMemoryRouter } from 'react-router';

import { App } from '../../app/App';
import { routes } from '../../app/router/routes.config';
import { createStore } from '../../app/store/store';

function renderTicket(id: string) {
  const router = createMemoryRouter(routes, { initialEntries: [`/tickets/${id}`] });
  render(<App store={createStore()} router={router} />);
}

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
    expect(screen.getByText(/Ответ дан 16\.12, 10:40 \(срок 16\.12, 11:12\)/)).toBeInTheDocument();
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

  it('решённое: оценка пользователя и причина закрытия, только просмотр', async () => {
    renderTicket('t2');
    expect(
      await screen.findByText(/Оценка пользователя: 5 из 5 · причина закрытия: Дана инструкция/),
    ).toBeInTheDocument();
    expect(screen.queryByRole('textbox')).toBeNull();
    expect(screen.queryByRole('combobox')).toBeNull();
  });

  it('ночное: автоответ в переписке; автора нет в данных ленты — «недоступна»', async () => {
    renderTicket('t3');
    expect(await screen.findByText(/Автоответ: оператор ответит после 10:00/)).toBeInTheDocument();
    expect(await screen.findByText('Лента автора недоступна.')).toBeInTheDocument();
    expect(screen.getByText('Действий за 30 минут нет.')).toBeInTheDocument();
  });

  it('карточка компании не загрузилась — сообщение, а не вечная загрузка', async () => {
    const backend = await import('../../app/api/fixtures/backend');
    const spy = vi.spyOn(backend, 'getCompany').mockImplementation(() => {
      throw new Error('нет связи');
    });
    renderTicket('t1');
    expect(await screen.findByText('Не удалось загрузить карточку компании.')).toBeInTheDocument();
    expect(screen.queryByText('Загрузка карточки компании…')).toBeNull();
    spy.mockRestore();
  });

  it.each(['tx', 'nope'])('чужое или несуществующее %s — «не найдено»', async (id) => {
    renderTicket(id);
    expect(
      await screen.findByRole('heading', { level: 1, name: 'Страница не найдена' }),
    ).toBeInTheDocument();
  });
});
