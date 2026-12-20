import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createMemoryRouter } from 'react-router';

import { App } from '../../app/App';
import { setOperatorLevel } from '../../app/api/fixtures/session';
import { resetStaffing } from '../../app/api/fixtures/staffing';
import { routes } from '../../app/router/routes.config';
import { createStore } from '../../app/store/store';

function renderAdmin() {
  const router = createMemoryRouter(routes, { initialEntries: ['/admin'] });
  render(<App store={createStore()} router={router} />);
}

function row(table: HTMLElement, text: string) {
  const found = within(table)
    .getAllByRole('row')
    .find((item) => item.textContent.includes(text));
  if (found === undefined) {
    throw new Error(`нет строки ${text}`);
  }
  return found;
}

beforeEach(() => {
  resetStaffing();
  setOperatorLevel('lead');
});

afterEach(() => {
  setOperatorLevel('L2');
});

describe('администрирование руководителя: закрепления', () => {
  it('показывает компании с АМ и свободные', async () => {
    renderAdmin();
    const section = await screen.findByRole('region', { name: 'Закрепления' });
    const table = await within(section).findByRole('table');
    expect(row(table, 'ООО «Альфа»')).toHaveTextContent('Анна Смирнова');
    expect(row(table, 'ООО «Бета»')).toHaveTextContent('свободна');
  });

  it('закрепляет свободную компанию одним нажатием', async () => {
    const user = userEvent.setup();
    renderAdmin();
    const table = await within(
      await screen.findByRole('region', { name: 'Закрепления' }),
    ).findByRole('table');
    const beta = row(table, 'ООО «Бета»');
    await user.selectOptions(within(beta).getByLabelText('Закрепить за'), 'am3');
    await user.click(within(beta).getByRole('button', { name: 'Закрепить' }));
    expect(await within(beta).findByRole('status')).toHaveTextContent('Передано обращений: 0');
    await waitFor(() => {
      expect(row(table, 'ООО «Бета»')).toHaveTextContent('Вера Ким');
    });
  });

  it('передаёт компанию вторым нажатием и сообщает, сколько обращений перешло', async () => {
    const user = userEvent.setup();
    renderAdmin();
    const table = await within(
      await screen.findByRole('region', { name: 'Закрепления' }),
    ).findByRole('table');
    const alpha = row(table, 'ООО «Альфа»');
    const select = within(alpha).getByLabelText('Передать');
    // Текущего АМ в списке нет: передать самому себе нельзя.
    expect(within(select).queryByRole('option', { name: 'Анна Смирнова' })).toBeNull();
    await user.selectOptions(select, 'am2');
    await user.click(within(alpha).getByRole('button', { name: 'Передать' }));
    const confirm = within(alpha).getByRole('button', {
      name: 'Нажмите ещё раз: открытые обращения перейдут новому',
    });
    await user.click(confirm);
    expect(await within(alpha).findByRole('status')).toHaveTextContent('Передано обращений: 2');
    await waitFor(() => {
      expect(row(table, 'ООО «Альфа»')).toHaveTextContent('Борис Петров');
    });
  });
});

it('администратору раздел руководителя не показывается', async () => {
  setOperatorLevel('admin');
  renderAdmin();
  expect(await screen.findByRole('region', { name: 'Сотрудники' })).toBeVisible();
  expect(screen.queryByRole('region', { name: 'Закрепления' })).toBeNull();
});
