import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createMemoryRouter } from 'react-router';

import { App } from '../../app/App';
import { resetAudit } from '../../app/api/fixtures/audit';
import { setOperatorLevel } from '../../app/api/fixtures/session';
import { routes } from '../../app/router/routes.config';
import { createStore } from '../../app/store/store';

function renderAdmin() {
  const router = createMemoryRouter(routes, { initialEntries: ['/admin'] });
  render(<App store={createStore()} router={router} />);
}

async function section() {
  return screen.findByRole('region', { name: 'Журнал доступа' });
}

/** Номера записей в таблице сверху вниз. */
async function seqs(region: HTMLElement): Promise<string[]> {
  const table = await within(region).findByRole('table');
  return within(table)
    .getAllByRole('row')
    .slice(1)
    .map((row) => within(row).getAllByRole('cell')[0]?.textContent ?? '');
}

beforeEach(() => {
  resetAudit();
  setOperatorLevel('auditor');
});

afterEach(() => {
  setOperatorLevel('L2');
});

describe('журнал доступа аудитора', () => {
  it('новые сверху, с подписями и без названий компаний', async () => {
    renderAdmin();
    const region = await section();
    expect(await seqs(region)).toEqual(['5', '4', '3', '2', '1']);
    const table = within(region).getByRole('table');
    expect(table).toHaveTextContent('Система');
    expect(table).toHaveTextContent('Просмотр данных компании');
    expect(within(region).getByText('Записей: 5')).toBeVisible();
  });

  it('сужает по сотруднику и компании нажатием в строке и сбрасывает фильтр', async () => {
    const user = userEvent.setup();
    renderAdmin();
    const region = await section();
    await seqs(region);
    const [anna] = within(region).getAllByRole('button', { name: 'Анна Смирнова' });
    if (anna === undefined) throw new Error('нет кнопки сотрудника');
    await user.click(anna);
    await waitFor(async () => {
      expect(await seqs(region)).toEqual(['2', '1']);
    });
    await user.click(within(region).getByRole('button', { name: 'Сотрудник: Анна Смирнова ✕' }));
    await waitFor(async () => {
      expect(await seqs(region)).toHaveLength(5);
    });
    const [company] = within(region).getAllByRole('button', { name: '5b1c2d3e' });
    if (company === undefined) throw new Error('нет кнопки компании');
    await user.click(company);
    await waitFor(async () => {
      expect(await seqs(region)).toEqual(['4', '2']);
    });
    await user.click(within(region).getByRole('button', { name: 'Компания: 5b1c2d3e ✕' }));
    await user.click(await within(region).findByRole('button', { name: 'Система' }));
    await waitFor(async () => {
      expect(await seqs(region)).toEqual(['3']);
    });
  });

  it('фильтрует по действию и периоду по Москве; CSV — только за полный период', async () => {
    const user = userEvent.setup();
    renderAdmin();
    const region = await section();
    await seqs(region);
    await user.selectOptions(within(region).getByLabelText('Действие'), 'company_viewed');
    await waitFor(async () => {
      expect(await seqs(region)).toEqual(['4', '2']);
    });
    await user.selectOptions(within(region).getByLabelText('Действие'), '');
    // 06:30 МСК = 03:30Z: остаются записи с 04:00Z
    fireEvent.change(within(region).getByLabelText('С (МСК)'), {
      target: { value: '2026-12-20T06:30' },
    });
    await user.click(within(region).getByRole('button', { name: 'Показать' }));
    await waitFor(async () => {
      expect(await seqs(region)).toEqual(['5', '4']);
    });
    expect(within(region).queryByRole('link', { name: 'Выгрузить CSV' })).toBeNull();
    expect(region).toHaveTextContent('Для выгрузки CSV задайте период не длиннее 366 дней.');
    fireEvent.change(within(region).getByLabelText('По (МСК)'), {
      target: { value: '2026-12-21T06:30' },
    });
    await user.click(within(region).getByRole('button', { name: 'Показать' }));
    expect(await within(region).findByRole('link', { name: 'Выгрузить CSV' })).toHaveAttribute(
      'href',
      '/api/v1/audit/entries/?output=csv&from=2026-12-20T03%3A30%3A00.000Z&to=2026-12-21T03%3A30%3A00.000Z',
    );
  });

  it('проверяет цепочку по кнопке', async () => {
    const user = userEvent.setup();
    renderAdmin();
    const region = await section();
    await user.click(within(region).getByRole('button', { name: 'Проверить цепочку' }));
    expect(await within(region).findByRole('status')).toHaveTextContent('Цепочка цела: записей 5');
  });
});

describe('ссылка CSV', () => {
  it('только за период с обоими концами, не длиннее 366 дней', async () => {
    const { csvLink } = await import('./AuditSection');
    const from = '2025-01-01T00:00:00.000Z';
    expect(csvLink(undefined, from)).toBeNull();
    expect(csvLink(from, undefined)).toBeNull();
    expect(csvLink(from, '2026-01-02T00:00:00.000Z')).toContain('output=csv');
    expect(csvLink(from, '2026-01-02T00:00:01.000Z')).toBeNull();
    expect(csvLink(from, from)).toBeNull();
  });
});
