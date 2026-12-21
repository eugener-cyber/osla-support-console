// Сделки в имитации сервера: те же правила, что в support/api/deals.py (#193, ADR-0018).
// Компании и люди придуманные.
import {
  type DealItem,
  type DealOwner,
  type DealsQuery,
  type NewDeal,
  STAGES,
  validInn,
} from '../../../entities/deal/model';
import { ForbiddenError, ValidationError } from './errors';
import { moduleState } from './modules';
import { CURRENT_OPERATOR_ID, operatorLevel } from './session';

interface StoredDeal extends Omit<DealItem, 'phone' | 'email'> {
  contactName: string;
  contactPhone: string;
  contactEmail: string;
  source: string;
}

const OWNERS: DealOwner[] = [
  { id: 'sal1', fullName: 'Ветрова Ольга', active: true },
  { id: 'sal2', fullName: 'Мартынов Кирилл', active: true },
  { id: CURRENT_OPERATOR_ID, fullName: 'Оператор Анна', active: true },
];

function owner(id: string): DealOwner {
  return OWNERS.find((item) => item.id === id) ?? { id, fullName: 'Носов Дмитрий', active: false };
}

function seed(): StoredDeal[] {
  const base = {
    inn: '',
    amount: null,
    contactName: '',
    contactPhone: '',
    contactEmail: '',
    source: 'Форма сайта',
    closedAt: null,
    company: null,
  };
  return [
    {
      ...base,
      id: 'd1',
      number: 101,
      pipeline: 'workspace',
      stage: 'onboarding',
      title: 'СтройМонтаж-Север',
      inn: '7801234567',
      amount: '12499.00',
      contactName: 'Пётр Иванов',
      contactPhone: '+7 911 482-30-17',
      contactEmail: 'p.ivanov@stroymontazh.example',
      owner: owner('sal1'),
      createdAt: '2026-12-04T07:02:00Z',
      company: { id: 'c1', name: 'СтройМонтаж-Север' },
    },
    {
      ...base,
      id: 'd2',
      number: 102,
      pipeline: 'workspace',
      stage: 'new',
      title: 'ООО «Северный проект»',
      inn: '7804556781',
      contactName: 'Елена Громова',
      contactPhone: '+7 812 640-22-19',
      contactEmail: 'gromova@sevproekt.example',
      owner: owner('sal1'),
      createdAt: '2026-12-15T06:58:00Z',
    },
    {
      ...base,
      id: 'd3',
      number: 103,
      pipeline: 'workspace',
      stage: 'won',
      title: 'Балтийская инженерная',
      inn: '3906780441',
      amount: '37497.00',
      contactName: 'Ирина Павлова',
      contactPhone: '+7 401 255-90-31',
      contactEmail: 'pavlova@bik.example',
      owner: owner('sal2'),
      createdAt: '2026-11-02T07:00:00Z',
      closedAt: '2026-12-01T09:40:00Z',
    },
    {
      ...base,
      id: 'd4',
      number: 104,
      pipeline: 'workspace',
      stage: 'qualification',
      title: 'ЛесСтрой-Комплект',
      inn: '1001223344',
      amount: '12499.00',
      contactName: 'Олег Карпов',
      contactPhone: '+7 814 270-33-08',
      owner: owner('gone'),
      createdAt: '2026-12-12T11:10:00Z',
    },
    {
      ...base,
      id: 'd5',
      number: 105,
      pipeline: 'sales',
      stage: 'demo',
      title: 'ДСК «Восток»',
      inn: '2536009871',
      amount: '1200000.00',
      contactName: 'Андрей Ким',
      contactEmail: 'kim@dsk-vostok.example',
      owner: owner('sal2'),
      source: 'Отраслевая выставка',
      createdAt: '2026-11-28T07:00:00Z',
    },
  ] satisfies StoredDeal[];
}

let deals = seed();

/** Только для тестов: вернуть сделки имитации в исходное состояние. */
export function resetDeals(): void {
  deals = seed();
}

