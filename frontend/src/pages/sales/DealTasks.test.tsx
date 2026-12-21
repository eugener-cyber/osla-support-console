import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createMemoryRouter } from 'react-router';

import { App } from '../../app/App';
import { addDealTask, resetDeals, setDealTaskDone } from '../../app/api/fixtures/deals';
import { resetModules, toggleModule } from '../../app/api/fixtures/modules';
import { type OperatorLevel, setOperatorLevel } from '../../app/api/fixtures/session';
import { routes } from '../../app/router/routes.config';
import { createStore } from '../../app/store/store';
import { dueMark, moscowToday } from '../../entities/deal/model';

function renderAt(level: OperatorLevel, path: string) {
  setOperatorLevel(level);
  render(
    <App store={createStore()} router={createMemoryRouter(routes, { initialEntries: [path] })} />,
  );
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

describe('задачи по сделке (#193)', () => {
  it('добавить задачу и отметить выполненной', async () => {
    const user = userEvent.setup();
    renderAt('sales', '/sales/deals/d1');
    expect(await screen.findByRole('heading', { name: 'Задачи (1)' })).toBeInTheDocument();
    const form = screen.getByRole('form', { name: 'Новая задача' });
    await user.type(within(form).getByRole('textbox', { name: 'Задача' }), 'Выставить счёт');
    await user.click(within(form).getByRole('button', { name: 'Добавить' }));
    expect(await screen.findByRole('heading', { name: 'Задачи (2)' })).toBeInTheDocument();
    expect(screen.getByText('Поставлена задача')).toBeInTheDocument();
    const history = screen.getByRole('heading', { name: 'История' }).nextElementSibling;
    expect(history).not.toHaveTextContent('Выставить счёт');
    await user.click(screen.getByRole('checkbox', { name: 'Выставить счёт' }));
    expect(await screen.findByRole('heading', { name: 'Задачи (1)' })).toBeInTheDocument();
    expect(screen.getByText('Задача выполнена')).toBeInTheDocument();
  });

  it('у закрытой сделки задачи только для чтения', async () => {
    renderAt('sales', '/sales/deals/d3');
    await screen.findByRole('heading', { name: 'Задачи (0)' });
    expect(await screen.findByText('Задач нет.')).toBeInTheDocument();
    expect(screen.queryByRole('form', { name: 'Новая задача' })).toBeNull();
  });

  it('«Мои задачи» — только по моим открытым сделкам, по сроку', async () => {
    const user = userEvent.setup();
    renderAt('sales', '/sales');
    await user.click(await screen.findByRole('link', { name: 'Мои задачи' }));
    const table = await screen.findByRole('table');
    const rows = within(table).getAllByRole('row').slice(1);
    expect(rows.map((row) => within(row).getAllByRole('cell')[0]?.textContent)).toEqual([
      'Первый звонок',
      'Созвон: какой тариф нужен',
    ]);
    expect(table).toHaveTextContent('D-102: ООО «Северный проект»');
    expect(table).not.toHaveTextContent('Демо для отдела ПТО');
  });
});

describe('задачи: правила', () => {
  it('отметки срока по Москве', () => {
    expect(moscowToday(new Date('2026-12-15T21:30:00Z'))).toBe('2026-12-16');
    const open = { doneAt: null };
    expect(dueMark({ ...open, dueDate: '2026-12-15' }, '2026-12-16')).toBe('просрочена');
    expect(dueMark({ ...open, dueDate: '2026-12-16' }, '2026-12-16')).toBe('сегодня');
    expect(dueMark({ ...open, dueDate: '2026-12-17' }, '2026-12-16')).toBeNull();
    expect(dueMark({ doneAt: 'x', dueDate: '2026-12-15' }, '2026-12-16')).toBeNull();
  });

  it('имитация: текст, срок, закрытая сделка, повтор отметки', () => {
    setOperatorLevel('sales');
    expect(() => addDealTask({ id: 'd1', text: ' ', dueDate: '2099-01-01' })).toThrow('Текст');
    // Длина — после обрезки пробелов, как на сервере.
    expect(
      addDealTask({ id: 'd1', text: ` ${'x'.repeat(500)} `, dueDate: '2099-01-01' }),
    ).not.toBeNull();
    expect(() => addDealTask({ id: 'd1', text: 'Т', dueDate: '2000-01-01' })).toThrow('прошлом');
    expect(() => addDealTask({ id: 'd3', text: 'Т', dueDate: '2099-01-01' })).toThrow('закрыта');
    expect(addDealTask({ id: 'nope', text: 'Т', dueDate: '2099-01-01' })).toBeNull();
    expect(setDealTaskDone({ taskId: 't1', done: false })?.doneAt).toBeNull();
    expect(setDealTaskDone({ taskId: 'nope', done: true })).toBeNull();
  });
});
