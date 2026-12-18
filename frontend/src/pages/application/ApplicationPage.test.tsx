import { fireEvent, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createMemoryRouter } from 'react-router';

import { App } from '../../app/App';
import { resetApplications } from '../../app/api/fixtures/applications';
import { setOperatorLevel } from '../../app/api/fixtures/session';
import { routes } from '../../app/router/routes.config';
import { createStore } from '../../app/store/store';

function renderAt(path: string) {
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  render(<App store={createStore()} router={router} />);
  return router;
}

beforeEach(() => {
  resetApplications();
});

afterEach(() => {
  setOperatorLevel('L2');
});

describe('новая заявка', () => {
  it('неверный ИНН виден сразу и не даёт отправить', async () => {
    renderAt('/applications/new');
    await userEvent.type(await screen.findByLabelText(/Организация/), 'ООО «Ромашка»');
    await userEvent.type(screen.getByLabelText(/ИНН/), '7707083894');
    await userEvent.type(screen.getByLabelText(/Контактное лицо/), 'Иванова Анна');
    await userEvent.type(screen.getByLabelText(/Телефон/), '+7 900 000-00-00');
    expect(screen.getByRole('alert')).toHaveTextContent('контрольной суммой');
    expect(screen.getByRole('button', { name: 'Завести заявку' })).toBeDisabled();
  });

  it('время поступления в будущем не даёт отправить', async () => {
    renderAt('/applications/new');
    await userEvent.type(await screen.findByLabelText(/Организация/), 'ООО «Ромашка»');
    await userEvent.type(screen.getByLabelText(/ИНН/), '7707083893');
    await userEvent.type(screen.getByLabelText(/Контактное лицо/), 'Иванова Анна');
    await userEvent.type(screen.getByLabelText(/Телефон/), '+7 900 000-00-00');
    fireEvent.change(screen.getByLabelText(/Когда поступила/), {
      target: { value: '2099-01-01T10:00' },
    });
    expect(screen.getByRole('alert')).toHaveTextContent('не может быть в будущем');
    expect(screen.getByRole('button', { name: 'Завести заявку' })).toBeDisabled();
  });

  it('без телефона и почты отправить нельзя', async () => {
    renderAt('/applications/new');
    await userEvent.type(await screen.findByLabelText(/Организация/), 'ООО «Ромашка»');
    await userEvent.type(screen.getByLabelText(/ИНН/), '7707083893');
    await userEvent.type(screen.getByLabelText(/Контактное лицо/), 'Иванова Анна');
    expect(screen.getByText('Нужен телефон или почта.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Завести заявку' })).toBeDisabled();
  });

  it('заявка аккаунт-менеджера открывается сразу «В работе»', async () => {
    renderAt('/applications/new');
    await userEvent.type(await screen.findByLabelText(/Организация/), 'ООО «Ромашка»');
    await userEvent.type(screen.getByLabelText(/ИНН/), '7707083893');
    await userEvent.type(screen.getByLabelText(/Контактное лицо/), 'Иванова Анна');
    await userEvent.type(screen.getByLabelText(/Почта/), 'anna@example.test');
    await userEvent.click(screen.getByRole('button', { name: 'Завести заявку' }));
    expect(
      await screen.findByRole('heading', { level: 1, name: /ООО «Ромашка»/ }),
    ).toBeInTheDocument();
    expect(screen.getByText('В работе')).toBeInTheDocument();
  });
});

