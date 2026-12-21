import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createMemoryRouter } from 'react-router';

import { setOperatorLevel } from '../../app/api/fixtures/session';
import { App } from '../../app/App';
import { routes } from '../../app/router/routes.config';
import { createStore } from '../../app/store/store';

function renderAt(path: string) {
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  render(<App store={createStore()} router={router} />);
  return router;
}

afterEach(() => {
  setOperatorLevel('L2');
});

describe('вкладки карточки компании', () => {
  it('переключает вкладки и запоминает выбранную в адресе', async () => {
    const router = renderAt('/companies/c1');
    const tab = await screen.findByRole('tab', { name: 'Права' });
    expect(screen.getByRole('tab', { name: 'Обзор' })).toHaveAttribute('aria-selected', 'true');
    await userEvent.click(tab);
    expect(tab).toHaveAttribute('aria-selected', 'true');
    expect(router.state.location.search).toBe('?tab=permissions');
    expect(await screen.findByRole('heading', { name: 'Почему отказано' })).toBeInTheDocument();
    await userEvent.click(screen.getByRole('tab', { name: 'Обзор' }));
    expect(router.state.location.search).toBe('');
  });

  it('переключается стрелками, Home и End, фокус идёт за вкладкой', async () => {
    renderAt('/companies/c1');
    const overview = await screen.findByRole('tab', { name: 'Обзор' });
    expect(screen.getByRole('tab', { name: 'Права' })).toHaveAttribute('tabindex', '-1');
    overview.focus();
    await userEvent.keyboard('{ArrowRight}');
    expect(screen.getByRole('tab', { name: 'Обращения и заметки' })).toHaveFocus();
    await userEvent.keyboard('{End}');
    expect(screen.getByRole('tab', { name: 'Права' })).toHaveAttribute('aria-selected', 'true');
    await userEvent.keyboard('{ArrowRight}');
    expect(screen.getByRole('tab', { name: 'Обзор' })).toHaveFocus();
    await userEvent.keyboard('{ArrowLeft}');
    expect(screen.getByRole('tab', { name: 'Права' })).toHaveFocus();
    await userEvent.keyboard('{Home}');
    expect(screen.getByRole('tab', { name: 'Обзор' })).toHaveAttribute('aria-selected', 'true');
  });

  it('неизвестная вкладка в адресе открывает обзор', async () => {
    renderAt('/companies/c1?tab=nope');
    expect(await screen.findByRole('tab', { name: 'Обзор' })).toHaveAttribute(
      'aria-selected',
      'true',
    );
  });
});

describe('вкладка «Права»', () => {
  it('показывает роли и права только для чтения', async () => {
    renderAt('/companies/c1?tab=permissions');
    const roles = await screen.findByRole('region', { name: 'Роли и права' });
    const row = within(roles).getByText('Ольга Смирнова').closest('tr') as HTMLElement;
    expect(within(row).getByText('Сотрудник, Инженер ПТО')).toBeInTheDocument();
    expect(within(row).getByText('CDE: просмотр, запуск согласования')).toBeInTheDocument();
    expect(within(roles).queryByRole('button')).not.toBeInTheDocument();
  });

  it('«Почему отказано» называет право, смену прав и задержку применения', async () => {
    renderAt('/companies/c1?tab=permissions');
    const denials = await screen.findByRole('region', { name: 'Почему отказано' });
    const items = within(denials).getAllByRole('listitem');
    expect(items).toHaveLength(2);
    const [recent, later] = items as [HTMLElement, HTMLElement];
    expect(recent).toHaveTextContent('Не хватило права «CDE: запуск согласования»');
    expect(recent).toHaveTextContent('кто: Пётр Иванов');
    expect(recent).toHaveTextContent('могли ещё не примениться');
    expect(later).toHaveTextContent('Не хватило права «Диск: удаление»');
    expect(later).not.toHaveTextContent('могли ещё не примениться');
  });

  it('у компании без данных — пустые разделы', async () => {
    renderAt('/companies/c7?tab=permissions');
    expect(await screen.findByText('Данных о правах пока нет.')).toBeInTheDocument();
    expect(screen.getByText('Отказов по правам не было.')).toBeInTheDocument();
  });
});

