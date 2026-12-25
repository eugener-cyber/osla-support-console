import { cleanup, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createMemoryRouter } from 'react-router';

import { App } from '../../app/App';
import * as backend from '../../app/api/fixtures/backend';
import { resetRouting } from '../../app/api/fixtures/routing';
import { type OperatorLevel, setOperatorLevel } from '../../app/api/fixtures/session';
import { routes } from '../../app/router/routes.config';
import { createStore } from '../../app/store/store';

function renderAdmin(level: OperatorLevel) {
  setOperatorLevel(level);
  const router = createMemoryRouter(routes, { initialEntries: ['/admin'] });
  render(<App store={createStore()} router={router} />);
}

async function section() {
  return screen.findByRole('region', { name: 'Очереди обращений' });
}

beforeEach(() => {
  resetRouting();
});

afterEach(() => {
  vi.restoreAllMocks();
  setOperatorLevel('L2');
});

describe('очереди обращений', () => {
  it('руководитель видит правила по умолчанию; сохранить без изменений нельзя', async () => {
    renderAdmin('lead');
    const region = await section();
    expect(await within(region).findByLabelText('Очередь: Технический вопрос')).toHaveValue(
      'technical',
    );
    expect(within(region).getByLabelText('Очередь: Коммерческий вопрос')).toHaveValue('commercial');
    expect(region).toHaveTextContent('в SupDesk их ещё не меняли');
    expect(region).toHaveTextContent('Исполнители уже поступивших не меняются');
    expect(within(region).getByRole('button', { name: 'Сохранить' })).toBeDisabled();
    const options = within(within(region).getByLabelText('Очередь: Консультация')).getAllByRole(
      'option',
    );
    expect(options.map((option) => option.textContent)).toEqual([
      'Аккаунт-менеджер компании',
      'Техническая',
      'Коммерческая',
    ]);
    expect(region).toHaveTextContent('Пока их нет, обращения попадают руководителю');
  });

  it('администратор переносит предложения в техническую очередь', async () => {
    const user = userEvent.setup();
    const change = vi.spyOn(backend, 'changeTicketRouting');
    renderAdmin('admin');
    const region = await section();
    await user.selectOptions(
      await within(region).findByLabelText('Очередь: Предложение по развитию'),
      'technical',
    );
    await user.click(within(region).getByRole('button', { name: 'Сохранить' }));
    expect(await within(region).findByRole('status')).toHaveTextContent('Сохранено.');
    expect(region).toHaveTextContent('Изменил Анна Смирнова');
    expect(change).toHaveBeenCalledWith({
      routes: [
        { type: 'blocking', queue: 'technical' },
        { type: 'technical', queue: 'technical' },
        { type: 'consultation', queue: 'owner' },
        { type: 'commercial', queue: 'commercial' },
        { type: 'proposal', queue: 'technical' },
      ],
    });
    await user.selectOptions(within(region).getByLabelText('Очередь: Консультация'), 'technical');
    expect(within(region).queryByRole('status')).toBeNull();
  });

  it('руководитель возвращает коммерческие вопросы аккаунт-менеджеру (#285)', async () => {
    const user = userEvent.setup();
    renderAdmin('lead');
    const region = await section();
    const field = await within(region).findByLabelText('Очередь: Коммерческий вопрос');
    await user.selectOptions(field, 'owner');
    await user.click(within(region).getByRole('button', { name: 'Сохранить' }));
    expect(await within(region).findByRole('status')).toHaveTextContent('Сохранено.');
    expect(within(region).getByLabelText('Очередь: Коммерческий вопрос')).toHaveValue('owner');
  });

  it('отказ сервера показан текстом', async () => {
    const user = userEvent.setup();
    renderAdmin('lead');
    const region = await section();
    vi.spyOn(backend, 'changeTicketRouting').mockImplementation(() => {
      throw new backend.ForbiddenError('Правила очередей меняют руководитель и администратор');
    });
    await user.selectOptions(
      await within(region).findByLabelText('Очередь: Консультация'),
      'technical',
    );
    await user.click(within(region).getByRole('button', { name: 'Сохранить' }));
    expect(await within(region).findByRole('alert')).toHaveTextContent(
      'Правила очередей меняют руководитель и администратор',
    );
  });

  it('у аудитора раздела нет, у оператора нет всего администрирования', async () => {
    renderAdmin('auditor');
    await screen.findByRole('region', { name: 'Журнал доступа' });
    expect(screen.queryByRole('region', { name: 'Очереди обращений' })).toBeNull();
    cleanup();
    renderAdmin('L2');
    expect(await screen.findByRole('alert')).toHaveTextContent('недоступен');
    expect(screen.queryByRole('region', { name: 'Очереди обращений' })).toBeNull();
  });
});
