import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createMemoryRouter } from 'react-router';

import { App } from '../App';
import * as backend from '../api/fixtures/backend';
import { zoneLabel } from '../../entities/workHours/model';
import { setOperatorLevel } from '../api/fixtures/session';
import { createStore } from '../store/store';
import { initials, sectionTitle } from './Layout';
import { routes } from './routes.config';

function renderAt(path: string) {
  render(
    <App store={createStore()} router={createMemoryRouter(routes, { initialEntries: [path] })} />,
  );
}

afterEach(() => {
  setOperatorLevel('L2');
  vi.restoreAllMocks();
});

describe('оболочка консоли', () => {
  it('шапка: логотип, раздел, роль, инициалы и выход', async () => {
    setOperatorLevel('lead');
    renderAt('/dashboard');
    const bar = screen.getByRole('banner');
    expect(within(bar).getByRole('img', { name: 'OSLA' })).toBeInTheDocument();
    expect(within(bar).getByText('SupDesk')).toBeInTheDocument();
    expect(within(bar).getByText('Дашборд')).toBeInTheDocument();
    expect(await within(bar).findByText('Роль: руководитель')).toBeInTheDocument();
    expect(within(bar).getByText('ОА')).toBeInTheDocument();
    expect(within(bar).getByRole('button', { name: 'Выйти' })).toBeInTheDocument();
  });

  it('тема переключается двумя кнопками с отметкой выбранной', async () => {
    renderAt('/portfolio');
    const light = screen.getByRole('button', { name: 'Светлая тема' });
    const dark = screen.getByRole('button', { name: 'Тёмная тема' });
    expect(light).toHaveAttribute('aria-pressed', 'true');
    await userEvent.click(dark);
    expect(document.documentElement.dataset.theme).toBe('dark');
    expect(dark).toHaveAttribute('aria-pressed', 'true');
    await userEvent.click(light);
    expect(document.documentElement.dataset.theme).toBe('light');
  });

  it('меню: подпись раздела — имя ссылки, текущий раздел отмечен', async () => {
    renderAt('/tickets');
    const nav = screen.getByRole('navigation', { name: 'Разделы SupDesk' });
    const current = await within(nav).findByRole('link', { name: 'Обращения' });
    expect(current).toHaveAttribute('aria-current', 'page');
    expect(within(nav).getByRole('link', { name: 'Портфель' })).not.toHaveAttribute('aria-current');
  });
});

describe('вспомогательные', () => {
  it.each([
    ['Руководитель Лидия', 'РЛ'],
    ['анна', 'А'],
    ['  Игорь  Петрович Сидоров ', 'ИП'],
    ['', ''],
  ])('инициалы %s → %s', (name, expected) => {
    expect(initials(name)).toBe(expected);
  });

  it.each([
    ['/tickets/42', 'Обращения'],
    ['/feedback/fb1', 'Замечания'],
    ['/companies/c1', ''],
    ['/', ''],
  ])('раздел для %s — «%s»', (path, title) => {
    expect(sectionTitle(path)).toBe(title);
  });
});

describe('рабочие часы в шапке', () => {
  it.each([
    [true, 'Рабочие часы 10:00–19:00 МСК · сейчас рабочее время'],
    [false, 'Рабочие часы 10:00–19:00 МСК · сейчас нерабочее время'],
    [null, 'Рабочие часы 10:00–19:00 МСК'],
  ])('workingNow=%s', async (workingNow, text) => {
    vi.spyOn(backend, 'getWorkHoursNow').mockReturnValue({
      dayStart: '10:00',
      dayEnd: '19:00',
      timezone: 'Europe/Moscow',
      workingNow,
    });
    renderAt('/portfolio');
    expect(await within(screen.getByRole('banner')).findByText(text)).toBeInTheDocument();
  });

  it('ошибка — строки нет', async () => {
    vi.spyOn(backend, 'getWorkHoursNow').mockImplementation(() => {
      throw new backend.ForbiddenError('нет');
    });
    renderAt('/portfolio');
    await screen.findByText('Роль: аккаунт-менеджер');
    expect(screen.queryByText(/Рабочие часы/)).toBeNull();
  });

  it('незнакомый пояс показывается как есть', () => {
    expect(zoneLabel('Asia/Yekaterinburg')).toBe('Asia/Yekaterinburg');
  });
});
