import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Provider } from 'react-redux';
import { createMemoryRouter } from 'react-router';

import { App } from '../../app/App';
import { routes } from '../../app/router/routes.config';
import { createStore } from '../../app/store/store';
import { ContactUserForm } from './ContactUserForm';

function renderContacts(companyId: string) {
  const router = createMemoryRouter(routes, {
    initialEntries: [`/companies/${companyId}?tab=contacts`],
  });
  render(<App store={createStore()} router={router} />);
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe('контакт по инициативе оператора', () => {
  it('подставляет шаг пользователя, отправляет и показывает контакт в ленте', async () => {
    renderContacts('c1');
    const recipient = await screen.findByLabelText('Кому');
    const send = screen.getByRole('button', { name: 'Отправить пользователю' });
    expect(send).toBeDisabled();
    await userEvent.selectOptions(recipient, 'Ольга Смирнова');
    expect(screen.getByLabelText('Ждём шага')).toHaveDisplayValue('CDE: Запуск согласования');
    expect(send).toBeDisabled();
    await userEvent.type(screen.getByLabelText('Сообщение'), 'Право выдано, попробуйте снова');
    await userEvent.click(send);
    const contacts = screen.getByRole('region', { name: 'Заметки и контакты' });
    const entry = (await within(contacts).findByText('Право выдано, попробуйте снова')).closest(
      'li',
    ) as HTMLElement;
    expect(entry).toHaveTextContent('уведомление в приложении и письмо');
    expect(entry).toHaveTextContent('→ Ольга Смирнова');
    expect(entry).toHaveTextContent('Ждём шага: CDE: Запуск согласования');
    expect(screen.getByLabelText('Кому')).toHaveValue('');
  });

  it('без шага — контакт без ожидания', async () => {
    renderContacts('c1');
    await userEvent.selectOptions(await screen.findByLabelText('Кому'), 'Гость субподрядчика');
    expect(screen.getByLabelText('Ждём шага')).toHaveDisplayValue('без ожидания');
    expect(within(screen.getByLabelText('Ждём шага')).getAllByRole('option')).toHaveLength(1);
    await userEvent.type(screen.getByLabelText('Сообщение'), 'Пришлём приглашение повторно');
    await userEvent.click(screen.getByRole('button', { name: 'Отправить пользователю' }));
    const entry = (await screen.findByText('Пришлём приглашение повторно')).closest(
      'li',
    ) as HTMLElement;
    expect(entry).not.toHaveTextContent('Ждём шага');
  });

  it('в запрос уходит код шага, а не подпись; можно отказаться от ожидания', async () => {
    const backend = await import('../../app/api/fixtures/backend');
    const spy = vi.spyOn(backend, 'contactUser');
    renderContacts('c1');
    await userEvent.selectOptions(await screen.findByLabelText('Кому'), 'Пётр Иванов');
    await userEvent.type(screen.getByLabelText('Сообщение'), 'Исправили загрузку');
    await userEvent.click(screen.getByRole('button', { name: 'Отправить пользователю' }));
    await screen.findByText('Исправили загрузку');
    expect(spy.mock.calls[0]?.[0].followUp).toEqual({ scenario: 'disk', step: 'file_upload' });
    await userEvent.selectOptions(screen.getByLabelText('Кому'), 'Пётр Иванов');
    await userEvent.selectOptions(screen.getByLabelText('Ждём шага'), 'без ожидания');
    await userEvent.type(screen.getByLabelText('Сообщение'), 'Просто напоминание');
    await userEvent.click(screen.getByRole('button', { name: 'Отправить пользователю' }));
    await screen.findByText('Просто напоминание');
    expect(spy.mock.calls[1]?.[0].followUp).toBeUndefined();
  });

  it('пользователи не загрузились — сообщение вместо формы', async () => {
    const backend = await import('../../app/api/fixtures/backend');
    vi.spyOn(backend, 'getCompany').mockImplementation(() => {
      throw new Error('нет связи');
    });
    // Форма отдельно от страницы: на странице карточка с той же ошибкой не откроется вовсе.
    render(
      <Provider store={createStore()}>
        <ContactUserForm companyId="c1" />
      </Provider>,
    );
    expect(await screen.findByRole('alert')).toHaveTextContent('написать пользователю пока нельзя');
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
    expect(() =>
      backend.contactUser({
        companyId: 'c1',
        userId: 'u1',
        text: 'x',
        followUp: { scenario: 'cde', step: 'approval_start' },
      }),
    ).toThrow(backend.ValidationError);
    expect(backend.addNote('x1', 'x')).toBeNull();
  });
});

describe('написать пользователю: сбой отправки', () => {
  it('сообщение об ошибке, текст не стирается', async () => {
    const backend = await import('../../app/api/fixtures/backend');
    vi.spyOn(backend, 'contactUser').mockImplementation(() => {
      throw new Error('нет связи');
    });
    renderContacts('c1');
    await userEvent.selectOptions(await screen.findByLabelText('Кому'), 'Пётр Иванов');
    const field = screen.getByLabelText('Сообщение');
    await userEvent.type(field, 'Исправили загрузку');
    await userEvent.click(screen.getByRole('button', { name: 'Отправить пользователю' }));
    expect(await screen.findByText('Не удалось отправить сообщение.')).toHaveAttribute(
      'role',
      'alert',
    );
    expect(field).toHaveValue('Исправили загрузку');
  });
});

describe('написать пользователю: текст отказа', () => {
  it('лимит писем в час и отказ проверки — текст сервера, прочее — общий', async () => {
    const { sendFailure } = await import('./ContactUserForm');
    const limit = 'Слишком много писем пользователям за час, попробуйте позже';
    expect(sendFailure({ status: 429, message: limit })).toBe(limit);
    expect(sendFailure({ status: 400, message: 'Пользователь не состоит в этой компании' })).toBe(
      'Пользователь не состоит в этой компании',
    );
    expect(sendFailure({ status: 429 })).toBe('Не удалось отправить сообщение.');
    expect(sendFailure({ status: 500, message: 'сбой' })).toBe('Не удалось отправить сообщение.');
  });
});
