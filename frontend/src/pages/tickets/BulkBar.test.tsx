import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Provider } from 'react-redux';
import { createMemoryRouter } from 'react-router';

import { App } from '../../app/App';
import { consoleApi } from '../../app/api/consoleApi';
import * as backend from '../../app/api/fixtures/backend';
import { ValidationError } from '../../app/api/fixtures/errors';
import { createIncident } from '../../app/api/fixtures/incidents';
import { type OperatorLevel, setOperatorLevel } from '../../app/api/fixtures/session';
import { resetTickets, TICKETS } from '../../app/api/fixtures/tickets';
import { routes } from '../../app/router/routes.config';
import { createStore } from '../../app/store/store';
import { BULK_LIMIT, CLOSE_REASONS, WAITING_NOTE_MAX } from '../../entities/ticket/model';
import { BulkBar } from './BulkBar';

function renderQueue(level: OperatorLevel = 'L2') {
  setOperatorLevel(level);
  const router = createMemoryRouter(routes, { initialEntries: ['/tickets'] });
  const store = createStore();
  render(<App store={store} router={router} />);
  return { router, store };
}

function box(number: number): HTMLInputElement {
  return screen.getByRole('checkbox', { name: `Выбрать № ${String(number)}` });
}

function selectAll(): HTMLInputElement {
  return screen.getByRole('checkbox', { name: /Выбрать все на странице/ });
}

/** Ещё ``count`` открытых обращений видимой компании — для проверки лимита. */
function addTickets(count: number) {
  const sample = TICKETS.find((ticket) => ticket.number === 1045);
  if (!sample) {
    throw new Error('нет образца');
  }
  for (let n = 0; n < count; n += 1) {
    TICKETS.push({ ...structuredClone(sample), id: `bulk-${String(n)}`, number: 5000 + n });
  }
}

afterEach(() => {
  vi.restoreAllMocks();
  resetTickets();
  setOperatorLevel('L2');
});

