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

  it('чужой общий: архив доступен руководителю, но не аккаунт-менеджеру', async () => {
    open();
    await pick(/Запрос данных/);
    const card = screen.getByRole('article');
    expect(within(card).queryByRole('button')).toBeNull();
    cleanup();
    open('lead');
    await pick(/Запрос данных/);
    expect(screen.getByRole('button', { name: 'В архив' })).toBeInTheDocument();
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

  it.each(['admin', 'auditor', 'sales'] as const)('роль %s раздел не видит', async (level) => {
    const load = vi.spyOn(backend, 'getMacros');
    open(level);
    expect(await screen.findByRole('alert')).toHaveTextContent('недоступен для роли');
    expect(load).not.toHaveBeenCalled();
  });
});
