import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createMemoryRouter } from 'react-router';

import { App } from '../../app/App';
import { createDeal, resetDeals } from '../../app/api/fixtures/deals';
import { resetModules, toggleModule } from '../../app/api/fixtures/modules';
import { type OperatorLevel, setOperatorLevel } from '../../app/api/fixtures/session';
import { routes } from '../../app/router/routes.config';
import { createStore } from '../../app/store/store';

function renderAt(level: OperatorLevel, path: string) {
  setOperatorLevel(level);
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  render(<App store={createStore()} router={router} />);
  return router;
}

beforeEach(() => {
  resetModules();
  resetDeals();
  setOperatorLevel('admin');
  toggleModule({ key: 'crm', enabled: true });
});

afterEach(() => {
  setOperatorLevel('L2');
});

describe('карточка сделки (#193)', () => {
  it('открывается с доски, контакт — маской до кнопки', async () => {
    const user = userEvent.setup();
    renderAt('sales', '/sales');
    await user.click(await screen.findByRole('link', { name: 'СтройМонтаж-Север' }));
    expect(
      await screen.findByRole('heading', { name: 'D-101: СтройМонтаж-Север' }),
    ).toBeInTheDocument();
    expect(screen.getByText('Пётр Иванов')).toBeInTheDocument();
    expect(screen.queryByText('+7 911 482-30-17')).toBeNull();
    expect(screen.getByText(/\*\*\* \*\*-17 · p\*\*\*@stroymontazh.example/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Показать контакт' }));
    expect(await screen.findByText('+7 911 482-30-17')).toBeInTheDocument();
    expect(screen.getByText('p.ivanov@stroymontazh.example')).toBeInTheDocument();
  });

  it('неизвестная сделка — «не найдена»', async () => {
    renderAt('lead', '/sales/deals/nope');
    expect(await screen.findByRole('alert')).toHaveTextContent('Сделка не найдена.');
  });
});

describe('имитация сервера: правила сделки', () => {
  it('чужому — только руководитель, маска почты как на сервере', () => {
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
    expect(() => createDeal({ ...draft, title: ' ' })).toThrow('Нужно название');
    expect(createDeal(draft)?.amount).toBeNull();
    expect(createDeal({ ...draft, contactEmail: '@a.example' })?.email).toBe('***@a.example');
    expect(createDeal({ ...draft, contactEmail: 'нет' })?.email).toBe('***');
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
    expect(await screen.findByRole('heading', { name: /ООО «Тест»/ })).toBeInTheDocument();
    expect(screen.getByText('1 500,5 ₽')).toBeInTheDocument();
    expect(router.state.location.pathname).toMatch(/^\/sales\/deals\/d\d+$/);
    expect(screen.getByText('Сделка создана')).toBeInTheDocument();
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
    await screen.findByRole('heading', { name: /Холдинг/ });
    expect(screen.getByText('Мартынов Кирилл')).toBeInTheDocument();
  });
});