describe('групповые действия в очереди (#267)', () => {
  it('панель появляется при выборе; подтверждение с числом; итог со сделанными', async () => {
    const user = userEvent.setup();
    renderQueue();
    await screen.findByRole('table');
    expect(screen.queryByRole('region', { name: 'Групповое действие' })).toBeNull();
    await user.click(box(1045));
    await user.click(box(1039));
    const bar = screen.getByRole('region', { name: 'Групповое действие' });
    expect(bar).toHaveTextContent('Выбрано: 2 из 100');
    await user.selectOptions(within(bar).getByLabelText('Причина'), CLOSE_REASONS[1]);
    await user.click(within(bar).getByRole('button', { name: 'Применить к 2 обращения' }));
    const confirm = within(bar).getByRole('alertdialog', { name: 'Подтверждение' });
    expect(confirm).toHaveTextContent(
      `Перевести 2 обращения в «Решено» с причиной «${CLOSE_REASONS[1]}»?`,
    );
    await user.click(within(confirm).getByRole('button', { name: 'Да, применить' }));
    expect(await screen.findByText('Сделано: 2. Не удалось: 0.')).toBeInTheDocument();
    // Сделанные снимаются с выбора — панель скрыта.
    expect(screen.queryByRole('region', { name: 'Групповое действие' })).toBeNull();
  });

  it('отказ по одному обращению: причина в итоге, отказавшее остаётся выбранным', async () => {
    const user = userEvent.setup();
    renderQueue();
    await screen.findByRole('table');
    await user.click(box(1045));
    await user.click(box(1017)); // решённое: в «В работе» не переводится
    const bar = screen.getByRole('region', { name: 'Групповое действие' });
    await user.selectOptions(within(bar).getByLabelText('Новый статус'), 'in_progress');
    await user.click(within(bar).getByRole('button', { name: /Применить к/ }));
    await user.click(screen.getByRole('button', { name: 'Да, применить' }));
    const outcome = await screen.findByText('Сделано: 1. Не удалось: 1.');
    expect(outcome.closest('[role="status"]')).toHaveTextContent('№ 1017:');
    expect(box(1017)).toBeChecked();
    expect(box(1045)).not.toBeChecked();
  });

  it('привязка к инциденту предупреждает о смене статуса', async () => {
    setOperatorLevel('lead');
    createIncident({
      severity: 1, title: 'Сметы не открываются', notice: 'Сметы недоступны.',
      description: '', template: '', section: null, problem: null,
    }); // prettier-ignore
    const user = userEvent.setup();
    renderQueue();
    await screen.findByRole('table');
    await user.click(box(1045));
    const bar = screen.getByRole('region', { name: 'Групповое действие' });
    await user.selectOptions(within(bar).getByLabelText('Действие'), 'incident');
    await user.selectOptions(
      await within(bar).findByLabelText('Инцидент'),
      await within(bar).findByRole('option', { name: /INC-1/ }),
    );
    await user.click(within(bar).getByRole('button', { name: 'Применить к 1 обращение' }));
    expect(within(bar).getByRole('alertdialog')).toHaveTextContent(
      'Привязать 1 обращение к INC-1? Они перейдут в «Ждём специалиста» с заметкой «Инцидент INC-1».',
    );
    await user.click(screen.getByRole('button', { name: 'Да, применить' }));
    expect(await screen.findByText('Сделано: 1. Не удалось: 0.')).toBeInTheDocument();
  });

  it('«выбрать все» при строках больше лимита берёт первые 100 и говорит об этом', async () => {
    addTickets(BULK_LIMIT + 20);
    const user = userEvent.setup();
    renderQueue();
    await screen.findByRole('table');
    // Сначала видно 50 строк: показываем ещё, пока не станет больше 100.
    await user.click(await screen.findByRole('button', { name: /Показать ещё/ }));
    await user.click(await screen.findByRole('button', { name: /Показать ещё/ }));
    const rows = await screen.findAllByRole('checkbox', { name: /Выбрать № / });
    expect(rows.length).toBeGreaterThan(BULK_LIMIT);
    await user.click(selectAll());
    expect(screen.getByRole('region', { name: 'Групповое действие' })).toHaveTextContent(
      'Выбрано: 100 из 100',
    );
    expect(
      screen.getByText(`Выбрано 100 из ${String(rows.length)} на странице — больше за раз нельзя.`),
    ).toBeInTheDocument();
    const rest = rows.filter((row) => !(row as HTMLInputElement).checked);
    expect(rest.length).toBe(rows.length - BULK_LIMIT);
    expect(rest.every((row) => (row as HTMLInputElement).disabled)).toBe(true);
    // Повторное нажатие снимает весь выбор.
    await user.click(selectAll());
    expect(screen.queryByRole('region', { name: 'Групповое действие' })).toBeNull();
  });

  it('при немногих строках «выбрать все» отмечает все; один снятый — промежуточное', async () => {
    const user = userEvent.setup();
    renderQueue();
    await screen.findByRole('table');
    await user.click(selectAll());
    const rows = screen.getAllByRole('checkbox', { name: /Выбрать № / });
    expect(rows.every((row) => (row as HTMLInputElement).checked)).toBe(true);
    expect(screen.queryByText(/больше за раз нельзя/)).toBeNull();
    await user.click(rows[0] as HTMLElement);
    expect(selectAll().indeterminate).toBe(true);
  });

  it('смена фильтра сбрасывает выбор', async () => {
    const user = userEvent.setup();
    renderQueue();
    await screen.findByRole('table');
    await user.click(box(1045));
    await user.selectOptions(screen.getByLabelText('Статус'), 'new');
    await screen.findByRole('checkbox', { name: 'Выбрать № 1045' });
    expect(box(1045)).not.toBeChecked();
    expect(screen.queryByRole('region', { name: 'Групповое действие' })).toBeNull();
  });

  it('строка, пропавшая после перезапроса очереди, выпадает из выбора', async () => {
    const user = userEvent.setup();
    renderQueue();
    await screen.findByRole('table');
    await user.click(box(1045));
    await user.click(box(1039));
    // Пока выбирали, компания 1039 ушла из области сотрудника: сервер его больше не отдаёт.
    const gone = TICKETS.find((row) => row.number === 1039);
    if (gone) {
      gone.companyId = 'x1';
    }
    const bar = screen.getByRole('region', { name: 'Групповое действие' });
    await user.selectOptions(within(bar).getByLabelText('Новый статус'), 'in_progress');
    await user.click(within(bar).getByRole('button', { name: /Применить к/ }));
    await user.click(screen.getByRole('button', { name: 'Да, применить' }));
    expect(await screen.findByText('Сделано: 1. Не удалось: 1.')).toBeInTheDocument();
    // Отказавшее осталось бы выбранным, но после перезапроса строки нет — и выбора тоже.
    await waitFor(() => {
      expect(screen.queryByRole('checkbox', { name: 'Выбрать № 1039' })).toBeNull();
    });
    expect(screen.queryByRole('region', { name: 'Групповое действие' })).toBeNull();
  });
});

