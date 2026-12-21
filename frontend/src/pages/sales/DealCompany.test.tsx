import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createMemoryRouter } from 'react-router';

import { App } from '../../app/App';
import { linkDealCompany, resetDeals } from '../../app/api/fixtures/deals';
import { resetModules, toggleModule } from '../../app/api/fixtures/modules';
import { type OperatorLevel, setOperatorLevel } from '../../app/api/fixtures/session';
import { routes } from '../../app/router/routes.config';
import { createStore } from '../../app/store/store';

function renderAt(level: OperatorLevel, path: string) {
  setOperatorLevel(level);
  render(
    <App store={createStore()} router={createMemoryRouter(routes, { initialEntries: [path] })} />,
  );
}

function block() {
  return screen.findByRole('region', { name: 'Компания в продукте' });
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

describe('компания в карточке сделки (#193)', () => {
  it('поиск по ИНН только по кнопке, связь и сводка, снятие связи', async () => {
    const user = userEvent.setup();
    renderAt('sales', '/sales/deals/d2');
    const region = await block();
    expect(within(region).queryByText(/Найдена/)).toBeNull();
    await user.click(within(region).getByRole('button', { name: 'Найти компанию по ИНН' }));
    expect(await within(region).findByText('ПромФасад')).toBeInTheDocument();
    await user.click(within(region).getByRole('button', { name: 'Связать' }));
    expect(await within(region).findByText('Приглашения отправлены')).toBeInTheDocument();
    expect(region).toHaveTextContent('ещё не активирована');
    expect(region).toHaveTextContent('В норме');
    expect(region).toHaveTextContent('Оператор Анна');
    expect(screen.getByText('Связана с компанией')).toBeInTheDocument();
    await user.click(within(region).getByRole('button', { name: 'Снять связь' }));
    expect(
      await within(region).findByRole('button', { name: 'Найти компанию по ИНН' }),
    ).toBeInTheDocument();
    expect(screen.getByText('Связь с компанией снята')).toBeInTheDocument();
  });

  it('нет компании с таким ИНН', async () => {
    const user = userEvent.setup();
    renderAt('sales', '/sales/deals/d4');
    const region = await block();
    await user.click(within(region).getByRole('button', { name: 'Найти компанию по ИНН' }));
    expect(
      await within(region).findByText('Компании с ИНН 1001223344 среди клиентов нет.'),
    ).toBeInTheDocument();
  });

  it('смена ИНН сделки снимает связь', async () => {
    const user = userEvent.setup();
    renderAt('lead', '/sales/deals/d1');
    expect(await within(await block()).findByText('Первая ценность')).toBeInTheDocument();
    const form = screen.getByRole('form', { name: 'Правка' });
    const inn = within(form).getByRole('textbox', { name: 'ИНН' });
    await user.clear(inn);
    await user.type(inn, '7700000000');
    await user.click(within(form).getByRole('button', { name: 'Сохранить' }));
    expect(await screen.findByText('Связь с компанией снята')).toBeInTheDocument();
    expect(
      within(await block()).getByRole('button', { name: 'Найти компанию по ИНН' }),
    ).toBeInTheDocument();
  });

  it('у закрытой сделки без связи блока нет', async () => {
    renderAt('sales', '/sales/deals/d3');
    await screen.findByText('Сделка закрыта, действий нет.');
    expect(screen.queryByRole('region', { name: 'Компания в продукте' })).toBeNull();
  });

  it('имитация: связать можно только компанию с ИНН сделки', () => {
    setOperatorLevel('sales');
    expect(() => linkDealCompany({ id: 'd2', companyId: 'c1' })).toThrow('Нет компании');
    expect(linkDealCompany({ id: 'd1', companyId: 'c1' })?.events).toHaveLength(0);
    expect(linkDealCompany({ id: 'nope', companyId: null })).toBeNull();
  });
});
