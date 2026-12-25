import { cleanup, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createMemoryRouter } from 'react-router';

import { App } from '../../app/App';
import * as backend from '../../app/api/fixtures/backend';
import { routes } from '../../app/router/routes.config';
import { createStore } from '../../app/store/store';

const user = userEvent.setup();
const PASSWORD = 'Здравствуйте!\n\nНа странице входа нажмите «Забыли пароль» и укажите почту.';
const DATA = 'Пришлите, пожалуйста, снимок экрана и время, когда появилась ошибка.';

async function openTicket() {
  const router = createMemoryRouter(routes, { initialEntries: ['/tickets/t1'] });
  render(<App store={createStore()} router={router} />);
  return screen.findByLabelText<HTMLTextAreaElement>('Ответ пользователю');
}

async function openPicker() {
  await user.click(screen.getByRole('button', { name: 'Макросы' }));
  const dialog = await screen.findByRole('dialog', { name: 'Макросы' });
  await within(dialog).findAllByRole('option');
  return dialog;
}

const titles = (dialog: HTMLElement) =>
  within(dialog)
    .getAllByRole('option')
    .map((option) => option.firstChild?.textContent);

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe('макросы в ответе', () => {
  it('Enter вставляет туда, где курсор; ответ не отправлен, текст правится', async () => {
    const reply = vi.spyOn(backend, 'replyTicket');
    const edit = vi.spyOn(backend, 'editMacro');
    const field = await openTicket();
    await user.type(field, 'До  после');
    field.setSelectionRange(3, 3);
    const dialog = await openPicker();
    const search = within(dialog).getByRole('combobox', { name: 'Найти макрос' });
    expect(search).toHaveFocus();
    await user.type(search, 'пароль{Enter}');

    expect(screen.queryByRole('dialog')).toBeNull();
    expect(field).toHaveValue(`До ${PASSWORD} после`);
    expect(field).toHaveFocus();
    expect(field.selectionStart).toBe(3 + PASSWORD.length);
    await user.keyboard('!');
    expect(field).toHaveValue(`До ${PASSWORD}! после`);
    expect(reply).not.toHaveBeenCalled();
    expect(edit).not.toHaveBeenCalled();
  });

  it('выделенный текст заменяется; стрелки выбирают, рядом виден полный текст', async () => {
    const field = await openTicket();
    await user.type(field, 'заменить меня');
    field.setSelectionRange(0, 8);
    const dialog = await openPicker();
    expect(within(dialog).getByText(DATA)).toBeInTheDocument();
    await user.keyboard('{ArrowDown}{ArrowDown}{ArrowDown}{ArrowUp}');
    expect(within(dialog).getByRole('option', { selected: true })).toHaveTextContent('Моя подпись');
    await user.keyboard('{Enter}');
    expect(field).toHaveValue('С уважением, поддержка OSLA меня');
  });

  it('недавно вставленный — первым; архивных нет', async () => {
    const field = await openTicket();
    let dialog = await openPicker();
    expect(titles(dialog)).toEqual([
      'Запрос данных об ошибке',
      'Моя подпись',
      'Не получается войти',
    ]);
    await user.click(within(dialog).getByRole('option', { name: /Не получается войти/ }));
    expect(field).toHaveValue(PASSWORD);
    backend.archiveMacro({ id: 'm3', archived: true, version: 1 });
    dialog = await openPicker();
    await vi.waitFor(() => {
      expect(titles(dialog)).toEqual(['Не получается войти', 'Запрос данных об ошибке']);
    });
  });

  it('без хранилища браузера вставка работает', async () => {
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('закрыто');
    });
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('закрыто');
    });
    const field = await openTicket();
    await openPicker();
    await user.keyboard('{Enter}');
    expect(field).toHaveValue(DATA);
  });

  it('слишком длинный ответ не портится: окно объясняет отказ', async () => {
    const field = await openTicket();
    const long = 'я'.repeat(9_990);
    await user.click(field);
    await user.paste(long);
    const dialog = await openPicker();
    await user.keyboard('{Enter}');
    expect(within(dialog).getByRole('alert')).toHaveTextContent('длиннее 10 000 символов');
    expect(field).toHaveValue(long);
  });

  it('макросы не загрузились — ошибка в окне, Enter ничего не вставляет', async () => {
    vi.spyOn(backend, 'getMacros').mockImplementation(() => {
      throw new Error('нет связи');
    });
    const field = await openTicket();
    await user.click(screen.getByRole('button', { name: 'Макросы' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Не удалось загрузить макросы');
    await user.keyboard('{Enter}');
    expect(field).toHaveValue('');
  });

  it('ничего не нашлось: Enter ничего не делает', async () => {
    const field = await openTicket();
    const dialog = await openPicker();
    await user.keyboard('нет такого{Enter}');
    expect(within(dialog).getByText('Макросов не нашлось.')).toBeInTheDocument();
    await user.click(within(dialog).getByRole('button', { name: 'Закрыть' }));
    expect(field).toHaveValue('');
  });

  it('написанное сохраняется как личный макрос, ответ остаётся и не уходит', async () => {
    const reply = vi.spyOn(backend, 'replyTicket');
    const create = vi.spyOn(backend, 'createMacro');
    const field = await openTicket();
    expect(screen.getByRole('button', { name: 'Сохранить как макрос' })).toBeDisabled();
    await user.type(field, 'Счёт отправили');
    await user.click(screen.getByRole('button', { name: 'Сохранить как макрос' }));
    const dialog = screen.getByRole('dialog', { name: 'Сохранить как макрос' });
    expect(dialog).toHaveTextContent('Уберите из текста имя, контакты');
    await user.type(within(dialog).getByLabelText('Название'), 'Счёт{Enter}');

    expect(await screen.findByText('Макрос сохранён.')).toBeInTheDocument();
    expect(create).toHaveBeenCalledWith({
      title: 'Счёт',
      category: '',
      text: 'Счёт отправили',
      shared: false,
    });
    expect(reply).not.toHaveBeenCalled();
    expect(field).toHaveValue('Счёт отправили');
  });
});
