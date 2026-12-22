import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createMemoryRouter } from 'react-router';

import { App } from '../../app/App';
import { updateTicket } from '../../app/api/fixtures/backend';
import { createSection } from '../../app/api/fixtures/sections';
import { setOperatorLevel } from '../../app/api/fixtures/session';
import { resetTickets } from '../../app/api/fixtures/tickets';
import { routes } from '../../app/router/routes.config';
import { createStore } from '../../app/store/store';

function renderAt(path: string) {
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  render(<App store={createStore()} router={router} />);
}

afterEach(() => {
  resetTickets();
  setOperatorLevel('L2');
});

describe('«Ждём специалиста» (#225)', () => {
  it('перевод требует заметку, она видна в истории с ФИО', async () => {
    const user = userEvent.setup();
    renderAt('/tickets/t1');
    const status = await screen.findByRole('combobox', { name: 'Статус' });
    await user.selectOptions(status, 'waiting_staff');
    const save = screen.getByRole('button', { name: 'Сохранить' });
    expect(save).toBeDisabled();
    await user.type(screen.getByRole('textbox', { name: 'Кого или чего ждём' }), 'Инженер L3');
    await user.click(save);
    const history = screen.getByRole('region', { name: 'История' });
    expect(
      await within(history).findByText(/Статус: В работе → Ждём специалиста/),
    ).toBeInTheDocument();
    expect(within(history).getByText('Инженер L3')).toBeInTheDocument();
    expect(within(history).getByText(/Оператор Анна/)).toBeInTheDocument();
  });

  it('очередь: быстрый отбор «Ждём специалиста» со счётчиком', async () => {
    updateTicket({ id: 't1', status: 'waiting_staff', waitingNote: 'Инженер' });
    const user = userEvent.setup();
    renderAt('/tickets');
    const view = await screen.findByRole('button', { name: 'Ждём специалиста (1)' });
    await user.click(view);
    expect(
      await screen.findByRole('link', { name: /Не загружается файл на Диск/ }),
    ).toBeInTheDocument();
    expect(screen.getAllByRole('row')).toHaveLength(2);
  });

  it('имитация повторяет правила сервера для заметки', () => {
    expect(() => updateTicket({ id: 't1', status: 'waiting_staff', waitingNote: ' ' })).toThrow(
      'Укажите, кого или чего ждём',
    );
    expect(() => updateTicket({ id: 't1', status: 'waiting_user', waitingNote: 'x' })).toThrow(
      'только для «Ждём специалиста»',
    );
  });

  it('код раздела в имитации — как у сервера: подчёркивание и заглавные можно', () => {
    setOperatorLevel('admin');
    expect(
      createSection({ code: 'Help_Desk', name: 'Справка', position: 0, active: true }).code,
    ).toBe('Help_Desk');
  });
});
