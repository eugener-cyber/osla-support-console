import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createMemoryRouter } from 'react-router';

import { App } from '../../app/App';
import { setOperatorLevel } from '../../app/api/fixtures/session';
import { createSubstitution, resetStaffing } from '../../app/api/fixtures/staffing';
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

/** Поле datetime-local по Москве через N дней от сейчас. */
function moscowIn(days: number): string {
  const shifted = new Date(Date.now() + days * 86_400_000 + 3 * 3_600_000);
  return shifted.toISOString().slice(0, 16);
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
    expect(await within(beta).findByRole('status')).toHaveTextContent('Закреплено');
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
    expect(await within(alpha).findByRole('status')).toHaveTextContent('Обращений перешло: 2');
    await waitFor(() => {
      expect(row(table, 'ООО «Альфа»')).toHaveTextContent('Борис Петров');
    });
  });
});

describe('администрирование руководителя: замещения', () => {
  async function openTab() {
    const user = userEvent.setup();
    renderAdmin();
    await user.click(await screen.findByRole('button', { name: 'Замещения' }));
    const section = screen.getByRole('region', { name: 'Замещения' });
    const form = within(section).getByRole('form', { name: 'Новое замещение' });
    return { user, section, form };
  }

  async function fill(
    user: ReturnType<typeof userEvent.setup>,
    form: HTMLElement,
    [absent, substitute, from, to]: [string, string, number, number],
  ) {
    await waitFor(() => {
      expect(within(form).getAllByRole('option', { name: 'Анна Смирнова' })).toHaveLength(2);
    });
    await user.selectOptions(within(form).getByLabelText('Отсутствует'), absent);
    await user.selectOptions(within(form).getByLabelText('Замещает'), substitute);
    await user.type(within(form).getByLabelText('С (МСК)'), moscowIn(from));
    await user.type(within(form).getByLabelText('По (МСК)'), moscowIn(to));
    await user.click(within(form).getByRole('button', { name: 'Назначить' }));
  }

  it('назначает будущее замещение и отменяет его вторым нажатием', async () => {
    const { user, section, form } = await openTab();
    expect(await within(section).findByText('Идущих и будущих замещений нет.')).toBeVisible();
    await fill(user, form, ['am1', 'am2', 1, 3]);
    const table = await within(section).findByRole('table');
    expect(row(table, 'Анна Смирнова')).toHaveTextContent('Борис Петров');

    await user.click(within(table).getByRole('button', { name: 'Отменить' }));
    await user.click(within(table).getByRole('button', { name: 'Нажмите ещё раз: отменить' }));
    expect(await within(section).findByText('Идущих и будущих замещений нет.')).toBeVisible();
  });

  it('показывает отказ сервера: отсутствующий сам замещает другого', async () => {
    const { user, section, form } = await openTab();
    await fill(user, form, ['am1', 'am2', 1, 3]);
    await within(section).findByRole('table');
    await fill(user, form, ['am2', 'am3', 2, 4]);
    expect(await within(form).findByRole('alert')).toHaveTextContent('сам замещает другого');
  });

  it('замещение инженеров: другая роль — другие списки, выбор сброшен (#285)', async () => {
    const { user, section, form } = await openTab();
    const roles = within(form).getByRole('radiogroup', { name: 'Кого замещаем' });
    expect(within(roles).getByLabelText('Аккаунт-менеджера')).toBeChecked();
    await waitFor(() => {
      expect(within(form).getAllByRole('option', { name: 'Анна Смирнова' })).toHaveLength(2);
    });
    expect(within(form).queryByRole('option', { name: 'Инженер Пётр' })).toBeNull();
    await user.selectOptions(within(form).getByLabelText('Отсутствует'), 'am1');

    await user.click(within(roles).getByLabelText('Инженера'));
    await waitFor(() => {
      expect(within(form).getAllByRole('option', { name: 'Инженер Пётр' })).toHaveLength(2);
    });
    expect(within(form).queryByRole('option', { name: 'Анна Смирнова' })).toBeNull();
    expect(within(form).getByLabelText('Отсутствует')).toHaveValue('');
    expect(within(form).getByRole('button', { name: 'Назначить' })).toBeDisabled();

    await user.selectOptions(within(form).getByLabelText('Отсутствует'), 'st3');
    await user.selectOptions(within(form).getByLabelText('Замещает'), 'st5');
    await user.type(within(form).getByLabelText('С (МСК)'), moscowIn(1));
    await user.type(within(form).getByLabelText('По (МСК)'), moscowIn(3));
    await user.click(within(form).getByRole('button', { name: 'Назначить' }));
    const table = await within(section).findByRole('table');
    expect(row(table, 'Инженер Пётр')).toHaveTextContent('Инженер Ольга');
  });

  it('замещение коммерческих специалистов: свой список (#285)', async () => {
    const { user, section, form } = await openTab();
    await user.click(within(form).getByLabelText('Коммерческого специалиста'));
    await waitFor(() => {
      expect(within(form).getAllByRole('option', { name: 'Кира Лебедева' })).toHaveLength(2);
    });
    expect(within(form).queryByRole('option', { name: 'Анна Смирнова' })).toBeNull();
    await user.selectOptions(within(form).getByLabelText('Отсутствует'), 'cs1');
    await user.selectOptions(within(form).getByLabelText('Замещает'), 'cs2');
    await user.type(within(form).getByLabelText('С (МСК)'), moscowIn(1));
    await user.type(within(form).getByLabelText('По (МСК)'), moscowIn(3));
    await user.click(within(form).getByRole('button', { name: 'Назначить' }));
    const table = await within(section).findByRole('table');
    expect(row(table, 'Кира Лебедева')).toHaveTextContent('Марк Юдин');
  });

  it('имитация, как сервер, отказывает паре разных ролей (#285)', () => {
    const start = new Date(Date.now() + 86_400_000).toISOString();
    const end = new Date(Date.now() + 3 * 86_400_000).toISOString();
    expect(() =>
      createSubstitution({ absent: 'am1', substitute: 'st3', startsAt: start, endsAt: end }),
    ).toThrow('Замещающий должен быть той же роли');
    expect(() =>
      createSubstitution({ absent: 'cs1', substitute: 'st3', startsAt: start, endsAt: end }),
    ).toThrow('Замещающий должен быть той же роли');
    expect(() =>
      createSubstitution({ absent: 'nobody', substitute: 'st3', startsAt: start, endsAt: end }),
    ).toThrow('Нужен действующий сотрудник');
  });
});

it('администратору раздел руководителя не показывается', async () => {
  setOperatorLevel('admin');
  renderAdmin();
  expect(await screen.findByRole('region', { name: 'Сотрудники' })).toBeVisible();
  expect(screen.queryByRole('region', { name: 'Закрепления' })).toBeNull();
});