describe('итог и выбор: доступность и мелочи (#280)', () => {
  function outcomeBox(): HTMLElement {
    const box = document.querySelector<HTMLElement>('[role="status"][tabindex="-1"]');
    if (!box) {
      throw new Error('нет контейнера итога');
    }
    return box;
  }

  async function closeTwo(user: ReturnType<typeof userEvent.setup>) {
    await user.click(box(1045));
    await user.click(box(1039));
    const bar = screen.getByRole('region', { name: 'Групповое действие' });
    await user.selectOptions(within(bar).getByLabelText('Причина'), CLOSE_REASONS[1]);
    await user.click(within(bar).getByRole('button', { name: /Применить к/ }));
    await user.click(screen.getByRole('button', { name: 'Да, применить' }));
    await screen.findByText('Сделано: 2. Не удалось: 0.');
  }

  it('контейнер итога есть всегда; итог внутри него; фокус переходит на него', async () => {
    const user = userEvent.setup();
    renderQueue();
    await screen.findByRole('table');
    const container = outcomeBox();
    expect(container).toBeEmptyDOMElement();
    await closeTwo(user);
    expect(outcomeBox()).toBe(container);
    expect(container).toHaveTextContent('Сделано: 2. Не удалось: 0.');
    expect(document.activeElement).toBe(container);
  });

  it('«Скрыть итог» очищает контейнер, оставляет его в DOM и фокус на нём', async () => {
    const user = userEvent.setup();
    renderQueue();
    await screen.findByRole('table');
    await closeTwo(user);
    await user.click(screen.getByRole('button', { name: 'Скрыть итог' }));
    const container = outcomeBox();
    expect(container).toBeEmptyDOMElement();
    expect(document.activeElement).toBe(container);
  });

  it('итог не гаснет при выборе строк и убирается «Снять выбор»; фокус на «Выбрать все»', async () => {
    const user = userEvent.setup();
    renderQueue();
    await screen.findByRole('table');
    await closeTwo(user);
    await user.click(box(1042));
    expect(outcomeBox()).toHaveTextContent('Сделано: 2.');
    await user.click(screen.getByRole('button', { name: 'Снять выбор' }));
    expect(outcomeBox()).toBeEmptyDOMElement();
    expect(document.activeElement).toBe(selectAll());
  });

  it('вернувшаяся после перезапроса строка не выбрана', async () => {
    const user = userEvent.setup();
    renderQueue();
    await screen.findByRole('table');
    await user.click(box(1045));
    await user.click(box(1039));
    const gone = TICKETS.find((row) => row.number === 1039);
    if (!gone) {
      throw new Error('нет 1039');
    }
    const company = gone.companyId;
    gone.companyId = 'x1';
    const bar = screen.getByRole('region', { name: 'Групповое действие' });
    await user.selectOptions(within(bar).getByLabelText('Новый статус'), 'in_progress');
    await user.click(within(bar).getByRole('button', { name: /Применить к/ }));
    await user.click(screen.getByRole('button', { name: 'Да, применить' }));
    await waitFor(() => {
      expect(screen.queryByRole('checkbox', { name: 'Выбрать № 1039' })).toBeNull();
    });
    // Строка вернулась в область сотрудника; следующий перезапрос её покажет — невыбранной.
    gone.companyId = company;
    await user.click(box(1045));
    const again = screen.getByRole('region', { name: 'Групповое действие' });
    await user.selectOptions(within(again).getByLabelText('Новый статус'), 'waiting_user');
    await user.click(within(again).getByRole('button', { name: /Применить к/ }));
    await user.click(screen.getByRole('button', { name: 'Да, применить' }));
    expect(await screen.findByRole('checkbox', { name: 'Выбрать № 1039' })).not.toBeChecked();
  });

  it('возврат к прежнему фильтру не возвращает выбор', async () => {
    const user = userEvent.setup();
    renderQueue();
    await screen.findByRole('table');
    await user.click(box(1045));
    await user.selectOptions(screen.getByLabelText('Статус'), 'new');
    await screen.findByRole('table');
    await user.selectOptions(screen.getByLabelText('Статус'), '');
    expect(await screen.findByRole('checkbox', { name: 'Выбрать № 1045' })).not.toBeChecked();
  });

  it('заметка «кого ждём» ограничена как на сервере', async () => {
    const user = userEvent.setup();
    renderQueue();
    await screen.findByRole('table');
    await user.click(box(1045));
    const bar = screen.getByRole('region', { name: 'Групповое действие' });
    await user.selectOptions(within(bar).getByLabelText('Новый статус'), 'waiting_staff');
    expect(within(bar).getByLabelText(/Заметка, кого ждём/)).toHaveAttribute(
      'maxLength',
      String(WAITING_NOTE_MAX),
    );
  });
});

