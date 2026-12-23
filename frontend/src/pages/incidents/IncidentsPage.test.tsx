import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createMemoryRouter } from 'react-router';

import { App } from '../../app/App';
import {
  createIncident,
  getIncident,
  setTicketIncident,
  updateIncident,
} from '../../app/api/fixtures/incidents';
import { createProblem, updateProblem } from '../../app/api/fixtures/problems';
import { type OperatorLevel, setOperatorLevel } from '../../app/api/fixtures/session';
import { TICKETS } from '../../app/api/fixtures/tickets';
import { routes } from '../../app/router/routes.config';
import { createStore } from '../../app/store/store';

function renderAt(path: string, level: OperatorLevel = 'L2') {
  setOperatorLevel(level);
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  render(<App store={createStore()} router={router} />);
  return router;
}

/** Инцидент имитации от руководителя: управлять им может только руководитель или L3. */
function declare(title = 'Не открываются сметы', severity: 1 | 2 | 3 | 4 = 2) {
  const level = 'lead';
  setOperatorLevel(level);
  return createIncident({
    severity,
    title,
    notice: 'Сметы временно не открываются, чиним.',
    description: '',
    template: 'Знаем о сбое, чиним.',
    section: null,
    problem: null,
  });
}

afterEach(() => {
  setOperatorLevel('L2');
});

