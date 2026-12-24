import { dateTime, ticketsCount, time } from './format';

describe('формат времени', () => {
  it('всегда московское время, независимо от пояса браузера', () => {
    const instant = new Date('2026-12-16T07:40:00Z');
    expect(time.format(instant)).toBe('10:40');
    expect(dateTime.format(instant)).toBe('16.12, 10:40');
  });
});

describe('число обращений', () => {
  it.each([
    [1, '1 обращение'],
    [3, '3 обращения'],
    [5, '5 обращений'],
    [11, '11 обращений'],
    [21, '21 обращение'],
    [100, '100 обращений'],
  ])('%i → %s', (count, text) => {
    expect(ticketsCount(count)).toBe(text);
  });
});
