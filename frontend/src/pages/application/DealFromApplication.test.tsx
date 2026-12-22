import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createMemoryRouter } from 'react-router';

import { App } from '../../app/App';
import {
  closeApplication,
  getApplication,
  linkApplication,
  resetApplications,
} from '../../app/api/fixtures/applications';
import { createDealFromApplication, getDealOwners, resetDeals } from '../../app/api/fixtures/deals';
import { resetModules, toggleModule } from '../../app/api/fixtures/modules';
import {
  CURRENT_OPERATOR_ID,
  type OperatorLevel,
  setOperatorLevel,
} from '../../app/api/fixtures/session';
import { routes } from '../../app/router/routes.config';
import { createStore } from '../../app/store/store';

function renderAt(level: OperatorLevel, path: string) {
  setOperatorLevel(level);
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  render(<App store={createStore()} router={router} />);
  return router;
}

function crm(on: boolean) {
  setOperatorLevel('admin');
  toggleModule({ key: 'crm', enabled: on });
}

beforeEach(() => {
  resetModules();
  resetDeals();
  resetApplications();
});

afterEach(() => {
  setOperatorLevel('L2');
});

describe('сделка из заявки (#212)', () => {
  it('руководитель создаёт сделку и попадает в неё; в заявке — номер сделки', async () => {
    crm(true);
    const user = userEvent.setup();
    const router = renderAt('lead', '/applications/a1');
    const form = await screen.findByRole('form', { name: 'Сделка из заявки' });
    await user.click(within(form).getByRole('button', { name: 'Создать сделку' }));
    expect(await screen.findByRole('link', { name: /Из заявки №/ })).toBeInTheDocument();
    expect(router.state.location.pathname).toMatch(/^\/sales\/deals\//);

    await router.navigate('/applications/a1');
    expect(await screen.findByText(/По заявке создана сделка D-/)).toBeInTheDocument();
    expect(screen.queryByRole('form', { name: 'Сделка из заявки' })).toBeNull();
  });

  it('без модуля и не руководителю кнопки нет', async () => {
    crm(false);
    renderAt('lead', '/applications/a1');
    await screen.findByRole('heading', { name: /Заявка №/ });
    expect(screen.queryByRole('form', { name: 'Сделка из заявки' })).toBeNull();
  });

  it('имитация: только руководитель, одна на заявку, заявки нет — null', () => {
    crm(true);
    setOperatorLevel('sales');
    expect(() => createDealFromApplication({ applicationId: 'a1' })).toThrow('руководитель');
    setOperatorLevel('lead');
    const made = createDealFromApplication({ applicationId: 'a1' });
    expect(made?.application?.number).toBeGreaterThan(0);
    expect(made?.source).toBe('Заявка на подключение');
    expect(() => createDealFromApplication({ applicationId: 'a1' })).toThrow('уже есть сделка');
    expect(createDealFromApplication({ applicationId: 'nope' })).toBeNull();
  });

  it('имитация: из спама и отказа — 409', () => {
    crm(true);
    setOperatorLevel('lead');
    closeApplication({ id: 'a1', status: 'spam' });
    closeApplication({ id: 'a3', status: 'rejected', rejectReason: 'not_target' });
    for (const applicationId of ['a1', 'a3']) {
      expect(() => createDealFromApplication({ applicationId })).toThrow('не создают');
    }
  });

  it('имитация: связанная заявка связывает сделку с компанией тем же действием', () => {
    crm(true);
    setOperatorLevel('lead');
    linkApplication('a1', 'f1');
    const made = createDealFromApplication({ applicationId: 'a1' });
    expect(made?.company).toEqual({ id: 'f1', name: 'ООО «Северный мост»' });
    expect(made?.events.map((event) => event.kind)).toEqual(['created', 'company']);
  });

  it('менеджер продаж видит номер заявки текстом, без ссылки', async () => {
    crm(true);
    setOperatorLevel('lead');
    const made = createDealFromApplication({ applicationId: 'a1', ownerId: 'sal1' });
    renderAt('sales', `/sales/deals/${made?.id ?? ''}`);
    expect(await screen.findByText('Из заявки №101')).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /Из заявки/ })).toBeNull();
  });

  it('автор события о сделке в заявке — тот, кто создал', () => {
    crm(true);
    setOperatorLevel('lead');
    createDealFromApplication({ applicationId: 'a1' });
    const author = getDealOwners()?.find((owner) => owner.id === CURRENT_OPERATOR_ID);
    const event = getApplication('a1')?.events.find((item) => item.kind === 'deal');
    // Автор берётся из текущего сотрудника имитации сделок, а не подставляется строкой.
    expect(event?.staff).toEqual({ id: author?.id, fullName: author?.fullName });
  });
});
