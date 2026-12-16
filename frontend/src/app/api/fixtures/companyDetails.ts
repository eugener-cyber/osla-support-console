import type { CompanyCard } from '../../../entities/company/model';

type Details = Pick<CompanyCard, 'stageDates' | 'threshold' | 'users' | 'activity'>;

const MODULES = ['Задачник', 'Диск', 'CDE', 'Мессенджер'];

function activity(counts: [number, number][]): CompanyCard['activity'] {
  return MODULES.map((module, i) => ({
    module,
    days7: counts[i]?.[0] ?? 0,
    days30: counts[i]?.[1] ?? 0,
  }));
}

// Синтетические данные из прототипа консоли: вымышленные люди и компании.
export const DETAILS: Record<string, Details> = {
  c1: {
    stageDates: [
      '2026-12-01T10:00:00+03:00',
      '2026-12-02T11:00:00+03:00',
      '2026-12-02T15:00:00+03:00',
      '2026-12-03T09:40:00+03:00',
      '2026-12-13T10:00:00+03:00',
      null,
      null,
      null,
      null,
    ],
    threshold: { kind: 'due', dueAt: '2026-12-15T10:00:00+03:00', isStuck: true },
    users: [
      {
        id: 'u1',
        name: 'Пётр Иванов',
        role: 'Администратор',
        invite: 'none',
        lastLoginAt: '2026-12-16T10:09:00+03:00',
        platform: 'web',
        progress: {
          ref: { scenario: 'disk', step: 'file_upload' },
          scenario: 'Диск',
          step: 'Загрузка файла',
          lastCompletedStep: 'Создание папки',
          reason: 'attempt_failed',
          detail: '3 отказа подряд, код server (500)',
          eventsLabel: 'события 10:05–10:08',
        },
      },
      {
        id: 'u2',
        name: 'Ольга Смирнова',
        role: 'Сотрудник',
        invite: 'accepted',
        lastLoginAt: '2026-12-15T16:40:00+03:00',
        platform: 'web',
        progress: {
          ref: { scenario: 'cde', step: 'approval_start' },
          scenario: 'CDE',
          step: 'Запуск согласования',
          lastCompletedStep: 'Загрузка документа',
          reason: 'no_permission',
          detail: 'Кнопки нет: право выключено',
          eventsLabel: 'событие 14.12, 16:31',
        },
      },
      {
        id: 'u3',
        name: 'Денис Кузнецов',
        role: 'Сотрудник',
        invite: 'accepted',
        lastLoginAt: '2026-12-13T09:12:00+03:00',
        platform: 'mobile',
        progress: {
          ref: { scenario: 'tasks', step: 'assignment_sent' },
          scenario: 'Задачник',
          step: 'Поручение отправлено',
          lastCompletedStep: 'Поручение отправлено',
          reason: 'waiting',
          detail: 'Исполнитель не открыл поручение 2 дня',
          eventsLabel: 'событие 13.12, 09:12',
        },
      },
      {
        id: 'u4',
        name: 'Алина Орлова',
        role: 'Сотрудник',
        invite: 'accepted',
        lastLoginAt: '2026-12-15T11:02:00+03:00',
        platform: 'web',
        progress: {
          ref: { scenario: 'messenger', step: 'work_chat' },
          scenario: 'Мессенджер',
          step: 'Рабочий чат',
          lastCompletedStep: null,
          reason: 'searched',
          detail: '3 раза открывала «Чаты»',
          eventsLabel: 'события 14.12, 10:55–11:02',
        },
      },
      {
        id: 'u5',
        name: 'Гость субподрядчика',
        role: 'Гость',
        invite: 'expired',
        lastLoginAt: null,
        platform: null,
        progress: null,
      },
    ],
    activity: activity([
      [3, 12],
      [1, 9],
      [0, 2],
      [0, 0],
    ]),
  },
  c4: {
    stageDates: [
      '2026-11-10T10:00:00+03:00',
      '2026-11-10T12:00:00+03:00',
      '2026-11-11T10:00:00+03:00',
      '2026-11-11T14:00:00+03:00',
      '2026-11-13T10:00:00+03:00',
      '2026-11-15T10:00:00+03:00',
      '2026-11-18T10:00:00+03:00',
      '2026-12-07T10:00:00+03:00',
      null,
    ],
    threshold: { kind: 'due', dueAt: '2026-12-21T10:00:00+03:00', isStuck: false },
    users: [],
    activity: activity([
      [5, 31],
      [4, 20],
      [2, 8],
      [0, 3],
    ]),
  },
  c6: {
    stageDates: [
      '2026-11-20T10:00:00+03:00',
      '2026-11-20T12:00:00+03:00',
      '2026-11-21T10:00:00+03:00',
      '2026-11-24T10:00:00+03:00',
      '2026-11-27T10:00:00+03:00',
      '2026-12-10T10:00:00+03:00',
      null,
      null,
      null,
    ],
    threshold: { kind: 'not_calculated' },
    users: [],
    activity: activity([]),
  },
};
