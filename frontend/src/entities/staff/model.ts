import type { Role } from '../../app/router/access';

/** Сотрудник консоли в разделе администрирования (GET /api/v1/staff/, ADR-0002). */
export interface StaffMember {
  id: string;
  fullName: string;
  yandexLogin: string;
  role: Role;
  /** Вход уже привязан к аккаунту Яндекса: после этого логин не меняется. */
  bound: boolean;
  isBlocked: boolean;
  blockedAt: string | null;
}

export interface NewStaff {
  fullName: string;
  yandexLogin: string;
  role: Role;
}

export interface StaffUpdate {
  id: string;
  fullName?: string;
  yandexLogin?: string;
  role?: Role;
}

export const STAFF_ROLES: readonly Role[] = [
  'operator',
  'engineer',
  'lead',
  'admin',
  'auditor',
  'sales',
  'commercial',
];

/** Логин — полный адрес: имя, одна «@», домен, без пробелов. Окончательно проверяет сервер. */
export function validLogin(value: string): boolean {
  return /^[^\s@]+@[^\s@]+$/.test(value.trim());
}
