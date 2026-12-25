import { render, screen, waitFor, within } from '@testing-library/react';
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
    await userEvent.selectOptions(screen.getByLabelText('Тип'), 'Предложение по развитию');
    await waitFor(() => {
      expect(save).toBeEnabled();
    });
    expect(screen.queryByLabelText('Почему передаёте')).toBeNull(); // очередь та же
    await userEvent.click(save);
    expect(await screen.findByText(/Предложение по развитию · Новое/)).toBeInTheDocument();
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

  it('у решённого — только «Закрыто», причина выбирается при переходе (#236)', async () => {
    renderTicket('t2');
    const status = await screen.findByLabelText('Статус');
    expect(
      within(status)
        .getAllByRole('option')
        .map((o) => o.textContent),
    ).toEqual(['Решено', 'Закрыто']);
    // Пока статус не меняется, поля причины нет, сохранять нечего.
    expect(screen.queryByLabelText('Причина закрытия')).toBeNull();
    const save = screen.getByRole('button', { name: 'Сохранить' });
    expect(save).toBeDisabled();
    await userEvent.selectOptions(status, 'Закрыто');
    expect(save).toBeDisabled();
    await userEvent.selectOptions(screen.getByLabelText('Причина закрытия'), 'Дубликат');
    await userEvent.click(save);
    expect(await screen.findByText(/причина закрытия: Дубликат/)).toBeInTheDocument();
  });

  it('смена одного типа не отправляет статус: у «Ждём специалиста» тоже (#236)', async () => {
    const backend = await import('../../app/api/fixtures/backend');
    backend.updateTicket({ id: 't4', status: 'waiting_staff', waitingNote: 'Инженер' });
    const spy = vi.spyOn(backend, 'updateTicket');
    renderTicket('t4');
    await userEvent.selectOptions(await screen.findByLabelText('Тип'), 'Технический вопрос');
    await userEvent.type(await screen.findByLabelText('Почему передаёте'), 'Сбой');
    await userEvent.click(screen.getByRole('button', { name: 'Сохранить и передать' }));
    expect(await screen.findByText(/Технический вопрос · Ждём специалиста/)).toBeInTheDocument();
    expect(spy).toHaveBeenCalledWith({
      id: 't4',
      status: undefined,
      type: 'technical',
      closeReason: undefined,
      waitingNote: undefined,
      transferNote: 'Сбой',
      transferQueue: 'technical',
    });
  });

  it('у закрытого обращения тип не меняется (#236)', async () => {
    const backend = await import('../../app/api/fixtures/backend');
    backend.updateTicket({ id: 't2', status: 'closed', closeReason: 'Исправлено' });
    renderTicket('t2');
    expect(await screen.findByLabelText('Тип')).toBeDisabled();
    expect(() => backend.updateTicket({ id: 't2', type: 'technical' })).toThrow(
      'Обращение закрыто: тип не меняется',
    );
  });
});

describe('ошибки', () => {
  it('недоступность сервера и ошибка проверки звучат по-разному', async () => {
    const backend = await import('../../app/api/fixtures/backend');
    const spy = vi.spyOn(backend, 'updateTicket').mockImplementation(() => {
      throw new Error('нет связи');
    });
    renderTicket('t4');
    await userEvent.selectOptions(await screen.findByLabelText('Тип'), 'Коммерческий вопрос');
    await userEvent.type(await screen.findByLabelText('Почему передаёте'), 'Счёт');
    await userEvent.click(screen.getByRole('button', { name: 'Сохранить и передать' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('сервер недоступен');
    spy.mockImplementation(() => {
      throw new backend.ValidationError('Нельзя перевести обращение из «Решено» в «Новое»');
    });
    await userEvent.click(await screen.findByRole('button', { name: 'Сохранить и передать' }));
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
    // Как на сервере: в тот же статус и из «Решено» обратно в работу — нельзя (#236).
    expect(() => backend.updateTicket({ id: 't1', status: 'in_progress' })).toThrow(
      'Нельзя перевести',
    );
    expect(() => backend.updateTicket({ id: 't2', status: 'in_progress' })).toThrow(
      'Нельзя перевести',
    );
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
});
