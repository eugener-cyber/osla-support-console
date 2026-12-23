import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createMemoryRouter } from 'react-router';

import { App } from '../../app/App';
import { createIncident, updateIncident } from '../../app/api/fixtures/incidents';
import { createProblem, setTicketProblem } from '../../app/api/fixtures/problems';
import { type OperatorLevel, setOperatorLevel } from '../../app/api/fixtures/session';
import { routes } from '../../app/router/routes.config';
import { createStore } from '../../app/store/store';

function renderAt(path: string, level: OperatorLevel = 'L2') {
  setOperatorLevel(level);
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  render(<App store={createStore()} router={router} />);
}

function declare(template = 'Знаем о сбое, чиним. Сообщим, когда восстановим.') {
  setOperatorLevel('lead');
  return createIncident({
    severity: 1,
    title: 'Сметы не открываются',
    notice: 'Сметы временно не открываются.',
    description: '',
    template,
    section: null,
    problem: null,
  });
}

afterEach(() => {
  setOperatorLevel('L2');
});

describe('инцидент в карточке обращения (#249)', () => {
  it('аккаунт-менеджер привязывает к активному инциденту, вставляет шаблон и отвязывает', async () => {
    declare();
    const user = userEvent.setup();
    renderAt('/tickets/t1');
    const block = await screen.findByRole('region', { name: 'Инцидент' });
    const list = await within(block).findByRole('list', { name: 'Активные инциденты' });
    expect(within(list).getByText('SEV-1')).toHaveAttribute('data-urgent', 'true');
    await user.click(within(list).getByRole('button', { name: 'Привязать' }));
    expect(
      await within(block).findByRole('link', { name: 'INC-1 · Сметы не открываются' }),
    ).toBeInTheDocument();
    const history = screen.getByRole('region', { name: 'История' });
    expect(within(history).getByText(/Инцидент: — → INC-1/)).toBeInTheDocument();
    expect(within(history).getByText(/Статус: В работе → Ждём специалиста/)).toBeInTheDocument();

    const reply = screen.getByRole('textbox', { name: 'Ответ пользователю' });
    await user.type(reply, 'Здравствуйте!');
    await user.click(within(block).getByRole('button', { name: 'Вставить шаблон в ответ' }));
    expect(reply).toHaveValue('Здравствуйте!\n\nЗнаем о сбое, чиним. Сообщим, когда восстановим.');

    // Связь блоков: пока есть инцидент, проблему не предлагают и объясняют почему.
    const problem = screen.getByRole('region', { name: 'Проблема продукта' });
    expect(within(problem).getByText(/привязано к инциденту INC-1/)).toBeInTheDocument();
    expect(within(problem).queryByRole('searchbox')).toBeNull();

    await user.click(within(block).getByRole('button', { name: 'Отвязать' }));
    expect(await within(history).findByText(/Инцидент: INC-1 → —/)).toBeInTheDocument();
    expect(within(problem).getByRole('searchbox', { name: 'Найти проблему' })).toBeInTheDocument();
  });

  it('пустое поле ответа получает только шаблон', async () => {
    const incident = declare('Чиним.');
    const { setTicketIncident } = await import('../../app/api/fixtures/incidents');
    setTicketIncident({ id: 't1', incident: incident.id });
    const user = userEvent.setup();
    renderAt('/tickets/t1');
    const block = await screen.findByRole('region', { name: 'Инцидент' });
    await user.click(await within(block).findByRole('button', { name: 'Вставить шаблон в ответ' }));
    expect(screen.getByRole('textbox', { name: 'Ответ пользователю' })).toHaveValue('Чиним.');
  });

  it('у инцидента без шаблона кнопки нет', async () => {
    const incident = declare('');
    const { setTicketIncident } = await import('../../app/api/fixtures/incidents');
    setTicketIncident({ id: 't1', incident: incident.id });
    renderAt('/tickets/t1');
    const block = await screen.findByRole('region', { name: 'Инцидент' });
    expect(
      await within(block).findByText('Шаблона ответа у инцидента пока нет.'),
    ).toBeInTheDocument();
    expect(within(block).queryByRole('button', { name: 'Вставить шаблон в ответ' })).toBeNull();
  });

  it('при проблеме инцидент не предлагается и объясняется почему', async () => {
    declare();
    setOperatorLevel('L2');
    const problem = createProblem({ title: 'Дефект', description: '', section: null, devTask: '' });
    setTicketProblem({ id: 't1', problem: problem.id });
    renderAt('/tickets/t1');
    const block = await screen.findByRole('region', { name: 'Инцидент' });
    expect(within(block).getByText(/привязано к проблеме P-1/)).toBeInTheDocument();
    expect(within(block).queryByRole('button', { name: 'Привязать' })).toBeNull();
  });

  it('без активных инцидентов и у решённого обращения — пояснение', async () => {
    const incident = declare();
    updateIncident({ id: incident.id, status: 'monitoring' });
    const { resolveIncident } = await import('../../app/api/fixtures/incidents');
    resolveIncident({ id: incident.id, message: 'Итог', verified: true });
    renderAt('/tickets/t1');
    const block = await screen.findByRole('region', { name: 'Инцидент' });
    expect(await within(block).findByText('Активных инцидентов нет.')).toBeInTheDocument();
  });

  it('решённое обращение к инциденту не привязывается', async () => {
    declare();
    renderAt('/tickets/t2');
    const block = await screen.findByRole('region', { name: 'Инцидент' });
    expect(within(block).getByText(/Решённое или закрытое обращение/)).toBeInTheDocument();
  });

  it('переоткрытое обращение у завершённого инцидента — пояснение и «Отвязать»', async () => {
    const incident = declare();
    const { setTicketIncident, resolveIncident } = await import('../../app/api/fixtures/incidents');
    setTicketIncident({ id: 't1', incident: incident.id });
    updateIncident({ id: incident.id, status: 'monitoring' });
    resolveIncident({ id: incident.id, message: 'Итог', verified: true });
    const { TICKETS } = await import('../../app/api/fixtures/tickets');
    const ticket = TICKETS.find((row) => row.id === 't1');
    if (ticket) {
      ticket.status = 'in_progress';
    }
    renderAt('/tickets/t1');
    const block = await screen.findByRole('region', { name: 'Инцидент' });
    expect(
      await within(block).findByText(/Инцидент завершён, а обращение снова открыто/),
    ).toBeInTheDocument();
    expect(within(block).getByRole('button', { name: 'Отвязать' })).toBeInTheDocument();
    expect(within(block).queryByRole('button', { name: 'Вставить шаблон в ответ' })).toBeNull();
  });

  it('черновик ответа не переходит на другое обращение', async () => {
    const user = userEvent.setup();
    setOperatorLevel('L2');
    const router = createMemoryRouter(routes, { initialEntries: ['/tickets/t1'] });
    render(<App store={createStore()} router={router} />);
    await user.type(await screen.findByRole('textbox', { name: 'Ответ пользователю' }), 'Черновик');
    await router.navigate('/tickets/t3');
    await waitFor(() => {
      expect(screen.getByRole('textbox', { name: 'Ответ пользователю' })).toHaveValue('');
    });
  });
});
