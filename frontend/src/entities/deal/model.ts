/**
 * Сделки раздела «Продажи (CRM)» (#193, ADR-0018). Воронки, стадии и причины отказа — как в
 * support/services/deals.py; сервер проверяет переходы сам, здесь только подписи.
 */
export const PIPELINES = ['workspace', 'sales'] as const;
export type Pipeline = (typeof PIPELINES)[number];

export const PIPELINE_LABELS: Record<Pipeline, string> = {
  workspace: 'Workspace',
  sales: 'Управляемые продажи',
};

export const STAGES: Record<Pipeline, readonly (readonly [string, string])[]> = {
  workspace: [
    ['new', 'Новая заявка'],
    ['qualification', 'Квалификация'],
    ['verification', 'Проверка компании (ИНН)'],
    ['onboarding', 'Подключение'],
    ['activated', 'Активирована'],
    ['purchase', 'Выбор тарифа / счёт'],
    ['won', 'Оплачено'],
    ['lost', 'Отказ'],
  ],
  sales: [
    ['new', 'Новая возможность'],
    ['qualification', 'Квалификация'],
    ['demo', 'Демо / пилот'],
    ['proposal', 'КП / расчёт'],
    ['approval', 'Согласование'],
    ['contract', 'Договор и счёт'],
    ['won', 'Договор подписан'],
    ['lost', 'Отказ'],
  ],
};

export const FINAL_STAGES: readonly string[] = ['won', 'lost'];

export function stageLabel(pipeline: Pipeline, stage: string): string {
  return STAGES[pipeline].find(([key]) => key === stage)?.[1] ?? stage;
}

export function isPipeline(value: string): value is Pipeline {
  return PIPELINES.some((item) => item === value);
}

export interface DealOwner {
  id: string;
  fullName: string;
  /** false — ответственный заблокирован или сменил роль: сделку передаёт руководитель. */
  active: boolean;
}

/** Строка списка: телефон и почта — маской, полностью — только в карточке по запросу. */
export interface DealItem {
  id: string;
  number: number;
  pipeline: Pipeline;
  stage: string;
  title: string;
  inn: string;
  /** Сумма строкой с копейками («12499.00»), null — не указана. */
  amount: string | null;
  phone: string;
  email: string;
  owner: DealOwner;
  closedAt: string | null;
  createdAt: string;
  company: { id: string; name: string } | null;
}

export interface DealsQuery {
  pipeline?: Pipeline;
  mine?: boolean;
  ownerless?: boolean;
  query?: string;
}

export interface NewDeal {
  pipeline: Pipeline;
  title: string;
  inn: string;
  contactName: string;
  contactPhone: string;
  contactEmail: string;
  amount: string;
  source: string;
  ownerId?: string;
}

export function validInn(value: string): boolean {
  return /^(\d{10}|\d{12})$/.test(value);
}

/** «12 499 ₽» — без копеек, если их нет; «сумма не указана» для null. */
export function formatAmount(amount: string | null): string {
  if (amount === null) {
    return 'сумма не указана';
  }
  const value = Number(amount);
  return `${value.toLocaleString('ru-RU', { maximumFractionDigits: 2 })} ₽`;
}
