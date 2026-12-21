import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createMemoryRouter } from 'react-router';

import { App } from '../../app/App';
import { getDealAnalytics, resetDeals } from '../../app/api/fixtures/deals';
import { resetModules, toggleModule } from '../../app/api/fixtures/modules';
import { setOperatorLevel } from '../../app/api/fixtures/session';
import { routes } from '../../app/router/routes.config';
import { createStore } from '../../app/store/store';
import { metric } from '../../entities/deal/model';

beforeEach(() => {
  resetModules();
  resetDeals();
  setOperatorLevel('admin');
  toggleModule({ key: 'crm', enabled: true });
});

afterEach(() => {
  setOperatorLevel('L2');
});

describe('аналитика продаж (#193)', () => {
  it('с доски — итог, стадии и менеджеры; воронка и период в адресе', async () => {
    const user = userEvent.setup();
    setOperatorLevel('lead');
    const router = createMemoryRouter(routes, { initialEntries: ['/sales'] });
    render(<App store={createStore()} router={router} />);
    await user.click(await screen.findByRole('link', { name: 'Аналитика' }));
    expect(await screen.findByRole('heading', { name: 'Аналитика продаж' })).toBeInTheDocument();
    const stages = await screen.findByRole('table', { name: 'Стадии' });
    expect(within(stages).getByText('Новая заявка')).toBeInTheDocument();
    expect(screen.getByRole('table', { name: 'Менеджеры' })).toBeInTheDocument();
    expect(screen.getByText('Конверсия в оплату')).toBeInTheDocument();
    expect(screen.getByText(/могут не убывать/)).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Управляемые продажи' }));
    expect(await screen.findByText('Новая возможность')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Неделя' }));
    expect(router.state.location.search).toBe('?pipeline=sales&period=week');
    expect(await screen.findByText(/с 14\.12\.2026 по 20\.12\.2026/)).toBeInTheDocument();
  });

  it('пустая выборка — «—», а не ноль', () => {
    expect(metric(null, ' %')).toBe('—');
    expect(metric(12.5, ' %')).toBe('12,5 %');
    expect(metric(0)).toBe('0');
  });

  it('имитация: вошедших в стадию не меньше, чем открытых в ней', () => {
    const result = getDealAnalytics({ pipeline: 'sales', period: 'quarter' });
    expect(result.stages.every((row) => row.entered >= row.open)).toBe(true);
    expect(result.period).toEqual({ start: '2026-10-01', end: '2026-12-31' });
  });
});
