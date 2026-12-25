import { cleanup, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createMemoryRouter } from 'react-router';

import { App } from '../../app/App';
import * as backend from '../../app/api/fixtures/backend';
import { type OperatorLevel, setOperatorLevel } from '../../app/api/fixtures/session';
import { routes } from '../../app/router/routes.config';
import { createStore } from '../../app/store/store';
import { changeOf } from '../../entities/macro/model';

const user = userEvent.setup();
const GOOD = 'Здравствуйте!\n\nНа странице входа нажмите «Забыли пароль» и укажите почту.';

async function openMacro(level: OperatorLevel, name = /Не получается войти/) {
  setOperatorLevel(level);
  const router = createMemoryRouter(routes, { initialEntries: ['/macros'] });
  render(<App store={createStore()} router={router} />);
  await user.click(await screen.findByRole('button', { name }));
}

beforeEach(() => {
  const text = GOOD.replace('нажмите', 'не нажимайте');
  backend.editMacro({
    id: 'm1',
    title: 'Вход',
    category: 'Вход',
    text,
    shared: true,
    version: 1,
  });
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  setOperatorLevel('L2');
});

describe('история макроса', () => {
  it('руководитель видит, кто и что изменил, и возвращает версию', async () => {
    await openMacro('lead', /^Вход/);
    await user.click(screen.getByRole('button', { name: 'История' }));
    const edited = await screen.findByRole('listitem', { name: 'Версия 2' });
    expect(edited).toHaveTextContent('Правка');
    expect(edited).toHaveTextContent('Анна Смирнова');
    const texts = (tag: string) =>
      [...edited.querySelectorAll(tag)].map((node) => node.textContent);
    expect(texts('del')).toEqual(['Не получается войти', 'нажмите']);
    expect(texts('ins')).toEqual(['Вход', 'не нажимайте']);
    // Нынешнюю версию возвращать некуда.
    expect(within(edited).queryByRole('button')).toBeNull();

    const first = screen.getByRole('listitem', { name: 'Версия 1' });
    expect(first).toHaveTextContent('Категория: Вход');
    await user.click(within(first).getByRole('button', { name: 'Вернуть эту версию' }));
    expect(backend.getMacros().find((m) => m.id === 'm1')?.version).toBe(2);
    expect(within(first).getByRole('button', { name: 'Вернуть' })).toHaveFocus();
    await user.click(within(first).getByRole('button', { name: 'Отмена' }));
    expect(screen.getByRole('heading', { name: 'История изменений' })).toHaveFocus();
    await user.click(within(first).getByRole('button', { name: 'Вернуть эту версию' }));
    await user.click(within(first).getByRole('button', { name: 'Вернуть' }));

    const restored = await screen.findByRole('listitem', { name: 'Версия 3' });
    expect(restored).toHaveTextContent('Возврат прежней версии 1');
    expect(backend.getMacros().find((m) => m.id === 'm1')).toMatchObject({
      title: 'Не получается войти',
      text: GOOD,
    });
    expect(screen.getAllByRole('listitem', { name: /^Версия/ })).toHaveLength(3);
  });

  it('макрос изменили до возврата — отказ объяснён, возврата нет', async () => {
    await openMacro('lead', /^Вход/);
    await user.click(screen.getByRole('button', { name: 'История' }));
    const first = await screen.findByRole('listitem', { name: 'Версия 1' });
    await user.click(within(first).getByRole('button', { name: 'Вернуть эту версию' }));
    backend.editMacro({
      id: 'm1',
      title: 'Вход',
      category: 'Вход',
      text: 'Сосед',
      shared: true,
      version: 2,
    });
    await user.click(within(first).getByRole('button', { name: 'Вернуть' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Макрос уже изменили');
    expect(backend.getMacros().find((m) => m.id === 'm1')?.text).toBe('Сосед');
    // История перечитана: правка соседа видна.
    expect(await screen.findByRole('listitem', { name: 'Версия 3' })).toBeInTheDocument();
  });

  it('возврат к тому же содержимому новой версии не создаёт', () => {
    setOperatorLevel('lead');
    backend.restoreMacro({ id: 'm1', to: 1, version: 2 });
    expect(backend.restoreMacro({ id: 'm1', to: 1, version: 3 })?.version).toBe(3);
    expect(backend.getMacroHistory('m1')).toHaveLength(3);
  });

  it('возврат сорвался — ошибка на экране, макрос прежний, можно повторить', async () => {
    vi.spyOn(backend, 'restoreMacro').mockImplementationOnce(() => {
      throw new Error('нет связи');
    });
    await openMacro('lead', /^Вход/);
    await user.click(screen.getByRole('button', { name: 'История' }));
    const first = await screen.findByRole('listitem', { name: 'Версия 1' });
    await user.click(within(first).getByRole('button', { name: 'Вернуть эту версию' }));
    await user.click(within(first).getByRole('button', { name: 'Вернуть' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Не удалось вернуть версию');
    expect(backend.getMacros().find((m) => m.id === 'm1')?.version).toBe(2);
    await user.click(within(first).getByRole('button', { name: 'Вернуть эту версию' }));
    await user.click(within(first).getByRole('button', { name: 'Вернуть' }));
    expect(await screen.findByRole('listitem', { name: 'Версия 3' })).toBeInTheDocument();
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('макрос изменили до открытия истории — возврат проходит с первого раза', async () => {
    await openMacro('lead', /^Вход/);
    backend.editMacro({
      id: 'm1',
      title: 'Вход',
      category: 'Вход',
      text: 'Сосед',
      shared: true,
      version: 2,
    });
    await user.click(screen.getByRole('button', { name: 'История' }));
    // Нынешнюю версию вернуть нельзя: кнопка у неё исчезает, когда пришёл свежий список.
    await vi.waitFor(() => {
      const latest = screen.getByRole('listitem', { name: 'Версия 3' });
      expect(within(latest).queryByRole('button')).toBeNull();
    });
    const first = await screen.findByRole('listitem', { name: 'Версия 1' });
    await user.click(within(first).getByRole('button', { name: 'Вернуть эту версию' }));
    await user.click(within(first).getByRole('button', { name: 'Вернуть' }));
    expect(await screen.findByRole('listitem', { name: 'Версия 4' })).toBeInTheDocument();
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('история не загрузилась — ошибка на экране', async () => {
    vi.spyOn(backend, 'getMacroHistory').mockImplementation(() => {
      throw new Error('нет связи');
    });
    await openMacro('lead', /^Вход/);
    await user.click(screen.getByRole('button', { name: 'История' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Не удалось загрузить историю');
  });

  it('в архиве версию не вернуть', async () => {
    await openMacro('lead', /^Вход/);
    await user.click(screen.getByRole('button', { name: 'В архив' }));
    await user.click(await screen.findByRole('button', { name: 'История' }));
    await screen.findByRole('listitem', { name: 'Версия 3' });
    expect(screen.queryByRole('button', { name: 'Вернуть эту версию' })).toBeNull();
    expect(screen.getByText(/сначала верните макрос из архива/)).toBeInTheDocument();
  });

  it('автору истории не видно; у личного макроса её нет и у руководителя', async () => {
    await openMacro('L2', /^Вход/);
    expect(screen.queryByRole('button', { name: 'История' })).toBeNull();
    cleanup();
    await openMacro('lead', /Моя подпись/);
    expect(screen.queryByRole('button', { name: 'История' })).toBeNull();
  });
});

describe('changeOf', () => {
  it.each([
    ['а б в', 'а г в', ['а ', 'б', 'г', ' в']],
    ['а', 'а б', ['а', '', ' б', '']],
    ['а а', 'а', ['а', ' а', '', '']],
    ['', 'новый', ['', '', 'новый', '']],
  ])('«%s» → «%s»', (before, after, parts) => {
    const { start, before: was, after: now, end } = changeOf(before, after);
    expect([start, was, now, end]).toEqual(parts);
    expect(start + was + end).toBe(before);
    expect(start + now + end).toBe(after);
  });
});
