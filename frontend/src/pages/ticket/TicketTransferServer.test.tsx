import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createMemoryRouter } from 'react-router';

import { App } from '../../app/App';
import * as backend from '../../app/api/fixtures/backend';
import { routes } from '../../app/router/routes.config';
import { createStore } from '../../app/store/store';

// Передача обращения (#285, П4) при медленных ответах сервера: порядок ответов задаёт тест.

const ME = { id: 'op', fullName: 'Анна', role: 'operator', sessionUntil: '2027-12-15T16:00:00Z' };
const URL_T4 = '/api/v1/tickets/t4/';
const PREVIEW = `${URL_T4}transfer/`;
const QUEUE = {
  count: 0,
  counts: { mine: 0, overdue: 0, night: 0, specialist: 0 },
  next: null,
  previous: null,
  results: [],
};

interface Answer {
  status?: number;
  body: unknown;
}
type Handler = (query: URLSearchParams) => Answer | Promise<Answer>;

const GONE: Answer = { status: 404, body: { detail: 'Не найдено.' } };
let handlers: Record<string, Handler>;
let calls: string[];
let bodies: Record<string, unknown>;

/** Ответ, который тест отпускает сам. */
function held() {
  let release: (answer: Answer) => void = () => undefined;
  const answer = new Promise<Answer>((resolve) => {
    release = resolve;
  });
  return { answer, release };
}

function moving(queue: string, assigneeName: string): Answer {
  return { body: { moves: true, queue, assigneeName } };
}

function open(entries = ['/tickets/t4']) {
  const router = createMemoryRouter(routes, { initialEntries: entries });
  render(<App store={createStore()} router={router} />);
  return router;
}

async function pickType(label: string) {
  await userEvent.selectOptions(await screen.findByLabelText('Тип'), label);
}

const save = (name = 'Сохранить и передать') => screen.getByRole('button', { name });

