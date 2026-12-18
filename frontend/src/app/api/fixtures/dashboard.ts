import type { AttentionItem, OperatorRow, ServiceSummary } from '../../../entities/dashboard/model';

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
