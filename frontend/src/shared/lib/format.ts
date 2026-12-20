// Время в консоли — московское: по нему работает служба и считается норматив (ТЗ, «Обращения»).
// Без явного пояса оператор в другом часовом поясе увидел бы сроки норматива со сдвигом.
export const TIME_ZONE = 'Europe/Moscow';

export const dateTime = new Intl.DateTimeFormat('ru-RU', {
  day: '2-digit',
  month: '2-digit',
  hour: '2-digit',
  minute: '2-digit',
  timeZone: TIME_ZONE,
});

export const date = new Intl.DateTimeFormat('ru-RU', {
  day: '2-digit',
  month: '2-digit',
  timeZone: TIME_ZONE,
});

export const time = new Intl.DateTimeFormat('ru-RU', {
  hour: '2-digit',
  minute: '2-digit',
  timeZone: TIME_ZONE,
});

/**
 * Значение поля datetime-local («2026-12-15T10:30» или с секундами) как время по Москве
 * (UTC+3, без перехода на летнее время) — независимо от часового пояса браузера.
 */
export function fromMoscowInput(value: string): Date {
  const withSeconds = value.length === 16 ? `${value}:00` : value;
  return new Date(`${withSeconds}+03:00`);
}
