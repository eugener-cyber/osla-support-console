import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { NormTimer } from './NormTimer';

describe('NormTimer', () => {
  it('говорит, что срок не рассчитан, если сервер не знает календаря', () => {
    render(<NormTimer firstResponse={{ state: 'unknown', dueAt: null }} />);

    expect(screen.getByText(/Срок не рассчитан/)).toBeInTheDocument();
  });

  it('показывает срок и просрочку', () => {
    const { rerender } = render(
      <NormTimer firstResponse={{ state: 'running', dueAt: '2026-12-17T10:00:00Z' }} />,
    );
    expect(screen.getByText(/Ответить до/)).toBeInTheDocument();

    rerender(<NormTimer firstResponse={{ state: 'overdue', dueAt: '2026-12-17T10:00:00Z' }} />);
    expect(screen.getByText(/Просрочено/)).toBeInTheDocument();
  });

  it('показывает ответ без срока, если срок не был рассчитан', () => {
    render(
      <NormTimer
        firstResponse={{ state: 'met', dueAt: null, respondedAt: '2026-12-17T10:00:00Z' }}
      />,
    );

    expect(screen.getByText(/Ответ дан/).textContent).not.toMatch(/срок/);
  });
});
