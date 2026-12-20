/** Рабочие часы службы (GET/PUT /api/v1/work-hours/, #139, ADR-0009). */
export interface WorkHours {
  /** ЧЧ:ММ по поясу службы. */
  dayStart: string;
  dayEnd: string;
  timezone: string;
  /** environment — часы из настроек сервера, их ещё не меняли в консоли. */
  source: 'environment' | 'console';
  changedAt: string | null;
  changedBy: { id: string; fullName: string } | null;
}

export interface WorkHoursChange {
  dayStart: string;
  dayEnd: string;
}
