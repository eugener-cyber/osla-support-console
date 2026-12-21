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

/** Часы службы и идёт ли сейчас рабочее время (GET /api/v1/work-hours/now/, #180). */
export interface WorkHoursNow {
  dayStart: string;
  dayEnd: string;
  timezone: string;
  /** null — производственного календаря на сегодня нет. */
  workingNow: boolean | null;
}

/** Короткое имя пояса для строки в шапке; незнакомый пояс — как есть. */
export function zoneLabel(zone: string): string {
  return zone === 'Europe/Moscow' ? 'МСК' : zone;
}
