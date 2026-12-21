import { type SyntheticEvent, useState } from 'react';

import { useChangeWorkHoursMutation, useGetWorkHoursQuery } from '../../app/api/consoleApi';
import type { WorkHours } from '../../entities/workHours/model';
import { failure, SERVER_DOWN } from '../../shared/lib/failure';
import { dateTime } from '../../shared/lib/format';
import panel from '../ticket/TicketPage.module.scss';

function Source({ hours }: { hours: WorkHours }) {
  if (hours.changedAt === null || hours.changedBy === null) {
    return <p className={panel.sub}>Часы из настроек сервера, в консоли их ещё не меняли.</p>;
  }
  return (
    <p className={panel.sub}>
      Изменил {hours.changedBy.fullName}, {dateTime.format(new Date(hours.changedAt))}.
    </p>
  );
}

function HoursForm({
  hours,
  onSaved,
  onEdit,
}: {
  hours: WorkHours;
  onSaved: () => void;
  onEdit: () => void;
}) {
  const [start, setStart] = useState(hours.dayStart);
  const [end, setEnd] = useState(hours.dayEnd);
  const [change, { isLoading, error, reset }] = useChangeWorkHoursMutation();
  const unchanged = start === hours.dayStart && end === hours.dayEnd;

  function submit(event: SyntheticEvent) {
    event.preventDefault();
    void change({ dayStart: start, dayEnd: end })
      .unwrap()
      .then(onSaved, () => undefined);
  }

  return (
    <form className={panel.panel} aria-label="Изменить рабочие часы" onSubmit={submit}>
      <label>
        С{' '}
        <input
          type="time"
          step={900}
          value={start}
          onChange={(e) => {
            reset();
            onEdit();
            setStart(e.target.value);
          }}
        />
      </label>{' '}
      <label>
        До{' '}
        <input
          type="time"
          step={900}
          value={end}
          onChange={(e) => {
            reset();
            onEdit();
            setEnd(e.target.value);
          }}
        />
      </label>{' '}
      <button type="submit" className="primary" disabled={isLoading || unchanged}>
        Сохранить
      </button>
      <p className={panel.sub}>
        Новые часы применяются к обращениям и заявкам, поступившим после сохранения. Сроки уже
        поступивших не меняются.
      </p>
      {error && <p role="alert">{failure(error, `Не удалось сохранить часы: ${SERVER_DOWN}`)}</p>}
    </form>
  );
}

/**
 * Рабочие часы службы (#139): руководитель и администратор. По ним считаются сроки новых
 * обращений и заявок и метрики; история изменений и журнал — на сервере (ADR-0009).
 */
export function WorkHoursSection() {
  const { data, isError, error } = useGetWorkHoursQuery(undefined);
  // Подтверждение живёт в разделе: форма после сохранения пересоздаётся по новым часам (#159).
  const [saved, setSaved] = useState(false);

  return (
    <section aria-label="Рабочие часы службы">
      <h2>Рабочие часы службы</h2>
      {isError && <p role="alert">{failure(error, `Не удалось загрузить часы: ${SERVER_DOWN}`)}</p>}
      {data && (
        <>
          <p>
            Сейчас: {data.dayStart}–{data.dayEnd} ({data.timezone}), по рабочим дням
            производственного календаря.
          </p>
          <Source hours={data} />
          <HoursForm
            key={`${data.dayStart}-${data.dayEnd}`}
            hours={data}
            onSaved={() => {
              setSaved(true);
            }}
            onEdit={() => {
              setSaved(false);
            }}
          />
          {saved && <p role="status">Сохранено.</p>}
        </>
      )}
    </section>
  );
}
