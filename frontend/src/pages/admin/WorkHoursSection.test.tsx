import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createMemoryRouter } from 'react-router';

import { App } from '../../app/App';
import { type OperatorLevel, setOperatorLevel } from '../../app/api/fixtures/session';
import { resetWorkHours } from '../../app/api/fixtures/workHours';
import { routes } from '../../app/router/routes.config';
import { createStore } from '../../app/store/store';

function renderAdmin(level: OperatorLevel) {
  setOperatorLevel(level);
  const router = createMemoryRouter(routes, { initialEntries: ['/admin'] });
  render(<App store={createStore()} router={router} />);
}

async function section() {
  return screen.findByRole('region', { name: 'Рабочие часы службы' });
}

beforeEach(() => {
  resetWorkHours();
});

afterEach(() => {
  setOperatorLevel('L2');
});

describe('рабочие часы службы', () => {
  it('руководитель видит часы из настроек сервера и правило применения', async () => {
    renderAdmin('lead');
    const region = await section();
    expect(await within(region).findByText(/Сейчас: 10:00–19:00/)).toBeInTheDocument();
    expect(region).toHaveTextContent('в SupDesk их ещё не меняли');
    expect(region).toHaveTextContent('Сроки уже поступивших не меняются');
    expect(within(region).getByRole('button', { name: 'Сохранить' })).toBeDisabled();
  });

  it('администратор меняет часы, и видно, кто изменил', async () => {
    const user = userEvent.setup();
    renderAdmin('admin');
    const region = await section();
    fireEvent.change(await within(region).findByLabelText('С'), { target: { value: '09:00' } });
    fireEvent.change(within(region).getByLabelText('До'), { target: { value: '18:00' } });
    await user.click(within(region).getByRole('button', { name: 'Сохранить' }));
    expect(await within(region).findByText(/Сейчас: 09:00–18:00/)).toBeInTheDocument();
    expect(region).toHaveTextContent('Изменил Анна Смирнова');
    expect(within(region).getByRole('status')).toHaveTextContent('Сохранено.');
    fireEvent.change(within(region).getByLabelText('До'), { target: { value: '17:00' } });
    expect(within(region).queryByRole('status')).toBeNull();
  });

  it('отказ показывает правило сервера', async () => {
    const user = userEvent.setup();
    renderAdmin('lead');
    const region = await section();
    fireEvent.change(await within(region).findByLabelText('С'), { target: { value: '19:00' } });
    fireEvent.change(within(region).getByLabelText('До'), { target: { value: '18:00' } });
    await user.click(within(region).getByRole('button', { name: 'Сохранить' }));
    expect(await within(region).findByRole('alert')).toHaveTextContent(
      'Конец рабочего дня должен быть позже начала',
    );
  });

  it('у аудитора раздела нет, у оператора нет всего администрирования', async () => {
    renderAdmin('auditor');
    await screen.findByRole('region', { name: 'Журнал доступа' });
    expect(screen.queryByRole('region', { name: 'Рабочие часы службы' })).toBeNull();
    cleanup();
    renderAdmin('L2');
    expect(await screen.findByRole('alert')).toHaveTextContent('недоступен');
    expect(screen.queryByRole('region', { name: 'Рабочие часы службы' })).toBeNull();
  });
});
