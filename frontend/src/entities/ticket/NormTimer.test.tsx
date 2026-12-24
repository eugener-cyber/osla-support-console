import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { workDuration } from '../../shared/lib/format';
import type { FirstResponse } from './model';
import { NormTimer, normLevel } from './NormTimer';

const DUE = '2026-12-17T10:00:00Z';

function running(left: number | null, total: number | null): FirstResponse {
  return { state: 'running', dueAt: DUE, workMinutesLeft: left, workMinutesTotal: total };
}

function overdue(left: number | null): FirstResponse {
  return { state: 'overdue', dueAt: DUE, workMinutesLeft: left, workMinutesTotal: 240 };
}

describe('workDuration', () => {
  it.each([
    [0, '0м'],
    [15, '15м'],
    [83, '1ч 23м'],
    [1085, '18ч 5м'],
  ])('%i минут — «%s»', (minutes, text) => {
    expect(workDuration(minutes)).toBe(text);
  });
});

describe('normLevel (#265)', () => {
  it.each([
    [121, 240, 'ok'],
    [120, 240, 'warning'], // ровно 50 % — уже предупреждение
    [61, 240, 'warning'],
    [60, 240, 'danger'], // ровно 25 % — уже опасность
    [0, 240, 'danger'],
  ] as const)('осталось %i из %i — %s', (left, total, level) => {
    expect(normLevel(running(left, total))).toBe(level);
  });

  it('без длины норматива — уровень по состоянию', () => {
    expect(normLevel(running(30, 0))).toBe('ok');
    expect(normLevel(running(null, null))).toBe('ok');
    expect(normLevel(overdue(null))).toBe('danger');
  });

  it('нет уровня, если ответ дан или срок не рассчитан', () => {
    expect(normLevel({ state: 'unknown', dueAt: null })).toBeNull();
    expect(
      normLevel({ state: 'met', dueAt: DUE, respondedAt: DUE, workMinutesSpent: 10 }),
    ).toBeNull();
  });
});

describe('NormTimer', () => {
  it('говорит, что срок не рассчитан, если сервер не знает календаря', () => {
    render(<NormTimer firstResponse={{ state: 'unknown', dueAt: null }} />);

    expect(screen.getByText(/Срок не рассчитан/)).toBeInTheDocument();
  });

  it('показывает остаток, а точный срок и время расчёта — для экранного чтения', () => {
    const { container } = render(
      <NormTimer firstResponse={running(83, 240)} asOf={Date.parse('2026-12-17T08:05:00Z')} />,
    );

    expect(container.textContent).toMatch(/осталось 1ч 23м/);
    expect(container.textContent).toMatch(/ответить до 17\.12, 13:00 \(на 11:05\)/);
    expect(container.querySelector('[aria-hidden="true"]')).not.toBeNull();
  });

  it('без рабочих минут показывает срок, как раньше', () => {
    render(<NormTimer firstResponse={running(null, null)} />);

    expect(screen.getByText(/Ответить до 17\.12/)).toBeInTheDocument();
  });

  it('просрочку показывает в рабочих минутах', () => {
    const { container } = render(<NormTimer firstResponse={overdue(-40)} />);

    expect(screen.getByText(/Просрочено на 40м/)).toBeInTheDocument();
    // Кольцо просрочки залито целиком: иначе оно выглядит как «спокойное» серое.
    const ring = container.querySelector<HTMLElement>('[aria-hidden="true"]');
    expect(ring?.style.getPropertyValue('--share')).toBe('1');
  });

  it('если после срока рабочего времени не было, показывает срок, а не «0м»', () => {
    render(<NormTimer firstResponse={overdue(0)} />);

    expect(screen.getByText(/Просрочено: срок был 17\.12/).textContent).not.toMatch(/0м/);
  });

  it('ответ дан: за сколько, и пометка, если позже срока', () => {
    const { rerender } = render(
      <NormTimer
        firstResponse={{
          state: 'met',
          dueAt: DUE,
          respondedAt: '2026-12-17T09:00:00Z',
          workMinutesSpent: 35,
        }}
      />,
    );
    expect(screen.getByText(/Ответ дан за 35м/).textContent).not.toMatch(/позже/);

    rerender(
      <NormTimer
        firstResponse={{
          state: 'met',
          dueAt: DUE,
          respondedAt: '2026-12-17T12:00:00Z',
          workMinutesSpent: 310,
        }}
      />,
    );
    expect(screen.getByText(/Ответ дан за 5ч 10м, позже срока/)).toBeInTheDocument();
  });

  it('показывает ответ без срока, если срок не был рассчитан', () => {
    render(
      <NormTimer
        firstResponse={{ state: 'met', dueAt: null, respondedAt: DUE, workMinutesSpent: null }}
      />,
    );

    expect(screen.getByText(/Ответ дан/).textContent).not.toMatch(/срок/);
  });
});
