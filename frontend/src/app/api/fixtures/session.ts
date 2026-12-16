// Уровень оператора в имитации сервера. Настоящий сервер берёт его из сессии (#10, #21).
export type OperatorLevel = 'L2' | 'L3';

let level: OperatorLevel = 'L2';

export function operatorLevel(): OperatorLevel {
  return level;
}

/** Только для тестов и ручной проверки в режиме разработки. */
export function setOperatorLevel(next: OperatorLevel): void {
  level = next;
}
