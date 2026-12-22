import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createMemoryRouter } from 'react-router';

import { App } from '../../app/App';
import { setTicketSection } from '../../app/api/fixtures/backend';
import { createSection, getSections, updateSection } from '../../app/api/fixtures/sections';
import { type OperatorLevel, setOperatorLevel } from '../../app/api/fixtures/session';
import { resetTickets } from '../../app/api/fixtures/tickets';
import { routes } from '../../app/router/routes.config';
import { createStore } from '../../app/store/store';
import { eventValue } from '../../entities/ticket/model';

function renderAt(path: string, level: OperatorLevel = 'L2') {
  setOperatorLevel(level);
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  render(<App store={createStore()} router={router} />);
}

afterEach(() => {
  resetTickets();
  setOperatorLevel('L2');
});

describe('раздел продукта у обращения (#224)', () => {
  it('оператор ставит раздел, история показывает смену по-русски', async () => {
    const user = userEvent.setup();
    renderAt('/tickets/t1');
    const select = await screen.findByRole('combobox', { name: 'Раздел продукта' });
    await within(select).findByRole('option', { name: 'Диск' });
    await user.selectOptions(select, 'disk');
    await user.click(screen.getByRole('button', { name: 'Сохранить раздел' }));
    const history = screen.getByRole('region', { name: 'История' });
    expect(await within(history).findByText(/Раздел: — → Диск/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Сохранить раздел' })).toBeDisabled();
  });

  it('скрытый раздел новым не предлагается, у старого обращения остаётся', async () => {
    setOperatorLevel('admin');
    updateSection({ code: 'disk', active: false });
    renderAt('/tickets/t2');
    const select = await screen.findByRole('combobox', { name: 'Раздел продукта' });
    expect(await within(select).findByRole('option', { name: 'Диск (скрыт)' })).toBeInTheDocument();
    expect(() => setTicketSection({ id: 't1', section: 'disk' })).toThrow('скрыт');
  });

  it('очередь отбирает по разделу и без раздела', async () => {
    const user = userEvent.setup();
    renderAt('/tickets', 'lead');
    const filter = await screen.findByRole('combobox', { name: 'Раздел' });
    await within(filter).findByRole('option', { name: 'Диск' });
    await user.selectOptions(filter, 'disk');
    expect(await screen.findByText(/№ \d+ ·/)).toBeInTheDocument();
    expect(screen.getAllByRole('row')).toHaveLength(2);
    await user.selectOptions(filter, 'none');
    await waitFor(() => {
      expect(screen.getAllByRole('row').length).toBeGreaterThan(2);
    });
    expect(screen.queryByRole('link', { name: /Как пригласить субподрядчика/ })).toBeNull();
  });

  it('справочник в имитации: только администратор, код и название уникальны', () => {
    setOperatorLevel('lead');
    expect(() => createSection({ code: 'x', name: 'X', position: 0, active: true })).toThrow(
      'администратор',
    );
    setOperatorLevel('admin');
    expect(() => createSection({ code: 'Плохо', name: 'X', position: 0, active: true })).toThrow(
      'латиница',
    );
    expect(() => createSection({ code: 'disk', name: 'X', position: 0, active: true })).toThrow(
      'кодом',
    );
    expect(() => createSection({ code: 'x', name: 'СОД', position: 0, active: true })).toThrow(
      'названием',
    );
    expect(() => updateSection({ code: 'cde', name: ' ' })).toThrow('Нужно название');
    expect(updateSection({ code: 'missing', active: false })).toBeNull();
    createSection({ code: 'lms', name: 'Обучение', position: 5, active: true });
    expect(getSections()[0]?.code).toBe('lms');
  });

  it('подписи истории: статус, тип, раздел и неизвестный код', () => {
    const sections = [{ code: 'disk', name: 'Диск' }];
    expect(eventValue({ kind: 'status' }, 'resolved', sections)).toBe('Решено');
    expect(eventValue({ kind: 'type' }, 'blocking', sections)).toBe('Блокирующая проблема');
    expect(eventValue({ kind: 'section' }, 'disk', sections)).toBe('Диск');
    expect(eventValue({ kind: 'section' }, 'gone', sections)).toBe('gone');
    expect(eventValue({ kind: 'status' }, 'later', sections)).toBe('later');
    expect(eventValue({ kind: 'status' }, '', sections)).toBe('—');
  });
});
