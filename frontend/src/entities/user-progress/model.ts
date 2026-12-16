// Значения совпадают с бэкендом: support.services.user_progress.Reason.
export const REASONS = ['no_permission', 'attempt_failed', 'waiting', 'searched', 'gone'] as const;
export type Reason = (typeof REASONS)[number];

export const REASON_LABELS: Record<Reason, string> = {
  no_permission: 'Нет прав',
  attempt_failed: 'Попытка не удалась',
  waiting: 'Ждёт другого участника',
  searched: 'Искал и не нашёл',
  gone: 'Не вернулся',
};

// Коды сценариев совпадают с бэкендом: support.services.events.Scenario.
export type ScenarioCode = 'employee_onboarding' | 'disk' | 'cde' | 'tasks' | 'messenger';

/** Шаг сценария, как его называют события scenario_step: по нему сервер сверяет действия. */
export interface StepRef {
  scenario: ScenarioCode;
  step: string;
}

export interface UserProgress {
  /** Код незавершённого шага; подписи ниже — для людей. */
  ref: StepRef;
  scenario: string;
  step: string;
  lastCompletedStep: string | null;
  reason: Reason | null;
  /** Что именно произошло — формирует сервер по событиям. */
  detail: string;
  /** Подпись ссылки на события, по которым определена причина. */
  eventsLabel: string;
}
