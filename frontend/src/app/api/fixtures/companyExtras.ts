import type {
  CompanyContacts,
  CompanyPermissions,
  UserTechnical,
} from '../../../entities/company/model';

// Синтетические данные: вымышленные люди, права и обращения.
export const TECHNICAL: Record<string, UserTechnical> = {
  u1: {
    lastError: 'server 500 при загрузке файла',
    appVersion: 'web 2.14.0',
    device: 'Chrome 131, Windows',
  },
  u2: { lastError: null, appVersion: 'web 2.14.0', device: 'Edge 131, Windows' },
  u3: { lastError: null, appVersion: 'mobile 1.9.2', device: 'Android 15' },
};

export const PERMISSIONS: Record<string, CompanyPermissions> = {
  c1: {
    users: [
      {
        userId: 'u1',
        name: 'Пётр Иванов',
        roles: ['Администратор'],
        granted: [
          { module: 'Диск', actions: ['просмотр', 'загрузка', 'удаление'] },
          { module: 'CDE', actions: ['просмотр', 'запуск согласования'] },
        ],
      },
      {
        userId: 'u2',
        name: 'Ольга Смирнова',
        roles: ['Сотрудник', 'Инженер ПТО'],
        granted: [
          { module: 'Диск', actions: ['просмотр', 'загрузка'] },
          { module: 'CDE', actions: ['просмотр', 'запуск согласования'] },
        ],
      },
    ],
    denials: [
      {
        userId: 'u2',
        userName: 'Ольга Смирнова',
        at: '2026-12-14T16:31:00+03:00',
        action: 'Запуск согласования',
        missingPermission: 'CDE: запуск согласования',
        lastChange: { at: '2026-12-14T16:30:00+03:00', by: 'Пётр Иванов' },
        mayNotBeApplied: true,
      },
      {
        userId: 'u2',
        userName: 'Ольга Смирнова',
        at: '2026-12-15T09:10:00+03:00',
        action: 'Удаление файла',
        missingPermission: 'Диск: удаление',
        lastChange: { at: '2026-12-14T16:30:00+03:00', by: 'Пётр Иванов' },
        mayNotBeApplied: false,
      },
    ],
  },
};

export const CONTACTS: Record<string, CompanyContacts> = {
  c1: {
    tickets: [
      {
        id: 't1',
        number: 1042,
        subject: 'Не загружается файл на Диск',
        status: 'in_progress',
        blocking: true,
        createdAt: '2026-12-16T10:12:00+03:00',
      },
      {
        id: 't2',
        number: 1017,
        subject: 'Как пригласить субподрядчика',
        status: 'resolved',
        blocking: false,
        createdAt: '2026-12-09T14:00:00+03:00',
      },
    ],
    entries: [
      {
        id: 'n1',
        at: '2026-12-14T11:20:00+03:00',
        author: 'Оператор Анна',
        channel: 'call',
        text: 'Объяснила, как включить право на запуск согласования',
        followUp: { step: 'Права выданы Ольге Смирновой', doneAt: '2026-12-14T16:30:00+03:00' },
      },
      {
        id: 'n2',
        at: '2026-12-15T10:00:00+03:00',
        author: 'Оператор Анна',
        channel: 'email',
        text: 'Напомнила гостю субподрядчика о приглашении',
        followUp: { step: 'Гость принял приглашение', doneAt: null },
      },
    ],
  },
};
