// Роль сотрудника в имитации сервера. Настоящий сервер берёт её из сессии (#10, #21).
export type OperatorLevel = 'L2' | 'L3' | 'lead' | 'admin' | 'auditor' | 'sales' | 'commercial';

/** Сотрудник, от имени которого работает имитация: оператор «Анна» (op1). */
export const CURRENT_OPERATOR_ID = 'op1';

let level: OperatorLevel = 'L2';

export function operatorLevel(): OperatorLevel {
  return level;
}

/** Только для тестов и ручной проверки в режиме разработки. */
export function setOperatorLevel(next: OperatorLevel): void {
  level = next;
}
