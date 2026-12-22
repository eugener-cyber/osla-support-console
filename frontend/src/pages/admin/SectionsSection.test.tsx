import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createMemoryRouter } from 'react-router';

import { App } from '../../app/App';
import { type OperatorLevel, setOperatorLevel } from '../../app/api/fixtures/session';
import { routes } from '../../app/router/routes.config';
import { createStore } from '../../app/store/store';

function renderAt(level: OperatorLevel) {
  setOperatorLevel(level);
  const router = createMemoryRouter(routes, { initialEntries: ['/admin'] });
  render(<App store={createStore()} router={router} />);
}

afterEach(() => {
  setOperatorLevel('L2');
});

describe('справочник разделов продукта в админке (#224)', () => {
  it('администратор добавляет, переименовывает и скрывает раздел', async () => {
    const user = userEvent.setup();
    renderAt('admin');
    const block = await screen.findByRole('region', { name: 'Разделы продукта' });
    await user.type(within(block).getByRole('textbox', { name: 'Код нового раздела' }), 'lms');
    await user.type(
      within(block).getByRole('textbox', { name: 'Название нового раздела' }),
      'Обучение',
    );
    await user.click(within(block).getByRole('button', { name: 'Добавить' }));
    const row = await within(block).findByRole('form', { name: 'Раздел Обучение' });

    const name = within(row).getByRole('textbox', { name: 'Название' });
    await user.clear(name);
    await user.type(name, 'Академия');
    await user.click(within(row).getByRole('button', { name: 'Сохранить' }));
    const renamed = await within(block).findByRole('form', { name: 'Раздел Академия' });
    await user.click(within(renamed).getByRole('button', { name: 'Скрыть' }));
    expect(
      await within(block).findByText(/скрыт: новым обращениям не выбирается/),
    ).toBeInTheDocument();

    await user.type(within(block).getByRole('textbox', { name: 'Код нового раздела' }), 'disk');
    await user.type(within(block).getByRole('textbox', { name: 'Название нового раздела' }), 'Ещё');
    await user.click(within(block).getByRole('button', { name: 'Добавить' }));
    expect(await within(block).findByRole('alert')).toHaveTextContent('кодом уже есть');
  });

  it('пустой или дробный порядок не отправляется', async () => {
    const user = userEvent.setup();
    renderAt('admin');
    const row = await screen.findByRole('form', { name: 'Раздел Диск' });
    const order = within(row).getByRole('spinbutton', { name: 'Порядок' });
    const save = within(row).getByRole('button', { name: 'Сохранить' });
    await user.clear(order);
    expect(save).toBeDisabled();
    await user.type(order, '1.5');
    expect(save).toBeDisabled();
    await user.clear(order);
    await user.type(order, '15');
    expect(save).toBeEnabled();
  });

  it('руководитель справочник не видит', async () => {
    renderAt('lead');
    await screen.findByRole('heading', { level: 1 });
    expect(screen.queryByRole('region', { name: 'Разделы продукта' })).toBeNull();
  });
});