/** Как IsSalesStaff: модуль выключен — 404 (null), чужая роль — 403. */
function me(): DealOwner | null {
  if (moduleState().crm !== true) {
    return null;
  }
  const level = operatorLevel();
  if (level === 'sales') {
    return owner('sal1');
  }
  if (level === 'lead') {
    return owner(CURRENT_OPERATOR_ID);
  }
  throw new ForbiddenError('Сделки ведут менеджеры продаж и руководитель');
}

function maskPhone(phone: string): string {
  const digits = phone.replace(/\D/g, '');
  if (phone === '') {
    return '';
  }
  return digits.length < 2 ? '***' : `*** **-${digits.slice(-2)}`;
}

function maskEmail(email: string): string {
  const [name = '', domain = ''] = email.split('@');
  if (email === '') {
    return '';
  }
  return name !== '' && domain !== '' ? `${name.slice(0, 1)}***@${domain}` : '***';
}

function phoneDigits(value: string): string {
  const digits = value.replace(/\D/g, '');
  return digits.length === 11 && digits.startsWith('8') ? `7${digits.slice(1)}` : digits;
}

function item(deal: StoredDeal): DealItem {
  return {
    id: deal.id,
    number: deal.number,
    pipeline: deal.pipeline,
    stage: deal.stage,
    title: deal.title,
    inn: deal.inn,
    amount: deal.amount,
    phone: maskPhone(deal.contactPhone),
    email: maskEmail(deal.contactEmail),
    owner: deal.owner,
    closedAt: deal.closedAt,
    createdAt: deal.createdAt,
    company: deal.company,
  };
}

/** Почта и телефон — только точно; название и ИНН — по подстроке, как на сервере. */
function matches(deal: StoredDeal, query: string): boolean {
  if (query.includes('@')) {
    return deal.contactEmail.toLowerCase() === query.toLowerCase();
  }
  const digits = phoneDigits(query);
  if (digits.length >= 10) {
    return phoneDigits(deal.contactPhone) === digits;
  }
  return deal.title.toLowerCase().includes(query.toLowerCase()) || deal.inn.includes(query);
}

export function getDeals(query: DealsQuery): DealItem[] | null {
  const current = me();
  if (current === null) {
    return null;
  }
  const text = (query.query ?? '').trim();
  return deals
    .filter((deal) => query.pipeline === undefined || deal.pipeline === query.pipeline)
    .filter((deal) => query.mine !== true || deal.owner.id === current.id)
    .filter((deal) => query.ownerless !== true || (!deal.owner.active && deal.closedAt === null))
    .filter((deal) => text === '' || matches(deal, text))
    .sort((a, b) => b.createdAt.localeCompare(a.createdAt))
    .map(item);
}

export function getDealOwners(): Omit<DealOwner, 'active'>[] | null {
  if (me() === null) {
    return null;
  }
  return OWNERS.map(({ id, fullName }) => ({ id, fullName }));
}

export function createDeal(draft: NewDeal): DealItem | null {
  const current = me();
  if (current === null) {
    return null;
  }
  if (draft.title.trim() === '') {
    throw new ValidationError('Нужно название сделки');
  }
  if (draft.inn !== '' && !validInn(draft.inn)) {
    throw new ValidationError('ИНН — 10 или 12 цифр');
  }
  const ownerId = draft.ownerId ?? current.id;
  if (operatorLevel() !== 'lead' && ownerId !== current.id) {
    throw new ForbiddenError('Поручить чужую сделку другому может руководитель');
  }
  const deal: StoredDeal = {
    id: `d${String(deals.length + 1)}`,
    number: 101 + deals.length,
    pipeline: draft.pipeline,
    stage: STAGES[draft.pipeline][0]?.[0] ?? 'new',
    title: draft.title.trim(),
    inn: draft.inn,
    amount: draft.amount === '' ? null : Number(draft.amount).toFixed(2),
    contactName: draft.contactName.trim(),
    contactPhone: draft.contactPhone.trim(),
    contactEmail: draft.contactEmail.trim(),
    source: draft.source.trim(),
    owner: owner(ownerId),
    closedAt: null,
    createdAt: new Date().toISOString(),
    company: null,
  };
  deals = [deal, ...deals];
  return item(deal);
}
