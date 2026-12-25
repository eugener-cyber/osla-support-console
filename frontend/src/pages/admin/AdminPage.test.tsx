import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createMemoryRouter } from 'react-router';

import { App } from '../../app/App';
import { setOperatorLevel } from '../../app/api/fixtures/session';
import { getStaff, resetStaff } from '../../app/api/fixtures/staff';
import { routes } from '../../app/router/routes.config';
import { createStore } from '../../app/store/store';

function renderAdmin() {
  const router = createMemoryRouter(routes, { initialEntries: ['/admin'] });
  render(<App store={createStore()} router={router} />);
}

async function staffTable() {
  const section = await screen.findByRole('region', { name: 'Сотрудники' });
  return within(section).findByRole('table');
}

function row(table: HTMLElement, name: string) {
  const found = within(table)
    .getAllByRole('row')
    .find((item) => item.textContent.includes(name));
  if (found === undefined) {
    throw new Error(`нет строки ${name}`);
  }
  return found;
}

beforeEach(() => {
  resetStaff();
  setOperatorLevel('admin');
});

afterEach(() => {
  setOperatorLevel('L2');
});

describe('администрирование: сотрудники', () => {
  it('администратор видит сотрудников: действующие сначала, вход и статус', async () => {
    renderAdmin();
    const table = await staffTable();
    const rows = within(table).getAllByRole('row').slice(1);
    expect(rows.map((item) => within(item).getAllByRole('cell')[0]?.textContent)).toEqual([
      'Администратор Ольга',
      'Инженер Пётр',
      'Оператор Анна',
      'Бывший Иван',
    ]);
    expect(row(table, 'Инженер Пётр')).toHaveTextContent('ждёт первого входа');
    expect(row(table, 'Бывший Иван')).toHaveTextContent(/заблокирован \d/);
    // Себя заблокировать нельзя: кнопки нет.
    expect(
      within(row(table, 'Администратор Ольга')).queryByRole('button', { name: 'Заблокировать' }),
    ).not.toBeInTheDocument();
  });

  it('заводит сотрудника; логин без домена не отправляется', async () => {
    const user = userEvent.setup();
    renderAdmin();
    await staffTable();
    const form = screen.getByRole('form', { name: 'Новый сотрудник' });
    await user.type(within(form).getByLabelText('ФИО'), 'Мария Иванова');
    await user.type(within(form).getByLabelText('Логин Яндекс 360'), 'maria');
    expect(within(form).getByRole('button', { name: 'Завести' })).toBeDisabled();
    expect(within(form).getByText(/имя@домен/)).toBeInTheDocument();
    await user.type(within(form).getByLabelText('Логин Яндекс 360'), '@osla.ru');
    await user.selectOptions(within(form).getByLabelText('Роль'), 'lead');
    await user.click(within(form).getByRole('button', { name: 'Завести' }));
    expect(await screen.findByText('Мария Иванова')).toBeInTheDocument();
    expect(row(await staffTable(), 'Мария Иванова')).toHaveTextContent('руководитель');
    expect(within(form).getByLabelText('ФИО')).toHaveValue('');
  });

  it('заводит коммерческого специалиста (#285)', async () => {
    const user = userEvent.setup();
    renderAdmin();
    await staffTable();
    const form = screen.getByRole('form', { name: 'Новый сотрудник' });
    await user.type(within(form).getByLabelText('ФИО'), 'Кира Лебедева');
    await user.type(within(form).getByLabelText('Логин Яндекс 360'), 'kira@osla.ru');
    await user.selectOptions(within(form).getByLabelText('Роль'), 'commercial');
    await user.click(within(form).getByRole('button', { name: 'Завести' }));
    expect(await screen.findByText('Кира Лебедева')).toBeInTheDocument();
    expect(row(await staffTable(), 'Кира Лебедева')).toHaveTextContent('коммерческий специалист');
  });

  it('показывает отказ сервера: логин уже занят', async () => {
    const user = userEvent.setup();
    renderAdmin();
    await staffTable();
    const form = screen.getByRole('form', { name: 'Новый сотрудник' });
    await user.type(within(form).getByLabelText('ФИО'), 'Другая Анна');
    await user.type(within(form).getByLabelText('Логин Яндекс 360'), 'ANNA@other.ru');
    await user.click(within(form).getByRole('button', { name: 'Завести' }));
    expect(await within(form).findByRole('alert')).toHaveTextContent(
      'Сотрудник с таким логином уже есть',
    );
  });

  it('правка: логин закрыт после привязки, отказ сервера при смене роли АМ с клиентами', async () => {
    const user = userEvent.setup();
    renderAdmin();
    const table = await staffTable();
    await user.click(within(row(table, 'Оператор Анна')).getByRole('button', { name: 'Изменить' }));
    const form = screen.getByRole('form', { name: 'Изменить: Оператор Анна' });
    expect(within(form).getByLabelText('Логин')).toBeDisabled();
    await user.selectOptions(within(form).getByLabelText('Роль'), 'lead');
    await user.click(within(form).getByRole('button', { name: 'Сохранить' }));
    expect(await within(form).findByRole('alert')).toHaveTextContent(
      'Сначала руководитель передаёт клиентов сотрудника',
    );
    await user.click(within(form).getByRole('button', { name: 'Отмена' }));
    expect(screen.queryByRole('form', { name: 'Изменить: Оператор Анна' })).not.toBeInTheDocument();
  });

  it('правка до первого входа меняет логин и ФИО; свою роль сменить нельзя', async () => {
    const user = userEvent.setup();
    renderAdmin();
    let table = await staffTable();
    await user.click(within(row(table, 'Инженер Пётр')).getByRole('button', { name: 'Изменить' }));
    const form = screen.getByRole('form', { name: 'Изменить: Инженер Пётр' });
    const login = within(form).getByLabelText('Логин');
    await user.clear(login);
    await user.type(login, 'petr.s@osla.ru');
    await user.clear(within(form).getByLabelText('ФИО'));
    await user.type(within(form).getByLabelText('ФИО'), 'Инженер Пётр С.');
    await user.click(within(form).getByRole('button', { name: 'Сохранить' }));
    table = await staffTable();
    expect(await within(table).findByText('petr.s@osla.ru')).toBeInTheDocument();
    expect(getStaff().find((m) => m.id === 'st3')?.fullName).toBe('Инженер Пётр С.');

    await user.click(
      within(row(table, 'Администратор Ольга')).getByRole('button', { name: 'Изменить' }),
    );
    const own = screen.getByRole('form', { name: 'Изменить: Администратор Ольга' });
    expect(within(own).getByLabelText('Роль')).toBeDisabled();
    expect(within(own).getByText('Свою роль сменить нельзя.')).toBeInTheDocument();
  });

  it('блокирует вторым нажатием и разблокирует', async () => {
    const user = userEvent.setup();
    renderAdmin();
    const table = await staffTable();
    const anna = within(row(table, 'Оператор Анна'));
    await user.click(anna.getByRole('button', { name: 'Заблокировать' }));
    expect(getStaff().find((m) => m.id === 'op1')?.isBlocked).toBe(false);
    await user.click(anna.getByRole('button', { name: 'Нажмите ещё раз, чтобы заблокировать' }));
    // Список перезагружается после блокировки: ждём вторую кнопку, а не первую найденную.
    await waitFor(async () => {
      expect(
        within(await staffTable()).getAllByRole('button', { name: 'Разблокировать' }),
      ).toHaveLength(2);
    });
    await user.click(
      within(row(await staffTable(), 'Бывший Иван')).getByRole('button', {
        name: 'Разблокировать',
      }),
    );
    expect(getStaff().find((m) => m.id === 'st4')?.isBlocked).toBe(false);
  });
});

describe('администрирование: другие роли', () => {
  it('руководитель видит закрепления, а не сотрудников', async () => {
    setOperatorLevel('lead');
    renderAdmin();
    expect(await screen.findByRole('region', { name: 'Закрепления' })).toBeInTheDocument();
    expect(screen.queryByRole('region', { name: 'Сотрудники' })).not.toBeInTheDocument();
  });

  it('аудитор видит журнал доступа без сотрудников', async () => {
    setOperatorLevel('auditor');
    renderAdmin();
    expect(await screen.findByRole('region', { name: 'Журнал доступа' })).toBeInTheDocument();
    expect(screen.queryByRole('region', { name: 'Сотрудники' })).not.toBeInTheDocument();
  });
});
