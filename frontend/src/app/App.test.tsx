import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createMemoryRouter } from 'react-router';

import { App } from './App';
import { setOperatorLevel } from './api/fixtures/session';
import { routes } from './router/routes.config';
import { createStore } from './store/store';

function renderAt(path: string) {
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  render(<App store={createStore()} router={router} />);
  return router;
}

describe('оболочка консоли', () => {
  afterEach(() => {
    setOperatorLevel('L2');
  });

  it('с корня ведёт в портфель', async () => {
    const router = renderAt('/');
    expect(await screen.findByRole('heading', { level: 1, name: 'Портфель' })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe('/portfolio');
  });

  it.each([
    ['/portfolio', 'Портфель'],
    ['/tickets', 'Обращения'],
    ['/dashboard', 'Мои показатели'],
    ['/companies/c1', 'СтройМонтаж-Север'],
  ])('маршрут %s показывает страницу «%s»', async (path, title) => {
    renderAt(path);
    expect(await screen.findByRole('heading', { level: 1, name: title })).toBeInTheDocument();
  });

  it('руководителю доступно администрирование, оператору — нет', async () => {
    setOperatorLevel('lead');
    renderAt('/admin');
    expect(
      await screen.findByRole('heading', { level: 1, name: 'Администрирование' }),
    ).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Дашборд' })).toBeInTheDocument();
  });

  it('оператор по прямой ссылке на администрирование получает объяснение', async () => {
    renderAt('/admin');
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Раздел «Администрирование» недоступен для роли «аккаунт-менеджер».',
    );
    expect(screen.queryByRole('link', { name: 'Администрирование' })).not.toBeInTheDocument();
  });

  it('неизвестный маршрут — «не найдено»', () => {
    renderAt('/nope');
    expect(
      screen.getByRole('heading', { level: 1, name: 'Страница не найдена' }),
    ).toBeInTheDocument();
  });

  it('навигация доступна и отмечает текущий раздел', async () => {
    renderAt('/portfolio');
    const nav = screen.getByRole('navigation', { name: 'Разделы SupDesk' });
    expect(nav).toBeInTheDocument();
    expect(await screen.findByRole('link', { name: 'Портфель' })).toHaveAttribute(
      'aria-current',
      'page',
    );
    await userEvent.click(screen.getByRole('link', { name: 'Обращения' }));
    expect(screen.getByRole('heading', { level: 1, name: 'Обращения' })).toBeInTheDocument();
  });

  it('переключатель темы меняет атрибут data-theme', async () => {
    renderAt('/portfolio');
    expect(document.documentElement.dataset.theme).toBe('light');
    await userEvent.click(screen.getByRole('button', { name: 'Тёмная тема' }));
    expect(document.documentElement.dataset.theme).toBe('dark');
    expect(screen.getByRole('button', { name: 'Светлая тема' })).toBeInTheDocument();
  });
});