beforeEach(() => {
  const ticket = backend.getTicket('t4');
  vi.stubEnv('VITE_CONSOLE_API', 'server');
  calls = [];
  bodies = {};
  handlers = {
    'GET /api/v1/me/': () => ({ body: ME }),
    'GET /api/v1/product-sections/': () => ({ body: [] }),
    'GET /api/v1/tickets/': () => ({ body: QUEUE }),
    [`GET ${URL_T4}`]: () => ({ body: ticket }),
    [`GET ${PREVIEW}`]: () => moving('technical', 'Пётр'),
  };
  vi.stubGlobal(
    'fetch',
    vi.fn(async (request: Request) => {
      const url = new URL(request.url);
      const key = `${request.method} ${url.pathname}`;
      calls.push(key);
      if (request.method !== 'GET') {
        bodies[key] = await request.clone().json();
      }
      const answer = (await handlers[key]?.(url.searchParams)) ?? GONE;
      return new Response(JSON.stringify(answer.body), {
        status: answer.status ?? 200,
        headers: { 'Content-Type': 'application/json' },
      });
    }),
  );
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

describe('предпросмотр', () => {
  it('для нового типа не показывает ответ для прежнего', async () => {
    const second = held();
    handlers[`GET ${PREVIEW}`] = (query) =>
      query.get('type') === 'commercial' ? second.answer : moving('technical', 'Пётр');
    open();
    await pickType('Технический вопрос');
    await screen.findByText(/уйдёт: Техническая, исполнитель Пётр/);
    await pickType('Коммерческий вопрос');
    expect(screen.queryByText(/Обращение уйдёт/)).toBeNull();
    expect(save('Сохранить')).toBeDisabled();
    second.release(moving('commercial', 'Кира'));
    expect(await screen.findByText(/уйдёт: Коммерческая, исполнитель Кира/)).toBeInTheDocument();
  });

  it('при повторном выборе того же типа спрашивает заново и ждёт ответа', async () => {
    open();
    await pickType('Технический вопрос');
    await screen.findByText(/исполнитель Пётр/);
    await pickType('Консультация');
    const again = held();
    handlers[`GET ${PREVIEW}`] = () => again.answer;
    await pickType('Технический вопрос');
    expect(await screen.findByText(/Проверяем, куда уйдёт/)).toBeInTheDocument();
    expect(screen.queryByText(/исполнитель Пётр/)).toBeNull();
    again.release(moving('technical', 'Ольга'));
    expect(await screen.findByText(/исполнитель Ольга/)).toBeInTheDocument();
  });

  it('после сбоя повторяется кнопкой', async () => {
    handlers[`GET ${PREVIEW}`] = () => ({ status: 503, body: {} });
    open();
    await pickType('Технический вопрос');
    const retry = await screen.findByRole('button', { name: 'Проверить ещё раз' });
    handlers[`GET ${PREVIEW}`] = () => moving('technical', 'Пётр');
    await userEvent.click(retry);
    expect(await screen.findByText(/исполнитель Пётр/)).toBeInTheDocument();
  });
});

describe('сохранение', () => {
  it('пока карточка перечитывается, форма не отправляется — ни до, ни после', async () => {
    open(['/', '/tickets/t4']);
    await pickType('Технический вопрос');
    await userEvent.type(await screen.findByLabelText('Почему передаёте'), 'Сбой');
    const before = held();
    const ticket = backend.getTicket('t4');
    handlers[`POST ${URL_T4}reply/`] = () => ({ body: ticket });
    handlers[`GET ${URL_T4}`] = () => before.answer;
    await userEvent.type(screen.getByLabelText('Ответ пользователю'), 'Смотрим');
    await userEvent.click(save('Отправить ответ'));
    await waitFor(() => {
      expect(save()).toBeDisabled();
    });
    before.release({ body: ticket });
    await waitFor(() => {
      expect(save()).toBeEnabled();
    });

    const after = held();
    handlers[`GET ${URL_T4}`] = () => after.answer;
    handlers[`PATCH ${URL_T4}`] = () => ({
      body: { ...ticket, type: 'technical', queue: 'technical' },
    });
    await userEvent.click(save());
    await waitFor(() => {
      expect(calls).toContain(`PATCH ${URL_T4}`);
    });
    await userEvent.click(save());
    expect(save()).toBeDisabled();
    expect(calls.filter((call) => call.startsWith('PATCH'))).toHaveLength(1);
    after.release(GONE);
    expect(await screen.findByText('Обращение передано: Техническая.')).toHaveFocus();
  });

  it('фокус встаёт на сообщение о передаче в тот же миг, когда оно появилось (#342)', async () => {
    const ticket = backend.getTicket('t4');
    handlers[`PATCH ${URL_T4}`] = () => {
      handlers[`GET ${URL_T4}`] = () => GONE;
      return { body: { ...ticket, type: 'technical', queue: 'technical' } };
    };
    open();
    await pickType('Технический вопрос');
    await userEvent.type(await screen.findByLabelText('Почему передаёте'), 'Сбой');

    const text = 'Обращение передано: Техническая.';
    const focused: (Element | null)[] = [];
    const observer = new MutationObserver(() => {
      if (focused.length === 0 && screen.queryByText(text)) {
        focused.push(document.activeElement);
      }
    });
    observer.observe(document.body, { childList: true, subtree: true });
    try {
      await userEvent.click(save());
      const notice = await screen.findByText(text);
      expect(focused).toEqual([notice]);
    } finally {
      observer.disconnect();
    }
  });

  it('после сохранения ждёт новую карточку, даже если висит другой запрос страницы', async () => {
    const other = held();
    handlers[`GET ${URL_T4}kb-suggestions/`] = () => other.answer;
    open();
    await pickType('Технический вопрос');
    await userEvent.type(await screen.findByLabelText('Почему передаёте'), 'Сбой');
    const ticket = backend.getTicket('t4');
    handlers[`PATCH ${URL_T4}`] = () => {
      handlers[`GET ${URL_T4}`] = () => GONE;
      return { body: { ...ticket, type: 'technical', queue: 'technical' } };
    };
    const loaded = calls.filter((call) => call === `GET ${URL_T4}`).length;
    await userEvent.click(save());
    await waitFor(() => {
      expect(calls).toContain(`PATCH ${URL_T4}`);
    });
    await new Promise((done) => setTimeout(done, 50)); // ответ PATCH обработан
    // Карточка ещё не перечитана, а отправить по прежним данным уже нельзя.
    expect(calls.filter((call) => call === `GET ${URL_T4}`)).toHaveLength(loaded);
    expect(save()).toBeDisabled();
    other.release({ body: [] });
    // Прежний ответ карточки не стёр память о передаче: сообщение, а не «не найдено».
    expect(await screen.findByText('Обращение передано: Техническая.')).toBeInTheDocument();
  });

  it('часы ушли назад: после перечитывания кнопка снова работает', async () => {
    const ticket = backend.getTicket('t4');
    const real = Date.now.bind(Date);
    handlers[`PATCH ${URL_T4}`] = () => {
      vi.spyOn(Date, 'now').mockImplementation(() => real() - 5000);
      return { body: ticket };
    };
    open();
    await userEvent.selectOptions(await screen.findByLabelText('Статус'), 'В работе');
    await userEvent.click(save('Сохранить'));
    await waitFor(() => {
      expect(calls.filter((call) => call === `GET ${URL_T4}`)).toHaveLength(2);
    });
    await waitFor(() => {
      expect(save('Сохранить')).toBeEnabled();
    });
  });

  it('второй щелчок, пока сохранение идёт, ничего не отправляет', async () => {
    const patch = held();
    handlers[`PATCH ${URL_T4}`] = () => patch.answer;
    open();
    await pickType('Технический вопрос');
    await userEvent.type(await screen.findByLabelText('Почему передаёте'), 'Сбой');
    await userEvent.dblClick(save());
    expect(save()).toBeDisabled();
    expect(calls.filter((call) => call.startsWith('PATCH'))).toHaveLength(1);
    patch.release({ status: 400, body: { detail: 'Отказ' } });
    expect(await screen.findByText('Отказ')).toBeInTheDocument();
    expect(save()).toBeEnabled();
  });

  it('вернули прежний тип, а сервер отказал: только сообщение об отказе', async () => {
    const patch = held();
    handlers[`PATCH ${URL_T4}`] = () => patch.answer;
    open();
    await pickType('Технический вопрос');
    await userEvent.type(await screen.findByLabelText('Почему передаёте'), 'Сбой');
    await userEvent.click(save());
    await pickType('Консультация');
    patch.release({ status: 400, body: { detail: 'Правила очередей изменились' } });
    expect(await screen.findByText('Правила очередей изменились')).toBeInTheDocument();
  });

  it('доступ после решения остался, а пропал позже: прежнее «решено» не показывается', async () => {
    const ticket = backend.getTicket('t4');
    const resolved = { ...ticket, status: 'resolved', closeReason: 'Дана инструкция' };
    handlers[`PATCH ${URL_T4}`] = async () => {
      handlers[`GET ${URL_T4}`] = () => ({ body: resolved });
      await new Promise((done) => setTimeout(done, 5));
      return { body: resolved };
    };
    open();
    await userEvent.selectOptions(await screen.findByLabelText('Статус'), 'Решено');
    await userEvent.selectOptions(screen.getByLabelText('Причина закрытия'), 'Дана инструкция');
    await userEvent.click(save('Сохранить'));
    await screen.findByText(/· Решено ·/);
    await waitFor(() => {
      expect(screen.getByLabelText('Статус')).toHaveValue('resolved');
    });

    handlers[`GET ${URL_T4}`] = () => GONE;
    handlers[`POST ${URL_T4}reply/`] = () => ({ body: resolved });
    await userEvent.type(screen.getByLabelText('Ответ пользователю'), 'Ещё вопрос?');
    await userEvent.click(save('Отправить ответ'));
    await waitFor(() => {
      expect(screen.queryByLabelText('Статус')).toBeNull();
    });
    expect(screen.queryByText(/доступ к нему закончился/)).toBeNull();
  });
});

describe('исполнитель (П5)', () => {
  const PUT = `PUT ${URL_T4}assignee/`;
  const sent = () => calls.filter((call) => call === PUT).length;
  const assign = () => screen.getByRole('button', { name: 'Назначить' });
  const after = () => ({ ...backend.getTicket('t4'), assigneeId: 'e1', assigneeName: 'Пётр' });

  async function choose() {
    await screen.findByRole('option', { name: 'Пётр (инженер)' });
    await userEvent.selectOptions(screen.getByLabelText('Новый исполнитель'), 'Пётр (инженер)');
  }

  beforeEach(() => {
    handlers['GET /api/v1/me/'] = () => ({ body: { ...ME, role: 'lead' } });
    handlers['GET /api/v1/tickets/assignees/'] = () => ({
      body: [{ id: 'e1', fullName: 'Пётр', role: 'engineer', active: true }],
    });
  });

  it('пока карточка не перечитана, второй раз не назначить', async () => {
    const other = held();
    handlers[`GET ${URL_T4}kb-suggestions/`] = () => other.answer;
    handlers[PUT] = () => {
      handlers[`GET ${URL_T4}`] = () => ({ body: after() });
      return { body: after() };
    };
    open();
    await choose();
    await userEvent.click(assign());
    expect(await screen.findByText('Сохранено, обновляем карточку…')).toBeInTheDocument();
    expect(screen.getByText(/^Исполнитель:/)).toHaveFocus();
    await choose();
    expect(assign()).toBeDisabled();
    other.release({ body: [] });
    expect(await screen.findByText('Исполнитель: Пётр')).toBeInTheDocument();
    expect(screen.queryByText('Сохранено, обновляем карточку…')).toBeNull();
    expect(sent()).toBe(1);
  });

  it('назначено, а карточка не перечиталась: сообщение и повтор', async () => {
    handlers[PUT] = () => {
      handlers[`GET ${URL_T4}`] = () => ({ status: 503, body: {} });
      return { body: after() };
    };
    open();
    await choose();
    await userEvent.click(assign());
    expect(await screen.findByText(/^Сохранено. Карточку обновить не удалось/)).toBeVisible();
    handlers[`GET ${URL_T4}`] = () => ({ body: after() });
    await userEvent.click(screen.getByRole('button', { name: 'Обновить карточку' }));
    expect(await screen.findByText('Исполнитель: Пётр')).toBeInTheDocument();
    expect(screen.queryByText(/Карточку обновить не удалось/)).toBeNull();
    // Кнопки уже нет, но место на странице не потеряно.
    expect(document.activeElement).toHaveAttribute('role', 'status');
  });

  it('пока назначение идёт, руководитель пишет ответ: фокус остаётся в поле', async () => {
    const put = held();
    handlers[PUT] = () => put.answer;
    open();
    await choose();
    await userEvent.click(assign());
    const reply = screen.getByRole('textbox', { name: /Ответ пользователю/ });
    await userEvent.type(reply, 'Добр');
    handlers[`GET ${URL_T4}`] = () => ({ body: after() });
    put.release({ body: after() });
    expect(await screen.findByText('Исполнитель: Пётр')).toBeInTheDocument();
    expect(reply).toHaveFocus();
    expect(reply).toHaveValue('Добр');
  });

  it('второй щелчок ничего не шлёт; после отказа выбор и заметка на месте', async () => {
    const put = held();
    handlers[PUT] = () => put.answer;
    open();
    await choose();
    await userEvent.type(screen.getByLabelText('Заметка исполнителю'), 'Срочно');
    await userEvent.dblClick(assign());
    expect(assign()).toBeDisabled();
    expect(sent()).toBe(1);
    put.release({ status: 400, body: { detail: 'Отказ' } });
    expect(await screen.findByText('Отказ')).toBeInTheDocument();
    expect(screen.getByLabelText('Новый исполнитель')).toHaveValue('e1');
    expect(screen.getByLabelText('Заметка исполнителю')).toHaveValue('Срочно');
  });

  it('список — для этого обращения; назначение уходит на сервер', async () => {
    const ticket = backend.getTicket('t4');
    const asked: (string | null)[] = [];
    handlers['GET /api/v1/tickets/assignees/'] = (query) => {
      asked.push(query.get('ticket'));
      return { body: [{ id: 'e1', fullName: 'Пётр', role: 'engineer', active: true }] };
    };
    handlers[PUT] = () => {
      const after = { ...ticket, assigneeId: 'e1', assigneeName: 'Пётр' };
      handlers[`GET ${URL_T4}`] = () => ({ body: after });
      return { body: after };
    };
    open();
    const select = await screen.findByLabelText('Новый исполнитель');
    await screen.findByRole('option', { name: 'Пётр (инженер)' });
    await userEvent.selectOptions(select, 'Пётр (инженер)');
    await userEvent.type(screen.getByLabelText('Заметка исполнителю'), 'Ваш профиль');
    await userEvent.click(screen.getByRole('button', { name: 'Назначить' }));
    expect(await screen.findByText('Исполнитель: Пётр')).toBeInTheDocument();
    expect(bodies[PUT]).toEqual({ assignee: 'e1', assigneeNote: 'Ваш профиль' });
    expect(new Set(asked)).toEqual(new Set(['t4']));
  });
});
