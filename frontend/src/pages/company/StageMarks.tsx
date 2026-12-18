import { type SyntheticEvent, useState } from 'react';

import { useGetMeQuery, useMarkStageMutation } from '../../app/api/consoleApi';
import { type CompanyCard, MANUAL_STAGES, STAGES } from '../../entities/company/model';
import { date } from '../../shared/lib/format';
import styles from './CompanyPage.module.scss';

type Stage = (typeof MANUAL_STAGES)[number];

/** Дата из поля ввода — полдень по Москве, чтобы день не сдвигался из-за часового пояса. */
function moscowNoon(day: string): string {
  return `${day}T12:00:00+03:00`;
}

function StageMark({ card, stage }: { card: CompanyCard; stage: Stage }) {
  const [day, setDay] = useState('');
  const [markStage, { isLoading, isError }] = useMarkStageMutation();
  const reachedAt = card.stageDates[stage - 1] ?? null;
  const title = STAGES[stage - 1];

  async function submit(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    const result = await markStage({ companyId: card.id, stage, reachedAt: moscowNoon(day) });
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
      {isError && <p role="alert">Не удалось сохранить: дата не может быть в будущем.</p>}
    </form>
  );
}

/** Отметки этапов 1–2: данных о заявке и проверке в ASU нет, их ставит руководитель. */
export function StageMarks({ card }: { card: CompanyCard }) {
  const { data: me } = useGetMeQuery(undefined);
  if (me?.role !== 'lead') {
    return null;
  }
  return (
    <section aria-labelledby="stage-marks">
      <h2 id="stage-marks">Отметки руководителя</h2>
      {MANUAL_STAGES.map((stage) => (
        <StageMark key={stage} card={card} stage={stage} />
      ))}
    </section>
  );
}
