import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createMemoryRouter } from 'react-router';

import { App } from '../../app/App';
import { routes } from '../../app/router/routes.config';
import { createStore } from '../../app/store/store';
import type { FeedEvent } from '../../entities/feed/model';
import { describe as describeEvent } from '../../widgets/feed-sessions/describe';

function renderAt(path: string) {
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  render(<App store={createStore()} router={router} />);
  return router;
}

describe('лента действий пользователя', () => {
  it('показывает сессии от новой к старой, с платформой и выходом', async () => {
    renderAt('/companies/c1/users/u1');
    expect(
      await screen.findByRole('heading', { level: 1, name: 'Лента действий: Пётр Иванов' }),
    ).toBeInTheDocument();
    const sessions = screen.getAllByRole('region');
    expect(sessions).toHaveLength(2);
    const [recent, older] = sessions as [HTMLElement, HTMLElement];
    expect(recent).toHaveTextContent('Web');
    expect(recent).toHaveTextContent('без выхода');
    expect(older).toHaveTextContent('Mobile');
    expect(within(older).getByText('Выход')).toBeInTheDocument();
  });

  it('выделяет неудачи с кодом и объектом только типом и номером', async () => {
    renderAt('/companies/c1/users/u1');
    const failed = await screen.findByText(/Не удалось: Диск, Файл № 5531 — код server \(500\)/);
    expect(failed.closest('span')?.textContent).toMatch(/^Неудача: /);
    expect(screen.getByText(/Отказ по правам: Архивирование документа/)).toBeInTheDocument();
    expect(screen.getByText('Открыл раздел «Задачник»')).toBeInTheDocument();
  });

  it('фильтр «только неудачи» — параметр запроса к серверу', async () => {
    const router = renderAt('/companies/c1/users/u1');
    await userEvent.click(await screen.findByLabelText('Только неудачные попытки'));
    expect(router.state.location.search).toBe('?failures=1');
    // Пока сервер пересчитывает фильтр, на экране прежний ответ: ждём именно новый.
    await waitFor(() => {
      expect(screen.queryByText('Выход')).toBeNull();
    });
    expect(screen.getByText(/Ошибка в приложении/)).toBeInTheDocument();
    expect(screen.queryByText(/Открыл раздел/)).toBeNull();
    await userEvent.click(screen.getByLabelText('Только неудачные попытки'));
    expect(await screen.findByText('Выход')).toBeInTheDocument();
  });

  it('при смене фильтра страница остаётся на месте и фокус на флажке', async () => {
    renderAt('/companies/c1/users/u1');
    const checkbox = await screen.findByLabelText('Только неудачные попытки');
    await userEvent.click(checkbox);
    expect(screen.queryByText('Загрузка…')).toBeNull();
    expect(checkbox).toBeInTheDocument();
    expect(checkbox).toHaveFocus();
    await waitFor(() => {
      expect(screen.queryByText('Выход')).toBeNull();
    });
    expect(checkbox).toHaveFocus();
  });

  it('пользователь без событий', async () => {
    renderAt('/companies/c1/users/u3');
    expect(await screen.findByText('Событий нет.')).toBeInTheDocument();
  });

  it.each(['/companies/x1/users/u1', '/companies/c4/users/u1'])(
    'чужая компания или чужой пользователь %s — «не найдено»',
    async (path) => {
      renderAt(path);
      expect(
        await screen.findByRole('heading', { level: 1, name: 'Страница не найдена' }),
      ).toBeInTheDocument();
    },
  );

  it('из карточки по ссылке событий открывается лента с неудачами', async () => {
    const router = renderAt('/companies/c1');
    await userEvent.click(await screen.findByRole('link', { name: 'события 10:05–10:08' }));
    expect(router.state.location.pathname).toBe('/companies/c1/users/u1');
    expect(router.state.location.search).toBe('?failures=1');
  });
});

describe('подписи событий', () => {
  const at = '2026-12-16T10:00:00+03:00';
  it.each<[FeedEvent, string]>([
    [{ kind: 'user_login', id: '1', at, method: 'password' }, 'Вход (по паролю)'],
    [{ kind: 'user_login', id: '2', at, method: 'oidc' }, 'Вход (единый вход)'],
    [
      {
        kind: 'permission_denied',
        id: '3',
        at,
        module: 'CDE',
        permission: 'CDE: архив',
        action: null,
      },
      'Отказ по правам: CDE, нет права «CDE: архив»',
    ],
    [
      {
        kind: 'action_failed',
        id: '4',
        at,
        module: 'Диск',
        objectType: 'Папка',
        objectNumber: null,
        httpStatus: 409,
        errorCode: 'conflict',
      },
      'Не удалось: Диск, Папка — код conflict (409)',
    ],
    [
      {
        kind: 'client_error',
        id: '5',
        at,
        screen: 'Чаты',
        action: 'Отправка',
        errorKind: 'offline',
      },
      'Ошибка в приложении: Чаты, Отправка — нет связи',
    ],
  ])('%#', (event, text) => {
    expect(describeEvent(event)).toBe(text);
  });
});

describe('лента: сбои', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('первая загрузка не удалась — сообщение', async () => {
    const backend = await import('../../app/api/fixtures/backend');
    vi.spyOn(backend, 'getUserFeed').mockImplementation(() => {
      throw new Error('нет связи');
    });
    renderAt('/companies/c1/users/u1');
    expect(await screen.findByRole('alert')).toHaveTextContent('Не удалось загрузить ленту.');
  });

  it('обновление не удалось — прежняя лента остаётся, над ней сообщение', async () => {
    renderAt('/companies/c1/users/u1');
    await screen.findByText('Выход');
    const backend = await import('../../app/api/fixtures/backend');
    vi.spyOn(backend, 'getUserFeed').mockImplementation(() => {
      throw new Error('нет связи');
    });
    await userEvent.click(screen.getByLabelText('Только неудачные попытки'));
    expect(await screen.findByRole('alert')).toHaveTextContent('Не удалось обновить ленту.');
    expect(screen.getByText('Выход')).toBeInTheDocument();
  });
});