describe('BulkBar: действия по правам (#280)', () => {
  function bar(canLink: { incident: boolean; problem: boolean }) {
    render(
      <Provider store={createStore()}>
        <BulkBar
          ids={['a']}
          rows={[{ id: 'a', number: 1, createdAt: '2026-12-01T00:00:00Z' }]}
          canLink={canLink}
          canAssign={false}
          onDone={() => {}}
          onRun={() => {}}
          onClear={() => {}}
        />
      </Provider>,
    );
    return screen
      .getAllByRole('option')
      .filter((option) => option.closest('label')?.textContent.startsWith('Действие'))
      .map((option) => option.textContent);
  }

  it('без прав на привязки — смена статуса и объединение (#277), без привязок', () => {
    expect(bar({ incident: false, problem: false })).toEqual([
      'Сменить статус',
      'Объединить в одно',
    ]);
  });

  it('с правом только на проблемы — статус и проблема', () => {
    expect(bar({ incident: false, problem: true })).toEqual([
      'Сменить статус',
      'Привязать к проблеме',
      'Объединить в одно',
    ]);
  });
});

describe('объединение дублей (#277)', () => {
  async function chooseMerge(user: ReturnType<typeof userEvent.setup>) {
    await user.click(box(1045));
    await user.click(box(1039));
    const bar = screen.getByRole('region', { name: 'Групповое действие' });
    await user.selectOptions(within(bar).getByLabelText('Действие'), 'merge');
    return bar;
  }

  it('подтверждение для трёх выбранных считает два дубля (#302)', async () => {
    const user = userEvent.setup();
    renderQueue();
    await screen.findByRole('table');
    await user.click(box(1042));
    const bar = await chooseMerge(user);
    await user.click(within(bar).getByRole('button', { name: 'Применить к 3 обращения' }));
    expect(within(bar).getByRole('alertdialog', { name: 'Подтверждение' })).toHaveTextContent(
      'Основное остаётся, ещё 2 обращения будут закрыты как дубли, клиенту придёт письмо.',
    );
  });

  it('основное по умолчанию — самое раннее; подтверждение называет его и письмо клиенту', async () => {
    const user = userEvent.setup();
    renderQueue();
    await screen.findByRole('table');
    const bar = await chooseMerge(user);
    // 1039 создано раньше 1045.
    expect(within(bar).getByLabelText('Основное обращение')).toHaveDisplayValue('№ 1039');
    await user.click(within(bar).getByRole('button', { name: 'Применить к 2 обращения' }));
    expect(within(bar).getByRole('alertdialog', { name: 'Подтверждение' })).toHaveTextContent(
      'Объединить 2 обращения в № 1039? Основное остаётся, ещё 1 обращение будет закрыто как дубль, клиенту придёт письмо.',
    );
    await user.click(screen.getByRole('button', { name: 'Да, применить' }));
    // Итог — в постоянном контейнере #280, фокус на нём.
    const outcome = await screen.findByText('Сделано: 1. Не удалось: 0.');
    const container = outcome.closest('[role="status"]');
    expect(container).not.toBeNull();
    expect(document.activeElement).toBe(container);
    const main = TICKETS.find((row) => row.number === 1039);
    const duplicate = TICKETS.find((row) => row.number === 1045);
    expect(duplicate).toMatchObject({ status: 'closed', closeReason: 'Дубликат' });
    expect(duplicate?.mergedInto?.number).toBe(1039);
    expect(main?.merged.map((row) => row.number)).toEqual([1045]);
  });

  it('другое основное можно выбрать; одно выбранное — объединять нечего', async () => {
    const user = userEvent.setup();
    renderQueue();
    await screen.findByRole('table');
    const bar = await chooseMerge(user);
    await user.selectOptions(within(bar).getByLabelText('Основное обращение'), '№ 1045');
    await user.click(within(bar).getByRole('button', { name: 'Применить к 2 обращения' }));
    expect(screen.getByRole('alertdialog', { name: 'Подтверждение' })).toHaveTextContent(
      'в № 1045?',
    );
    await user.click(screen.getByRole('button', { name: 'Отмена' }));
    await user.click(box(1039));
    expect(within(bar).getByText('Выберите два обращения или больше.')).toBeInTheDocument();
    expect(within(bar).getByRole('button', { name: /Применить к/ })).toBeDisabled();
  });

  it('другой автор — отказ по этому обращению в итоге', async () => {
    const user = userEvent.setup();
    renderQueue();
    await screen.findByRole('table');
    await user.click(box(1045));
    await user.click(box(1042));
    const bar = screen.getByRole('region', { name: 'Групповое действие' });
    await user.selectOptions(within(bar).getByLabelText('Действие'), 'merge');
    await user.selectOptions(within(bar).getByLabelText('Основное обращение'), '№ 1045');
    await user.click(within(bar).getByRole('button', { name: /Применить к/ }));
    await user.click(screen.getByRole('button', { name: 'Да, применить' }));
    expect(await screen.findByText('Сделано: 0. Не удалось: 1.')).toBeInTheDocument();
    expect(
      screen.getByText('№ 1042: Другой автор: объединяются только обращения одного клиента'),
    ).toBeInTheDocument();
  });
});