describe('инциденты SEV (#249)', () => {
  it('руководитель объявляет инцидент и попадает в карточку', async () => {
    const user = userEvent.setup();
    const router = renderAt('/incidents', 'lead');
    expect(await screen.findByText('Инцидентов нет.')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Объявить' }));
    const form = screen.getByRole('form', { name: 'Новый инцидент' });
    expect(within(form).getByText(/видят все сотрудники/)).toBeInTheDocument();
    const submit = within(form).getByRole('button', { name: 'Объявить инцидент' });
    await user.type(within(form).getByRole('textbox', { name: 'Заголовок' }), 'Диск недоступен');
    expect(submit).toBeDisabled();
    await user.type(
      within(form).getByRole('textbox', { name: 'Плашка в продукте' }),
      'Диск временно недоступен',
    );
    await user.selectOptions(within(form).getByRole('combobox', { name: 'Класс' }), '1');
    await user.click(submit);
    expect(
      await screen.findByRole('heading', { level: 1, name: 'INC-1 · Диск недоступен' }),
    ).toBeInTheDocument();
    expect(router.state.location.pathname).toBe('/incidents/inc1');
    expect(screen.getByText('Плашка в продукте:')).toBeInTheDocument();
  });

  it('аккаунт-менеджер видит список без кнопки «Объявить» и без форм в карточке', async () => {
    const incident = declare();
    const user = userEvent.setup();
    renderAt('/incidents');
    expect(await screen.findByRole('link', { name: 'INC-1' })).toBeInTheDocument();
    expect(screen.getByText('SEV-2')).toHaveAttribute('data-urgent', 'true');
    expect(screen.queryByRole('button', { name: 'Объявить' })).toBeNull();
    await user.click(screen.getByRole('link', { name: 'INC-1' }));
    expect(await screen.findByRole('heading', { level: 1 })).toHaveTextContent(incident.title);
    expect(screen.queryByRole('form', { name: 'Текст инцидента' })).toBeNull();
    expect(screen.queryByRole('form', { name: 'Сообщить о ходе работ' })).toBeNull();
  });

  it('отборы: активные по умолчанию, завершённые — отдельно', async () => {
    const done = declare('Старый сбой', 4);
    updateIncident({ id: done.id, status: 'monitoring' });
    const { resolveIncident } = await import('../../app/api/fixtures/incidents');
    resolveIncident({ id: done.id, message: 'Починили.', verified: true });
    declare('Новый сбой', 3);
    const user = userEvent.setup();
    renderAt('/incidents');
    expect(await screen.findByText('Новый сбой')).toBeInTheDocument();
    expect(screen.queryByText('Старый сбой')).toBeNull();
    expect(screen.getByText('SEV-3')).toHaveAttribute('data-urgent', 'false');
    await user.click(screen.getByRole('button', { name: 'Закрыт' }));
    expect(await screen.findByText('Старый сбой')).toBeInTheDocument();
    expect(screen.queryByText('Новый сбой')).toBeNull();
    await user.click(screen.getByRole('button', { name: 'Все' }));
    expect(await screen.findByText('Новый сбой')).toBeInTheDocument();
    expect(screen.getByText('Старый сбой')).toBeInTheDocument();
  });

  it('ход работ — с подтверждением, статусы обращений не меняются', async () => {
    const incident = declare();
    setTicketIncident({ id: 't1', incident: incident.id });
    const user = userEvent.setup();
    renderAt(`/incidents/${incident.id}`, 'lead');
    const form = await screen.findByRole('form', { name: 'Сообщить о ходе работ' });
    expect(screen.getByRole('link', { name: /№ \d+/ })).toBeInTheDocument();
    await user.type(within(form).getByRole('textbox', { name: 'Текст сообщения' }), 'Нашли.');
    await user.click(within(form).getByRole('button', { name: 'Отправить сообщение' }));
    const confirm = within(form).getByRole('group', { name: 'Подтверждение' });
    expect(confirm).toHaveTextContent('обращений: 1');
    await user.click(within(confirm).getByRole('button', { name: 'Отмена' }));
    expect(getIncident(incident.id)?.updates).toHaveLength(0);
    await user.click(within(form).getByRole('button', { name: 'Отправить сообщение' }));
    await user.click(within(form).getByRole('button', { name: 'Подтвердить отправку' }));
    expect(await within(form).findByRole('status')).toHaveTextContent('ушло в 1 обращ.');
    const feed = await screen.findByRole('list', { name: 'Лента инцидента' });
    expect(within(feed).getByText('Нашли.')).toBeInTheDocument();
    expect(TICKETS.find((t) => t.id === 't1')?.status).toBe('waiting_staff');
  });

  it('закрыть можно только из «Восстановлено, проверяем» и с отметкой проверки', async () => {
    const incident = declare();
    setTicketIncident({ id: 't1', incident: incident.id });
    const user = userEvent.setup();
    renderAt(`/incidents/${incident.id}`, 'L3');
    const status = await screen.findByRole('form', { name: 'Статус инцидента' });
    expect(screen.queryByRole('form', { name: 'Закрыть инцидент' })).toBeNull();
    await user.selectOptions(within(status).getByRole('combobox'), 'Восстановлено, проверяем');
    await user.click(within(status).getByRole('button', { name: 'Сменить статус' }));
    const form = await screen.findByRole('form', { name: 'Закрыть инцидент' });
    const submit = within(form).getByRole('button', { name: 'Закрыть инцидент' });
    await user.type(within(form).getByRole('textbox', { name: 'Итоговый текст' }), 'Починили.');
    expect(submit).toBeDisabled();
    await user.click(within(form).getByRole('checkbox', { name: 'Восстановление проверено' }));
    await user.click(submit);
    await user.click(within(form).getByRole('button', { name: 'Подтвердить закрытие' }));
    await waitFor(() => {
      expect(screen.getByText('Закрыт')).toBeInTheDocument();
    });
    expect(TICKETS.find((t) => t.id === 't1')?.status).toBe('resolved');
    expect(screen.queryByRole('form', { name: 'Сообщить о ходе работ' })).toBeNull();
  });

  it('отмена: отказ сервера при открытых обращениях, после отвязки — отменён', async () => {
    const incident = declare();
    setTicketIncident({ id: 't1', incident: incident.id });
    const user = userEvent.setup();
    renderAt(`/incidents/${incident.id}`, 'lead');
    const form = await screen.findByRole('form', { name: 'Отменить инцидент' });
    await user.type(within(form).getByRole('textbox', { name: 'Причина' }), 'Ложная тревога');
    await user.click(within(form).getByRole('button', { name: 'Отменить инцидент' }));
    expect(await within(form).findByRole('alert')).toHaveTextContent('отвяжите');
    setOperatorLevel('lead');
    setTicketIncident({ id: 't1', incident: null });
    await user.click(within(form).getByRole('button', { name: 'Отменить инцидент' }));
    expect(await screen.findByText('Отменён')).toBeInTheDocument();
  });

  it('правка текста уходит только изменёнными полями, проблема показывается свежей', async () => {
    setOperatorLevel('lead');
    const problem = createProblem({
      title: 'Дефект смет',
      description: '',
      section: null,
      devTask: '',
    });
    const incident = declare();
    updateIncident({ id: incident.id, problem: problem.id });
    updateProblem({ id: problem.id, title: 'Дефект открытия смет' });
    const user = userEvent.setup();
    renderAt(`/incidents/${incident.id}`, 'lead');
    expect(
      await screen.findByRole('link', { name: 'P-1 · Дефект открытия смет' }),
    ).toBeInTheDocument();
    const form = screen.getByRole('form', { name: 'Текст инцидента' });
    const save = within(form).getByRole('button', { name: 'Сохранить' });
    expect(save).toBeDisabled();
    const title = within(form).getByRole('textbox', { name: 'Заголовок' });
    await user.clear(title);
    await user.type(title, 'Сметы и отчёты не открываются');
    await user.click(save);
    expect(
      await screen.findByRole('heading', {
        level: 1,
        name: 'INC-1 · Сметы и отчёты не открываются',
      }),
    ).toBeInTheDocument();
  });

  it('баннер в шапке: самый тяжёлый инцидент, ссылка на карточку и число остальных', async () => {
    declare('Мелкий сбой', 4);
    const severe = declare('Продукт недоступен', 1);
    const user = userEvent.setup();
    const router = renderAt('/portfolio');
    const banner = await screen.findByRole('link', { name: /Идёт инцидент/ });
    expect(banner).toHaveTextContent('Идёт инцидент INC-2 · SEV-1 · Продукт недоступен · и ещё 1');
    expect(banner).toHaveAttribute('data-urgent', 'true');
    await user.click(banner);
    expect(router.state.location.pathname).toBe(`/incidents/${severe.id}`);
  });

  it('баннера нет без активных инцидентов и у ролей без доступа', async () => {
    declare();
    renderAt('/kb', 'admin');
    expect(await screen.findByRole('heading', { level: 1 })).toBeInTheDocument();
    expect(screen.queryByText(/Идёт инцидент/)).toBeNull();
  });
});
