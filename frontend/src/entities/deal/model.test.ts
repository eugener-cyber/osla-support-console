import { eventText } from './model';

describe('история сделки (#211)', () => {
  const stage = (details: Record<string, string>) =>
    eventText('workspace', { kind: 'stage', at: '2026-12-22T09:00:00Z', details, staff: null });

  it('автоперевод по активации компании подписан', () => {
    expect(stage({ from: 'new', to: 'activated', auto: 'company_activated' })).toBe(
      'Новая заявка → Активирована · автоматически: компания активирована',
    );
    expect(stage({ from: 'new', to: 'qualification' })).toBe('Новая заявка → Квалификация');
  });
});
