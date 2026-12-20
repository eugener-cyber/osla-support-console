import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createMemoryRouter } from 'react-router';

import { resetTickets } from '../../app/api/fixtures/tickets';
import { App } from '../../app/App';
import { routes } from '../../app/router/routes.config';
import { createStore } from '../../app/store/store';

function renderTicket(id: string) {
  const router = createMemoryRouter(routes, { initialEntries: [`/tickets/${id}`] });
  render(<App store={createStore()} router={router} />);
}

afterEach(() => {
  resetTickets();
  vi.restoreAllMocks();
});

describe('действия оператора в обращении', () => {
  it('ответ попадает в переписку, первый ответ закрывает норматив и берёт обращение в работу', async () => {
    renderTicket('t3');
    const field = await screen.findByLabelText('Ответ пользователю');
    const send = screen.getByRole('button', { name: 'Отправить ответ' });
    await userEvent.type(field, '   ');
    expect(send).toBeDisabled();
    await userEvent.type(field, 'Проверили: письмо ушло в спам, отправили повторно.');
    await userEvent.click(send);
    const conversation = screen.getByRole('region', { name: 'Переписка' });
    expect(
      await within(conversation).findByText('Проверили: письмо ушло в спам, отправили повторно.'),
    ).toBeInTheDocument();
    expect(field).toHaveValue('');
    expect(await screen.findByText(/Технический вопрос · В работе/)).toBeInTheDocument();
    expect(screen.getByText(/Ответ дан/)).toBeInTheDocument();
  });

  it('смена типа сохраняется и видна в заголовке', async () => {
    renderTicket('t4');
    const save = await screen.findByRole('button', { name: 'Сохранить' });
    expect(save).toBeDisabled();
    await userEvent.selectOptions(screen.getByLabelText('Тип'), 'Технический вопрос');
    await userEvent.click(save);
    expect(await screen.findByText(/Технический вопрос · Новое/)).toBeInTheDocument();
  });

  it('закрыть без причины нельзя, с причиной — можно, причина видна', async () => {
    renderTicket('t1');
    await userEvent.selectOptions(await screen.findByLabelText('Статус'), 'Закрыто');
    const reason = screen.getByLabelText('Причина закрытия');
    const save = screen.getByRole('button', { name: 'Сохранить' });
    expect(save).toBeDisabled();
    await userEvent.selectOptions(reason, 'Исправлено');
    await userEvent.click(save);
    expect(await screen.findByText(/Блокирующая проблема · Закрыто/)).toBeInTheDocument();
    expect(screen.getByText(/причина закрытия: Исправлено/)).toBeInTheDocument();
  });

  it('повторное открытие снимает причину закрытия', async () => {
    renderTicket('t2');
    await userEvent.selectOptions(await screen.findByLabelText('Статус'), 'В работе');
    expect(screen.queryByLabelText('Причина закрытия')).toBeNull();
    await userEvent.click(screen.getByRole('button', { name: 'Сохранить' }));
    expect(await screen.findByText(/Консультация · В работе/)).toBeInTheDocument();
    expect(screen.queryByText(/причина закрытия/)).toBeNull();
  });
});

describe('ошибки и смена причины', () => {
  it('у закрытого обращения можно сменить только причину', async () => {
    renderTicket('t2');
    const save = await screen.findByRole('button', { name: 'Сохранить' });
    expect(save).toBeDisabled();
    await userEvent.selectOptions(screen.getByLabelText('Причина закрытия'), 'Дубликат');
    expect(save).toBeEnabled();
    await userEvent.click(save);
    expect(await screen.findByText(/причина закрытия: Дубликат/)).toBeInTheDocument();
  });

  it('недоступность сервера и ошибка проверки звучат по-разному', async () => {
    const backend = await import('../../app/api/fixtures/backend');
    const spy = vi.spyOn(backend, 'updateTicket').mockImplementation(() => {
      throw new Error('нет связи');
    });
    renderTicket('t4');
    await userEvent.selectOptions(await screen.findByLabelText('Тип'), 'Коммерческий вопрос');
    await userEvent.click(screen.getByRole('button', { name: 'Сохранить' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('сервер недоступен');
    spy.mockImplementation(() => {
      throw new backend.ValidationError('Нельзя перевести обращение из «Решено» в «Новое»');
    });
    await userEvent.click(screen.getByRole('button', { name: 'Сохранить' }));
    // Текст сервера, а не догадка экрана о причине закрытия (#155).
    expect(
      await screen.findByText('Нельзя перевести обращение из «Решено» в «Новое»'),
    ).toBeInTheDocument();
    expect(screen.queryByText(/проверьте причину закрытия/)).not.toBeInTheDocument();
  });
});

describe('проверки сервера', () => {
  it('без причины закрытия и с пустым ответом — ошибка проверки 400', async () => {
    const backend = await import('../../app/api/fixtures/backend');
    expect(() => backend.updateTicket({ id: 't4', status: 'resolved' })).toThrow(
      backend.ValidationError,
    );
    expect(() =>
      backend.updateTicket({ id: 't4', status: 'closed', closeReason: 'выдуманная' }),
    ).toThrow(backend.ValidationError);
    expect(() => backend.replyTicket('t4', '  ')).toThrow(backend.ValidationError);
    expect(backend.updateTicket({ id: 'tx', status: 'in_progress' })).toBeNull();
  });
});

describe('сбои и неполные данные', () => {
  it('ответ не отправился — сообщение, текст остаётся', async () => {
    const backend = await import('../../app/api/fixtures/backend');
    vi.spyOn(backend, 'replyTicket').mockImplementation(() => {
      throw new Error('нет связи');
    });
    renderTicket('t3');
    const field = await screen.findByLabelText('Ответ пользователю');
    await userEvent.type(field, 'Проверяем');
    await userEvent.click(screen.getByRole('button', { name: 'Отправить ответ' }));
    expect(await screen.findByText('Не удалось отправить ответ.')).toHaveAttribute('role', 'alert');
    expect(field).toHaveValue('Проверяем');
  });

  it('решённое без причины (старые данные): сохранить можно только с причиной', async () => {
    const backend = await import('../../app/api/fixtures/backend');
    const real = backend.getTicket('t2');
    if (!real) throw new Error('нет данных t2');
    vi.spyOn(backend, 'getTicket').mockReturnValue({ ...real, closeReason: null });
    renderTicket('t2');
    const save = await screen.findByRole('button', { name: 'Сохранить' });
    expect(screen.getByLabelText('Причина закрытия')).toHaveValue('');
    expect(save).toBeDisabled();
  });
});
