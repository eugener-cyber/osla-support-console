import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import { MemoryRouter } from 'react-router';

import type { KbListItem } from '../../entities/kb/model';
import { buildKbTree } from '../../entities/kb/tree';
import { KbTree, type KbTreeOpen } from './KbTree';

/** ~312 статей, как на стенде: 7 разделов по 4–5 подразделов. */
function generated(): KbListItem[] {
  const modules = [
    'Управление',
    'Производство',
    'Закупки',
    'Задачи',
    'Настройки',
    'Меню',
    'Начало',
  ];
  return Array.from({ length: 312 }, (_, n) => {
    const module = modules[n % modules.length] ?? '';
    return {
      id: `OSLA-KB-${String(n + 1).padStart(3, '0')}`,
      title: `Статья ${String(n + 1)}`,
      type: 'Инструкция',
      module,
      path: `${module} › Подраздел ${String(n % 5)}`,
      category: '',
      tags: [],
      flagged: n % 10 === 0,
    };
  });
}

function Harness({ items }: { items: KbListItem[] }) {
  const [state, setState] = useState<KbTreeOpen>({ open: [], openSub: [] });
  return (
    <MemoryRouter>
      <KbTree sections={buildKbTree(items)} state={state} onChange={setState} />
    </MemoryRouter>
  );
}

describe('дерево на объёме стенда (#295)', () => {
  it('«Развернуть все» на 312 статьях — быстро', async () => {
    const user = userEvent.setup();
    render(<Harness items={generated()} />);
    const started = performance.now();
    await user.click(screen.getByRole('button', { name: 'Развернуть все' }));
    const spent = performance.now() - started;
    expect(screen.getAllByRole('link')).toHaveLength(312);
    console.info(`«Развернуть все», 312 статей: ${spent.toFixed(0)} мс (jsdom)`);
    // Запас для медленной машины CI; в браузере в разы быстрее.
    expect(spent).toBeLessThan(2000);
  });
});
