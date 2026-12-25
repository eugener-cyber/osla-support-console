import { cleanup, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createMemoryRouter } from 'react-router';

import { App } from '../../app/App';
import { resetModules } from '../../app/api/fixtures/modules';
import { type OperatorLevel, setOperatorLevel } from '../../app/api/fixtures/session';
import { routes } from '../../app/router/routes.config';
import { createStore } from '../../app/store/store';

function renderAt(level: OperatorLevel, path: string) {
  setOperatorLevel(level);
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  render(<App store={createStore()} router={router} />);
  return router;
}

function menu() {
  return screen.getByRole('navigation', { name: 'Разделы SupDesk' });
}

beforeEach(() => {
  resetModules();
});

afterEach(() => {
  setOperatorLevel('L2');
});

describe('модули консоли (#193)', () => {
  it('администратор видит CRM выключенной с установки', async () => {
    renderAt('admin', '/admin');
    const region = await screen.findByRole('region', { name: 'Модули' });
    expect(
      await within(region).findByRole('checkbox', { name: 'Продажи (CRM)' }),
    ).not.toBeChecked();
    expect(region).toHaveTextContent('Выключен с установки SupDesk');
  });

  it('включение показывает, кто включил, а выключение снова прячет', async () => {
    const user = userEvent.setup();
    renderAt('admin', '/admin');
    const region = await screen.findByRole('region', { name: 'Модули' });
    const box = await within(region).findByRole('checkbox', { name: 'Продажи (CRM)' });
    await user.click(box);
    expect(await within(region).findByText(/Включил Администратор Ольга/)).toBeInTheDocument();
    expect(box).toBeChecked();
    await user.click(box);
    expect(await within(region).findByText(/Выключил Администратор Ольга/)).toBeInTheDocument();
  });

  it.each<OperatorLevel>(['lead', 'auditor'])(
    'не администратору (%s) раздела нет',
    async (level) => {
      renderAt(level, '/admin');
      await screen.findByRole('heading', { name: 'Администрирование' });
      expect(screen.queryByRole('region', { name: 'Модули' })).toBeNull();
    },
  );
});

describe('раздел «Продажи» по выключателю', () => {
  it('выключен — руководителю нет пункта меню и прямой ссылки', async () => {
    renderAt('lead', '/sales');
    expect(await screen.findByRole('alert')).toHaveTextContent('Раздел «Продажи» выключен.');
    expect(within(menu()).queryByRole('link', { name: 'Продажи' })).toBeNull();
  });

  it('включён — руководитель видит пункт меню и раздел', async () => {
    const user = userEvent.setup();
    renderAt('admin', '/admin');
    const region = await screen.findByRole('region', { name: 'Модули' });
    await user.click(await within(region).findByRole('checkbox', { name: 'Продажи (CRM)' }));
    await within(region).findByText(/Включил/);
    cleanup();
    renderAt('lead', '/sales');
    expect(await screen.findByRole('heading', { name: 'Продажи' })).toBeInTheDocument();
    expect(within(menu()).getByRole('link', { name: 'Продажи' })).toBeInTheDocument();
  });

  it('включён — аккаунт-менеджеру раздел недоступен по роли', async () => {
    setOperatorLevel('admin');
    const { toggleModule } = await import('../../app/api/fixtures/modules');
    toggleModule({ key: 'crm', enabled: true });
    renderAt('L2', '/sales');
    expect(await screen.findByRole('alert')).toHaveTextContent('недоступен для роли');
  });
});

describe('менеджер продаж (#193)', () => {
  it('при выключенном модуле попадает в базу знаний, и «Продаж» в меню нет', async () => {
    renderAt('sales', '/');
    expect(await screen.findByRole('heading', { name: 'База знаний' })).toBeInTheDocument();
    expect(within(menu()).queryByRole('link', { name: 'Продажи' })).toBeNull();
    expect(within(menu()).queryByRole('link', { name: 'Портфель' })).toBeNull();
  });

  it('при включённом модуле начинает с «Продаж»', async () => {
    setOperatorLevel('admin');
    const { toggleModule } = await import('../../app/api/fixtures/modules');
    toggleModule({ key: 'crm', enabled: true });
    renderAt('sales', '/');
    expect(await screen.findByRole('heading', { name: 'Продажи' })).toBeInTheDocument();
    expect(
      within(menu())
        .getAllByRole('link')
        .map((link) => link.textContent),
    ).toEqual(['Продажи', 'База знаний', 'Замечания']);
  });

  it('портфель по прямой ссылке недоступен', async () => {
    renderAt('sales', '/portfolio');
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'недоступен для роли «менеджер продаж»',
    );
  });
});

describe('имитация сервера', () => {
  it('незнакомый модуль — 404, повтор того же значения — без изменений', async () => {
    const { toggleModule, getModules } = await import('../../app/api/fixtures/modules');
    setOperatorLevel('admin');
    expect(toggleModule({ key: 'bot', enabled: true })).toBeNull();
    expect(toggleModule({ key: 'crm', enabled: false })?.changedAt).toBeNull();
    expect(getModules()[0]?.enabled).toBe(false);
  });
});
