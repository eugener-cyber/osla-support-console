import type { Ticket } from '../../../entities/ticket/model';
import type { Person } from '../../../entities/staffing/model';
import { CURRENT_OPERATOR_ID } from './session';
import { companyCardOf } from './companies';
import { queueOf } from './routing';

// Синтетические обращения: вымышленные люди и тексты.
const INITIAL: readonly Omit<Ticket, 'companyCard' | 'queue' | 'assigneeId' | 'assigneeName'>[] = [
  {
    id: 't1',
    number: 1042,
    subject: 'Не загружается файл на Диск',
    type: 'blocking',
    status: 'in_progress',
    blocking: true,
    createdAt: '2026-12-16T10:12:00+03:00',
    companyId: 'c1',
    companyName: 'СтройМонтаж-Север',
    authorId: 'u1',
    authorName: 'Пётр Иванов',
    arrivedAfterHours: false,
    firstResponse: {
      state: 'met',
      dueAt: '2026-12-16T11:12:00+03:00',
      respondedAt: '2026-12-16T10:40:00+03:00',
      workMinutesSpent: 28,
    },
    context: {
      role: 'Администратор',
      device: 'Web, Chrome 131, Windows',
      events: [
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
      ],
    },
    messages: [
      {
        id: 'm1',
        at: '2026-12-16T10:12:00+03:00',
        from: 'user',
        author: 'Пётр Иванов',
        text: 'Третий раз пытаюсь загрузить файл, выдаёт ошибку.',
      },
      {
        id: 'm2',
        at: '2026-12-16T10:40:00+03:00',
        from: 'operator',
        author: 'Оператор Анна',
        text: 'Видим ошибку сервера, передали специалисту. Напишем, как исправим.',
      },
    ],
    rating: null,
    closeReason: null,
    section: null,
    history: [],
    problem: null,
    incident: null,
    mergedInto: null,
    merged: [],
  },
  {
    id: 't3',
    number: 1045,
    subject: 'Не приходит приглашение сотруднику',
    type: 'technical',
    status: 'new',
    blocking: false,
    createdAt: '2026-12-15T22:40:00+03:00',
    companyId: 'c3',
    companyName: 'Монолит-Инвест',
    authorId: 'u9',
    authorName: 'Ирина Белова',
    arrivedAfterHours: true,
    firstResponse: {
      state: 'running',
      dueAt: '2026-12-16T14:00:00+03:00',
      workMinutesLeft: 83,
      workMinutesTotal: 240,
    },
    context: { role: 'Администратор', device: 'Mobile, Android 15', events: [] },
    messages: [
      {
        id: 'm3',
        at: '2026-12-15T22:40:00+03:00',
        from: 'user',
        author: 'Ирина Белова',
        text: 'Отправила приглашение, сотрудник говорит, что письма нет.',
      },
      {
        id: 'm4',
        at: '2026-12-15T22:40:00+03:00',
        from: 'system',
        author: 'SupDesk',
        text: 'Автоответ: оператор ответит после 10:00 по Москве.',
      },
    ],
    rating: null,
    closeReason: null,
    section: null,
    history: [],
    problem: null,
    incident: null,
    mergedInto: null,
    merged: [],
  },
  {
    id: 't4',
    number: 1039,
    subject: 'Как настроить маршрут согласования',
    type: 'consultation',
    status: 'new',
    blocking: false,
    createdAt: '2026-12-15T11:00:00+03:00',
    companyId: 'c3',
    companyName: 'Монолит-Инвест',
    authorId: 'u9',
    authorName: 'Ирина Белова',
    arrivedAfterHours: false,
    firstResponse: {
      state: 'overdue',
      dueAt: '2026-12-15T15:00:00+03:00',
      workMinutesLeft: -40,
      workMinutesTotal: 60,
    },
    context: { role: 'Администратор', device: 'Web, Edge 131, Windows', events: [] },
    messages: [
      {
        id: 'm5',
        at: '2026-12-15T11:00:00+03:00',
        from: 'user',
        author: 'Ирина Белова',
        text: 'Где задаётся порядок согласующих?',
      },
    ],
    rating: null,
    closeReason: null,
    section: null,
    history: [],
    problem: null,
    incident: null,
    mergedInto: null,
    merged: [],
  },
  {
    id: 't2',
    number: 1017,
    subject: 'Как пригласить субподрядчика',
    type: 'consultation',
    status: 'resolved',
    blocking: false,
    createdAt: '2026-12-09T14:00:00+03:00',
    companyId: 'c1',
    companyName: 'СтройМонтаж-Север',
    authorId: 'u1',
    authorName: 'Пётр Иванов',
    arrivedAfterHours: false,
    firstResponse: {
      state: 'met',
      dueAt: '2026-12-09T18:00:00+03:00',
      respondedAt: '2026-12-09T14:30:00+03:00',
      workMinutesSpent: 150,
    },
    context: { role: 'Администратор', device: 'Web, Chrome 131, Windows', events: [] },
    messages: [
      {
        id: 'm6',
        at: '2026-12-09T14:00:00+03:00',
        from: 'user',
        author: 'Пётр Иванов',
        text: 'Нужно добавить подрядчика гостем.',
      },
    ],
    rating: 5,
    closeReason: 'Дана инструкция',
    section: { code: 'disk', name: 'Диск' },
    history: [],
    problem: null,
    incident: null,
    mergedInto: null,
    merged: [],
  },
  {
    id: 'tx',
    number: 1050,
    subject: 'Обращение чужой компании',
    type: 'technical',
    status: 'new',
    blocking: false,
    createdAt: '2026-12-16T09:00:00+03:00',
    companyId: 'x1',
    companyName: 'Чужая компания',
    authorId: 'ux',
    authorName: 'Посторонний',
    arrivedAfterHours: false,
    firstResponse: {
      state: 'running',
      dueAt: '2026-12-16T13:00:00+03:00',
      workMinutesLeft: 45,
      workMinutesTotal: 240,
    },
    context: { role: 'Сотрудник', device: 'Web', events: [] },
    messages: [],
    rating: null,
    closeReason: null,
    section: null,
    history: [],
    problem: null,
    incident: null,
    mergedInto: null,
    merged: [],
  },
];

/** Аккаунт-менеджер компании в имитации: «Балтийскую» ведёт Борис, остальные — «Анна». */
export function ownerOf(companyName: string): Person {
  return companyName.startsWith('Балтийск')
    ? { id: 'op2', fullName: 'Оператор Борис' }
    : { id: CURRENT_OPERATOR_ID, fullName: 'Оператор Анна' };
}

function seed(): Ticket[] {
  return structuredClone([...INITIAL]).map((ticket) => ({
    ...ticket,
    assigneeId: ownerOf(ticket.companyName).id,
    assigneeName: ownerOf(ticket.companyName).fullName,
    queue: queueOf(ticket.type),
    companyCard: companyCardOf(ticket.companyId),
  }));
}

/** Рабочая копия: имитация сервера меняет её при ответах и смене статуса. */
export const TICKETS: Ticket[] = seed();

/** Вернуть обращения к исходному состоянию — для изоляции тестов. */
export function resetTickets(): void {
  TICKETS.splice(0, TICKETS.length, ...seed());
}