describe('исполнитель группе (#285, П5)', () => {
  it('аккаунт-менеджеру действие не предлагается', async () => {
    const user = userEvent.setup();
    renderQueue();
    await screen.findByRole('table');
    await user.click(box(1045));
    expect(screen.queryByRole('option', { name: 'Назначить исполнителя' })).toBeNull();
  });

  /** Выбрать одно обращение и действие «Назначить исполнителя». */
  async function begin() {
    const user = userEvent.setup();
    const { store } = renderQueue('lead');
    await screen.findByRole('table');
    await user.click(box(1045));
    const bar = screen.getByRole('region', { name: 'Групповое действие' });
    await user.selectOptions(within(bar).getByLabelText('Действие'), 'Назначить исполнителя');
    return { user, bar, store };
  }

  async function ask({ user, bar }: Awaited<ReturnType<typeof begin>>) {
    await within(bar).findByRole('option', { name: 'Инженер Пётр (инженер)' });
    await user.selectOptions(
      within(bar).getByLabelText('Новый исполнитель'),
      'Инженер Пётр (инженер)',
    );
    await user.click(within(bar).getByRole('button', { name: /^Применить/ }));
  }

  it('список не загрузился: сообщение и повтор', async () => {
    const failing = vi.spyOn(backend, 'getTicketAssignees').mockImplementation(() => {
      throw new Error('нет связи');
    });
    const { user, bar } = await begin();
    expect(await within(bar).findByRole('alert')).toHaveTextContent('Не удалось загрузить список');
    failing.mockRestore();
    await user.click(within(bar).getByRole('button', { name: 'Загрузить ещё раз' }));
    await within(bar).findByRole('option', { name: 'Инженер Пётр (инженер)' });
    expect(within(bar).queryByRole('alert')).toBeNull();
  });

  /** Второй потребитель того же списка — отбор очереди: его обновление приходит и сюда. */
  function update(
    { store }: Awaited<ReturnType<typeof begin>>,
    people: ReturnType<typeof backend.getTicketAssignees>,
  ) {
    vi.spyOn(backend, 'getTicketAssignees').mockReturnValue(people);
    act(() => {
      void store.dispatch(
        consoleApi.endpoints.getTicketAssignees.initiate(undefined, { forceRefetch: true }),
      );
    });
  }

  it('ушедших и руководителей в списке нет: передать им нельзя (#326)', async () => {
    const started = await begin();
    update(started, [
      ...(backend.getTicketAssignees() ?? []),
      { ...backend.LEFT_ENGINEER, role: 'engineer', active: false },
    ]);
    await screen.findByRole('option', { name: 'Инженер Семён (не работает с обращениями)' });
    const select = within(started.bar).getByLabelText('Новый исполнитель');
    await within(select).findByRole('option', { name: 'Инженер Пётр (инженер)' });
    expect(within(select).queryByRole('option', { name: /Семён|Лидия/ })).toBeNull();
  });

  const LOST = /Выбранного больше нет в списке/;

  it('пояснение о пропавшем уходит с первой правкой и у других действий не всплывает', async () => {
    const started = await begin();
    await ask(started);
    const { user, bar } = started;
    update(started, []);
    expect(await within(bar).findByText(LOST)).toBeInTheDocument();
    await user.selectOptions(within(bar).getByLabelText('Действие'), 'Сменить статус');
    expect(within(bar).queryByText(LOST)).toBeNull();
    await user.selectOptions(within(bar).getByLabelText('Новый статус'), 'Ждём специалиста');
    expect(within(bar).getByRole('button', { name: /^Применить/ })).toBeDisabled();
    expect(within(bar).queryByText(LOST)).toBeNull();
  });

  it('сотрудник вернулся и пропал снова: пояснение гаснет, затем фокус опять на нём', async () => {
    const started = await begin();
    const all = backend.getTicketAssignees();
    await ask(started);
    const { user, bar } = started;
    update(started, []);
    expect(await within(bar).findByText(LOST)).toHaveFocus();
    update(started, all);
    await waitFor(() => {
      expect(within(bar).queryByText(LOST)).toBeNull();
    });
    await user.click(within(bar).getByRole('button', { name: /^Применить/ }));
    update(started, []);
    expect(await within(bar).findByText(LOST)).toHaveFocus();
  });

  it('подтверждение закрылось, а человек уже в другом поле: фокус не отбирается', async () => {
    const started = await begin();
    await ask(started);
    const elsewhere = screen.getByLabelText('Создано');
    elsewhere.focus();
    update(started, []);
    expect(await within(started.bar).findByText(LOST)).toBeInTheDocument();
    expect(elsewhere).toHaveFocus();
  });

  it('сотрудник пропал из свежего списка: подтверждение закрывается', async () => {
    const started = await begin();
    await ask(started);
    const { bar } = started;
    expect(within(bar).getByRole('alertdialog')).toHaveTextContent('Инженер Пётр');
    const rest = (backend.getTicketAssignees() ?? []).filter((row) => row.id !== 'st3');
    update(started, rest);
    await waitFor(() => {
      expect(within(bar).queryByRole('alertdialog')).toBeNull();
    });
    expect(within(bar).getByRole('button', { name: /^Применить/ })).toBeDisabled();
    expect(within(bar).getByRole('alert')).toHaveTextContent('Выбранного больше нет в списке');
    expect(within(bar).getByRole('alert')).toHaveFocus();
  });

  it('имитация, как сервер, отказывает не руководителю', () => {
    setOperatorLevel('L2');
    expect(() =>
      backend.bulkTickets({ ids: ['t4'], action: 'assignee', assignee: 'st3', assigneeNote: '' }),
    ).toThrow('Исполнителя меняет руководитель');
  });

  it('негодный сотрудник — отказ на весь запрос, выбор остаётся', async () => {
    const started = await begin();
    await ask(started);
    vi.spyOn(backend, 'bulkTickets').mockImplementation(() => {
      throw new ValidationError('Нужен действующий сотрудник');
    });
    await started.user.click(screen.getByRole('button', { name: 'Да, применить' }));
    expect(await screen.findByText('Нужен действующий сотрудник')).toBeInTheDocument();
    expect(box(1045)).toBeChecked();
    expect(screen.queryByText(/^Сделано/)).toBeNull();
  });

  it('имитация: негодный сотрудник — отказ, а не построчный итог', () => {
    setOperatorLevel('lead');
    expect(() =>
      backend.bulkTickets({ action: 'assignee', ids: ['t4'], assignee: 'lead1', assigneeNote: '' }),
    ).toThrow('Нужен действующий');
  });

  it('руководитель передаёт группу; прежнему исполнителю — без изменений', async () => {
    const user = userEvent.setup();
    setOperatorLevel('lead');
    const [first, second] = TICKETS.filter((ticket) => [1045, 1039].includes(ticket.number));
    if (!first || !second) throw new Error('нет обращений');
    backend.reassignTicket({ id: first.id, assignee: 'st3', assigneeNote: '' });
    renderQueue('lead');
    await screen.findByRole('table');
    await user.click(box(1045));
    await user.click(box(1039));
    const bar = screen.getByRole('region', { name: 'Групповое действие' });
    await user.selectOptions(within(bar).getByLabelText('Действие'), 'Назначить исполнителя');
    const select = within(bar).getByLabelText('Новый исполнитель');
    await within(select).findByRole('option', { name: 'Инженер Пётр (инженер)' });
    expect(within(select).queryByRole('option', { name: /руководитель/ })).toBeNull();
    const apply = within(bar).getByRole('button', { name: 'Применить к 2 обращения' });
    expect(apply).toBeDisabled();
    await user.selectOptions(select, 'Инженер Пётр (инженер)');
    await user.type(within(bar).getByLabelText(/Заметка исполнителю/), 'Разберите вместе');
    await user.click(apply);
    const confirm = within(bar).getByRole('alertdialog', { name: 'Подтверждение' });
    expect(confirm).toHaveTextContent(
      'Передать 2 обращения? Новый исполнитель — Инженер Пётр (инженер).',
    );
    await user.click(within(confirm).getByRole('button', { name: 'Да, применить' }));
    expect(
      await screen.findByText('Сделано: 2 (из них без изменений: 1). Не удалось: 0.'),
    ).toBeInTheDocument();
    expect(first.history.at(-1)?.note).toBe('');
    expect(second.history.at(-1)).toMatchObject({
      kind: 'assignee',
      after: 'Инженер Пётр',
      note: 'Разберите вместе',
    });
  });
});
