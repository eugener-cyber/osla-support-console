import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createMemoryRouter } from 'react-router';

import { App } from '../../app/App';
import { routes } from '../../app/router/routes.config';
import { createStore } from '../../app/store/store';

function renderContacts(companyId: string) {
  const router = createMemoryRouter(routes, {
    initialEntries: [`/companies/${companyId}?tab=contacts`],
  });
  render(<App store={createStore()} router={router} />);
}

describe('контакт по инициативе оператора', () => {
  it('подставляет шаг пользователя, отправляет и показывает контакт в ленте', async () => {
    renderContacts('c1');
    const recipient = await screen.findByLabelText('Кому');
    const send = screen.getByRole('button', { name: 'Отправить пользователю' });
    expect(send).toBeDisabled();
    await userEvent.selectOptions(recipient, 'Ольга Смирнова');
    expect(screen.getByLabelText('Ждём шага (необязательно)')).toHaveValue('Запуск согласования');
    expect(send).toBeDisabled();
    await userEvent.type(screen.getByLabelText('Сообщение'), 'Право выдано, попробуйте снова');
    await userEvent.click(send);
    const contacts = screen.getByRole('region', { name: 'Заметки и контакты' });
    const entry = (await within(contacts).findByText('Право выдано, попробуйте снова')).closest(
      'li',
    ) as HTMLElement;
    expect(entry).toHaveTextContent('уведомление в приложении и письмо');
    expect(entry).toHaveTextContent('→ Ольга Смирнова');
    expect(entry).toHaveTextContent('Ждём шага: Запуск согласования');
    expect(screen.getByLabelText('Кому')).toHaveValue('');
  });

  it('без шага — контакт без ожидания', async () => {
    renderContacts('c1');
    await userEvent.selectOptions(await screen.findByLabelText('Кому'), 'Гость субподрядчика');
    expect(screen.getByLabelText('Ждём шага (необязательно)')).toHaveValue('');
    await userEvent.type(screen.getByLabelText('Сообщение'), 'Пришлём приглашение повторно');
    await userEvent.click(screen.getByRole('button', { name: 'Отправить пользователю' }));
    const entry = (await screen.findByText('Пришлём приглашение повторно')).closest(
      'li',
    ) as HTMLElement;
    expect(entry).not.toHaveTextContent('Ждём шага');
  });

  it('у компании без пользователей формы нет', async () => {
    renderContacts('c4');
    await screen.findByRole('region', { name: 'Заметки и контакты' });
    expect(screen.queryByLabelText('Кому')).toBeNull();
  });

  it('сервер: пустое сообщение или заметка — 400, чужие — 404', async () => {
    const backend = await import('../../app/api/fixtures/backend');
    expect(() => backend.contactUser({ companyId: 'c1', userId: 'u1', text: ' ' })).toThrow(
      backend.ValidationError,
    );
    expect(backend.contactUser({ companyId: 'c4', userId: 'u1', text: 'x' })).toBeNull();
    expect(backend.contactUser({ companyId: 'x1', userId: 'u1', text: 'x' })).toBeNull();
    expect(() => backend.addNote('c1', '   ')).toThrow(backend.ValidationError);
    expect(backend.addNote('x1', 'x')).toBeNull();
  });
});
