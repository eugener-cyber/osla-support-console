import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createMemoryRouter } from 'react-router';

import { App } from '../App';
import { routes } from '../router/routes.config';
import { createStore } from '../store/store';
import { consoleApi } from './consoleApi';
import { goToLogin } from './navigation';
import { csrfToken } from './serverQuery';
import * as capture from '../../widgets/feedback/capture';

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
  section: null,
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
  history: [
    {
      at: '2026-12-15T07:20:00Z',
      kind: 'section',
      before: '',
      after: 'disk',
      staffName: 'Анна',
      note: '',
    },
  ],
  problem: null,
  incident: null,
  mergedInto: null,
  merged: [],
};

// Форма support/api/tickets.py, QueuePageSerializer.
/** Страница очереди обращений: счётчики быстрых отборов — с #180. */
function page(results: unknown[], count = results.length) {
  return { count, counts: { mine: 0, overdue: 0, night: 0 }, next: null, previous: null, results };
}

function queueItems(n: number) {
  return Array.from({ length: n }, (_, i) => ({
    ...QUEUE_ITEM,
    id: `3f1d9a7e-0000-4000-8000-${String(i).padStart(12, '0')}`,
    number: 100 + i,
  }));
}

const KB_ITEM = {
  id: 'OSLA-KB-010',
  title: 'Тестовая статья',
  type: 'Инструкция',
  module: 'Задачи',
  path: 'Задачи',
  category: '',
  tags: [],
  flagged: false,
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
      // Читаем только JSON: тело-форма замечания не JSON, в вызовах оно — null.
      const json = request.headers.get('Content-Type')?.startsWith('application/json') === true;
      const text = json ? await request.text() : '';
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

// Форма support/api/portfolio.py.
const ROW = {
  id: 'c1',
  name: 'Север',
  inn: '',
  stage: 2,
  daysOnStage: 3,
  signal: 'stuck',
  signalHint: 'Пространство готово: дольше порога',
  actions7d: 0,
  openTickets: 0,
  hasBlockingTicket: false,
  lastContact: null,
};
const CARD = {
  ...ROW,
  stageDates: [
    null,
    '2026-11-25T09:00:00Z',
    '2026-12-01T09:00:00Z',
    null,
    null,
    null,
    null,
    null,
    null,
  ],
  threshold: { kind: 'due', dueAt: '2026-12-02T09:00:00Z', isStuck: true },
  users: [
    {
      id: 'u1',
      name: 'Орлов Олег',
      role: 'Пользователь',
      invite: 'none',
      lastLoginAt: null,
      platform: null,
      progress: null,
    },
  ],
  activity: [],
  applications: [],
};

// Форма support/api/dashboard.py.
const DASHBOARD = {
  scope: 'own',
  summary: {
    openTickets: 2,
    overdueTickets: 1,
    companiesWithoutOwner: 0,
    stuckCompanies: 0,
    applicationsWithoutContact: 1,
  },
  operators: [
    {
      id: 'op1',
      name: 'Оператор Анна',
      companies: 1,
      openTickets: 2,
      firstResponseMedianMinutes: 45,
      normMet: 1,
      normTotal: 2,
      resolvedFirstTime: 0,
      reopened: 0,
      escalated: 0,
      ratingCount: 0,
      ratingSum: 0,
      companiesActivated: 0,
      blockersRemoved: 0,
      signalsReacted: 0,
      signalsTotal: 0,
      applicationsReceived: 3,
      contactOnTime: 2,
      contactTotal: 3,
      applicationsActivated: 0,
    },
  ],
  attention: [
    {
      id: 'overdue_ticket:t1',
      kind: 'overdue_ticket',
      title: '№12 · СК Монолит',
      link: '/tickets/t1',
      operatorName: 'Оператор Анна',
    },
  ],
  quality: {
    historySince: null,
    resolutionMedianMinutes: null,
    handedOver: { count: 0, total: 0 },
    reopened: null,
    backlogNow: 2,
    backlogAtStart: null,
    sections: [],
    noSection: 0,
    timeToFirstValue: { medianMinutes: null, companies: 0 },
  },
};

const HOURS = {
  dayStart: '10:00',
  dayEnd: '19:00',
  timezone: 'Europe/Moscow',
  source: 'environment',
  changedAt: null,
  changedBy: null,
};

const ROUTING = {
  routes: [
    { type: 'blocking', queue: 'technical' },
    { type: 'technical', queue: 'technical' },
    { type: 'consultation', queue: 'owner' },
    { type: 'commercial', queue: 'owner' },
    { type: 'proposal', queue: 'owner' },
  ],
  source: 'default',
  changedAt: null,
  changedBy: null,
};

describe('консоль на настоящем API', () => {
  it('лента приходит с сервера: фильтр, обрезка, сессия без платформы', async () => {
    serve({
      'GET /api/v1/me/': { body: ME },
      'GET /api/v1/companies/c1/users/u1/feed/': { body: FEED },
    });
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
      'GET /api/v1/tickets/': { body: page([QUEUE_ITEM]) },
      [`GET /api/v1/tickets/${TICKET.id}/`]: { body: TICKET },
      [`POST /api/v1/tickets/${TICKET.id}/reply/`]: { body: TICKET },
    });
    renderAt(`/tickets/${TICKET.id}`);

    expect(await screen.findByText('Смета не открывается')).toBeInTheDocument();
    expect(await screen.findByText(/Оператор Ольга, аккаунт-менеджер/)).toBeInTheDocument();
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

  it('очередь по страницам: «Показать ещё» и сброс при смене фильтра', async () => {
    serve({
      'GET /api/v1/me/': { body: ME },
      'GET /api/v1/tickets/': { body: page(queueItems(50), 120) },
    });
    renderAt('/tickets');
    await userEvent.click(
      await screen.findByRole('button', { name: 'Показать ещё (показано 50 из 120)' }),
    );
    await vi.waitFor(() => {
      expect(calls.at(-1)?.url).toBe('/api/v1/tickets/?limit=100');
    });
    await userEvent.selectOptions(screen.getByRole('combobox', { name: /Статус/ }), 'new');
    await vi.waitFor(() => {
      expect(calls.at(-1)?.url).toBe('/api/v1/tickets/?status=new&limit=50');
    });
  });

  it('ошибка поля замечания — текст поля, а не общий (#186)', async () => {
    // Снимок не прикладываем: картинку-Blob в теле запроса jsdom не отправит.
    vi.spyOn(capture, 'captureViewport').mockResolvedValue(null);
    serve({
      'GET /api/v1/me/': { body: { ...ME, feedback: true } },
      'GET /api/v1/tickets/': { body: page([QUEUE_ITEM]) },
      'POST /api/v1/feedback/': {
        status: 400,
        body: { route: ['Адрес страницы указан неверно'] },
      },
    });
    renderAt('/tickets');
    await userEvent.click(await screen.findByRole('button', { name: 'Идея / Проблема' }));
    const form = await screen.findByRole('dialog', { name: 'Сообщить о находке' });
    await userEvent.type(within(form).getByLabelText('Что случилось и где'), 'Не работает');
    await userEvent.click(within(form).getByRole('button', { name: /Отправить/ }));
    expect(await within(form).findByRole('alert')).toHaveTextContent(
      'Адрес страницы указан неверно',
    );
  });

  it('база знаний: поиск и модуль уходят параметрами, статья — по номеру (#188)', async () => {
    const item = KB_ITEM;
    serve({
      'GET /api/v1/me/': { body: ME },
      'GET /api/v1/kb/': { body: [item] },
      'GET /api/v1/kb/OSLA-KB-010/': {
        body: {
          ...item,
          roles: [],
          keywords: [],
          questions: [],
          reviewFlags: [],
          body: 'Текст статьи',
          related: [],
        },
      },
    });
    renderAt(
      '/kb?query=%D0%B7%D0%B0%D0%B4%D0%B0%D1%87%D0%B0&module=%D0%97%D0%B0%D0%B4%D0%B0%D1%87%D0%B8',
    );
    await userEvent.click(await screen.findByRole('link', { name: 'Тестовая статья' }));
    expect(await screen.findByText('Текст статьи')).toBeInTheDocument();
    const urls = calls.map((call) => call.url);
    expect(urls).toContain(`/api/v1/kb/?query=${encodeURIComponent('задача')}`);
    expect(urls).toContain('/api/v1/kb/OSLA-KB-010/');
  });

  it('раздел базы знаний: пока список грузится, «Раздел не найден» не показан (#360)', async () => {
    serve({
      'GET /api/v1/me/': { body: ME },
      'GET /api/v1/kb/': { body: [KB_ITEM] },
    });
    const answer = globalThis.fetch;
    let release = () => {};
    const held = new Promise<void>((resolve) => {
      release = resolve;
    });
    vi.stubGlobal('fetch', async (request: Request) => {
      if (new URL(request.url).pathname === '/api/v1/kb/') {
        await held;
      }
      return answer(request);
    });
    renderAt(`/kb?module=${encodeURIComponent('Задачи')}`);
    expect(await screen.findByRole('heading', { level: 1, name: 'Задачи' })).toBeInTheDocument();
    expect(screen.getByText('Загрузка…')).toBeInTheDocument();
    expect(screen.queryByText('Раздел не найден.')).toBeNull();
    release();
    expect(await screen.findByRole('link', { name: KB_ITEM.title })).toBeInTheDocument();
  });

  it('раздел базы знаний: список не загрузился — ошибка, а не «Раздел не найден» (#360)', async () => {
    serve({
      'GET /api/v1/me/': { body: ME },
      'GET /api/v1/kb/': { status: 500, body: { detail: 'Нет' } },
    });
    renderAt(`/kb?module=${encodeURIComponent('Задачи')}`);
    expect(await screen.findByText('Не удалось загрузить статьи.')).toBeInTheDocument();
    expect(screen.queryByText('Раздел не найден.')).toBeNull();
  });

  it('база знаний без статей — «Статей не найдено» (#360)', async () => {
    serve({ 'GET /api/v1/me/': { body: ME }, 'GET /api/v1/kb/': { body: [] } });
    renderAt('/kb');
    expect(await screen.findByText('Статей не найдено.')).toBeInTheDocument();
    expect(screen.queryByRole('list', { name: 'Разделы' })).toBeNull();
  });

  it.each([
    [404, 'Статья не найдена.'],
    [500, 'Не удалось загрузить статью.'],
  ])('статья базы знаний: ответ %i — своё сообщение (#191)', async (status, text) => {
    serve({
      'GET /api/v1/me/': { body: ME },
      'GET /api/v1/kb/OSLA-KB-010/': { status, body: { detail: 'Нет' } },
    });
    renderAt('/kb/OSLA-KB-010');
    expect(await screen.findByRole('alert')).toHaveTextContent(text);
  });

  it('компании для отбора очереди — из лёгкого списка, не из портфеля (#184)', async () => {
    serve({
      'GET /api/v1/me/': { body: ME },
      'GET /api/v1/tickets/': { body: page([QUEUE_ITEM]) },
      'GET /api/v1/companies/': { body: [{ id: QUEUE_ITEM.companyId, name: 'Смета-Строй' }] },
    });
    renderAt('/tickets');
    expect(await screen.findByRole('option', { name: 'Смета-Строй' })).toBeInTheDocument();
    const urls = calls.map((call) => call.url);
    expect(urls).toContain('/api/v1/companies/');
    expect(urls.some((url) => url.startsWith('/api/v1/portfolio/'))).toBe(false);
  });

  it('у потолка сервера кнопки нет — просим уточнить фильтр', async () => {
    serve({
      'GET /api/v1/me/': { body: ME },
      'GET /api/v1/tickets/': { body: page(queueItems(50), 250) },
    });
    renderAt('/tickets');
    for (const limit of ['100', '150', '200']) {
      await userEvent.click(await screen.findByRole('button', { name: /Показать ещё/ }));
      await vi.waitFor(() => {
        expect(calls.at(-1)?.url).toBe(`/api/v1/tickets/?limit=${limit}`);
      });
    }
    expect(await screen.findByText(/Уточните фильтр, чтобы увидеть остальные/)).toBeVisible();
    expect(screen.queryByRole('button', { name: /Показать ещё/ })).not.toBeInTheDocument();
  });

  it('фильтр очереди уходит параметром, пустые поля — нет', async () => {
    serve({ 'GET /api/v1/tickets/': { body: page([QUEUE_ITEM]) } });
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

  it('смена одного типа в карточке — PATCH без статуса, с заметкой и очередью (#236, #285)', async () => {
    serve({
      'GET /api/v1/me/': { body: ME },
      'GET /api/v1/product-sections/': { body: [] },
      [`GET /api/v1/tickets/${TICKET.id}/`]: { body: TICKET },
      [`PATCH /api/v1/tickets/${TICKET.id}/`]: { body: TICKET },
      [`GET /api/v1/tickets/${TICKET.id}/transfer/`]: {
        body: { moves: true, queue: 'commercial', assigneeName: null },
      },
    });
    renderAt(`/tickets/${TICKET.id}`);
    await userEvent.selectOptions(await screen.findByLabelText('Тип'), 'Коммерческий вопрос');
    expect(await screen.findByText(/исполнитель не назначен/)).toBeInTheDocument();
    expect(calls.map((c) => c.url)).toContain(
      `/api/v1/tickets/${TICKET.id}/transfer/?type=commercial`,
    );
    await userEvent.type(screen.getByLabelText('Почему передаёте'), ' Счёт ');
    await userEvent.click(screen.getByRole('button', { name: 'Сохранить и передать' }));
    await waitFor(() => {
      expect(calls.filter((c) => c.method === 'PATCH')).toHaveLength(1);
    });
    expect(calls.find((c) => c.method === 'PATCH')?.body).toEqual({
      type: 'commercial',
      transferNote: 'Счёт',
      transferQueue: 'commercial',
    });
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

  it('инциденты уходят на маршруты support/api/incidents.py (#249)', async () => {
    serve({});
    const { store } = renderAt('/login');
    const api = consoleApi.endpoints;
    await store.dispatch(api.getIncidents.initiate({ active: true }));
    await store.dispatch(api.getActiveIncidents.initiate(undefined));
    await store.dispatch(
      api.createIncident.initiate({
        severity: 1,
        title: 'Сбой',
        notice: 'Чиним',
        description: '',
        template: '',
        section: null,
        problem: null,
      }),
    );
    await store.dispatch(api.updateIncident.initiate({ id: 'i', status: 'monitoring' }));
    await store.dispatch(api.postIncidentUpdate.initiate({ id: 'i', message: 'Ход' }));
    await store.dispatch(
      api.resolveIncident.initiate({ id: 'i', message: 'Итог', verified: true }),
    );
    await store.dispatch(api.cancelIncident.initiate({ id: 'i', reason: 'Ошибка' }));
    await store.dispatch(api.setTicketIncident.initiate({ id: 't', incident: 'i' }));
    // GET повторяются: изменения сбрасывают тег Incidents, и открытые запросы читаются заново.
    expect(calls.slice(0, 2).map((call) => call.url)).toEqual([
      '/api/v1/incidents/?active=true',
      '/api/v1/incidents/active/',
    ]);
    const changes = calls.filter((call) => call.method !== 'GET');
    expect(changes.map((call) => [call.method, call.url, call.body])).toEqual([
      [
        'POST',
        '/api/v1/incidents/',
        {
          severity: 1,
          title: 'Сбой',
          notice: 'Чиним',
          description: '',
          template: '',
          section: null,
          problem: null,
        },
      ],
      ['PATCH', '/api/v1/incidents/i/', { status: 'monitoring' }],
      ['POST', '/api/v1/incidents/i/updates/', { message: 'Ход' }],
      ['POST', '/api/v1/incidents/i/resolve/', { message: 'Итог', verified: true }],
      ['POST', '/api/v1/incidents/i/cancel/', { reason: 'Ошибка' }],
      ['PUT', '/api/v1/tickets/t/incident/', { incident: 'i' }],
    ]);
  });

  it('баннер инцидента в шапке — с сервера, со ссылкой на карточку (#249)', async () => {
    serve({
      'GET /api/v1/me/': { body: ME },
      'GET /api/v1/incidents/active/': {
        body: [{ id: 'i1', number: 7, severity: 2, title: 'Диск недоступен' }],
      },
    });
    renderAt('/kb');
    const banner = await screen.findByRole('link', { name: /Идёт инцидент/ });
    expect(banner).toHaveTextContent('Идёт инцидент INC-7 · SEV-2 · Диск недоступен');
    expect(banner).toHaveAttribute('href', '/incidents/i1');
  });

  it('401 ведёт на страницу входа', async () => {
    serve({ 'GET /api/v1/me/': { status: 401, body: { detail: 'Нет сессии' } } });
    renderAt('/tickets');
    expect(await screen.findByText('Не удалось загрузить данные сотрудника.')).toBeVisible();
    expect(goToLogin).toHaveBeenCalled();
    // Без сотрудника не отказываем по роли и не зовём API раздела.
    expect(screen.queryByText(/недоступен для роли/)).not.toBeInTheDocument();
    expect(calls.map((call) => call.url)).toEqual(['/api/v1/me/']);
  });

  it.each([
    [
      'operator',
      [
        'Портфель',
        'Обращения',
        'Проблемы',
        'Инциденты',
        'Макросы',
        'Заявки',
        'Дашборд',
        'База знаний',
      ],
    ],
    ['engineer', ['Портфель', 'Обращения', 'Проблемы', 'Инциденты', 'Макросы', 'База знаний']],
    [
      'lead',
      [
        'Портфель',
        'Обращения',
        'Проблемы',
        'Инциденты',
        'Макросы',
        'Заявки',
        'Дашборд',
        'Администрирование',
        'База знаний',
      ],
    ],
    ['admin', ['Администрирование', 'База знаний']],
    ['auditor', ['Администрирование', 'База знаний']],
  ])('меню роли %s — только её разделы', async (role, sections) => {
    serve({ 'GET /api/v1/me/': { body: { ...ME, role } } });
    renderAt('/admin');
    const nav = screen.getByRole('navigation', { name: 'Разделы SupDesk' });
    await screen.findByRole('button', { name: 'Выйти' });
    expect(
      within(nav)
        .getAllByRole('link')
        .map((link) => link.textContent),
    ).toEqual(sections);
  });

  it('пока сотрудник не загружен, пунктов меню нет', () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(() => new Promise(() => undefined)),
    );
    renderAt('/portfolio');
    const nav = screen.getByRole('navigation', { name: 'Разделы SupDesk' });
    expect(within(nav).queryAllByRole('link')).toEqual([]);
    expect(screen.getByRole('status')).toHaveTextContent('Загрузка…');
  });

  it('аудитор по прямой ссылке на ленту пользователя — отказ без запроса данных', async () => {
    serve({ 'GET /api/v1/me/': { body: { ...ME, role: 'auditor' } } });
    renderAt('/companies/c1/users/u1');
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Раздел «Портфель» недоступен для роли «аудитор».',
    );
    // Часы службы в шапке (#180) — настройка, а не данные клиентов.
    const data = calls.map((call) => call.url).filter((url) => url !== '/api/v1/work-hours/now/');
    expect(data).toEqual(['/api/v1/me/']);
  });

  it.each([
    ['auditor', '/admin'],
    ['admin', '/admin'],
    ['engineer', '/tickets'],
  ])('с корня %s попадает в %s', async (role, path) => {
    serve({ 'GET /api/v1/me/': { body: { ...ME, role } } });
    const { router } = renderAt('/');
    await screen.findByRole('button', { name: 'Выйти' });
    await vi.waitFor(() => {
      expect(router.state.location.pathname).toBe(path);
    });
  });

  it('вне сети OSLA — на страницу входа с причиной (#73)', async () => {
    serve({
      'GET /api/v1/me/': {
        status: 403,
        body: {
          detail: 'Доступ к SupDesk — только из сети OSLA или через VPN',
          code: 'outside_network',
        },
      },
    });
    renderAt('/tickets');
    await vi.waitFor(() => {
      expect(goToLogin).toHaveBeenCalledWith('network');
    });
  });

  it('обычный отказ 403 на страницу входа не уводит', async () => {
    serve({
      'GET /api/v1/me/': { body: ME },
      'GET /api/v1/tickets/': { status: 403, body: { detail: 'Недостаточно прав' } },
    });
    renderAt('/tickets');
    expect(await screen.findByRole('alert')).toBeVisible();
    expect(goToLogin).not.toHaveBeenCalled();
  });

  it('сервер недоступен на корне — ошибка, а не переадресация', async () => {
    serve({ 'GET /api/v1/me/': { status: 503, body: {} } });
    const { router } = renderAt('/');
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Не удалось загрузить данные сотрудника.',
    );
    expect(router.state.location.pathname).toBe('/');
  });

  it('незнакомая роль показывается как есть, а не «undefined»', async () => {
    serve({ 'GET /api/v1/me/': { body: { ...ME, role: 'contractor' } } });
    renderAt('/admin');
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Раздел «Администрирование» недоступен для роли «contractor».',
    );
    expect(screen.getByText('Оператор Ольга, contractor')).toBeVisible();
  });

  it('роль с именем свойства объекта тоже показывается как есть', async () => {
    serve({ 'GET /api/v1/me/': { body: { ...ME, role: 'constructor' } } });
    renderAt('/admin');
    expect(await screen.findByRole('alert')).toHaveTextContent('для роли «constructor».');
  });

  it('роль без разделов — объяснение вместо переадресации', async () => {
    serve({ 'GET /api/v1/me/': { body: { ...ME, role: 'contractor' } } });
    const { router } = renderAt('/');
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Для вашей роли в SupDesk нет доступных разделов.',
    );
    expect(router.state.location.pathname).toBe('/');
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

  it('портфель приходит с сервера, фильтры уходят параметрами', async () => {
    serve({ 'GET /api/v1/me/': { body: ME }, 'GET /api/v1/portfolio/': { body: [ROW] } });
    renderAt('/portfolio');
    expect(await screen.findByText('Север')).toBeInTheDocument();
    expect(screen.getByText('ИНН не указан')).toBeInTheDocument();
    await userEvent.selectOptions(screen.getByLabelText(/Этап/), '2');
    await vi.waitFor(() => {
      expect(calls.map((call) => call.url)).toContain('/api/v1/portfolio/?stage=2');
    });
  });

  it('карточка с сервера; руководитель отмечает и снимает этап', async () => {
    serve({
      'GET /api/v1/me/': { body: { ...ME, role: 'lead' } },
      'GET /api/v1/companies/c1/': { body: CARD },
      'PUT /api/v1/companies/c1/stages/1/': {
        body: { stage: 1, reachedAt: '2026-11-20T09:00:00Z' },
      },
      'DELETE /api/v1/companies/c1/stages/2/': { status: 204, body: null },
    });
    renderAt('/companies/c1');
    expect(await screen.findByRole('heading', { name: 'Север' })).toBeInTheDocument();
    expect(screen.getByText('нет данных')).toBeInTheDocument();
    const forms = await screen.findAllByRole('button', { name: 'Отметить' });
    const [dayInput] = screen.getAllByLabelText(/Заявка подана/);
    await userEvent.type(dayInput as HTMLElement, '2026-11-20');
    await userEvent.click(forms[0] as HTMLElement);
    await userEvent.click(screen.getByRole('button', { name: 'Снять отметку' }));
    const changes = calls.filter((call) => call.method !== 'GET');
    expect(changes).toEqual([
      {
        url: '/api/v1/companies/c1/stages/1/',
        method: 'PUT',
        csrf: 'tok+1',
        body: { reachedAt: '2026-11-20T12:00:00+03:00' },
      },
      { url: '/api/v1/companies/c1/stages/2/', method: 'DELETE', csrf: 'tok+1', body: null },
    ]);
  });

  it('отказ сервера в отметке показывается его текстом (#155)', async () => {
    serve({
      'GET /api/v1/me/': { body: { ...ME, role: 'lead' } },
      'GET /api/v1/companies/c1/': { body: CARD },
      'PUT /api/v1/companies/c1/stages/1/': {
        status: 400,
        body: { reachedAt: ['Этап 1 по заявке можно сдвинуть только раньше'] },
      },
    });
    renderAt('/companies/c1');
    const [dayInput] = await screen.findAllByLabelText(/Заявка подана/);
    await userEvent.type(dayInput as HTMLElement, '2026-11-19');
    await userEvent.click(
      (await screen.findAllByRole('button', { name: 'Отметить' }))[0] as HTMLElement,
    );
    expect(
      await screen.findByText('Этап 1 по заявке можно сдвинуть только раньше'),
    ).toBeInTheDocument();
    expect(screen.queryByText(/не может быть в будущем/)).not.toBeInTheDocument();
  });

  it('сбой сервера в отметке — общее сообщение', async () => {
    serve({
      'GET /api/v1/me/': { body: { ...ME, role: 'lead' } },
      'GET /api/v1/companies/c1/': { body: CARD },
      'PUT /api/v1/companies/c1/stages/1/': { status: 500, body: { detail: 'сбой' } },
    });
    renderAt('/companies/c1');
    const [dayInput] = await screen.findAllByLabelText(/Заявка подана/);
    expect(dayInput).toHaveAttribute('max');
    await userEvent.type(dayInput as HTMLElement, '2026-11-20');
    await userEvent.click(
      (await screen.findAllByRole('button', { name: 'Отметить' }))[0] as HTMLElement,
    );
    expect(await screen.findByText(/Не удалось сохранить отметку/)).toBeInTheDocument();
  });

  it('счётчик заявок на пункте меню: число и подпись, 0 — без числа', async () => {
    serve({
      'GET /api/v1/me/': { body: ME },
      'GET /api/v1/applications/counter/': { body: { waiting: 3 } },
    });
    renderAt('/admin');
    const nav = screen.getByRole('navigation', { name: 'Разделы SupDesk' });
    expect(
      await within(nav).findByRole('link', { name: 'Заявки, ждут первого контакта: 3' }),
    ).toHaveAttribute('href', '/applications');

    cleanup();
    serve({
      'GET /api/v1/me/': { body: ME },
      'GET /api/v1/applications/counter/': { body: { waiting: 0 } },
    });
    renderAt('/admin');
    await screen.findByRole('button', { name: 'Выйти' });
    await waitFor(() => {
      expect(calls.map((call) => call.url)).toContain('/api/v1/applications/counter/');
    });
    expect(screen.getByRole('link', { name: 'Заявки' })).toHaveTextContent(/^Заявки$/);
  });

  it('инженер не запрашивает счётчик заявок', async () => {
    serve({ 'GET /api/v1/me/': { body: { ...ME, role: 'engineer' } } });
    renderAt('/admin');
    await screen.findByRole('button', { name: 'Выйти' });
    expect(calls.some((call) => call.url.includes('counter'))).toBe(false);
  });

  it('карточка компании ссылается на её заявку', async () => {
    serve({
      'GET /api/v1/me/': { body: ME },
      'GET /api/v1/companies/c1/': {
        body: { ...CARD, applications: [{ id: 'a-1', number: 101 }] },
      },
    });
    renderAt('/companies/c1');
    expect(await screen.findByRole('link', { name: 'Заявка №101' })).toHaveAttribute(
      'href',
      '/applications/a-1',
    );
  });

  it('связь отправляет компанию и показывает переданные обращения', async () => {
    const APP = {
      id: 'a-1', number: 101, receivedAt: '2026-12-15T07:00:00Z', organization: 'ООО «Мост»',
      inn: '7707083893', status: 'new', assignee: { id: 'op1', fullName: 'Анна' },
      firstContactDueAt: null, firstContactAt: null, overdue: false, innElsewhere: 'Борис',
      companyMatch: true, companyId: null, channel: 'site', contactName: 'Иванова',
      contactPhone: '+7 900', contactEmail: '', services: '', rejectReason: null,
      duplicateOf: null, closedAt: null, company: null, consent: null, events: [],
    }; // prettier-ignore
    const LINKED = { ...APP, status: 'linked', company: { id: 'c9', name: 'ООО «Мост»' } };
    serve({
      'GET /api/v1/me/': { body: { ...ME, role: 'lead' } },
      'GET /api/v1/applications/a-1/': { body: APP },
      'GET /api/v1/applications/a-1/companies/': {
        body: [{ id: 'c9', name: 'ООО «Мост»', inn: '7707083893', owner: 'Борис', mine: false }],
      },
      'POST /api/v1/applications/a-1/link/': { body: { ...LINKED, movedTickets: 2 } },
    });
    renderAt('/applications/a-1');
    const block = await screen.findByRole('region', { name: 'Компания' });
    await userEvent.click(await within(block).findByRole('button', { name: 'Связать' }));
    serve({
      'GET /api/v1/me/': { body: { ...ME, role: 'lead' } },
      'GET /api/v1/applications/a-1/': { body: LINKED },
      'POST /api/v1/applications/a-1/link/': { body: { ...LINKED, movedTickets: 2 } },
    });
    await userEvent.click(within(block).getByRole('button', { name: /Подтвердить связь/ }));
    expect(
      await screen.findByText('Передано обращений прежнего аккаунт-менеджера: 2'),
    ).toBeInTheDocument();
    expect(calls.find((call) => call.method === 'POST')?.body).toEqual({ company: 'c9' });
  });

  it('инженер видит портфель без заявок и не запрашивает их', async () => {
    serve({
      'GET /api/v1/me/': { body: { ...ME, role: 'engineer' } },
      'GET /api/v1/portfolio/': { body: [ROW] },
    });
    renderAt('/portfolio');
    await screen.findByRole('table', { name: 'Компании' });
    expect(screen.queryByRole('region', { name: 'Заявки' })).not.toBeInTheDocument();
    expect(calls.some((call) => call.url.startsWith('/api/v1/applications/'))).toBe(false);
  });

  it('ошибка поля от сервера показывается в форме заявки', async () => {
    serve({
      'GET /api/v1/me/': { body: ME },
      'POST /api/v1/applications/': {
        status: 400,
        body: { contactPhone: ['Телефон: цифры и знаки + ( ) -'] },
      },
    });
    renderAt('/applications/new');
    await userEvent.type(await screen.findByLabelText(/Организация/), 'ООО «Ромашка»');
    await userEvent.type(screen.getByLabelText(/ИНН/), '7707083893');
    await userEvent.type(screen.getByLabelText(/Контактное лицо/), 'Иванова Анна');
    await userEvent.type(screen.getByLabelText(/Телефон/), '+7 (900)');
    fireEvent.change(screen.getByLabelText(/Когда поступила/), {
      target: { value: '2026-12-15T10:30' },
    });
    await userEvent.click(screen.getByRole('button', { name: 'Завести заявку' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Телефон: цифры и знаки');
    expect(calls.find((call) => call.method === 'POST')?.body).toMatchObject({
      channel: 'phone',
      inn: '7707083893',
      receivedAt: '2026-12-15T07:30:00.000Z', // 10:30 МСК при любом поясе браузера
    });
  });

  it('сотрудники: список, заведение, правка только изменённых полей, блокировка', async () => {
    const ADMIN = { ...ME, role: 'admin' };
    const ANNA = {
      id: 's-1', fullName: 'Анна', yandexLogin: 'anna@osla.ru', role: 'operator', bound: false,
      isBlocked: false, blockedAt: null as string | null,
    }; // prettier-ignore
    const routesFor = (anna: typeof ANNA) => ({
      'GET /api/v1/me/': { body: ADMIN },
      'GET /api/v1/staff/': { body: [anna] },
      'POST /api/v1/staff/': { status: 201, body: anna },
      'PATCH /api/v1/staff/s-1/': { body: anna },
      'POST /api/v1/staff/s-1/block/': { body: { ...anna, isBlocked: true } },
      'POST /api/v1/staff/s-1/unblock/': { body: anna },
    });
    serve(routesFor(ANNA));
    renderAt('/admin');
    const section = await screen.findByRole('region', { name: 'Сотрудники' });
    expect(await within(section).findByText('anna@osla.ru')).toBeInTheDocument();
    expect(calls.map((call) => `${call.method} ${call.url}`)).toContain('GET /api/v1/staff/');

    const form = within(section).getByRole('form', { name: 'Новый сотрудник' });
    await userEvent.type(within(form).getByLabelText('ФИО'), 'Мария');
    await userEvent.type(within(form).getByLabelText('Логин Яндекс 360'), 'maria@osla.ru');
    await userEvent.selectOptions(within(form).getByLabelText('Роль'), 'engineer');
    await userEvent.click(within(form).getByRole('button', { name: 'Завести' }));
    await waitFor(() => {
      expect(calls.some((call) => call.method === 'POST')).toBe(true);
    });
    expect(calls.find((call) => call.method === 'POST')).toEqual({
      url: '/api/v1/staff/',
      method: 'POST',
      csrf: 'tok+1',
      body: { fullName: 'Мария', yandexLogin: 'maria@osla.ru', role: 'engineer' },
    });

    serve(routesFor(ANNA));
    await userEvent.click(within(section).getByRole('button', { name: 'Изменить' }));
    const edit = within(section).getByRole('form', { name: 'Изменить: Анна' });
    await userEvent.selectOptions(within(edit).getByLabelText('Роль'), 'lead');
    await userEvent.click(within(edit).getByRole('button', { name: 'Сохранить' }));
    await waitFor(() => {
      expect(calls.some((call) => call.method === 'PATCH')).toBe(true);
    });
    expect(calls.find((call) => call.method === 'PATCH')).toEqual({
      url: '/api/v1/staff/s-1/',
      method: 'PATCH',
      csrf: 'tok+1',
      body: { role: 'lead' },
    });

    serve(routesFor(ANNA));
    await userEvent.click(within(section).getByRole('button', { name: 'Заблокировать' }));
    await userEvent.click(
      within(section).getByRole('button', { name: 'Нажмите ещё раз, чтобы заблокировать' }),
    );
    await waitFor(() => {
      expect(calls.some((call) => call.method === 'POST')).toBe(true);
    });
    expect(calls.find((call) => call.method === 'POST')).toMatchObject({
      url: '/api/v1/staff/s-1/block/',
      csrf: 'tok+1',
      body: null,
    });

    serve(routesFor({ ...ANNA, isBlocked: true, blockedAt: '2026-12-20T07:00:00Z' }));
    cleanup();
    renderAt('/admin');
    const again = await screen.findByRole('region', { name: 'Сотрудники' });
    await userEvent.click(await within(again).findByRole('button', { name: 'Разблокировать' }));
    await waitFor(() => {
      expect(calls.some((call) => call.method === 'POST')).toBe(true);
    });
    expect(calls.find((call) => call.method === 'POST')?.url).toBe('/api/v1/staff/s-1/unblock/');
  });

  it('отказ сервера в заведении сотрудника показывается его текстом', async () => {
    serve({
      'GET /api/v1/me/': { body: { ...ME, role: 'admin' } },
      'GET /api/v1/staff/': { body: [] },
      'POST /api/v1/staff/': {
        status: 400,
        body: { detail: 'Сотрудник с таким логином уже есть' },
      },
    });
    renderAt('/admin');
    const form = await screen.findByRole('form', { name: 'Новый сотрудник' });
    await userEvent.type(within(form).getByLabelText('ФИО'), 'Анна');
    await userEvent.type(within(form).getByLabelText('Логин Яндекс 360'), 'anna@other.ru');
    await userEvent.click(within(form).getByRole('button', { name: 'Завести' }));
    expect(await within(form).findByRole('alert')).toHaveTextContent(
      'Сотрудник с таким логином уже есть',
    );
  });

  it('отказ в правах на сотрудников — текст сервера, а не «сервер недоступен»', async () => {
    serve({
      'GET /api/v1/me/': { body: { ...ME, role: 'admin' } },
      'GET /api/v1/staff/': {
        status: 403,
        body: { detail: 'Сотрудниками управляет администратор SupDesk' },
      },
      'GET /api/v1/work-hours/': { body: HOURS },
      'GET /api/v1/ticket-routing/': { body: ROUTING },
      'GET /api/v1/modules/': { body: [] },
      'GET /api/v1/product-sections/': { body: [] },
    });
    renderAt('/admin');
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Сотрудниками управляет администратор SupDesk',
    );
  });

  it.each([
    [200, 'Как загрузить файл на Диск'],
    [500, 'Не удалось подобрать статьи.'],
  ])('статьи по теме обращения: путь запроса и ответ %i (#196)', async (status, text) => {
    const article = {
      id: 'OSLA-KB-003',
      title: 'Как загрузить файл на Диск',
      type: 'Инструкция',
      module: 'Управление',
      path: 'Управление › Диск',
      flagged: false,
    };
    serve({
      'GET /api/v1/me/': { body: ME },
      [`GET /api/v1/tickets/${TICKET.id}/`]: { body: TICKET },
      [`GET /api/v1/tickets/${TICKET.id}/kb-suggestions/`]: {
        status,
        body: status === 200 ? [article] : { detail: 'Ошибка' },
      },
    });
    renderAt(`/tickets/${TICKET.id}`);
    const region = await screen.findByRole('region', { name: 'Статьи по теме' });
    expect(await within(region).findByText(text)).toBeInTheDocument();
    expect(calls.some((c) => c.url === `/api/v1/tickets/${TICKET.id}/kb-suggestions/`)).toBe(true);
  });

  it('проблемы: отбор статуса и раздела уходит в запрос списка (#226)', async () => {
    serve({
      'GET /api/v1/me/': { body: ME },
      'GET /api/v1/product-sections/': {
        body: [{ code: 'disk', name: 'Диск', position: 10, active: true }],
      },
      'GET /api/v1/problems/': { body: [] },
    });
    renderAt('/problems');
    expect(await screen.findByText('Проблем нет.')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Исправлена' }));
    await userEvent.selectOptions(screen.getByRole('combobox', { name: 'Раздел' }), 'disk');
    await waitFor(() => {
      expect(calls.some((c) => c.url === '/api/v1/problems/?status=fixed&section=disk')).toBe(true);
    });
  });

  it('проблема у обращения: путь и тело PUT, затем карточка перечитывается (#226)', async () => {
    const problem = {
      id: '7c0e7a54-0000-4000-8000-000000000226',
      number: 4,
      title: 'Не грузятся большие файлы',
      status: 'open',
      section: null,
      devTask: '',
      authorName: 'Анна',
      createdAt: '2026-12-22T07:00:00Z',
      ticketCount: 0,
      companyCount: 0,
    };
    serve({
      'GET /api/v1/me/': { body: ME },
      'GET /api/v1/product-sections/': { body: [] },
      'GET /api/v1/problems/': { body: [problem] },
      [`GET /api/v1/tickets/${TICKET.id}/`]: { body: TICKET },
      [`PUT /api/v1/tickets/${TICKET.id}/problem/`]: { body: TICKET },
    });
    renderAt(`/tickets/${TICKET.id}`);
    const block = await screen.findByRole('region', { name: 'Проблема продукта' });
    await userEvent.type(within(block).getByRole('searchbox', { name: 'Найти проблему' }), 'P-4');
    await userEvent.click(await within(block).findByRole('button', { name: 'Привязать' }));
    expect(calls.map((c) => c.url)).toContain('/api/v1/problems/?search=P-4&open=true');
    await waitFor(() => {
      expect(calls.filter((c) => c.url === `/api/v1/tickets/${TICKET.id}/`)).toHaveLength(2);
    });
    const put = calls.filter((c) => c.method === 'PUT');
    expect(put).toEqual([
      expect.objectContaining({
        url: `/api/v1/tickets/${TICKET.id}/problem/`,
        body: { problem: problem.id },
      }),
    ]);
    expect(put[0]?.csrf).not.toBeNull();
  });

  it('модули: путь и тело PUT, после него меню берёт новое состояние из /me (#193)', async () => {
    const crm = { key: 'crm', name: 'Продажи (CRM)', changedAt: null, changedBy: null };
    serve({
      'GET /api/v1/me/': { body: { ...ME, role: 'admin', modules: { crm: false } } },
      'GET /api/v1/staff/': { body: [] },
      'GET /api/v1/work-hours/': { body: HOURS },
      'GET /api/v1/ticket-routing/': { body: ROUTING },
      'GET /api/v1/modules/': { body: [{ ...crm, enabled: false }] },
      'PUT /api/v1/modules/crm/': { body: { ...crm, enabled: true } },
    });
    renderAt('/admin');
    await userEvent.click(await screen.findByRole('checkbox', { name: 'Продажи (CRM)' }));
    const put = () => calls.filter((c) => c.method === 'PUT' && c.url === '/api/v1/modules/crm/');
    await waitFor(() => {
      expect(put()).toHaveLength(1);
    });
    expect(put()[0]?.body).toEqual({ enabled: true });
    await waitFor(() => {
      expect(calls.filter((c) => c.url === '/api/v1/me/').length).toBeGreaterThan(1);
    });
  });

  it('рабочие часы: путь, тело PUT и текст отказа сервера (#139)', async () => {
    serve({
      'GET /api/v1/me/': { body: { ...ME, role: 'lead' } },
      'GET /api/v1/assignments/': { body: [] },
      'GET /api/v1/staffing/managers/': { body: [] },
      'GET /api/v1/substitutions/': { body: [] },
      'GET /api/v1/work-hours/': { body: HOURS },
      'GET /api/v1/ticket-routing/': { body: ROUTING },
      'PUT /api/v1/work-hours/': {
        status: 400,
        body: { detail: ['Время задаётся с шагом 15 минут'] },
      },
    });
    renderAt('/admin');
    const region = await screen.findByRole('region', { name: 'Рабочие часы службы' });
    fireEvent.change(await within(region).findByLabelText('С'), { target: { value: '09:10' } });
    await userEvent.click(within(region).getByRole('button', { name: 'Сохранить' }));
    expect(await within(region).findByRole('alert')).toHaveTextContent(
      'Время задаётся с шагом 15 минут',
    );
    expect(calls.filter((call) => call.method === 'PUT')).toEqual([
      expect.objectContaining({
        url: '/api/v1/work-hours/',
        body: { dayStart: '09:10', dayEnd: '19:00' },
      }),
    ]);
  });

  it('очереди обращений: путь, тело PUT и текст отказа сервера (#285)', async () => {
    serve({
      'GET /api/v1/me/': { body: { ...ME, role: 'admin' } },
      'GET /api/v1/staff/': { body: [] },
      'GET /api/v1/work-hours/': { body: HOURS },
      'GET /api/v1/ticket-routing/': { body: ROUTING },
      'GET /api/v1/modules/': { body: [] },
      'GET /api/v1/product-sections/': { body: [] },
      'PUT /api/v1/ticket-routing/': {
        status: 400,
        body: { detail: ['Укажите очередь для каждого типа обращения'] },
      },
    });
    renderAt('/admin');
    const region = await screen.findByRole('region', { name: 'Очереди обращений' });
    await userEvent.selectOptions(
      await within(region).findByLabelText('Очередь: Консультация'),
      'technical',
    );
    await userEvent.click(within(region).getByRole('button', { name: 'Сохранить' }));
    expect(await within(region).findByRole('alert')).toHaveTextContent(
      'Укажите очередь для каждого типа обращения',
    );
    const routes = ROUTING.routes.map((r) =>
      r.type === 'consultation' ? { ...r, queue: 'technical' } : r,
    );
    expect(calls.filter((call) => call.method === 'PUT')).toEqual([
      expect.objectContaining({ url: '/api/v1/ticket-routing/', body: { routes } }),
    ]);
  });

  it('макросы: пока список не пришёл — «Загрузка…», а не «не нашлось» (#331)', async () => {
    serve({ 'GET /api/v1/me/': { body: ME } });
    const served = globalThis.fetch;
    vi.stubGlobal('fetch', (input: RequestInfo | URL, init?: RequestInit) =>
      (input instanceof Request ? input.url : String(input)).includes('/macros/')
        ? new Promise(() => undefined)
        : served(input, init),
    );
    renderAt('/macros');
    await screen.findByRole('heading', { level: 1, name: 'Макросы' });
    expect(screen.getByRole('status')).toHaveTextContent('Загрузка…');
    expect(screen.queryByText('Макросов не нашлось.')).toBeNull();
  });

  it('макросы: пути и тела создания, правки, архива, истории и возврата (#331)', async () => {
    const macro = {
      id: 'm-1',
      title: 'Вход',
      category: 'Вход',
      text: 'Новый',
      shared: true,
      archived: false,
      version: 2,
      author: { id: 'a-1', fullName: 'Анна' },
      updatedAt: '2026-12-25T10:00:00Z',
      canEdit: true,
    };
    const row = {
      ...macro,
      op: 'edited',
      restoredFrom: null,
      changedAt: macro.updatedAt,
      changedBy: macro.author,
    };
    serve({
      'GET /api/v1/me/': { body: { ...ME, role: 'lead' } },
      'GET /api/v1/macros/': { body: [macro] },
      'POST /api/v1/macros/': { status: 201, body: macro },
      'PUT /api/v1/macros/m-1/': { body: macro },
      'POST /api/v1/macros/m-1/archive/': { body: macro },
      'GET /api/v1/macros/m-1/history/': {
        body: [row, { ...row, version: 1, op: 'created', text: 'Старый' }],
      },
      'POST /api/v1/macros/m-1/restore/': { body: macro },
    });
    renderAt('/macros');
    const press = async (name: string) => {
      await userEvent.click(await screen.findByRole('button', { name }));
    };
    await press('ВходВход');
    await press('Копировать');
    await press('Сохранить');
    await press('Изменить');
    await press('Сохранить');
    await press('В архив');
    await press('История');
    await press('Вернуть эту версию');
    await press('Вернуть');
    await waitFor(() => {
      expect(calls.at(-1)?.url).not.toBe('/api/v1/macros/m-1/archive/');
      expect(calls.filter((call) => call.method !== 'GET')).toHaveLength(4);
    });
    const fields = { title: 'Вход', category: 'Вход', text: 'Новый' };
    expect(calls.filter((call) => call.method !== 'GET')).toEqual(
      [
        {
          method: 'POST',
          url: '/api/v1/macros/',
          body: { ...fields, title: 'Вход (копия)', shared: false },
        },
        {
          method: 'PUT',
          url: '/api/v1/macros/m-1/',
          body: { ...fields, shared: true, version: 2 },
        },
        {
          method: 'POST',
          url: '/api/v1/macros/m-1/archive/',
          body: { archived: true, version: 2 },
        },
        { method: 'POST', url: '/api/v1/macros/m-1/restore/', body: { to: 1, version: 2 } },
      ].map((call) => expect.objectContaining(call) as unknown),
    );
  });

  it('закрепления и замещения руководителя: пути, тела и тексты отказов', async () => {
    const LEAD = { ...ME, role: 'lead' };
    const ANNA = { id: 'a-1', fullName: 'Анна' };
    const BORIS = { id: 'b-1', fullName: 'Борис' };
    const ALPHA = { companyId: 'c-1', name: 'Альфа', inn: null, operator: ANNA,
                    since: '2026-12-01T09:00:00Z' }; // prettier-ignore
    const SUB = { id: 'sb-1', absent: ANNA, substitute: BORIS, startsAt: '2027-01-10T06:00:00Z',
                  endsAt: '2027-01-20T06:00:00Z' }; // prettier-ignore
    const base = {
      'GET /api/v1/me/': { body: LEAD },
      'GET /api/v1/staffing/managers/': { body: [ANNA, BORIS] },
      'GET /api/v1/assignments/': { body: [ALPHA] },
      'GET /api/v1/substitutions/': { body: [SUB] },
    };
    serve({
      ...base,
      'POST /api/v1/assignments/': {
        status: 201,
        body: { companyId: 'c-1', operator: BORIS, movedTickets: 3 },
      },
    });
    renderAt('/admin');
    const assignments = await screen.findByRole('region', { name: 'Закрепления' });
    await within(assignments).findByText('Альфа');
    await waitFor(() => {
      expect(within(assignments).getAllByRole('option', { name: 'Борис' })).toHaveLength(1);
    });
    await userEvent.selectOptions(within(assignments).getByLabelText('Передать'), 'b-1');
    await userEvent.click(within(assignments).getByRole('button', { name: 'Передать' }));
    await userEvent.click(
      within(assignments).getByRole('button', {
        name: 'Нажмите ещё раз: открытые обращения перейдут новому',
      }),
    );
    expect(await within(assignments).findByRole('status')).toHaveTextContent(
      'Обращений перешло: 3',
    );
    expect(calls.find((call) => call.method === 'POST')).toEqual({
      url: '/api/v1/assignments/',
      method: 'POST',
      csrf: 'tok+1',
      body: { company: 'c-1', operator: 'b-1' },
    });

    // Сервер присылает detail и строкой, и списком (ошибка модели, ревью #130).
    serve({
      ...base,
      'POST /api/v1/substitutions/': {
        status: 400,
        body: { detail: ['Замещающий сам отсутствует в эти даты'] },
      },
      'POST /api/v1/substitutions/sb-1/end/': { body: SUB },
    });
    await userEvent.click(screen.getByRole('button', { name: 'Замещения' }));
    const substitutions = screen.getByRole('region', { name: 'Замещения' });
    const form = within(substitutions).getByRole('form', { name: 'Новое замещение' });
    await userEvent.selectOptions(within(form).getByLabelText('Отсутствует'), 'b-1');
    await userEvent.selectOptions(within(form).getByLabelText('Замещает'), 'a-1');
    fireEvent.change(within(form).getByLabelText('С (МСК)'), {
      target: { value: '2027-01-12T09:00' },
    });
    fireEvent.change(within(form).getByLabelText('По (МСК)'), {
      target: { value: '2027-01-15T18:00' },
    });
    await userEvent.click(within(form).getByRole('button', { name: 'Назначить' }));
    expect(await within(form).findByRole('alert')).toHaveTextContent(
      'Замещающий сам отсутствует в эти даты',
    );
    expect(calls.find((call) => call.method === 'POST')).toEqual({
      url: '/api/v1/substitutions/',
      method: 'POST',
      csrf: 'tok+1',
      body: {
        absent: 'b-1',
        substitute: 'a-1',
        startsAt: '2027-01-12T06:00:00.000Z', // 09:00 МСК при любом поясе браузера
        endsAt: '2027-01-15T15:00:00.000Z',
      },
    });

    const table = await within(substitutions).findByRole('table');
    await userEvent.click(within(table).getByRole('button', { name: 'Отменить' }));
    await userEvent.click(within(table).getByRole('button', { name: 'Нажмите ещё раз: отменить' }));
    await waitFor(() => {
      expect(calls.some((call) => call.url === '/api/v1/substitutions/sb-1/end/')).toBe(true);
    });
    expect(calls.find((call) => call.url === '/api/v1/substitutions/sb-1/end/')).toMatchObject({
      method: 'POST',
      body: null,
    });
  });

  it('замещение инженеров: список из staffing/engineers/ и тело POST (#285)', async () => {
    const PETR = { id: 'e-1', fullName: 'Пётр' };
    const OLGA = { id: 'e-2', fullName: 'Ольга' };
    serve({
      'GET /api/v1/me/': { body: { ...ME, role: 'lead' } },
      'GET /api/v1/assignments/': { body: [] },
      'GET /api/v1/staffing/managers/': { body: [] },
      'GET /api/v1/staffing/engineers/': { body: [PETR, OLGA] },
      'GET /api/v1/substitutions/': { body: [] },
      'GET /api/v1/work-hours/': { body: HOURS },
      'GET /api/v1/ticket-routing/': { body: ROUTING },
      'POST /api/v1/substitutions/': {
        status: 400,
        body: { detail: 'Замещающий должен быть той же роли' },
      },
    });
    renderAt('/admin');
    await userEvent.click(await screen.findByRole('button', { name: 'Замещения' }));
    const form = screen.getByRole('form', { name: 'Новое замещение' });
    await userEvent.click(within(form).getByLabelText('Инженера'));
    await within(form).findAllByRole('option', { name: 'Пётр' }); // список инженеров загружен
    await userEvent.selectOptions(within(form).getByLabelText('Отсутствует'), 'e-1');
    await userEvent.selectOptions(within(form).getByLabelText('Замещает'), 'e-2');
    fireEvent.change(within(form).getByLabelText('С (МСК)'), {
      target: { value: '2027-01-12T09:00' },
    });
    fireEvent.change(within(form).getByLabelText('По (МСК)'), {
      target: { value: '2027-01-15T18:00' },
    });
    await userEvent.click(within(form).getByRole('button', { name: 'Назначить' }));
    expect(await within(form).findByRole('alert')).toHaveTextContent(
      'Замещающий должен быть той же роли',
    );
    expect(calls.some((call) => call.url === '/api/v1/staffing/engineers/')).toBe(true);
    expect(calls.find((call) => call.method === 'POST')).toMatchObject({
      url: '/api/v1/substitutions/',
      body: { absent: 'e-1', substitute: 'e-2' },
    });
  });

  it('замещение коммерческих специалистов: список из staffing/specialists/ (#285)', async () => {
    serve({
      'GET /api/v1/me/': { body: { ...ME, role: 'lead' } },
      'GET /api/v1/assignments/': { body: [] },
      'GET /api/v1/staffing/managers/': { body: [] },
      'GET /api/v1/staffing/specialists/': { body: [{ id: 's-1', fullName: 'Кира' }] },
      'GET /api/v1/substitutions/': { body: [] },
      'GET /api/v1/work-hours/': { body: HOURS },
      'GET /api/v1/ticket-routing/': { body: ROUTING },
    });
    renderAt('/admin');
    await userEvent.click(await screen.findByRole('button', { name: 'Замещения' }));
    const form = screen.getByRole('form', { name: 'Новое замещение' });
    await userEvent.click(within(form).getByLabelText('Коммерческого специалиста'));
    expect(await within(form).findAllByRole('option', { name: 'Кира' })).toHaveLength(2);
  });

  it('коммерческий специалист: карточка без запросов компании и привязок (#285)', async () => {
    const url = `/api/v1/tickets/${TICKET.id}/`;
    serve({
      'GET /api/v1/me/': { body: { ...ME, role: 'commercial' } },
      [`GET ${url}`]: {
        body: {
          ...TICKET,
          context: { role: '', device: '', events: [] },
          companyCard: { name: 'Монолит', inn: '7707083893', stage: 2, operatorName: 'Анна' },
        },
      },
      [`GET ${url}kb-suggestions/`]: { body: [] },
      'GET /api/v1/product-sections/': { body: [] },
    });
    renderAt(`/tickets/${TICKET.id}`);
    const card = await screen.findByRole('region', { name: 'Монолит' });
    expect(card).toHaveTextContent('ИНН: 7707083893');
    expect(card).toHaveTextContent('Аккаунт-менеджер: Анна');
    expect(
      calls.filter(({ url: path }) => /companies|problems|incidents|applications/.test(path)),
    ).toEqual([]);
  });

  it('журнал аудитора: параметры фильтров, проверка цепочки, текст отказа', async () => {
    const AUDITOR = { ...ME, role: 'auditor' };
    const ROW = {
      seq: 7, occurred_at: '2026-12-20T07:00:00Z', actor_id: 'a-1', actor_role: 'operator',
      action: 'company_viewed', company_id: 'c0ffee00-0000-4000-8000-000000000001',
      object_type: '', object_id: '', details: { rows: 1 },
      actionLabel: 'Просмотр данных компании', actorName: 'Анна',
    }; // prettier-ignore
    const PAGE = {
      count: 1,
      results: [ROW],
      actions: [{ value: 'company_viewed', label: 'Просмотр данных компании' }],
    };
    serve({
      'GET /api/v1/me/': { body: AUDITOR },
      'GET /api/v1/audit/view/': { body: PAGE },
      'GET /api/v1/audit/chain/': {
        body: { ok: false, entries: 9, last_seq: 9, last_hash: 'f'.repeat(64), broken_seq: 4,
                reason: 'hash' }, // prettier-ignore
      },
    });
    renderAt('/admin');
    const region = await screen.findByRole('region', { name: 'Журнал доступа' });
    await within(region).findByText('{"rows":1}');
    expect(calls.find((call) => call.url.startsWith('/api/v1/audit/view/'))?.url).toBe(
      '/api/v1/audit/view/?offset=0',
    );

    await userEvent.click(within(region).getByRole('button', { name: 'Анна' }));
    await userEvent.selectOptions(within(region).getByLabelText('Действие'), 'company_viewed');
    await waitFor(() => {
      expect(calls.map((call) => call.url)).toContain(
        '/api/v1/audit/view/?action=company_viewed&actor=a-1&offset=0',
      );
    });

    await userEvent.click(within(region).getByRole('button', { name: 'Проверить цепочку' }));
    expect(await within(region).findByRole('status')).toHaveTextContent(
      'Цепочка нарушена на записи №4',
    );

    cleanup();
    serve({
      'GET /api/v1/me/': { body: AUDITOR },
      'GET /api/v1/audit/view/': {
        status: 400,
        body: { from: ['Нужен часовой пояс, например +03:00 или Z'] },
      },
    });
    renderAt('/admin');
    expect(await screen.findByRole('alert')).toHaveTextContent('Нужен часовой пояс');
  });

  it('журнал аудитора: листание по 50 и конец периода', async () => {
    serve({
      'GET /api/v1/me/': { body: { ...ME, role: 'auditor' } },
      'GET /api/v1/audit/view/': { body: { count: 120, results: [], actions: [] } },
    });
    renderAt('/admin');
    const region = await screen.findByRole('region', { name: 'Журнал доступа' });
    const newer = await within(region).findByRole('button', { name: '← Новее' });
    expect(newer).toBeDisabled();
    await userEvent.click(within(region).getByRole('button', { name: 'Старее →' }));
    await userEvent.click(within(region).getByRole('button', { name: 'Старее →' }));
    expect(within(region).getByRole('button', { name: 'Старее →' })).toBeDisabled();
    await userEvent.click(newer);
    // Ввод по сегментам: промежуточные даты не уходят на сервер, запрос — один, по «Показать».
    const before = calls.length;
    for (const value of [
      '0002-12-20T12:00',
      '0020-12-20T12:00',
      '0202-12-20T12:00',
      '2026-12-20T12:00',
    ]) {
      // prettier-ignore
      fireEvent.change(within(region).getByLabelText('По (МСК)'), { target: { value } });
    }
    expect(calls.length).toBe(before);
    await userEvent.click(within(region).getByRole('button', { name: 'Показать' }));
    await waitFor(() => {
      expect(calls.map((call) => call.url)).toContain(
        '/api/v1/audit/view/?to=2026-12-20T09%3A00%3A00.000Z&offset=0',
      );
    });
    expect(calls.slice(before).filter((call) => call.url.includes('to='))).toHaveLength(1);
    const offsets = calls.map((call) => new URL(call.url, 'http://x').searchParams.get('offset'));
    expect(offsets).toEqual(expect.arrayContaining(['0', '50', '100']));
  });

  it('права с сервера: роли и отказы «нет данных», страницы по «Показать ещё» (#166)', async () => {
    const person = (id: string, name: string) => ({
      userId: id,
      name,
      roles: null,
      granted: [
        {
          module: 'TASK',
          name: 'Задачи',
          scope: 'COMPANY',
          actions: ['read', 'create', 'approve'],
        },
      ],
    });
    serve({
      'GET /api/v1/me/': { body: ME },
      'GET /api/v1/companies/c1/': { body: CARD },
      'GET /api/v1/companies/c1/permissions/': {
        body: { users: [person('u1', 'Пётр Петров')], total: 2, nextOffset: 1, denials: null },
      },
    });
    renderAt('/companies/c1?tab=permissions');
    const roles = await screen.findByRole('region', { name: 'Роли и права' });
    const row = within(roles).getByText('Пётр Петров').closest('tr') as HTMLElement;
    expect(within(row).getByText('нет данных')).toBeVisible();
    expect(within(row).getByText('Задачи (компания): просмотр, создание, approve')).toBeVisible();
    expect(screen.getByText(/Данных об отказах пока нет/)).toBeVisible();
    expect(screen.queryByText('Отказов по правам не было.')).toBeNull();
    expect(calls.at(-1)?.url).toBe('/api/v1/companies/c1/permissions/');

    serve({
      'GET /api/v1/companies/c1/permissions/': {
        body: { users: [person('u2', 'Анна Смирнова')], total: 2, nextOffset: null, denials: null },
      },
    });
    await userEvent.click(screen.getByRole('button', { name: 'Показать ещё (показано 1 из 2)' }));
    expect(await within(roles).findByText('Анна Смирнова')).toBeVisible();
    expect(within(roles).getByText('Пётр Петров')).toBeVisible();
    expect(calls.at(-1)?.url).toBe('/api/v1/companies/c1/permissions/?offset=1');
    expect(screen.queryByRole('button', { name: /Показать ещё/ })).toBeNull();
  });

  it('права: у пользователя без прав так и написано', async () => {
    serve({
      'GET /api/v1/me/': { body: ME },
      'GET /api/v1/companies/c1/': { body: CARD },
      'GET /api/v1/companies/c1/permissions/': {
        body: {
          users: [{ userId: 'u1', name: 'Пётр Петров', roles: null, granted: [] }],
          total: 1,
          nextOffset: null,
          denials: null,
        },
      },
    });
    renderAt('/companies/c1?tab=permissions');
    expect(await screen.findByText('нет прав')).toBeVisible();
  });

  it('права: Core не ответил — сообщение об ошибке', async () => {
    serve({
      'GET /api/v1/me/': { body: ME },
      'GET /api/v1/companies/c1/': { body: CARD },
      'GET /api/v1/companies/c1/permissions/': { status: 503, body: { detail: 'Core не ответил' } },
    });
    renderAt('/companies/c1?tab=permissions');
    expect(await screen.findByText('Не удалось загрузить права.')).toHaveAttribute('role', 'alert');
  });

  it('инженер видит карточку эскалации, но ручных отметок этапов не видит', async () => {
    serve({
      'GET /api/v1/me/': { body: { ...ME, role: 'engineer' } },
      'GET /api/v1/companies/c1/': { body: CARD },
    });
    renderAt('/companies/c1');
    expect(await screen.findByText(/Заявка подана/)).toBeInTheDocument();
    expect(screen.queryByText('Ручные отметки этапов')).not.toBeInTheDocument();
  });

  it('дашборд приходит с сервера', async () => {
    serve({ 'GET /api/v1/me/': { body: ME }, 'GET /api/v1/dashboard/': { body: DASHBOARD } });
    renderAt('/dashboard');
    expect(await screen.findByRole('heading', { name: 'Мои показатели' })).toBeVisible();
    expect(screen.getByRole('link', { name: '№12 · СК Монолит' })).toHaveAttribute(
      'href',
      '/tickets/t1',
    );
    expect(screen.getByRole('rowheader', { name: 'Оператор Анна' })).toBeVisible();
    expect(calls.map((call) => call.url)).toContain('/api/v1/dashboard/');
  });

  it('дашборд без прав — понятная ошибка', async () => {
    serve({ 'GET /api/v1/me/': { body: ME }, 'GET /api/v1/dashboard/': { status: 403, body: {} } });
    renderAt('/dashboard');
    expect(await screen.findByRole('alert')).toHaveTextContent('Не удалось загрузить дашборд.');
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
    expect(down.error).toEqual({ status: 503, message: 'Сервер SupDesk недоступен' });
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
