import { dateTime, time } from './format';

describe('формат времени', () => {
  it('всегда московское время, независимо от пояса браузера', () => {
    const instant = new Date('2026-12-16T07:40:00Z');
    expect(time.format(instant)).toBe('10:40');
    expect(dateTime.format(instant)).toBe('16.12, 10:40');
  });
});
