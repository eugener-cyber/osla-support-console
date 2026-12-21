// Модули в имитации сервера: те же правила, что в support/modules.py (#193).
import type { ConsoleModule, ModuleState } from '../../../entities/modules/model';
import { ForbiddenError } from './errors';
import { operatorLevel } from './session';

function seed(): ConsoleModule[] {
  return [{ key: 'crm', name: 'Продажи (CRM)', enabled: false, changedAt: null, changedBy: null }];
}

let modules = seed();

/** Только для тестов: вернуть модули имитации в исходное состояние. */
export function resetModules(): void {
  modules = seed();
}

/** Как IsAdmin на сервере. */
function onlyAdmin(): void {
  if (operatorLevel() !== 'admin') {
    throw new ForbiddenError('Модули включает администратор консоли');
  }
}

/** Состояние модулей для `/me`. */
export function moduleState(): ModuleState {
  return Object.fromEntries(modules.map((item) => [item.key, item.enabled]));
}

export function getModules(): ConsoleModule[] {
  onlyAdmin();
  return modules;
}

/** `null` — нет такого модуля: consoleApi отвечает 404, как сервер. */
export function toggleModule({
  key,
  enabled,
}: {
  // Строкой, как в адресе: сервер отвечает 404 на незнакомый ключ.
  key: string;
  enabled: boolean;
}): ConsoleModule | null {
  onlyAdmin();
  const found = modules.find((item) => item.key === key);
  if (found === undefined) {
    return null;
  }
  if (found.enabled === enabled) {
    return found;
  }
  const next: ConsoleModule = {
    ...found,
    enabled,
    changedAt: new Date().toISOString(),
    changedBy: { id: 'adm1', fullName: 'Администратор Ольга' },
  };
  modules = modules.map((item) => (item === found ? next : item));
  return next;
}
