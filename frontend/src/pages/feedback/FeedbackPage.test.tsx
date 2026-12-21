import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createMemoryRouter } from 'react-router';

import { App } from '../../app/App';
import * as backend from '../../app/api/fixtures/backend';
import { createFeedback, resetFeedback, seedFeedback } from '../../app/api/fixtures/feedback';
import { setOperatorLevel } from '../../app/api/fixtures/session';
import { routes } from '../../app/router/routes.config';
import { createStore } from '../../app/store/store';

function renderAt(path: string) {
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  render(<App store={createStore()} router={router} />);
  return router;
}

function draft(text: string) {
  return {
    kind: 'idea' as const,
    text,
    route: '/portfolio',
    appVersion: '1.0',
    platform: 'Linux · Chrome · 1280×800',
    clientLog: 'nav /portfolio',
    screenshot: new Blob(['x'], { type: 'image/jpeg' }),
  };
}

beforeEach(() => {
  resetFeedback();
});

afterEach(() => {
  setOperatorLevel('L2');
  vi.restoreAllMocks();
});

describe('раздел «Замечания»', () => {
  it('руководитель видит все замечания и бейдж новых в меню', async () => {
    setOperatorLevel('lead');
    seedFeedback('Не грузится лента');
    seedFeedback('Кнопка уезжает');
    renderAt('/feedback');
    const table = await screen.findByRole('table');
    expect(within(table).getAllByRole('row')).toHaveLength(3);
    expect(within(table).getByText('Кнопка уезжает')).toBeInTheDocument();
    expect(
      await screen.findByRole('link', { name: 'Замечания, ждут внимания: 2' }),
    ).toBeInTheDocument();
    expect(screen.getByText(/Все замечания сотрудников/)).toBeInTheDocument();
  });

  it('сотрудник видит только свои; отбор по статусу', async () => {
    seedFeedback('Чужое замечание');
    createFeedback(draft('Моё замечание'));
    const user = userEvent.setup();
    renderAt('/feedback');
    const table = await screen.findByRole('table');
    expect(within(table).getByText('Моё замечание')).toBeInTheDocument();
    expect(within(table).queryByText('Чужое замечание')).toBeNull();
    await user.click(screen.getByRole('button', { name: 'Исправлено (0)' }));
    expect(await screen.findByText('Замечаний нет.')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Все' }));
    expect(await screen.findByRole('table')).toBeInTheDocument();
  });

  it('модуль выключен — раздела нет', async () => {
    const me = backend.getMe();
    vi.spyOn(backend, 'getMe').mockReturnValue({ ...me, feedback: false });
    renderAt('/feedback');
    expect(await screen.findByRole('alert')).toHaveTextContent('Раздел «Замечания» выключен.');
    expect(screen.queryByRole('link', { name: /Замечания/ })).toBeNull();
  });

  it('ошибка сервера — сообщение', async () => {
    vi.spyOn(backend, 'getFeedbackList').mockImplementation(() => {
      throw new backend.ForbiddenError('Нет доступа');
    });
    renderAt('/feedback');
    expect(await screen.findByRole('alert')).toHaveTextContent('Нет доступа');
  });
});

describe('карточка замечания', () => {
  it('руководитель меняет статус, приоритет и заметку; история пишется', async () => {
    setOperatorLevel('lead');
    const item = createFeedback(draft('Таблица уезжает\nна узком экране'));
    const user = userEvent.setup();
    renderAt(`/feedback/${item.id}`);
    expect(await screen.findByRole('heading', { name: 'Замечание №1: Идея' })).toBeInTheDocument();
    expect(screen.getByRole('img', { name: 'Снимок экрана к замечанию №1' })).toHaveAttribute(
      'src',
      `/api/v1/feedback/${item.id}/screenshot/`,
    );
    expect(screen.getByText('nav /portfolio')).toBeInTheDocument();
    const form = screen.getByRole('form', { name: 'Разбор' });
    const save = within(form).getByRole('button', { name: 'Сохранить' });
    expect(save).toBeDisabled();
    await user.selectOptions(within(form).getByLabelText('Статус'), 'testing');
    await user.selectOptions(within(form).getByLabelText('Приоритет'), 'high');
    await user.type(within(form).getByLabelText('Заметка для автора'), 'Поправили ширину');
    await user.click(save);
    const history = await screen.findByRole('list', { name: 'История' });
    expect(
      within(history).getByText(/Статус: Запрос на исправление → Исправлено/),
    ).toBeInTheDocument();
    expect(within(history).getByText(/Приоритет: Обычный → Высокий/)).toBeInTheDocument();
    expect(screen.getByText('Поправили ширину', { selector: 'span' })).toBeInTheDocument();
  });

  it('автор принимает исправление', async () => {
    const item = createFeedback(draft('Нет фильтра'));
    setOperatorLevel('lead');
    backend.changeFeedback({ id: item.id, status: 'testing' });
    setOperatorLevel('L2');
    const user = userEvent.setup();
    renderAt(`/feedback/${item.id}`);
    const accept = await screen.findByRole('group', { name: 'Приёмка' });
    expect(screen.queryByRole('form', { name: 'Разбор' })).toBeNull();
    await user.click(within(accept).getByRole('button', { name: 'Принять' }));
    expect(await screen.findByText(/Исправлено → Принято/)).toBeInTheDocument();
    expect(screen.queryByRole('group', { name: 'Приёмка' })).toBeNull();
  });

  it('автор возвращает в работу только с комментарием', async () => {
    const item = createFeedback(draft('Нет фильтра'));
    setOperatorLevel('lead');
    backend.changeFeedback({ id: item.id, status: 'testing' });
    setOperatorLevel('L2');
    const user = userEvent.setup();
    renderAt(`/feedback/${item.id}`);
    const accept = await screen.findByRole('group', { name: 'Приёмка' });
    const back = within(accept).getByRole('button', { name: 'Вернуть в работу' });
    expect(back).toBeDisabled();
    await user.type(within(accept).getByLabelText('Что осталось не так'), 'Фильтр не сбрасывается');
    await user.click(back);
    const history = await screen.findByRole('list', { name: 'История' });
    expect(await within(history).findByText('Фильтр не сбрасывается')).toBeInTheDocument();
    expect(within(history).getByText(/Исправлено → В работе/)).toBeInTheDocument();
  });

  it('переписка: комментарий добавляется, поле очищается', async () => {
    const item = createFeedback({ ...draft('Вопрос'), screenshot: null });
    const user = userEvent.setup();
    renderAt(`/feedback/${item.id}`);
    expect(await screen.findByText('Истории пока нет.')).toBeInTheDocument();
    expect(screen.queryByRole('img', { name: /Снимок экрана/ })).toBeNull();
    const field = screen.getByLabelText('Текст комментария');
    await user.type(field, 'Уточнение к замечанию');
    await user.click(screen.getByRole('button', { name: 'Написать' }));
    expect(await screen.findByText('Уточнение к замечанию')).toBeInTheDocument();
    expect(field).toHaveValue('');
  });

  it('разбор отправляет только изменённые поля (#186)', async () => {
    setOperatorLevel('lead');
    const item = createFeedback(draft('Только статус'));
    const spy = vi.spyOn(backend, 'changeFeedback');
    const user = userEvent.setup();
    renderAt(`/feedback/${item.id}`);
    const form = await screen.findByRole('form', { name: 'Разбор' });
    await user.selectOptions(within(form).getByLabelText('Статус'), 'work');
    await user.click(within(form).getByRole('button', { name: 'Сохранить' }));
    await waitFor(() => {
      expect(spy).toHaveBeenCalledWith({ id: item.id, status: 'work' });
    });
  });

  it('ошибка сохранения разбора и комментария показывается', async () => {
    setOperatorLevel('lead');
    const item = createFeedback(draft('Ошибка'));
    vi.spyOn(backend, 'changeFeedback').mockImplementation(() => {
      throw new backend.ValidationError('Неизвестный статус');
    });
    vi.spyOn(backend, 'commentFeedback').mockImplementation(() => {
      throw new backend.ValidationError('Напишите комментарий');
    });
    const user = userEvent.setup();
    renderAt(`/feedback/${item.id}`);
    const form = await screen.findByRole('form', { name: 'Разбор' });
    await user.selectOptions(within(form).getByLabelText('Статус'), 'work');
    await user.click(within(form).getByRole('button', { name: 'Сохранить' }));
    expect(await within(form).findByRole('alert')).toHaveTextContent('Неизвестный статус');
    await user.type(screen.getByLabelText('Текст комментария'), 'x');
    await user.click(screen.getByRole('button', { name: 'Написать' }));
    expect(await screen.findByText('Напишите комментарий')).toBeInTheDocument();
  });

  it('чужое или несуществующее — ошибка и ссылка на список', async () => {
    seedFeedback('Чужое');
    renderAt('/feedback/fb1');
    expect(await screen.findByRole('alert')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'К списку замечаний' })).toBeInTheDocument();
  });
});
