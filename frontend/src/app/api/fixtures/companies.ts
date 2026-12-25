import type { PortfolioRow } from '../../../entities/company/model';
import type { TicketCompanyCard } from '../../../entities/ticket/model';
import { CURRENT_OPERATOR_ID, operatorLevel } from './session';

// Синтетические данные из прототипа консоли: вымышленные компании, не клиенты OSLA.
const PORTFOLIO: readonly PortfolioRow[] = [
  {
    id: 'c1',
    name: 'СтройМонтаж-Север',
    inn: '7801234567',
    stage: 4,
    daysOnStage: 3,
    signal: 'failed',
    signalHint: 'Загрузка файла: 3 попытки, ошибка сервера',
    actions7d: 4,
    openTickets: 1,
    hasBlockingTicket: true,
    lastContact: '2026-12-14T11:20:00+03:00',
    onSubstitution: false,
  },
  {
    id: 'c2',
    name: 'ГеоПроект Урал',
    inn: '6670112908',
    stage: 3,
    daysOnStage: 2,
    signal: 'stuck',
    signalHint: 'Администратор вошёл, но рабочего действия нет 2 дня (порог 1 день)',
    actions7d: 1,
    openTickets: 0,
    hasBlockingTicket: false,
    lastContact: null,
    onSubstitution: false,
  },
  {
    id: 'c3',
    name: 'Монолит-Инвест',
    inn: '7714556120',
    stage: 5,
    daysOnStage: 4,
    signal: 'permission',
    signalHint: 'Запуск согласования: у пользователя выключено право',
    actions7d: 3,
    openTickets: 2,
    hasBlockingTicket: false,
    lastContact: '2026-12-11T15:00:00+03:00',
    onSubstitution: false,
  },
  {
    id: 'c4',
    name: 'Балтийская инженерная компания',
    inn: '3906780441',
    stage: 7,
    daysOnStage: 9,
    signal: 'ok',
    signalHint: 'Совместная работа 2 недели подряд',
    actions7d: 11,
    openTickets: 0,
    hasBlockingTicket: false,
    lastContact: '2026-12-03T10:00:00+03:00',
    onSubstitution: false,
  },
  {
    id: 'c5',
    name: 'ТеплоСетьСтрой',
    inn: '5406330017',
    stage: 2,
    daysOnStage: 1,
    signal: 'stuck',
    signalHint: 'Администратор не вошёл за сутки после Ready',
    actions7d: 0,
    openTickets: 0,
    hasBlockingTicket: false,
    lastContact: null,
    onSubstitution: true,
  },
  {
    id: 'c6',
    name: 'ПромФасад',
    inn: '7203445019',
    stage: 5,
    daysOnStage: 6,
    signal: 'ok',
    signalHint: 'Этап в пределах порога',
    actions7d: 2,
    openTickets: 1,
    hasBlockingTicket: true,
    lastContact: '2026-12-08T16:30:00+03:00',
    onSubstitution: false,
  },
  {
    id: 'c7',
    name: 'Новая Линия',
    inn: '7701998877',
    stage: null,
    daysOnStage: null,
    signal: null,
    signalHint: 'Нет дат этапов: заявка ещё не пришла из CRM',
    actions7d: 0,
    openTickets: 0,
    hasBlockingTicket: false,
    lastContact: null,
    onSubstitution: false,
  },
  {
    id: 'c8',
    name: 'Северный Терминал',
    inn: '7802000111',
    stage: 8,
    daysOnStage: 20,
    signal: 'ok',
    signalHint: 'Регулярная работа',
    actions7d: 24,
    openTickets: 0,
    hasBlockingTicket: false,
    lastContact: '2026-11-25T12:00:00+03:00',
    onSubstitution: false,
  },
];

type Owner = { id: string; fullName: string } | null;

/** Компания копии Core: строка портфеля и её аккаунт-менеджер (null — свободна). */
export interface StoredCompany extends PortfolioRow {
  owner: Owner;
}

const ANNA = { id: CURRENT_OPERATOR_ID, fullName: 'Оператор Анна' };
const BORIS = { id: 'op2', fullName: 'Оператор Борис' };

/** Компания без данных о работе — только из Core: этапа, сигнала и контактов ещё нет. */
function bare(id: string, name: string, inn: string, owner: Owner): StoredCompany {
  return {
    id, name, inn, owner, stage: null, daysOnStage: null, signal: null, signalHint: '',
    actions7d: 0, openTickets: 0, hasBlockingTicket: false, lastContact: null,
    onSubstitution: false,
  }; // prettier-ignore
}

/**
 * Одна копия Core на всю имитацию, как одна таблица на сервере (#220): портфель Анны c1–c8 и
 * компании для связи заявок — свободная с ИНН заявки №101, компания Бориса с ИНН заявки №102 и
 * свободная для ручного поиска.
 */
function seed(): StoredCompany[] {
  return [
    ...PORTFOLIO.map((row) => ({ ...row, owner: ANNA })),
    bare('f1', 'ООО «Северный мост»', '7707083893', null),
    bare('f2', 'ООО «Смирнов и партнёры»', '500100732259', BORIS),
    bare('f3', 'ООО «Ромашка»', '7736050003', null),
  ];
}

let store = seed();

/** Только для тестов: вернуть компании имитации в исходное состояние. */
export function resetCompanies(): void {
  store = seed();
}

/** Все компании Core, без учёта видимости: для связи заявок и сделок. */
export function allCompanies(): readonly StoredCompany[] {
  return store;
}

/** Закрепить компанию за аккаунт-менеджером — связь заявки (#115). */
export function assignOwner(id: string, owner: Owner): void {
  // Новые объекты, а не правка на месте: кэш RTK Query замораживает прежние ответы.
  store = store.map((one) => (one.id === id ? { ...one, owner } : one));
}

/**
 * Портфель текущего сотрудника: руководитель видит все компании, остальные — закреплённые за
 * «Анной», коммерческий специалист — ни одной (#285). Упрощение: инженер L3 видит то же, что L2,
 * без видимости по эскалациям.
 */
export function visibleCompanies(): PortfolioRow[] {
  const lead = operatorLevel() === 'lead';
  if (operatorLevel() === 'commercial') {
    return [];
  }
  return store
    .filter((one) => lead || one.owner?.id === CURRENT_OPERATOR_ID)
    .map((one) => {
      const row: PortfolioRow & { owner?: Owner } = { ...one };
      delete row.owner;
      return row;
    });
}

/** Краткая карточка компании обращения (#285): есть у всех ролей, даже без доступа к компании. */
export function companyCardOf(id: string): TicketCompanyCard {
  const found = store.find((one) => one.id === id);
  return {
    name: found?.name ?? '',
    inn: found?.inn ?? '',
    stage: found?.stage ?? null,
    operatorName: found?.owner?.fullName ?? null,
  };
}
