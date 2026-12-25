import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createMemoryRouter } from 'react-router';

import { App } from '../../app/App';
import { feedbackItems, resetFeedback } from '../../app/api/fixtures/feedback';
import { routes } from '../../app/router/routes.config';
import { createStore } from '../../app/store/store';
import * as backend from '../../app/api/fixtures/backend';
import * as capture from './capture';
import { errorText } from './FeedbackButton';

const SHOT = 'data:image/jpeg;base64,/9j/';

function renderConsole() {
  const router = createMemoryRouter(routes, { initialEntries: ['/portfolio'] });
  render(<App store={createStore()} router={router} />);
}

async function openForm() {
  const user = userEvent.setup();
  renderConsole();
  await user.click(await screen.findByRole('button', { name: 'Идея / Проблема' }));
  return { user, form: await screen.findByRole('dialog', { name: 'Сообщить о находке' }) };
}

beforeEach(() => {
  resetFeedback();
  vi.spyOn(capture, 'captureViewport').mockResolvedValue({} as HTMLCanvasElement);
  vi.spyOn(capture, 'shrink').mockReturnValue(SHOT);
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe('кнопка «Идея / Проблема»', () => {
  it('замечание со снимком уходит на сервер и форма закрывается', async () => {
    const { user, form } = await openForm();
    expect(await within(form).findByRole('img', { name: 'Снимок экрана' })).toHaveAttribute(
      'src',
      SHOT,
    );
    await user.click(within(form).getByRole('radio', { name: 'Мешает' }));
    await user.type(within(form).getByLabelText('Что случилось и где'), 'Таблица уезжает');
    await user.click(within(form).getByRole('button', { name: 'Отправить' }));

    expect(await screen.findByRole('status')).toHaveTextContent('Замечание №1 сохранено');
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(feedbackItems()).toMatchObject([
      { kind: 'mesh', text: 'Таблица уезжает', route: '/portfolio', hasScreenshot: true },
    ]);
  });

  it('снимок можно не прикладывать', async () => {
    const { user, form } = await openForm();
    await user.click(
      await within(form).findByRole('checkbox', { name: 'Приложить снимок экрана' }),
    );
    expect(within(form).queryByRole('img')).toBeNull();
    await user.type(within(form).getByLabelText('Что случилось и где'), 'Нет кнопки');
    await user.click(within(form).getByRole('button', { name: 'Отправить' }));
    await screen.findByRole('status');
    expect(feedbackItems()[0]?.hasScreenshot).toBe(false);
  });

  it('слишком большой снимок — предлагает отправить без него, без запроса', async () => {
    vi.spyOn(capture, 'shrink').mockReturnValue(null);
    const { form } = await openForm();
    expect(
      await within(form).findByText(/Снимок слишком большой — отправьте без снимка/),
    ).toBeInTheDocument();
    expect(within(form).queryByRole('checkbox')).toBeNull();
  });

  it('снимок не получился — можно отправить без него', async () => {
    vi.spyOn(capture, 'captureViewport').mockResolvedValue(null);
    const { form } = await openForm();
    expect(await within(form).findByText(/Снимок экрана не получился/)).toBeInTheDocument();
  });

  it('пока текст короче 3 символов, отправить нельзя; Escape закрывает форму', async () => {
    const { user, form } = await openForm();
    await within(form).findByRole('img');
    await user.type(within(form).getByLabelText('Что случилось и где'), 'ab');
    expect(within(form).getByRole('button', { name: 'Отправить' })).toBeDisabled();
    await user.keyboard('{Escape}');
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(screen.getByRole('button', { name: 'Идея / Проблема' })).toBeInTheDocument();
  });

  it('отмена закрывает форму', async () => {
    const { user, form } = await openForm();
    await user.click(within(form).getByRole('button', { name: 'Отмена' }));
    expect(screen.queryByRole('dialog')).toBeNull();
  });
});

describe('ошибки отправки', () => {
  it('413 от nginx — понятный текст про снимок', () => {
    expect(errorText({ status: 413, message: 'Ошибка сервера (413)' })).toBe(
      'Снимок слишком большой — отправьте без снимка',
    );
  });

  it('прочее — текст сервера или общий', () => {
    expect(errorText({ status: 400, message: 'Неверный путь экрана' })).toBe(
      'Неверный путь экрана',
    );
    expect(errorText(undefined)).toBe('Не удалось отправить. Попробуйте ещё раз.');
  });

  it('ошибка сервера показывается, текст замечания сохраняется', async () => {
    vi.spyOn(backend, 'createFeedback').mockImplementation(() => {
      throw new backend.ValidationError('Неверный путь экрана');
    });
    const { user, form } = await openForm();
    const field = within(form).getByLabelText('Что случилось и где');
    await user.type(field, 'Не работает');
    await user.click(within(form).getByRole('button', { name: 'Отправить' }));
    expect(await within(form).findByRole('alert')).toHaveTextContent('Неверный путь экрана');
    expect(field).toHaveValue('Не работает');
  });
});

describe('модуль выключен на сервере', () => {
  it('кнопки нет', async () => {
    const me = backend.getMe();
    vi.spyOn(backend, 'getMe').mockReturnValue({ ...me, feedback: false });
    renderConsole();
    await screen.findByRole('navigation', { name: 'Разделы SupDesk' });
    await screen.findByText(new RegExp(me.fullName));
    expect(screen.queryByRole('button', { name: 'Идея / Проблема' })).toBeNull();
  });
});
