import type { FeedSession } from '../../../entities/feed/model';

// Синтетическая лента: вымышленные действия. Объекты — только тип и номер.
export const FEEDS: Record<string, FeedSession[]> = {
  'c1/u1': [
    {
      id: 's2',
      platform: 'web',
      startedAt: '2026-12-16T10:02:00+03:00',
      endedAt: null,
      events: [
        { kind: 'user_login', id: 'e10', at: '2026-12-16T10:02:00+03:00', method: 'oidc' },
        { kind: 'screen_viewed', id: 'e11', at: '2026-12-16T10:03:00+03:00', screen: 'Диск' },
        {
          kind: 'scenario_step',
          id: 'e12',
          at: '2026-12-16T10:04:00+03:00',
          scenario: 'Диск',
          step: 'Загрузка файла',
          status: 'started',
        },
        {
          kind: 'action_failed',
          id: 'e13',
          at: '2026-12-16T10:05:00+03:00',
          module: 'Диск',
          objectType: 'Файл',
          objectNumber: '5531',
          httpStatus: 500,
          errorCode: 'server',
        },
        {
          kind: 'client_error',
          id: 'e14',
          at: '2026-12-16T10:08:00+03:00',
          screen: 'Диск',
          action: 'Загрузка файла',
          errorKind: 'upload_failed',
        },
      ],
    },
    {
      id: 's1',
      platform: 'mobile',
      startedAt: '2026-12-15T18:10:00+03:00',
      endedAt: '2026-12-15T18:25:00+03:00',
      events: [
        { kind: 'user_login', id: 'e1', at: '2026-12-15T18:10:00+03:00', method: 'password' },
        { kind: 'screen_viewed', id: 'e2', at: '2026-12-15T18:11:00+03:00', screen: 'Задачник' },
        {
          kind: 'permission_denied',
          id: 'e3',
          at: '2026-12-15T18:15:00+03:00',
          module: 'CDE',
          permission: 'CDE: архив',
          action: 'Архивирование документа',
        },
        {
          kind: 'scenario_step',
          id: 'e4',
          at: '2026-12-15T18:20:00+03:00',
          scenario: 'Диск',
          step: 'Создание папки',
          status: 'completed',
        },
        { kind: 'user_logout', id: 'e5', at: '2026-12-15T18:25:00+03:00' },
      ],
    },
  ],
};
