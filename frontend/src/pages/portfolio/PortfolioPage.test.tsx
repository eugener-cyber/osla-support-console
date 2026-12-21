import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createMemoryRouter } from 'react-router';

import { App } from '../../app/App';
import { routes } from '../../app/router/routes.config';
import { createStore } from '../../app/store/store';
import { needsAttention } from '../../entities/company/model';

function renderPortfolio() {
  const router = createMemoryRouter(routes, { initialEntries: ['/portfolio'] });
  render(<App store={createStore()} router={router} />);
  return router;
}

function companyNames(): string[] {
  return within(screen.getByRole('table', { name: 'Компании' }))
    .getAllByRole('link')
    .map((link) => link.textContent);
}

async function expectCompanies(names: string[]) {
  await waitFor(() => {
    expect(companyNames()).toEqual(names);
  });
}

describe('портфель оператора', () => {
  it('показывает компании в порядке срочности с сервера', async () => {
    renderPortfolio();
    await expectCompanies([
      'СтройМонтаж-Север',
      'Монолит-Инвест',
      'ГеоПроект Урал',
      'ТеплоСетьСтрой',
      'ПромФасад',
      'Северный Терминал',
      'Балтийская инженерная компания',
      'Новая Линия',
    ]);
  });

  it('компания без данных помечена «Нет данных», а не «В норме»', async () => {
    renderPortfolio();
    const row = (await screen.findByRole('link', { name: 'Новая Линия' })).closest('tr');
    expect(row).not.toBeNull();
    expect(within(row as HTMLElement).getByText('Нет данных')).toBeInTheDocument();
  });

  it('фильтрует по сигналу и этапу', async () => {
    renderPortfolio();
    await userEvent.selectOptions(await screen.findByLabelText('Сигнал'), 'Застрял');
    await expectCompanies(['ГеоПроект Урал', 'ТеплоСетьСтрой']);
    await userEvent.selectOptions(screen.getByLabelText('Этап'), 'Пространство готово');
    await expectCompanies(['ТеплоСетьСтрой']);
    await userEvent.selectOptions(screen.getByLabelText('Этап'), 'Все');
    await userEvent.selectOptions(screen.getByLabelText('Сигнал'), 'Все');
    await waitFor(() => {
      expect(companyNames()).toHaveLength(8);
    });
  });

  it('ищет по названию и по ИНН с пробелами', async () => {
    renderPortfolio();
    const search = await screen.findByLabelText('Поиск');
    await userEvent.type(search, 'монолит');
    await expectCompanies(['Монолит-Инвест']);
    await userEvent.clear(search);
    await userEvent.type(search, '6670 112');
    await expectCompanies(['ГеоПроект Урал']);
    await userEvent.clear(search);
    await userEvent.type(search, 'zzz');
    expect(await screen.findByText('Ничего не найдено.')).toBeInTheDocument();
  });

  it('ведёт в карточку компании', async () => {
    const router = renderPortfolio();
    await userEvent.click(await screen.findByRole('link', { name: 'ГеоПроект Урал' }));
    expect(router.state.location.pathname).toBe('/companies/c2');
  });
});

describe('портфель: сбой', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('сервер недоступен — сообщение', async () => {
    const backend = await import('../../app/api/fixtures/backend');
    vi.spyOn(backend, 'getPortfolio').mockImplementation(() => {
      throw new Error('нет связи');
    });
    renderPortfolio();
    expect(await screen.findByRole('alert')).toHaveTextContent('Не удалось загрузить портфель.');
  });
});

describe('быстрые отборы портфеля (#180)', () => {
  it('«Требуют внимания» и «На замещении» со счётчиками', async () => {
    renderPortfolio();
    await screen.findByRole('table', { name: 'Компании' });
    expect(screen.getByRole('button', { name: 'Все (8)' })).toHaveAttribute('aria-pressed', 'true');
    await userEvent.click(screen.getByRole('button', { name: 'Требуют внимания (5)' }));
    expect(new Set(companyNames())).toEqual(
      new Set([
        'СтройМонтаж-Север',
        'Монолит-Инвест',
        'ГеоПроект Урал',
        'ТеплоСетьСтрой',
        'ПромФасад',
      ]),
    );
    expect(companyNames()).not.toContain('Балтийская инженерная компания');
    expect(companyNames()).not.toContain('Новая Линия');
    await userEvent.click(screen.getByRole('button', { name: 'На замещении (1)' }));
    expect(companyNames()).toEqual(['ТеплоСетьСтрой']);
    await userEvent.click(screen.getByRole('button', { name: 'Все (8)' }));
    expect(companyNames()).toHaveLength(8);
  });

  it('счётчики учитывают серверные фильтры', async () => {
    renderPortfolio();
    await screen.findByRole('table', { name: 'Компании' });
    await userEvent.selectOptions(screen.getByLabelText('Сигнал'), 'ok');
    expect(await screen.findByRole('button', { name: 'Требуют внимания (1)' })).toBeInTheDocument();
  });
});

describe('признак «требует внимания»', () => {
  it.each([
    [{ signal: 'ok' as const, hasBlockingTicket: false }, false],
    [{ signal: null, hasBlockingTicket: false }, false],
    [{ signal: 'stuck' as const, hasBlockingTicket: false }, true],
    [{ signal: 'ok' as const, hasBlockingTicket: true }, true],
  ])('%o → %s', (row, expected) => {
    expect(needsAttention(row)).toBe(expected);
  });
});
