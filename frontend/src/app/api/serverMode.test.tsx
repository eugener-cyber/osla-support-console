import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createMemoryRouter } from 'react-router';

import { App } from '../App';
import { routes } from '../router/routes.config';
import { createStore } from '../store/store';
import { consoleApi } from './consoleApi';
import { goToLogin } from './navigation';
import { csrfToken } from './serverQuery';

vi.mock('./navigation', () => ({ LOGIN_PATH: '/login', goToLogin: vi.fn() }));

// Ответы в форме сериализаторов бэкенда (support/api/tickets.py, contacts.py, auth.py).
const ME = {
  id: '95f52009-7ea7-496c-aef5-6c864b9af22d',
  fullName: 'Оператор Ольга',
  role: 'operator',
  sessionUntil: '2026-12-15T16:00:00Z',
};
const QUEUE_ITEM = {
  id: '3f1d9a7e-0000-4000-8000-000000000001',
  number: 17,
  subject: 'Не открывается смета',
  status: 'new',
  type: 'technical',
  blocking: false,
  createdAt: '2026-12-15T07:10:00Z',
  companyId: 'c0000000-0000-4000-8000-000000000001',
  companyName: 'Монолит',
  authorName: 'Пётр Смирнов',
  assigneeId: null,
  arrivedAfterHours: false,
  firstResponse: { state: 'running', dueAt: '2026-12-15T11:10:00Z', respondedAt: null },
};
const TICKET = {
  ...QUEUE_ITEM,
  authorId: 'a0000000-0000-4000-8000-000000000001',
  context: { role: 'Прораб', device: 'iOS 18', events: [] },
  messages: [
    {
      id: 'm1',
      at: '2026-12-15T07:10:00Z',
      from: 'user',
      author: 'Пётр Смирнов',
      text: 'Смета не открывается',
    },
  ],
  rating: null,
  closeReason: null,
};

interface Call {
  url: string;
  method: string;
  csrf: string | null;
  body: unknown;
}

let calls: Call[];

function serve(routes: Record<string, { status?: number; body: unknown }>) {
  calls = [];
  vi.stubGlobal(
    'fetch',
    vi.fn(async (request: Request) => {
      const url = new URL(request.url);
      const text = await request.text();
      calls.push({
        url: url.pathname + url.search,
        method: request.method,
        csrf: request.headers.get('X-CSRFToken'),
        body: text ? JSON.parse(text) : null,
      });
      const answer = routes[`${request.method} ${url.pathname}`] ?? {
        status: 404,
        body: { detail: 'Не найдено.' },
      };
      return new Response(JSON.stringify(answer.body), {
        status: answer.status ?? 200,
        headers: { 'Content-Type': 'application/json' },
      });
    }),
  );
}

function renderAt(path: string) {
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  const store = createStore();
  render(<App store={store} router={router} />);
  return { router, store };
}

beforeEach(() => {
  vi.stubEnv('VITE_CONSOLE_API', 'server');
  document.cookie = 'csrftoken=tok%2B1';
  vi.mocked(goToLogin).mockClear();
});

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  document.cookie = 'csrftoken=; expires=Thu, 01 Jan 1970 00:00:00 GMT';
});

const FEED = {
  companyId: 'c1',
  userId: 'u1',
  userName: 'Пётр Смирнов',
  companyName: 'Монолит',
  truncated: true,
  sessions: [
    {
      id: 'e1',
      platform: null,
      startedAt: '2026-12-15T07:00:00Z',
      endedAt: null,
      events: [
        {
          kind: 'permission_denied',
          id: 'e1',
          at: '2026-12-15T07:00:00Z',
          module: 'disk',
          permission: 'disk.edit',
          action: null,
        },
      ],
    },
  ],
};

