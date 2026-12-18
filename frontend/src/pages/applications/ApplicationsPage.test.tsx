import { render, screen, within } from '@testing-library/react';
import { createMemoryRouter } from 'react-router';

import { App } from '../../app/App';
import { resetApplications } from '../../app/api/fixtures/applications';
import { setOperatorLevel } from '../../app/api/fixtures/session';
import { routes } from '../../app/router/routes.config';
import { createStore } from '../../app/store/store';

function renderAt(path: string) {
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  render(<App store={createStore()} router={router} />);
  return router;
}

beforeEach(() => {
  resetApplications();
});

afterEach(() => {
  setOperatorLevel('L2');
});

describe('заявки в портфеле', () => {
  it('аккаунт-менеджер видит свои открытые заявки, просроченная — первой', async () => {
    renderAt('/portfolio');
    const block = await screen.findByRole('region', { name: 'Заявки' });
    const rows = await within(block).findAllByRole('row');
    expect(rows.map((row) => row.textContent)).toEqual([
      expect.stringContaining('Заявка'),
      expect.stringContaining('просрочено'),
      expect.stringContaining('контакт'),
    ]);
    expect(within(block).queryByText(/Монолит/)).not.toBeInTheDocument();
  });

  it('руководитель видит и чужие, срок без календаря — «не рассчитан»', async () => {
    setOperatorLevel('lead');
    renderAt('/applications');
    expect(await screen.findByText('срок не рассчитан')).toBeInTheDocument();
    expect(screen.getByText('АО «Монолит»')).toBeInTheDocument();
  });
});
