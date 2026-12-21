import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createMemoryRouter } from 'react-router';

import { App } from '../../app/App';
import { ConflictError } from '../../app/api/fixtures/errors';
import { createDeal, moveDeal, reassignDeal, resetDeals } from '../../app/api/fixtures/deals';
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

function actions() {
  return screen.findByRole('region', { name: 'Действия' });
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

  it('стадии только вперёд и «выиграно», переход в истории', async () => {
    const user = userEvent.setup();
    renderAt('sales', '/sales/deals/d1');
    const select = await within(await actions()).findByRole('combobox', {
      name: 'Перевести на стадию',
    });
    const options = within(select)
      .getAllByRole('option')
      .map((option) => option.textContent);
    expect(options).toEqual(['— выберите —', 'Активирована', 'Выбор тарифа / счёт', 'Оплачено']);
    await user.selectOptions(select, 'purchase');
    await user.click(within(await actions()).getByRole('button', { name: 'Перевести' }));
    expect(await screen.findByText('Подключение → Выбор тарифа / счёт')).toBeInTheDocument();
    expect(screen.getByText(/Workspace · Выбор тарифа \/ счёт/)).toBeInTheDocument();
  });

  it('отказ: причина и пояснение, потом только чтение', async () => {
    const user = userEvent.setup();
    renderAt('sales', '/sales/deals/d2');
    const form = await screen.findByRole('form', { name: 'Отказ' });
    const close = within(form).getByRole('button', { name: 'Закрыть сделку' });
    await user.selectOptions(within(form).getByRole('combobox', { name: 'Причина' }), 'timing');
    expect(close).toBeDisabled();
    await user.type(within(form).getByRole('textbox', { name: 'Пояснение' }), 'Вернутся весной');
    await user.click(close);
    expect(await screen.findByText('Сделка закрыта, действий нет.')).toBeInTheDocument();
    expect(screen.getByText('Сроки. Вернутся весной')).toBeInTheDocument();
    expect(screen.getByText('Закрыта отказом: Сроки')).toBeInTheDocument();
  });

  it('правка пишет в историю только имена полей', async () => {
    const user = userEvent.setup();
    renderAt('sales', '/sales/deals/d1');
    const form = await screen.findByRole('form', { name: 'Правка' });
    const amount = within(form).getByRole('textbox', { name: 'Сумма, ₽' });
    await user.clear(amount);
    await user.type(amount, '24998');
    await user.click(within(form).getByRole('button', { name: 'Сохранить' }));
    expect(await screen.findByText('Изменены поля: сумма')).toBeInTheDocument();
    expect(screen.getByText('24 998 ₽')).toBeInTheDocument();
  });

  it('менеджер передаёт свою сделку, а чужую может только взять себе', async () => {
    const user = userEvent.setup();
    renderAt('sales', '/sales/deals/d5');
    const select = await within(await actions()).findByRole('combobox', { name: 'Передать' });
    await within(select).findByRole('option', { name: 'Себе' });
    expect(within(select).getAllByRole('option')).toHaveLength(2);
    await user.selectOptions(select, 'sal1');
    await user.click(within(await actions()).getByRole('button', { name: 'Передать' }));
    expect(await screen.findByText('Сменился ответственный')).toBeInTheDocument();
    const again = within(await actions()).getByRole('combobox', { name: 'Передать' });
    expect(
      within(again)
        .getAllByRole('option')
        .map((option) => option.textContent),
    ).toEqual(['— кому —', 'Мартынов Кирилл', 'Оператор Анна']);
  });

  it('неизвестная сделка — «не найдена»', async () => {
    renderAt('lead', '/sales/deals/nope');
    expect(await screen.findByRole('alert')).toHaveTextContent('Сделка не найдена.');
  });
});

describe('имитация сервера: правила сделки', () => {
  it('назад нельзя, отказ не стадией, чужую — только руководитель', () => {
    setOperatorLevel('sales');
    expect(() => moveDeal({ id: 'd1', stage: 'new' })).toThrow('Назад');
    expect(() => moveDeal({ id: 'd1', stage: 'lost' })).toThrow('причиной');
    expect(() => moveDeal({ id: 'd1', stage: 'demo' })).toThrow('Нет такой');
    expect(() => reassignDeal({ id: 'd5', ownerId: 'op1' })).toThrow('руководитель');
    expect(() => reassignDeal({ id: 'd1', ownerId: 'gone' })).toThrow('действующий');
    expect(() => moveDeal({ id: 'd3', stage: 'won' })).toThrow(ConflictError);
    expect(moveDeal({ id: 'nope', stage: 'won' })).toBeNull();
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
