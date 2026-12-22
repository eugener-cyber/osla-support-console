import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createMemoryRouter } from 'react-router';

import { App } from '../../app/App';
import {
  closeEscalation,
  openEscalation,
  resetEscalations,
} from '../../app/api/fixtures/escalations';
import { type OperatorLevel, setOperatorLevel } from '../../app/api/fixtures/session';
import { routes } from '../../app/router/routes.config';
import { createStore } from '../../app/store/store';
import { escalationStatus, toMoscowInput } from '../../entities/escalation/model';

const DAY = 24 * 60 * 60 * 1000;

function renderAt(level: OperatorLevel) {
  setOperatorLevel(level);
  render(
    <App
      store={createStore()}
      router={createMemoryRouter(routes, { initialEntries: ['/companies/c1'] })}
    />,
  );
}

beforeEach(() => {
  resetEscalations();
});

afterEach(() => {
  setOperatorLevel('L2');
});

describe('эскалации на L3 (#210)', () => {
  it('аккаунт-менеджер эскалирует, продлевает и закрывает', async () => {
    const user = userEvent.setup();
    renderAt('L2');
    const form = await screen.findByRole('form', { name: 'Эскалировать' });
    await user.selectOptions(
      within(form).getByRole('combobox', { name: 'Инженер' }),
      await within(form).findByRole('option', { name: 'Инженер Пётр' }),
    );
    await user.click(within(form).getByRole('button', { name: 'Эскалировать' }));
    expect(await screen.findByText(/Инженер Пётр — открыта/)).toBeInTheDocument();

    await user.selectOptions(
      within(form).getByRole('combobox', { name: 'Инженер' }),
      within(form).getByRole('option', { name: 'Инженер Пётр' }),
    );
    await user.click(within(form).getByRole('button', { name: 'Эскалировать' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('уже эскалирована');

    await user.click(screen.getByRole('button', { name: 'Продлить' }));
    await user.click(screen.getByRole('button', { name: 'Закрыть' }));
    expect(await screen.findByText(/Инженер Пётр — закрыта/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Продлить' })).toBeNull();
  });

  it('инженер видит только «Закрыть», без формы и продления', async () => {
    setOperatorLevel('lead');
    openEscalation({
      companyId: 'c1',
      engineerId: 'st3',
      dueAt: new Date(Date.now() + DAY).toISOString(),
    });
    renderAt('L3');
    expect(await screen.findByText(/Инженер Пётр — открыта/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Закрыть' })).toBeInTheDocument();
    expect(screen.queryByRole('form', { name: 'Эскалировать' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Продлить' })).toBeNull();
  });
});

describe('эскалации: правила', () => {
  it('статус и поле срока по Москве', () => {
    const base = { id: 'e', companyId: 'c1', engineer: { id: 'x', fullName: 'x' },
      openedBy: { id: 'y', fullName: 'y' }, openedAt: '2026-12-20T09:00:00Z' }; // prettier-ignore
    const now = new Date('2026-12-22T09:00:00Z');
    expect(escalationStatus({ ...base, dueAt: '2026-12-23T09:00:00Z', closedAt: null }, now)).toBe(
      'открыта',
    );
    expect(escalationStatus({ ...base, dueAt: '2026-12-22T09:00:00Z', closedAt: null }, now)).toBe(
      'срок вышел',
    );
    expect(escalationStatus({ ...base, dueAt: '2026-12-23T09:00:00Z', closedAt: 'z' }, now)).toBe(
      'закрыта',
    );
    expect(toMoscowInput(new Date('2026-12-22T21:30:00Z'))).toBe('2026-12-23T00:30');
  });

  it('имитация: срок, инженер, роль', () => {
    setOperatorLevel('L2');
    const soon = new Date(Date.now() + DAY).toISOString();
    expect(() => openEscalation({ companyId: 'c1', engineerId: 'nope', dueAt: soon })).toThrow(
      'L3',
    );
    expect(() =>
      openEscalation({
        companyId: 'c1',
        engineerId: 'st3',
        dueAt: new Date(Date.now() - 1).toISOString(),
      }),
    ).toThrow('позже');
    expect(() =>
      openEscalation({
        companyId: 'c1',
        engineerId: 'st3',
        dueAt: new Date(Date.now() + 31 * DAY).toISOString(),
      }),
    ).toThrow('30 дней');
    setOperatorLevel('lead');
    const other = openEscalation({ companyId: 'c1', engineerId: 'st5', dueAt: soon });
    setOperatorLevel('L3');
    expect(closeEscalation(other.id)).toBeNull(); // чужая инженеру — 404
    setOperatorLevel('auditor');
    expect(() => openEscalation({ companyId: 'c1', engineerId: 'st3', dueAt: soon })).toThrow(
      'руководитель',
    );
  });
});
