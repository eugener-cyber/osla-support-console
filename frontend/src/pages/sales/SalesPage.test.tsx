import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createMemoryRouter } from 'react-router';

import { App } from '../../app/App';
import { getDeals, resetDeals } from '../../app/api/fixtures/deals';
import { resetModules, toggleModule } from '../../app/api/fixtures/modules';
import { type OperatorLevel, setOperatorLevel } from '../../app/api/fixtures/session';
import { routes } from '../../app/router/routes.config';
import { createStore } from '../../app/store/store';

function crmOn() {
  setOperatorLevel('admin');
  toggleModule({ key: 'crm', enabled: true });
}

function renderAt(level: OperatorLevel, path: string) {
  setOperatorLevel(level);
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  render(<App store={createStore()} router={router} />);
  return router;
}

beforeEach(() => {
  resetModules();
  resetDeals();
  crmOn();
});

afterEach(() => {
  setOperatorLevel('L2');
});

describe('доска сделок (#193)', () => {
  it('колонки по стадиям воронки, телефон маской', async () => {
    renderAt('sales', '/sales');
    const column = await screen.findByRole('region', { name: 'Подключение' });
    const card = within(column).getByRole('article', { name: 'Сделка D-101' });
    expect(card).toHaveTextContent('СтройМонтаж-Север');
    expect(card).toHaveTextContent('12 499 ₽');
    expect(card).toHaveTextContent('*** **-17');
    expect(card).toHaveTextContent('связана с компанией');
    expect(screen.queryByText(/482-30-17/)).toBeNull();
    expect(within(screen.getByRole('region', { name: 'Оплачено' })).getByText('1')).toBeVisible();
    expect(screen.getByText(/Открытых: 3 · \+ 1 закрыто/)).toBeInTheDocument();
  });

  it('вторая воронка и «Мои сделки» таблицей', async () => {
    const user = userEvent.setup();
    renderAt('sales', '/sales');
    await user.click(await screen.findByRole('button', { name: 'Управляемые продажи' }));
    const demo = await screen.findByRole('region', { name: 'Демо / пилот' });
    expect(within(demo).getByText('ДСК «Восток»')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Мои сделки' }));
    const table = await screen.findByRole('table');
    expect(within(table).getAllByRole('row')).toHaveLength(3);
    expect(table).toHaveTextContent('ООО «Северный проект»');
    expect(table).not.toHaveTextContent('ДСК');
  });

  it('руководитель видит сделки без действующего ответственного', async () => {
    const user = userEvent.setup();
    renderAt('lead', '/sales');
    await user.click(await screen.findByRole('button', { name: 'Без ответственного' }));
    const table = await screen.findByRole('table');
    expect(table).toHaveTextContent('ЛесСтрой-Комплект');
    expect(within(table).getAllByRole('row')).toHaveLength(2);
  });

  it('менеджеру продаж отбора без ответственного нет', async () => {
    renderAt('sales', '/sales');
    await screen.findByRole('button', { name: 'Мои сделки' });
    expect(screen.queryByRole('button', { name: 'Без ответственного' })).toBeNull();
  });

  it('поиск: название по части, телефон только целиком', async () => {
    const user = userEvent.setup();
    renderAt('sales', '/sales');
    const search = await screen.findByRole('searchbox', { name: 'Поиск' });
    // Одной проверкой «есть одна и нет другой»: так ждём именно ответа на новый поиск.
    async function only(shown: string, hidden: string) {
      await waitFor(() => {
        expect(screen.getByText(shown)).toBeInTheDocument();
        expect(screen.queryByText(hidden)).toBeNull();
      });
    }
    await user.type(search, 'северн');
    await only('ООО «Северный проект»', 'СтройМонтаж-Север');
    await user.clear(search);
    await user.type(search, '8 911 482-30-17');
    await only('СтройМонтаж-Север', 'ООО «Северный проект»');
    await user.clear(search);
    await user.type(search, '482-30');
    await waitFor(() => {
      expect(screen.getAllByText('Нет сделок')).toHaveLength(8);
    });
  });
});

describe('имитация сервера сделок', () => {
  it('модуль выключен — нет, чужая роль — отказ, почта — только целиком', () => {
    setOperatorLevel('L2');
    expect(() => getDeals({})).toThrow('Сделки ведут менеджеры продаж и руководитель');
    setOperatorLevel('sales');
    expect(getDeals({ query: 'kim@DSK-vostok.example' })).toHaveLength(1);
    expect(getDeals({ query: 'kim@dsk' })).toHaveLength(0);
    resetModules();
    expect(getDeals({})).toBeNull();
  });
});