describe('вкладка «Обращения и заметки»', () => {
  it('показывает обращения компании и контакты с результатом', async () => {
    renderAt('/companies/c1?tab=contacts');
    const tickets = await screen.findByRole('region', { name: 'Обращения' });
    expect(within(tickets).getByText('№ 1042')).toBeInTheDocument();
    expect(within(tickets).getByText('блокирующее')).toBeInTheDocument();
    expect(within(tickets).getByText('Решено')).toBeInTheDocument();
    const contacts = screen.getByRole('region', { name: 'Заметки и контакты' });
    expect(
      within(contacts).getByText(/После контакта: Права выданы Ольге Смирновой/),
    ).toBeInTheDocument();
    expect(within(contacts).getByText('Ждём шага: Гость принял приглашение')).toBeInTheDocument();
  });

  it('добавляет заметку, пустую сохранить нельзя', async () => {
    renderAt('/companies/c4?tab=contacts');
    expect(await screen.findByText('Заметок и контактов пока нет.')).toBeInTheDocument();
    const save = screen.getByRole('button', { name: 'Сохранить заметку' });
    const field = screen.getByLabelText('Новая заметка');
    await userEvent.type(field, '   ');
    expect(save).toBeDisabled();
    await userEvent.type(field, 'Договорились созвониться в пятницу');
    await userEvent.click(save);
    expect(await screen.findByText('Договорились созвониться в пятницу')).toBeInTheDocument();
    expect(field).toHaveValue('');
  });
});

describe('технические поля', () => {
  it('оператор L2 их не видит', async () => {
    renderAt('/companies/c1');
    await screen.findByRole('region', { name: 'Пользователи' });
    expect(screen.queryByRole('columnheader', { name: 'Технические данные' })).toBeNull();
    expect(screen.queryByText(/web 2\.14\.0/)).toBeNull();
  });

  it('специалист L3 видит версию, устройство и последнюю ошибку', async () => {
    setOperatorLevel('L3');
    renderAt('/companies/c1');
    const users = await screen.findByRole('region', { name: 'Пользователи' });
    expect(
      within(users).getByRole('columnheader', { name: 'Технические данные' }),
    ).toBeInTheDocument();
    const row = within(users).getByText('Пётр Иванов').closest('tr') as HTMLElement;
    expect(within(row).getByText(/web 2\.14\.0 · Chrome 131, Windows/)).toBeInTheDocument();
    expect(within(row).getByText(/server 500 при загрузке файла/)).toBeInTheDocument();
  });
});

describe('вкладки: прочие клавиши и сбои', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('другая клавиша не переключает вкладку и не уводит фокус', async () => {
    const router = renderAt('/companies/c1');
    const overview = await screen.findByRole('tab', { name: 'Обзор' });
    overview.focus();
    await userEvent.keyboard('{Enter}');
    await userEvent.keyboard('a');
    expect(overview).toHaveFocus();
    expect(overview).toHaveAttribute('aria-selected', 'true');
    expect(router.state.location.search).toBe('');
  });

  it('заметка не сохранилась — сообщение, текст остаётся в поле', async () => {
    const backend = await import('../../app/api/fixtures/backend');
    vi.spyOn(backend, 'addNote').mockImplementation(() => {
      throw new Error('нет связи');
    });
    renderAt('/companies/c1?tab=contacts');
    const field = await screen.findByLabelText('Новая заметка');
    await userEvent.type(field, 'Перезвонить завтра');
    await userEvent.click(screen.getByRole('button', { name: 'Сохранить заметку' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Не удалось сохранить заметку.');
    expect(field).toHaveValue('Перезвонить завтра');
  });

  it('отказ без смены прав — так и написано, без предупреждения о задержке', async () => {
    const backend = await import('../../app/api/fixtures/backend');
    const real = backend.getCompanyPermissions('c1');
    if (!real) throw new Error('нет данных c1');
    const denials = real.denials ?? [];
    vi.spyOn(backend, 'getCompanyPermissions').mockReturnValue({
      ...real,
      denials: denials.map((d) => ({ ...d, lastChange: null, mayNotBeApplied: false })),
    });
    renderAt('/companies/c1?tab=permissions');
    expect((await screen.findAllByText('Права пользователя не менялись.')).length).toBe(
      denials.length,
    );
    expect(screen.queryByText(/могли ещё не примениться/)).toBeNull();
  });

  it.each([
    ['permissions', 'getCompanyPermissions', 'Не удалось загрузить права.'],
    ['contacts', 'getCompanyContacts', 'Не удалось загрузить обращения и заметки.'],
  ] as const)('вкладка %s не загрузилась — сообщение', async (tab, method, message) => {
    const backend = await import('../../app/api/fixtures/backend');
    vi.spyOn(backend, method).mockImplementation(() => {
      throw new Error('нет связи');
    });
    renderAt(`/companies/c1?tab=${tab}`);
    expect(await screen.findByText(message)).toHaveAttribute('role', 'alert');
  });
});
