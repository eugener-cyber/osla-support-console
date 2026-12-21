import { render, screen } from '@testing-library/react';

import { APPLICATION_STATUS_TONES, APPLICATION_STATUSES } from '../../entities/application/model';
import { STATUS_TONE, STATUSES } from '../../entities/feedback/model';
import { TICKET_STATUS_TONES, TICKET_STATUSES } from '../../entities/ticket/model';
import { StatusChip } from './StatusChip';

describe('плашка статуса', () => {
  it('подпись — текстом, точка скрыта от чтения экрана', () => {
    const { container } = render(<StatusChip label="В работе" tone="work" />);
    expect(screen.getByText('В работе')).toHaveClass('chip', 'work');
    expect(container.querySelector('[aria-hidden="true"]')).not.toBeNull();
  });

  it('у каждого статуса есть тон', () => {
    for (const status of TICKET_STATUSES) expect(TICKET_STATUS_TONES[status]).toBeDefined();
    for (const status of APPLICATION_STATUSES)
      expect(APPLICATION_STATUS_TONES[status]).toBeDefined();
    for (const status of STATUSES) expect(STATUS_TONE[status]).toBeDefined();
  });
});
