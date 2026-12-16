import type { FeedEvent } from '../../entities/feed/model';

const CLIENT_ERRORS: Record<Extract<FeedEvent, { kind: 'client_error' }>['errorKind'], string> = {
  validation: 'ошибка в форме',
  offline: 'нет связи',
  upload_failed: 'загрузка не удалась',
  silent_redirect: 'перебросило на другой экран',
};

/** Подпись события в ленте. Объекты — только тип и номер, без названий и содержимого. */
export function describe(event: FeedEvent): string {
  switch (event.kind) {
    case 'user_login':
      return `Вход (${event.method === 'oidc' ? 'единый вход' : 'по паролю'})`;
    case 'user_logout':
      return 'Выход';
    case 'screen_viewed':
      return `Открыл раздел «${event.screen}»`;
    case 'scenario_step':
      return `${event.scenario}: ${event.step} — ${event.status === 'started' ? 'начал' : 'сделал'}`;
    case 'permission_denied':
      return `Отказ по правам: ${event.action ?? event.module}, нет права «${event.permission}»`;
    case 'action_failed': {
      const object = event.objectNumber
        ? `${event.objectType} № ${event.objectNumber}`
        : event.objectType;
      return `Не удалось: ${event.module}, ${object} — код ${event.errorCode} (${String(event.httpStatus)})`;
    }
    case 'client_error':
      return `Ошибка в приложении: ${event.screen}, ${event.action} — ${CLIENT_ERRORS[event.errorKind]}`;
  }
}