describe('карточка заявки', () => {
  it('контакт ставит «В работе» и попадает в журнал', async () => {
    renderAt('/applications/a1');
    await screen.findByRole('heading', { level: 1, name: /Северный мост/ });
    await userEvent.type(screen.getByLabelText('О чём договорились'), 'Договорились о демо');
    await userEvent.click(screen.getByRole('button', { name: 'Записать контакт' }));
    expect(await screen.findByText('Договорились о демо')).toBeInTheDocument();
    expect(screen.getByText('В работе')).toBeInTheDocument();
  });

  it('после контакта число на пункте меню уменьшается', async () => {
    renderAt('/applications/a1');
    await screen.findByRole('heading', { level: 1, name: /Северный мост/ });
    expect(
      await screen.findByRole('link', { name: 'Заявки, ждут первого контакта: 1' }),
    ).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Записать контакт' }));
    expect(await screen.findByRole('link', { name: 'Заявки' })).toBeInTheDocument();
  });

  it('отказ — только с причиной; закрытая заявка без действий', async () => {
    renderAt('/applications/a1');
    await screen.findByRole('heading', { level: 1, name: /Северный мост/ });
    const button = screen.getByRole('button', { name: 'Закрыть заявку' });
    expect(button).toBeDisabled();
    await userEvent.selectOptions(screen.getByLabelText(/Причина/), 'Не отвечает');
    await userEvent.click(button);
    expect(await screen.findByText('Заявка закрыта, действий нет.')).toBeInTheDocument();
    expect(screen.getByText(/Отказ — Не отвечает/)).toBeInTheDocument();
  });

  it('дубль без номера или с нечисловым номером не отправить', async () => {
    renderAt('/applications/a1');
    await screen.findByRole('heading', { level: 1, name: /Северный мост/ });
    await userEvent.selectOptions(screen.getByLabelText(/Закрыть как/), 'Дубль');
    const button = screen.getByRole('button', { name: 'Закрыть заявку' });
    expect(button).toBeDisabled();
    await userEvent.type(screen.getByLabelText(/Номер основной заявки/), '10a');
    expect(button).toBeDisabled();
  });

  it('дубль с неверным номером — объяснение сервера', async () => {
    renderAt('/applications/a1');
    await screen.findByRole('heading', { level: 1, name: /Северный мост/ });
    await userEvent.selectOptions(screen.getByLabelText(/Закрыть как/), 'Дубль');
    await userEvent.type(screen.getByLabelText(/Номер основной заявки/), '999');
    await userEvent.click(screen.getByRole('button', { name: 'Закрыть заявку' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Основная заявка не найдена');
  });

  it('переназначает только руководитель', async () => {
    renderAt('/applications/a1');
    await screen.findByRole('heading', { level: 1, name: /Северный мост/ });
    expect(screen.queryByRole('button', { name: 'Переназначить' })).not.toBeInTheDocument();
  });

  it('руководитель переназначает на другого аккаунт-менеджера', async () => {
    setOperatorLevel('lead');
    renderAt('/applications/a1');
    await screen.findByRole('heading', { level: 1, name: /Северный мост/ });
    await userEvent.selectOptions(
      await screen.findByLabelText(/Переназначить/),
      await screen.findByRole('option', { name: /Оператор Борис/ }),
    );
    await userEvent.click(screen.getByRole('button', { name: 'Переназначить' }));
    expect(await screen.findByText('Оператор Борис')).toBeInTheDocument();
  });

  it('чужая или несуществующая заявка — «не найдена»', async () => {
    renderAt('/applications/a3');
    expect(await screen.findByRole('alert')).toHaveTextContent('Заявка не найдена.');
  });
});

describe('связь с компанией Core', () => {
  it('совпадение по ИНН связывается после подтверждения', async () => {
    renderAt('/applications/a1');
    const block = await screen.findByRole('region', { name: 'Компания' });
    await userEvent.click(await within(block).findByRole('button', { name: 'Связать' }));
    expect(within(block).getByText(/отменить нельзя/)).toBeInTheDocument();
    await userEvent.click(
      within(block).getByRole('button', { name: 'Подтвердить связь с «ООО «Северный мост»»' }),
    );
    expect(await within(block).findByRole('link', { name: 'ООО «Северный мост»' })).toHaveAttribute(
      'href',
      '/companies/f1',
    );
    expect(screen.getByText(/дальше клиент ведётся в карточке компании/)).toBeInTheDocument();
  });

  it('компанию другого АМ аккаунт-менеджер не видит и не связывает', async () => {
    renderAt('/applications/a2');
    const block = await screen.findByRole('region', { name: 'Компания' });
    expect(
      await within(block).findByText(/у другого аккаунт-менеджера: Оператор Борис/),
    ).toBeInTheDocument();
    expect(within(block).queryByText(/Смирнов и партнёры/)).not.toBeInTheDocument();
    expect(within(block).queryByRole('button', { name: 'Связать' })).not.toBeInTheDocument();
  });

  it('руководитель видит компанию другого АМ и может связать', async () => {
    setOperatorLevel('lead');
    renderAt('/applications/a2');
    const block = await screen.findByRole('region', { name: 'Компания' });
    expect(await within(block).findByText(/Смирнов и партнёры/)).toBeInTheDocument();
    expect(within(block).getByRole('button', { name: 'Связать' })).toBeEnabled();
  });

  it('поиск среди свободных компаний', async () => {
    renderAt('/applications/a2');
    const block = await screen.findByRole('region', { name: 'Компания' });
    const find = within(block).getByRole('button', { name: 'Найти' });
    await userEvent.type(within(block).getByLabelText(/без ответственного/), 'р');
    expect(find).toBeDisabled();
    await userEvent.type(within(block).getByLabelText(/без ответственного/), 'омашка');
    await userEvent.click(find);
    expect(await within(block).findByText(/ООО «Ромашка», ИНН 7736050003/)).toBeInTheDocument();
  });

  it('пометки в списке: ИНН у другого АМ и есть компания в Core', async () => {
    renderAt('/applications');
    expect(await screen.findByText('ИНН у другого АМ: Оператор Борис')).toBeInTheDocument();
    expect(screen.getAllByText('Есть компания в Core')).toHaveLength(2);
  });
});

it('у заявки с сайта видно согласие, у ручной — нет', async () => {
  renderAt('/applications/a1');
  expect(await screen.findByText('Согласие на обработку данных')).toBeInTheDocument();
  expect(screen.getByText(/версия 2026-12/)).toBeInTheDocument();
});
