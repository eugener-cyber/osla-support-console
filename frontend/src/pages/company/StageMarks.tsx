import { type SyntheticEvent, useState } from 'react';

import { useGetMeQuery, useMarkStageMutation } from '../../app/api/consoleApi';
import { type CompanyCard, MANUAL_STAGES, STAGES } from '../../entities/company/model';
import { TIME_ZONE, date } from '../../shared/lib/format';
import styles from './CompanyPage.module.scss';

type Stage = (typeof MANUAL_STAGES)[number];

const moscowDay = new Intl.DateTimeFormat('en-CA', { timeZone: TIME_ZONE });

/** Сегодня по Москве в виде YYYY-MM-DD — как значение поля даты. */
export function todayInMoscow(now: Date = new Date()): string {
  return moscowDay.format(now);
}

/**
 * Момент для дня из поля ввода. Прошлый день — полдень по Москве, чтобы день не сдвигался
 * из-за часового пояса. Сегодня — текущий момент: полдень мог ещё не наступить, а дату из
 * будущего сервер отклоняет (ревью #88).
 */
export function reachedAtFor(day: string, now: Date = new Date()): string {
  return day === todayInMoscow(now) ? now.toISOString() : `${day}T12:00:00+03:00`;
}

function StageMark({ card, stage }: { card: CompanyCard; stage: Stage }) {
  const [day, setDay] = useState('');
  const [markStage, { isLoading, error }] = useMarkStageMutation();
  const reachedAt = card.stageDates[stage - 1] ?? null;
  const title = STAGES[stage - 1];

  async function submit(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    const result = await markStage({ companyId: card.id, stage, reachedAt: reachedAtFor(day) });
    if (!('error' in result)) {
      setDay('');
    }
  }

  return (
    <form onSubmit={(event) => void submit(event)} className={styles.form}>
      <label>
        {title}: {reachedAt ? date.format(new Date(reachedAt)) : 'не отмечено'}
        <input
          type="date"
          value={day}
          max={todayInMoscow()}
          required
          onChange={(event) => {
            setDay(event.target.value);
          }}
        />
      </label>
      <button type="submit" disabled={isLoading || day === ''}>
        Отметить
      </button>
      {reachedAt && (
        <button
          type="button"
          disabled={isLoading}
          onClick={() => void markStage({ companyId: card.id, stage, reachedAt: null })}
        >
          Снять отметку
        </button>
      )}
      {error && (
        <p role="alert">
          {'status' in error && error.status === 400
            ? 'Не удалось сохранить: дата не может быть в будущем.'
            : 'Не удалось сохранить отметку. Попробуйте ещё раз.'}
        </p>
      )}
    </form>
  );
}

/**
 * Ручные отметки этапов 1–2: данных о заявке и проверке в ASU нет. Ставят руководитель и
 * аккаунт-менеджер компании (ADR-0015); чья компания — проверяет сервер. Инженер не отмечает.
 */
export function StageMarks({ card }: { card: CompanyCard }) {
  const { data: me } = useGetMeQuery(undefined);
  if (me?.role !== 'lead' && me?.role !== 'operator') {
    return null;
  }
  return (
    <section aria-labelledby="stage-marks">
      <h2 id="stage-marks">Ручные отметки этапов</h2>
      {MANUAL_STAGES.map((stage) => (
        <StageMark key={stage} card={card} stage={stage} />
      ))}
    </section>
  );
}
