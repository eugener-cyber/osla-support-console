// Рабочие часы в имитации сервера: те же правила, что в support/work_hours.py (#139).
import type { WorkHours, WorkHoursChange, WorkHoursNow } from '../../../entities/workHours/model';
import { ForbiddenError, ValidationError } from './errors';
import { operatorLevel } from './session';

function seed(): WorkHours {
  return {
    dayStart: '10:00',
    dayEnd: '19:00',
    timezone: 'Europe/Moscow',
    source: 'environment',
    changedAt: null,
    changedBy: null,
  };
}

let hours = seed();

/** Только для тестов: вернуть часы имитации в исходное состояние. */
export function resetWorkHours(): void {
  hours = seed();
}

/** Как CanChangeWorkHours на сервере. */
function onlyLeadOrAdmin(): void {
  const level = operatorLevel();
  if (level !== 'lead' && level !== 'admin') {
    throw new ForbiddenError('Рабочие часы службы меняют руководитель и администратор');
  }
}

function minutes(value: string): number {
  const match = /^(\d{2}):(\d{2})$/.exec(value);
  if (match === null) {
    throw new ValidationError('Время в формате ЧЧ:ММ');
  }
  return Number(match[1]) * 60 + Number(match[2]);
}

export function getWorkHours(): WorkHours {
  onlyLeadOrAdmin();
  return hours;
}

export function changeWorkHours(change: WorkHoursChange): WorkHours {
  onlyLeadOrAdmin();
  const [start, end] = [minutes(change.dayStart), minutes(change.dayEnd)];
  if (start % 15 !== 0 || end % 15 !== 0) {
    throw new ValidationError('Время задаётся с шагом 15 минут');
  }
  if (end <= start) {
    throw new ValidationError('Конец рабочего дня должен быть позже начала');
  }
  if (change.dayStart !== hours.dayStart || change.dayEnd !== hours.dayEnd) {
    hours = {
      ...hours,
      ...change,
      source: 'console',
      changedAt: new Date().toISOString(),
      changedBy: { id: 'op1', fullName: 'Анна Смирнова' },
    };
  }
  return hours;
}

/** Часы сейчас — любому сотруднику; рабочее ли время, имитация не считает (рабочее). */
export function getWorkHoursNow(): WorkHoursNow {
  return {
    dayStart: hours.dayStart,
    dayEnd: hours.dayEnd,
    timezone: hours.timezone,
    workingNow: true,
  };
}
