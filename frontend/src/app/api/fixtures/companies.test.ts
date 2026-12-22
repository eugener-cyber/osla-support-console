import { linkApplication, resetApplications } from './applications';
import { getCompany, getPortfolio } from './backend';
import { createDealFromApplication, getDealCompanySummary, resetDeals } from './deals';
import { resetModules, toggleModule } from './modules';
import { setOperatorLevel } from './session';

beforeEach(() => {
  resetApplications();
  resetDeals();
  resetModules();
});

afterEach(() => {
  setOperatorLevel('L2');
});

const ids = () => getPortfolio({}).map((row) => row.id);

describe('одна копия Core в имитации (#220)', () => {
  it('L2 видит свои компании, руководитель — все, включая свободные и чужие', () => {
    setOperatorLevel('L2');
    expect(ids()).not.toContain('f1');
    expect(getCompany('f1')).toBeNull();
    setOperatorLevel('lead');
    expect(ids()).toEqual(expect.arrayContaining(['c1', 'f1', 'f2', 'f3']));
  });

  it('связь заявки закрепляет компанию: она в портфеле Анны и открывается', () => {
    setOperatorLevel('lead');
    linkApplication('a1', 'f1');
    setOperatorLevel('L2');
    expect(ids()).toContain('f1');
    expect(getCompany('f1')?.name).toBe('ООО «Северный мост»');
  });

  it('следующий тест видит f1 снова свободной', () => {
    setOperatorLevel('L2');
    expect(ids()).not.toContain('f1');
  });

  it('сводка компании сделки из связанной заявки отвечает, с аккаунт-менеджером', () => {
    setOperatorLevel('admin');
    toggleModule({ key: 'crm', enabled: true });
    setOperatorLevel('lead');
    linkApplication('a1', 'f1');
    const deal = createDealFromApplication({ applicationId: 'a1' });
    const summary = getDealCompanySummary(deal?.id ?? '');
    expect(summary).toMatchObject({ id: 'f1', stage: null, accountManager: 'Оператор Анна' });
  });
});
