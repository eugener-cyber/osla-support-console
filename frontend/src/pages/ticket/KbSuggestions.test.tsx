import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createMemoryRouter } from 'react-router';

import { App } from '../../app/App';
import { setOperatorLevel } from '../../app/api/fixtures/session';
import { stem, stems, suggestKb } from '../../app/api/fixtures/kb';
import { routes } from '../../app/router/routes.config';
import { createStore } from '../../app/store/store';

function renderTicket(id: string) {
  const router = createMemoryRouter(routes, { initialEntries: [`/tickets/${id}`] });
  render(<App store={createStore()} router={router} />);
}

async function panel() {
  return screen.findByRole('region', { name: 'Статьи по теме' });
}

afterEach(() => {
  setOperatorLevel('L2');
});

describe('статьи по теме обращения (#196)', () => {
  it('подсказывает статью по теме и сообщению и раскрывает её в панели', async () => {
    const user = userEvent.setup();
    renderTicket('t1');
    const region = await panel();
    const title = await within(region).findByRole('button', {
      name: 'Как загрузить файл на Диск',
    });
    expect(region).toHaveTextContent('OSLA-KB-003 · Управление › Диск');
    expect(title).toHaveAttribute('aria-expanded', 'false');
    await user.click(title);
    expect(await within(region).findByText('Откройте Диск')).toBeInTheDocument();
    expect(within(region).getByRole('link', { name: 'Открыть в базе знаний' })).toHaveAttribute(
      'href',
      '/kb/OSLA-KB-003',
    );
    await user.click(title);
    expect(within(region).queryByText('Откройте Диск')).toBeNull();
  });

  it('поиск заменяет подсказки, пустой поиск возвращает их', async () => {
    const user = userEvent.setup();
    renderTicket('t1');
    const region = await panel();
    await within(region).findByRole('button', { name: 'Как загрузить файл на Диск' });
    const input = within(region).getByRole('searchbox', { name: 'Поиск по базе знаний' });
    await user.type(input, 'смет');
    expect(
      await within(region).findByRole('button', { name: 'Обзор раздела «Сметы»' }),
    ).toBeInTheDocument();
    expect(region).toHaveTextContent('на доработке');
    expect(within(region).queryByRole('button', { name: 'Как загрузить файл на Диск' })).toBeNull();
    await user.clear(input);
    await user.type(input, 'нет такого');
    expect(await within(region).findByText('Ничего не найдено.')).toBeInTheDocument();
    await user.clear(input);
    expect(
      await within(region).findByRole('button', { name: 'Как загрузить файл на Диск' }),
    ).toBeInTheDocument();
  });

  it('нет подходящих статей — так и сказано', async () => {
    setOperatorLevel('lead');
    renderTicket('t4');
    expect(await within(await panel()).findByText('Подходящих статей нет.')).toBeInTheDocument();
  });
});

describe('подбор в имитации — как на сервере', () => {
  it('формы слова сводятся к одной основе', () => {
    expect(new Set(['файл', 'файла', 'файлы'].map(stem))).toEqual(new Set(['файл']));
    expect(new Set(['загрузка', 'загрузки', 'загрузить'].map(stem))).toEqual(new Set(['загруз']));
    expect(stems('Здравствуйте! Не могу ещё загрузить ФАЙЛ')).toEqual(
      new Set(['могу', 'загруз', 'файл']),
    );
  });

  it('основ не больше 50, подбор по весу', () => {
    expect(
      stems(Array.from({ length: 80 }, (_, n) => `${String(n).padStart(3, '0')}слово`).join(' '))
        .size,
    ).toBe(50);
    expect(suggestKb('загрузить файл').map((item) => item.id)).toEqual(['OSLA-KB-003']);
    expect(suggestKb('журнал работ смета').map((item) => item.id)).toEqual([
      'OSLA-KB-001',
      'OSLA-KB-002',
    ]);
    expect(suggestKb('')).toEqual([]);
  });
});
