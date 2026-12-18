/** Ошибка проверки в имитации сервера: consoleApi отвечает на неё 400, как настоящий API. */
export class ValidationError extends Error {}

/** Отказ в правах в имитации сервера: consoleApi отвечает на него 403, как настоящий API. */
export class ForbiddenError extends Error {}
