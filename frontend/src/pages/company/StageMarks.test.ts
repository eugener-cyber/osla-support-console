import { reachedAtFor, todayInMoscow } from './StageMarks';

describe('дата отметки этапа', () => {
  // 10:00 МСК 18.12.2026: полдень сегодня ещё не наступил.
  const morning = new Date('2026-12-18T07:00:00Z');

  it('сегодня по Москве — текущий момент, а не полдень в будущем', () => {
    expect(reachedAtFor('2026-12-18', morning)).toBe('2026-12-18T07:00:00.000Z');
  });

  it('прошлый день — полдень по Москве', () => {
    expect(reachedAtFor('2026-12-17', morning)).toBe('2026-12-17T12:00:00+03:00');
  });

  it('«сегодня» считается по Москве, а не по UTC', () => {
    // 22:30 UTC 17.12 — уже 01:30 МСК 18.12.
    expect(todayInMoscow(new Date('2026-12-17T22:30:00Z'))).toBe('2026-12-18');
    expect(todayInMoscow(morning)).toBe('2026-12-18');
  });
});