describe('консоль на настоящем API', () => {
  it('лента приходит с сервера: фильтр, обрезка, сессия без платформы', async () => {
    serve({ 'GET /api/v1/companies/c1/users/u1/feed/': { body: FEED } });
    renderAt('/companies/c1/users/u1?failures=1');
    expect(await screen.findByText(/Показаны последние события/)).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: /Платформа не видна/ })).toBeInTheDocument();
    expect(calls.map((call) => call.url)).toContain(
      '/api/v1/companies/c1/users/u1/feed/?failuresOnly=true',
    );
  });

  it('читает токен CSRF из куки', () => {
    expect(csrfToken('a=1; csrftoken=x%2By; b=2')).toBe('x+y');
    expect(csrfToken('a=1')).toBeNull();
  });

  it('очередь и обращение приходят с сервера, ответ уходит с CSRF', async () => {
    serve({
      'GET /api/v1/me/': { body: ME },
      'GET /api/v1/tickets/': { body: [QUEUE_ITEM] },
      [`GET /api/v1/tickets/${TICKET.id}/`]: { body: TICKET },
      [`POST /api/v1/tickets/${TICKET.id}/reply/`]: { body: TICKET },
    });
    renderAt(`/tickets/${TICKET.id}`);

    expect(await screen.findByText('Смета не открывается')).toBeInTheDocument();
    expect(await screen.findByText(/Оператор Ольга, оператор/)).toBeInTheDocument();
    await userEvent.type(screen.getByRole('textbox', { name: /Ответ/ }), 'Обновите приложение');
    await userEvent.click(screen.getByRole('button', { name: /Отправить/ }));

    const reply = calls.find((call) => call.method === 'POST');
    expect(reply).toEqual({
      url: `/api/v1/tickets/${TICKET.id}/reply/`,
      method: 'POST',
      csrf: 'tok+1',
      body: { text: 'Обновите приложение' },
    });
    expect(calls.filter((call) => call.method === 'GET').every((call) => call.csrf === null)).toBe(
      true,
    );
  });

  it('фильтр очереди уходит параметром, пустые поля — нет', async () => {
    serve({ 'GET /api/v1/tickets/': { body: [QUEUE_ITEM] } });
    const { store } = renderAt('/login');
    await store.dispatch(consoleApi.endpoints.getTicketQueue.initiate({ status: 'new' }));
    await store.dispatch(
      consoleApi.endpoints.updateTicket.initiate({ id: 'x', status: 'resolved', type: undefined }),
    );
    // Третий вызов — перезапрос очереди после изменения (инвалидация тега).
    expect(calls.slice(0, 2).map((call) => [call.method, call.url, call.body])).toEqual([
      ['GET', '/api/v1/tickets/?status=new', null],
      ['PATCH', '/api/v1/tickets/x/', { status: 'resolved' }],
    ]);
  });

  it('контакт и заметка уходят на маршруты компании', async () => {
    serve({});
    const { store } = renderAt('/login');
    await store.dispatch(
      consoleApi.endpoints.contactUser.initiate({ companyId: 'c', userId: 'u', text: 'Привет' }),
    );
    await store.dispatch(consoleApi.endpoints.addNote.initiate({ companyId: 'c', text: 'N' }));
    expect(calls.map((call) => [call.url, call.body])).toEqual([
      ['/api/v1/companies/c/contacts/', { userId: 'u', text: 'Привет' }],
      ['/api/v1/companies/c/notes/', { text: 'N' }],
    ]);
  });

  it('401 ведёт на страницу входа', async () => {
    serve({ 'GET /api/v1/tickets/': { status: 401, body: { detail: 'Нет сессии' } } });
    renderAt('/tickets');
    expect(await screen.findByText('Не удалось загрузить обращения.')).toBeInTheDocument();
    expect(goToLogin).toHaveBeenCalled();
  });

  it('страница входа не зовёт API и не уводит на себя же', async () => {
    serve({});
    renderAt('/login?error=no_2fa');
    expect(await screen.findByRole('alert')).toHaveTextContent('двухфакторную защиту');
    expect(screen.getByRole('link', { name: 'Войти через Яндекс' })).toHaveAttribute(
      'href',
      '/auth/yandex/login/',
    );
    expect(calls).toEqual([]);
    expect(goToLogin).not.toHaveBeenCalled();
  });

  it('разделы без серверного API говорят, что не подключены', async () => {
    serve({ 'GET /api/v1/me/': { body: ME } });
    renderAt('/portfolio');
    expect(await screen.findByText(/Портфель: раздел ещё не подключён/)).toBeInTheDocument();
    expect(calls.map((call) => call.url)).toEqual(['/api/v1/me/']);
  });

  it.each([
    ['/dashboard', 'Дашборд'],
    ['/companies/c1', 'Карточка компании'],
  ])('%s без сервера — «%s: не подключён»', async (path, section) => {
    serve({});
    renderAt(path);
    expect(
      await screen.findByText(new RegExp(`${section}: раздел ещё не подключён`)),
    ).toBeVisible();
  });

  it('выход: POST с CSRF и переход на вход', async () => {
    serve({ 'GET /api/v1/me/': { body: ME }, 'POST /auth/logout/': { status: 204, body: null } });
    renderAt('/portfolio');
    await userEvent.click(await screen.findByRole('button', { name: 'Выйти' }));
    expect(calls.at(-1)).toMatchObject({ url: '/auth/logout/', method: 'POST', csrf: 'tok+1' });
    expect(goToLogin).toHaveBeenCalled();
  });

  it('сервер недоступен и 403 — понятные ошибки', async () => {
    const { store } = renderAt('/login');
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('network')));
    const down = await store.dispatch(consoleApi.endpoints.getTicket.initiate('t'));
    serve({ 'GET /api/v1/tickets/t2/': { status: 403, body: {} } });
    const denied = await store.dispatch(consoleApi.endpoints.getTicket.initiate('t2'));
    expect(down.error).toEqual({ status: 503, message: 'Сервер консоли недоступен' });
    expect(denied.error).toEqual({ status: 403, message: 'Недостаточно прав' });
    // Тело — как у сервера: support/api/authentication.py, PermissionDenied(f"CSRF: {reason}").
    serve({
      'POST /api/v1/companies/c/notes/': {
        status: 403,
        body: { detail: 'CSRF: CSRF token missing.' },
      },
    });
    const stale = await store.dispatch(
      consoleApi.endpoints.addNote.initiate({ companyId: 'c', text: 'N' }),
    );
    expect(stale.error).toEqual({
      status: 403,
      message: 'Сессия устарела: обновите страницу и повторите',
    });
  });
});
