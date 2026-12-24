import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Provider } from 'react-redux';
import { createMemoryRouter } from 'react-router';

import { App } from '../../app/App';
import { createIncident } from '../../app/api/fixtures/incidents';
import { type OperatorLevel, setOperatorLevel } from '../../app/api/fixtures/session';
import { TICKETS } from '../../app/api/fixtures/tickets';
import { routes } from '../../app/router/routes.config';
import { createStore } from '../../app/store/store';
import { BULK_LIMIT, CLOSE_REASONS, WAITING_NOTE_MAX } from '../../entities/ticket/model';
import { BulkBar } from './BulkBar';

function renderQueue(level: OperatorLevel = 'L2') {
  setOperatorLevel(level);
  const router = createMemoryRouter(routes, { initialEntries: ['/tickets'] });
  render(<App store={createStore()} router={router} />);
  return router;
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
          canLink={canLink}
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

  it('без прав на привязки — только «Сменить статус»', () => {
    expect(bar({ incident: false, problem: false })).toEqual(['Сменить статус']);
  });

  it('с правом только на проблемы — статус и проблема', () => {
    expect(bar({ incident: false, problem: true })).toEqual([
      'Сменить статус',
      'Привязать к проблеме',
    ]);
  });
});
