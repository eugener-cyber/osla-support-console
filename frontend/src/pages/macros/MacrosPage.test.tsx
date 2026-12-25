import { cleanup, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createMemoryRouter } from 'react-router';

import { App } from '../../app/App';
import * as backend from '../../app/api/fixtures/backend';
import { type OperatorLevel, setOperatorLevel } from '../../app/api/fixtures/session';
import { routes } from '../../app/router/routes.config';
import { createStore } from '../../app/store/store';

const user = userEvent.setup();

function open(level: OperatorLevel = 'L2') {
  setOperatorLevel(level);
  const router = createMemoryRouter(routes, { initialEntries: ['/macros'] });
  render(<App store={createStore()} router={router} />);
}

async function names() {
  const list = await screen.findByRole('list', { name: 'Список макросов' });
  return within(list)
    .getAllByRole('button')
    .map((button) => button.textContent);
}

async function pick(name: RegExp) {
  await user.click(await screen.findByRole('button', { name }));
}

/** Карточка появляется раньше, чем перечитан список: ждём сам текст. */
async function cardShows(text: string) {
  await vi.waitFor(() => {
    expect(screen.getByRole('article')).toHaveTextContent(text);
  });
}

const stored = (id: string) => backend.getMacros().find((macro) => macro.id === id);

/** Сосед меняет макрос, пока форма открыта. */
function changeElsewhere(id: string, text: string) {
  const macro = backend.getMacros().find((row) => row.id === id);
  if (macro === undefined) {
    throw new Error(id);
  }
  const { title, category, shared, version } = macro;
  backend.editMacro({ id, title, category, text, shared, version });
}

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  setOperatorLevel('L2');
});

