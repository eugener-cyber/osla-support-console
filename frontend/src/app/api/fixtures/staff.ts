// Сотрудники в имитации сервера: те же правила, что в support/staff_admin.py (ADR-0002, #124).
import type { NewStaff, StaffMember, StaffUpdate } from '../../../entities/staff/model';
import { validLogin } from '../../../entities/staff/model';
import { ForbiddenError, ValidationError } from './errors';
import { operatorLevel } from './session';

/** Администратор, от имени которого работает имитация в роли admin. */
export const CURRENT_ADMIN_ID = 'adm1';

interface Row extends StaffMember {
  /** У сотрудника есть клиенты (закрепления, замещения, эскалации, заявки) — роль не меняется. */
  clients: number;
}

function seed(): Row[] {
  return [
    {
      id: CURRENT_ADMIN_ID, fullName: 'Администратор Ольга', yandexLogin: 'olga@osla.ru',
      role: 'admin', bound: true, isBlocked: false, blockedAt: null, clients: 0,
    },
    {
      id: 'op1', fullName: 'Оператор Анна', yandexLogin: 'anna@osla.ru', role: 'operator',
      bound: true, isBlocked: false, blockedAt: null, clients: 3,
    },
    {
      id: 'st3', fullName: 'Инженер Пётр', yandexLogin: 'petr@osla.ru', role: 'engineer',
      bound: false, isBlocked: false, blockedAt: null, clients: 0,
    },
    {
      id: 'st4', fullName: 'Бывший Иван', yandexLogin: 'ivan@osla.ru', role: 'operator',
      bound: true, isBlocked: true, blockedAt: '2026-12-10T09:00:00Z', clients: 0,
    },
  ]; // prettier-ignore
}

let rows = seed();
let next = 5;

/** Только для тестов: вернуть сотрудников имитации в исходное состояние. */
export function resetStaff(): void {
  rows = seed();
  next = 5;
}

function view(row: Row): StaffMember {
  return {
    id: row.id,
    fullName: row.fullName,
    yandexLogin: row.yandexLogin,
    role: row.role,
    bound: row.bound,
    isBlocked: row.isBlocked,
    blockedAt: row.blockedAt,
  };
}

function ordered(): StaffMember[] {
  return [...rows]
    .sort(
      (a, b) =>
        Number(a.isBlocked) - Number(b.isBlocked) || a.fullName.localeCompare(b.fullName, 'ru'),
    )
    .map(view);
}

function name(login: string): string {
  return login.split('@', 1)[0] ?? login;
}

function checkedLogin(value: string, exclude?: string): string {
  const login = value.trim().toLowerCase();
  if (!validLogin(login)) {
    throw new ValidationError('Логин — адрес в домене организации: имя@домен');
  }
  if (rows.some((row) => row.id !== exclude && name(row.yandexLogin) === name(login))) {
    throw new ValidationError('Сотрудник с таким логином уже есть');
  }
  return login;
}

function checkedName(value: string): string {
  const fullName = value.trim();
  if (fullName === '') {
    throw new ValidationError('Укажите ФИО');
  }
  return fullName;
}

/** Как IsAdmin на сервере: сотрудниками управляет только администратор. */
function onlyAdmin(): void {
  if (operatorLevel() !== 'admin') {
    throw new ForbiddenError('Сотрудниками управляет администратор консоли');
  }
}

export function getStaff(): StaffMember[] {
  onlyAdmin();
  return ordered();
}

export function createStaff(data: NewStaff): StaffMember {
  onlyAdmin();
  const row: Row = {
    id: `st${String(next++)}`,
    fullName: checkedName(data.fullName),
    yandexLogin: checkedLogin(data.yandexLogin),
    role: data.role,
    bound: false,
    isBlocked: false,
    blockedAt: null,
    clients: 0,
  };
  rows.push(row);
  return view(row);
}

export function updateStaff({ id, fullName, yandexLogin, role }: StaffUpdate): StaffMember | null {
  onlyAdmin();
  const row = rows.find((item) => item.id === id);
  if (row === undefined) {
    return null;
  }
  const changed = { ...row };
  if (fullName !== undefined) {
    changed.fullName = checkedName(fullName);
  }
  if (yandexLogin !== undefined) {
    const login = checkedLogin(yandexLogin, id);
    if (login !== row.yandexLogin && row.bound) {
      throw new ValidationError(
        'Логин меняется только до первого входа: дальше сотрудник узнаётся по аккаунту Яндекса',
      );
    }
    changed.yandexLogin = login;
  }
  if (role !== undefined && role !== row.role) {
    if (id === CURRENT_ADMIN_ID) {
      throw new ValidationError('Свою роль сменить нельзя');
    }
    if (row.clients > 0) {
      throw new ValidationError(
        `Сначала руководитель передаёт клиентов сотрудника: закрепления компаний: ${String(row.clients)}`,
      );
    }
    changed.role = role;
  }
  Object.assign(row, changed);
  return view(row);
}

export function setStaffBlocked(id: string, blocked: boolean): StaffMember | null {
  onlyAdmin();
  const row = rows.find((item) => item.id === id);
  if (row === undefined) {
    return null;
  }
  if (row.isBlocked === blocked) {
    return view(row);
  }
  if (blocked && id === CURRENT_ADMIN_ID) {
    throw new ValidationError('Себя заблокировать нельзя');
  }
  row.isBlocked = blocked;
  row.blockedAt = blocked ? '2026-12-20T10:00:00Z' : null;
  return view(row);
}
