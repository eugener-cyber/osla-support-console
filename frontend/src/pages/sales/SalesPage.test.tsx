import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createMemoryRouter } from 'react-router';

import { App } from '../../app/App';
import { createDeal, getDeals, resetDeals } from '../../app/api/fixtures/deals';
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
    expect(
      await within(screen.getByRole('region', { name: 'Демо / пилот' })).findByText('ДСК «Восток»'),
    ).toBeInTheDocument();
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
    const router = renderAt('sales', '/sales');
    const search = await screen.findByRole('searchbox', { name: 'Поиск' });
    await user.type(search, 'северн');
    await waitFor(() => {
      expect(router.state.location.search).toContain('query=');
    });
    await waitFor(() => {
      expect(screen.queryByText('СтройМонтаж-Север')).toBeNull();
    });
    expect(screen.getByText('ООО «Северный проект»')).toBeInTheDocument();
    await user.clear(search);
    await user.type(search, '8 911 482-30-17');
    expect(await screen.findByText('СтройМонтаж-Север')).toBeInTheDocument();
    await user.clear(search);
    await user.type(search, '482-30');
    await waitFor(() => {
      expect(screen.queryByText('СтройМонтаж-Север')).toBeNull();
    });
  });
});

describe('новая сделка (#193)', () => {
  it('менеджер продаж заводит сделку на себя', async () => {
    const user = userEvent.setup();
    const router = renderAt('sales', '/sales');
    await user.click(await screen.findByRole('link', { name: 'Новая сделка' }));
    await screen.findByRole('heading', { name: 'Новая сделка' });
    expect(screen.queryByRole('combobox', { name: 'Ответственный' })).toBeNull();
    expect(screen.getByText('Для ИП не указывайте ФИО в названии.')).toBeInTheDocument();
    await user.type(screen.getByRole('textbox', { name: 'Название' }), 'ООО «Тест»');
    await user.type(screen.getByRole('textbox', { name: 'ИНН' }), '123');
    expect(screen.getByRole('alert')).toHaveTextContent('ИНН — 10 или 12 цифр.');
    expect(screen.getByRole('button', { name: 'Завести сделку' })).toBeDisabled();
    await user.type(screen.getByRole('textbox', { name: 'ИНН' }), '4567890');
    await user.type(screen.getByRole('textbox', { name: 'Сумма, ₽' }), '1500,5');
    await user.click(screen.getByRole('button', { name: 'Завести сделку' }));
    const column = await screen.findByRole('region', { name: 'Новая заявка' });
    expect(within(column).getByText('ООО «Тест»')).toBeInTheDocument();
    expect(within(column).getByText('1 500,5 ₽')).toBeInTheDocument();
    expect(router.state.location.search).toBe('?view=workspace');
  });

  it('руководитель поручает сделку менеджеру', async () => {
    const user = userEvent.setup();
    renderAt('lead', '/sales/new?pipeline=sales');
    const owner = await screen.findByRole('combobox', { name: 'Ответственный' });
    expect(screen.getByRole('combobox', { name: 'Воронка' })).toHaveValue('sales');
    await within(owner).findByRole('option', { name: 'Мартынов Кирилл' });
    await user.selectOptions(owner, 'sal2');
    await user.type(screen.getByRole('textbox', { name: 'Название' }), 'Холдинг');
    await user.click(screen.getByRole('button', { name: 'Завести сделку' }));
    const column = await screen.findByRole('region', { name: 'Новая возможность' });
    expect(within(column).getByText('Мартынов Кирилл')).toBeInTheDocument();
  });
});

describe('имитация сервера сделок', () => {
  it('модуль выключен — нет, чужая роль — отказ, чужому — только руководитель', () => {
    setOperatorLevel('L2');
    expect(() => getDeals({})).toThrow('Сделки ведут менеджеры продаж и руководитель');
    setOperatorLevel('sales');
    const draft = {
      pipeline: 'sales' as const,
      title: 'Т',
      inn: '',
      contactName: '',
      contactPhone: '',
      contactEmail: '',
      amount: '',
      source: '',
    };
    expect(() => createDeal({ ...draft, ownerId: 'sal2' })).toThrow('руководитель');
    expect(() => createDeal({ ...draft, title: ' ' })).toThrow('Нужно название сделки');
    expect(() => createDeal({ ...draft, inn: '1' })).toThrow('ИНН');
    expect(getDeals({ query: 'kim@DSK-vostok.example' })).toHaveLength(1);
    expect(getDeals({ query: 'kim@dsk' })).toHaveLength(0);
    expect(createDeal(draft)?.amount).toBeNull();
    resetModules();
    expect(getDeals({})).toBeNull();
    expect(createDeal(draft)).toBeNull();
  });
});
