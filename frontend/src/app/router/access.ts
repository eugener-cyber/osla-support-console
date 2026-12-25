import type { ModuleKey, ModuleState } from '../../entities/modules/model';
import type { Me } from '../api/consoleApi';

export type Role = Me['role'];

/**
 * Разделы консоли и роли, которым они доступны. Один источник для меню, проверки маршрута и
 * перехода с корня. Права всё равно проверяет сервер: здесь только не ведём туда, где будет отказ.
 *
 * - Портфель и обращения: администратор и аудитор не видят данных компаний (ADR-0002).
 *   Коммерческий специалист видит только свои незакрытые обращения, компаний — нет (#285, ADR-0025).
 * - Проблемы продукта: аккаунт-менеджеры, инженеры и руководитель (#226, ADR-0020).
 * - Инциденты SEV: те же роли (#249, ADR-0021); объявляют и закрывают руководитель и инженер.
 * - Заявки: руководитель и аккаунт-менеджеры (ADR-0015, `IsApplicationStaff`).
 * - Дашборд: руководитель и аккаунт-менеджеры (ADR-0013, `IsDashboardViewer`).
 * - База знаний: все роли, только чтение (ADR-0017).
 * - Продажи (CRM): руководитель и менеджер продаж, только если администратор включил модуль
 *   (#193, ADR-0018). Менеджер продаж данных клиентов не видит: у него ещё только база знаний.
 * - Макросы: те, кто отвечает на обращения, и руководитель (#331, ADR-0026).
 * - Администрирование: сотрудники и роли, закрепление и замещения, журнал (#21). Какие вкладки
 *   внутри видит каждая роль, решит #21; страница пока заглушка.
 */
export const SECTIONS = [
  {
    key: 'portfolio',
    to: '/portfolio',
    label: 'Портфель',
    roles: ['operator', 'engineer', 'lead'],
  },
  {
    key: 'tickets',
    to: '/tickets',
    label: 'Обращения',
    roles: ['operator', 'engineer', 'lead', 'commercial'],
  },
  { key: 'problems', to: '/problems', label: 'Проблемы', roles: ['operator', 'engineer', 'lead'] },
  {
    key: 'incidents',
    to: '/incidents',
    label: 'Инциденты',
    roles: ['operator', 'engineer', 'lead'],
  },
  {
    key: 'macros',
    to: '/macros',
    label: 'Макросы',
    roles: ['operator', 'engineer', 'lead', 'commercial'],
  },
  { key: 'applications', to: '/applications', label: 'Заявки', roles: ['operator', 'lead'] },
  { key: 'dashboard', to: '/dashboard', label: 'Дашборд', roles: ['operator', 'lead'] },
  { key: 'sales', to: '/sales', label: 'Продажи', roles: ['lead', 'sales'], module: 'crm' },
  { key: 'admin', to: '/admin', label: 'Администрирование', roles: ['admin', 'lead', 'auditor'] },
  // Последним: стартовым разделом ни для кого не становится (#188, ADR-0017).
  {
    key: 'kb',
    to: '/kb',
    label: 'База знаний',
    roles: ['operator', 'engineer', 'lead', 'admin', 'auditor', 'sales', 'commercial'],
  },
] as const satisfies readonly {
  key: string;
  to: string;
  label: string;
  roles: readonly Role[];
  module?: ModuleKey;
}[];

export type SectionKey = (typeof SECTIONS)[number]['key'];

export const ROLE_LABELS: Record<Role, string> = {
  operator: 'аккаунт-менеджер',
  engineer: 'инженер',
  lead: 'руководитель',
  admin: 'администратор',
  auditor: 'аудитор',
  sales: 'менеджер продаж',
  commercial: 'коммерческий специалист',
};

/** Название роли; незнакомую серверу консоли роль показываем как есть, а не «undefined». */
export function roleLabel(role: string): string {
  // Только свои ключи: «constructor» и подобные не должны находить свойства Object.
  return Object.hasOwn(ROLE_LABELS, role) ? ROLE_LABELS[role as Role] : role;
}

/** Раздел модуля доступен, только пока модуль включён; без модуля — всегда. */
function moduleOn(section: (typeof SECTIONS)[number], modules: ModuleState): boolean {
  return !('module' in section) || modules[section.module] === true;
}

export function sectionsFor(role: Role, modules: ModuleState = {}) {
  return SECTIONS.filter(
    (section) => (section.roles as readonly Role[]).includes(role) && moduleOn(section, modules),
  );
}

/**
 * Стартовый раздел роли, если это не первый раздел меню. Инженер (L3) работает с обращениями
 * эскалаций, поэтому после входа сразу попадает в «Обращения» (решение Архитектора 18.12.2026).
 * Менеджер продаж — в «Продажи»; пока модуль выключен, раздела нет, и он попадает в базу знаний
 * (ADR-0018).
 */
export const HOME: Partial<Record<Role, SectionKey>> = { engineer: 'tickets', sales: 'sales' };

/** Куда вести с корня: стартовый раздел роли, если он ей доступен, иначе первый доступный. */
export function homeFor(role: Role, modules: ModuleState = {}) {
  const allowed = sectionsFor(role, modules);
  return allowed.find((item) => item.key === HOME[role]) ?? allowed[0];
}

export type Section = (typeof SECTIONS)[number];

const BY_KEY = Object.fromEntries(SECTIONS.map((item) => [item.key, item])) as Record<
  SectionKey,
  Section
>;

export function section(key: SectionKey): Section {
  return BY_KEY[key];
}

/** Инцидентами управляют руководитель и инженер L3 (#249, решение владельца 23.12.2026). */
export function managesIncidents(role: Role | undefined): boolean {
  return role === 'lead' || role === 'engineer';
}

/** Роли, которым открыты карточки компаний; коммерческому специалисту — только краткая (#285). */
export function seesCompanies(role: Role | undefined): boolean {
  return role !== undefined && (section('portfolio').roles as readonly Role[]).includes(role);
}

/** Групповые действия с обращениями — как `IsTicketStaff` на сервере (#267, #285). */
export function managesTicketsInBulk(role: Role | undefined): boolean {
  return role === 'operator' || role === 'engineer' || role === 'lead';
}