describe('макросы', () => {
  it('список — общие и свои личные; поиск по тексту и категория', async () => {
    open();
    expect(await names()).toEqual([
      'Запрос данных об ошибкеТехнические',
      'Моя подписьличный',
      'Не получается войтиВход',
    ]);
    await user.type(screen.getByRole('searchbox', { name: 'Поиск макросов' }), 'ПАРОЛЬ забыли');
    expect(await names()).toEqual(['Не получается войтиВход']);
    await user.clear(screen.getByRole('searchbox'));
    await user.selectOptions(screen.getByLabelText('Категория'), 'Технические');
    expect(await names()).toEqual(['Запрос данных об ошибкеТехнические']);
  });

  it('чужой общий: аккаунт-менеджер только копирует, руководитель меняет', async () => {
    open();
    await pick(/Запрос данных/);
    const card = screen.getByRole('article');
    expect(
      within(card)
        .getAllByRole('button')
        .map((b) => b.textContent),
    ).toEqual(['Копировать']);
    cleanup();
    open('lead');
    await pick(/Запрос данных/);
    expect(screen.getByRole('button', { name: 'Изменить' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'В архив' })).toBeInTheDocument();
  });

  it('новый макрос появляется в списке; без текста сохранить нельзя', async () => {
    const create = vi.spyOn(backend, 'createMacro');
    open();
    await pick(/Новый макрос/);
    await user.type(screen.getByLabelText('Название'), ' Счёт ');
    expect(screen.getByRole('button', { name: 'Сохранить' })).toBeDisabled();
    await user.type(screen.getByLabelText('Текст'), 'Пришлите ИНН');
    await user.click(screen.getByLabelText('Только мне'));
    await user.click(screen.getByRole('button', { name: 'Сохранить' }));
    expect(await screen.findByRole('article', { name: 'Счёт' })).toHaveTextContent('Пришлите ИНН');
    expect(create).toHaveBeenCalledWith({
      title: 'Счёт',
      category: '',
      text: 'Пришлите ИНН',
      shared: false,
    });
  });

  it('копия — новый личный макрос с тем же текстом', async () => {
    open();
    await pick(/Запрос данных/);
    await pick(/Копировать/);
    expect(screen.getByLabelText('Название')).toHaveValue('Запрос данных об ошибке (копия)');
    expect(screen.getByLabelText('Только мне')).toBeChecked();
  });

  it('общий нельзя сделать личным; правка сохраняется', async () => {
    open();
    await pick(/Не получается войти/);
    await pick(/Изменить/);
    expect(screen.queryByLabelText('Только мне')).toBeNull();
    await user.clear(screen.getByLabelText('Текст'));
    await user.type(screen.getByLabelText('Текст'), 'Новый текст');
    await user.click(screen.getByRole('button', { name: 'Сохранить' }));
    await cardShows('Новый текст');
  });

  it('макрос изменил другой: ввод остаётся, Enter чужое не затирает, сохраняет только кнопка', async () => {
    const edit = vi.spyOn(backend, 'editMacro');
    open();
    await pick(/Не получается войти/);
    await pick(/Изменить/);
    const field = screen.getByLabelText('Текст');
    await user.clear(field);
    await user.type(field, 'Мой вариант');
    changeElsewhere('m1', 'Вариант коллеги');
    await user.click(screen.getByRole('button', { name: 'Сохранить' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('Вариант коллеги');
    expect(field).toHaveValue('Мой вариант');
    expect(screen.getByLabelText('Название')).toHaveFocus();
    edit.mockClear();
    await user.type(screen.getByLabelText('Название'), '{Enter}');
    await user.type(screen.getByLabelText('Категория'), '{Enter}');
    expect(edit).not.toHaveBeenCalled();
    expect(stored('m1')?.text).toBe('Вариант коллеги');
    await user.click(screen.getByRole('button', { name: 'Сохранить мой вариант' }));
    await cardShows('Мой вариант');
  });

  it('макрос убрали в архив во время правки: вернуть можно из формы, ввод цел', async () => {
    open();
    await pick(/Не получается войти/);
    await pick(/Изменить/);
    await user.type(screen.getByLabelText('Текст'), ' Моё');
    backend.archiveMacro({ id: 'm1', archived: true, version: 1 });
    await user.click(screen.getByRole('button', { name: 'Сохранить' }));

    expect(await screen.findByText(/макрос убрали в архив/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Сохранить/ })).toBeNull();
    await pick(/Вернуть из архива/);
    await pick(/Сохранить мой вариант/);
    await cardShows('Моё');
    expect(stored('m1')).toMatchObject({ archived: false, version: 4 });
  });

  it('личный стал общим в другой вкладке: правка сохраняется, макрос остаётся общим', async () => {
    open();
    await pick(/Моя подпись/);
    await pick(/Изменить/);
    await user.type(screen.getByLabelText('Текст'), '!');
    const { title, category, text } = stored('m3') ?? { title: '', category: '', text: '' };
    backend.editMacro({ id: 'm3', title, category, text, shared: true, version: 1 });
    await user.click(screen.getByRole('button', { name: 'Сохранить' }));
    await pick(/Сохранить мой вариант/);
    await screen.findByRole('article');
    expect(stored('m3')).toMatchObject({ shared: true, text: 'С уважением, поддержка OSLA!' });
  });

  it('другой отказ сохранения: текст сервера на экране, ввод цел', async () => {
    vi.spyOn(backend, 'editMacro').mockImplementation(() => {
      throw new backend.ForbiddenError('Общий макрос меняют его автор и руководитель');
    });
    open();
    await pick(/Не получается войти/);
    await pick(/Изменить/);
    await user.type(screen.getByLabelText('Текст'), ' Моё');
    await user.click(screen.getByRole('button', { name: 'Сохранить' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('меняют его автор и руководитель');
    expect(screen.getByLabelText<HTMLTextAreaElement>('Текст').value).toMatch(/ Моё$/);
  });

  it('фокус: в форме — на названии, после отмены и сохранения — на макросе; отмена не меняет', async () => {
    open();
    await pick(/Новый макрос/);
    expect(screen.getByLabelText('Название')).toHaveFocus();
    await pick(/Отмена/);
    expect(screen.getByRole('button', { name: 'Новый макрос' })).toHaveFocus();
    await pick(/Не получается войти/);
    await pick(/Изменить/);
    await user.type(screen.getByLabelText('Название'), ' лишнее');
    await pick(/Отмена/);
    expect(screen.getByRole('article', { name: 'Не получается войти' })).toHaveFocus();
    expect(stored('m1')?.version).toBe(1);
    await pick(/Изменить/);
    await user.type(screen.getByLabelText('Текст'), '!');
    await user.click(screen.getByRole('button', { name: 'Сохранить' }));
    expect(await screen.findByRole('article')).toHaveFocus();
  });

  it('архив: макрос уходит из списка и возвращается', async () => {
    open();
    await pick(/Не получается войти/);
    await pick(/В архив/);
    await screen.findByRole('button', { name: 'Вернуть из архива' });
    expect(await names()).not.toContain('Не получается войтиВход');
    await user.click(screen.getByLabelText('Архив'));
    expect(await names()).toEqual(['Не получается войтиВход']);
    await pick(/Вернуть из архива/);
    expect(await screen.findByText('В архиве ничего не нашлось.')).toBeInTheDocument();
  });

  it('архив: макрос успели изменить — отказ объяснён', async () => {
    open();
    await pick(/Не получается войти/);
    // Сосед убрал в архив и вернул: версия уже другая.
    backend.archiveMacro({ id: 'm1', archived: true, version: 1 });
    backend.archiveMacro({ id: 'm1', archived: false, version: 2 });
    const load = vi.spyOn(backend, 'getMacros').mockClear();
    await pick(/В архив/);
    expect(await screen.findByRole('alert')).toHaveTextContent('Макрос уже изменили');
    // Отказ перечитал список: со второго раза получается.
    await vi.waitFor(() => {
      expect(load).toHaveBeenCalled();
    });
    await pick(/В архив/);
    expect(await screen.findByRole('button', { name: 'Вернуть из архива' })).toBeInTheDocument();
  });

  it('список не загрузился — ошибка, а не «не нашлось»', async () => {
    vi.spyOn(backend, 'getMacros').mockImplementation(() => {
      throw new Error('нет связи');
    });
    open();
    expect(await screen.findByRole('alert')).toHaveTextContent('Не удалось загрузить макросы');
    expect(screen.queryByText('Макросов не нашлось.')).toBeNull();
  });

  it.each(['admin', 'auditor', 'sales'] as const)('роль %s раздел не видит', async (level) => {
    const load = vi.spyOn(backend, 'getMacros');
    open(level);
    expect(await screen.findByRole('alert')).toHaveTextContent('недоступен для роли');
    expect(load).not.toHaveBeenCalled();
  });
});
