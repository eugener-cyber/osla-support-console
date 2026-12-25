import type {
  AttentionItem,
  OperatorRow,
  ServiceSummary,
  SpecialistRow,
  Quality,
  Transfers,
} from '../../../entities/dashboard/model';

// Синтетические показатели пилота: вымышленные операторы.
export const OPERATORS: OperatorRow[] = [
  {
    id: 'op1',
    name: 'Оператор Анна',
    companies: 5,
    openTickets: 3,
    firstResponseMedianMinutes: 38,
    normMet: 5,
    normTotal: 6,
    resolvedFirstTime: 4,
    reopened: 1,
    escalated: 1,
    ratingCount: 2,
    ratingSum: 9,
    companiesActivated: 1,
    blockersRemoved: 2,
    signalsReacted: 3,
    signalsTotal: 4,
    applicationsReceived: 4,
    contactOnTime: 2,
    contactTotal: 3,
    applicationsActivated: 1,
  },
  {
    id: 'op2',
    name: 'Оператор Борис',
    companies: 3,
    openTickets: 0,
    firstResponseMedianMinutes: null,
    normMet: 0,
    normTotal: 0,
    resolvedFirstTime: 0,
    reopened: 0,
    escalated: 0,
    ratingCount: 0,
    ratingSum: 0,
    companiesActivated: 0,
    blockersRemoved: 0,
    signalsReacted: 0,
    signalsTotal: 1,
    applicationsReceived: 1,
    contactOnTime: 0,
    contactTotal: 0,
    applicationsActivated: 0,
  },
];

export const SERVICE_SUMMARY: ServiceSummary = {
  openTickets: 3,
  overdueTickets: 1,
  companiesWithoutOwner: 1,
  stuckCompanies: 2,
  applicationsWithoutContact: 2,
};

export const OWN_SUMMARY: ServiceSummary = {
  openTickets: 3,
  overdueTickets: 1,
  companiesWithoutOwner: 0,
  stuckCompanies: 2,
  applicationsWithoutContact: 1,
};

export const ATTENTION: AttentionItem[] = [
  {
    id: 'a1',
    kind: 'overdue_ticket',
    title: '№ 1039 · Как настроить маршрут согласования',
    link: '/tickets/t4',
    operatorName: 'Оператор Анна',
  },
  {
    id: 'a5',
    kind: 'overdue_application',
    title: 'Заявка №101',
    link: '/applications/a1',
    operatorName: 'Оператор Анна',
  },
  {
    id: 'a2',
    kind: 'failed_attempt',
    title: 'СтройМонтаж-Север: загрузка файла, 3 попытки',
    link: '/companies/c1',
    operatorName: 'Оператор Анна',
  },
  {
    id: 'a3',
    kind: 'stuck_company',
    title: 'ТеплоСетьСтрой: администратор не вошёл за сутки',
    link: '/companies/c5',
    operatorName: 'Оператор Анна',
  },
  {
    id: 'a4',
    kind: 'no_owner',
    title: 'Новая Линия: компания без ответственного',
    link: '/companies/c7',
    operatorName: null,
  },
];

/** Показатели качества по истории (#227): у службы — полные, у своей строки — история ещё не
 * покрывает период, поэтому вместо долей «—». */
export const SERVICE_QUALITY: Quality = {
  historySince: '2026-11-01T09:00:00Z',
  resolutionMedianMinutes: 185,
  handedOver: { count: 2, total: 9 },
  reopened: { count: 1, total: 7 },
  backlogNow: 3,
  backlogAtStart: 5,
  sections: [
    { code: 'disk', name: 'Диск', count: 4 },
    { code: 'access', name: 'Вход и доступ', count: 2 },
    { code: 'tasks', name: 'Задачник', count: 1 },
  ],
  noSection: 2,
  timeToFirstValue: { medianMinutes: 1650, companies: 3 },
};

export const SPECIALISTS: SpecialistRow[] = [
  {
    id: 'st3',
    name: 'Инженер Пётр',
    role: 'engineer',
    received: 12,
    normMet: 9,
    normTotal: 11,
    resolved: 8,
    movedAway: 2,
  },
  {
    id: 'cs1',
    name: 'Кира Лебедева',
    role: 'commercial',
    received: 0,
    normMet: 0,
    normTotal: 0,
    resolved: 0,
    movedAway: 0,
  },
];

export const TRANSFERS: Transfers = {
  since: '2026-12-20T09:00:00Z',
  count: 5,
  total: 52,
  rows: [
    { type: 'consultation', from: 'owner', to: 'technical', count: 3 },
    { type: 'technical', from: 'technical', to: 'commercial', count: 2 },
  ],
};

export const OWN_QUALITY: Quality = {
  historySince: '2026-12-10T09:00:00Z',
  resolutionMedianMinutes: null,
  handedOver: null,
  reopened: null,
  backlogNow: 2,
  backlogAtStart: null,
  sections: [{ code: 'disk', name: 'Диск', count: 1 }],
  noSection: 0,
  timeToFirstValue: { medianMinutes: null, companies: 0 },
};
