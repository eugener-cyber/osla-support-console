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

/** Длительность в минутах: «1ч 23м», «15м», «0м»; больше суток — тоже часами («18ч 5м»). */
export function workDuration(minutes: number): string {
  const value = Math.max(0, Math.round(minutes));
  const hours = Math.floor(value / 60);
  const rest = value % 60;
  return hours === 0 ? `${String(rest)}м` : `${String(hours)}ч ${String(rest)}м`;
}

/** «1 обращение», «3 обращения», «12 обращений». */
export function ticketsCount(count: number): string {
  const tens = count % 100;
  const ones = count % 10;
  const word =
    tens >= 11 && tens <= 14
      ? 'обращений'
      : ones === 1
        ? 'обращение'
        : ones >= 2 && ones <= 4
          ? 'обращения'
          : 'обращений';
  return `${String(count)} ${word}`;
}

/** Дубли при объединении (#302): «ещё 1 обращение будет закрыто как дубль», «ещё 2 обращения будут закрыты как дубли». */
export function duplicatesClosed(count: number): string {
  const single = count % 10 === 1 && count % 100 !== 11;
  return `ещё ${ticketsCount(count)} ${single ? 'будет закрыто как дубль' : 'будут закрыты как дубли'}`;
}
