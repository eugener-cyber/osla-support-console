import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createMemoryRouter } from 'react-router';

import { App } from './App';
import { routes } from './router/routes.config';
import { createStore } from './store/store';

function renderAt(path: string) {
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  render(<App store={createStore()} router={router} />);
  return router;
}

describe('оболочка консоли', () => {
  it('с корня ведёт в портфель', () => {
    const router = renderAt('/');
    expect(screen.getByRole('heading', { level: 1, name: 'Портфель' })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe('/portfolio');
  });

  it.each([
    ['/portfolio', 'Портфель'],
    ['/tickets', 'Обращения'],
    ['/dashboard', 'Мои показатели'],
    ['/admin', 'Администрирование'],
    ['/companies/c1', 'СтройМонтаж-Север'],
  ])('маршрут %s показывает страницу «%s»', async (path, title) => {
    renderAt(path);
    expect(await screen.findByRole('heading', { level: 1, name: title })).toBeInTheDocument();
  });

  it('неизвестный маршрут — «не найдено»', () => {
    renderAt('/nope');
    expect(
      screen.getByRole('heading', { level: 1, name: 'Страница не найдена' }),
    ).toBeInTheDocument();
  });

  it('навигация доступна и отмечает текущий раздел', async () => {
    renderAt('/portfolio');
    const nav = screen.getByRole('navigation', { name: 'Разделы консоли' });
    expect(nav).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Портфель' })).toHaveAttribute('aria-current', 'page');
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
