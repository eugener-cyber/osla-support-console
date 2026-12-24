import { useEffect, useState } from 'react';

import { time } from '../../shared/lib/format';

/** Через сколько показывать, что остаток норматива на экране устарел (#265). */
export const STALE_AFTER_MS = 5 * 60_000;

/**
 * Устарели ли данные, полученные в `at`. Раз в минуту проверяет только возраст ответа:
 * сервер не опрашивается (каждый запрос очереди пишется в журнал доступа).
 */
export function useStale(at: number | undefined): boolean {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = window.setInterval(() => {
      setNow(Date.now());
    }, 60_000);
    return () => {
      window.clearInterval(id);
    };
  }, []);
  return at !== undefined && now - at >= STALE_AFTER_MS;
}

/** Подпись «остаток на ЧЧ:ММ» с кнопкой обновления, когда данные на экране устарели. */
export function StaleNote({ at, onRefresh }: { at: number; onRefresh: () => void }) {
  return (
    <p role="status">
      Остаток норматива — на {time.format(new Date(at))}.{' '}
      <button type="button" onClick={onRefresh}>
        Обновить
      </button>
    </p>
  );
}
