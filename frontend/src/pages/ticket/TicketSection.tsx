import { useState } from 'react';

import { useGetSectionsQuery, useSetTicketSectionMutation } from '../../app/api/consoleApi';
import { eventValue, mergeEventText, type Ticket } from '../../entities/ticket/model';
import { failure } from '../../shared/lib/failure';
import { dateTime } from '../../shared/lib/format';
import styles from './TicketPage.module.scss';

/**
 * Раздел продукта у обращения (#224): по разделам строятся частые затруднения.
 * Скрытый раздел в списке не предлагается, но у обращения, где он уже стоит, виден.
 */
export function SectionForm({ ticket }: { ticket: Ticket }) {
  const { data: sections } = useGetSectionsQuery(undefined);
  const [code, setCode] = useState(ticket.section?.code ?? '');
  const [save, { isLoading, error }] = useSetTicketSectionMutation();
  const options = (sections ?? []).filter((row) => row.active || row.code === ticket.section?.code);

  return (
    <form
      className={styles.panel}
      onSubmit={(event) => {
        event.preventDefault();
        void save({ id: ticket.id, section: code === '' ? null : code });
      }}
    >
      <label>
        Раздел продукта{' '}
        <select
          value={code}
          onChange={(e) => {
            setCode(e.target.value);
          }}
        >
          <option value="">Не определён</option>
          {options.map((row) => (
            <option key={row.code} value={row.code}>
              {row.name}
              {!row.active && ' (скрыт)'}
            </option>
          ))}
        </select>
      </label>{' '}
      <button type="submit" disabled={isLoading || code === (ticket.section?.code ?? '')}>
        Сохранить раздел
      </button>
      {error && <p role="alert">{failure(error, 'Не удалось сохранить раздел.')}</p>}
    </form>
  );
}

/** История обращения (#224): что и когда менялось; события ведутся с появления истории. */
export function History({ ticket }: { ticket: Ticket }) {
  const { data: sections = [] } = useGetSectionsQuery(undefined);
  const titles = {
    status: 'Статус',
    type: 'Тип',
    section: 'Раздел',
    problem: 'Проблема',
    incident: 'Инцидент',
    merge: 'Объединение',
    assignee: 'Исполнитель',
    queue: 'Очередь',
  } as const;
  return (
    <section aria-labelledby="history" className={styles.panel}>
      <h2 id="history">История</h2>
      {ticket.history.length === 0 ? (
        <p className={styles.sub}>Изменений пока не было.</p>
      ) : (
        <ol>
          {ticket.history.map((event, index) => (
            <li key={index}>
              {event.kind === 'merge' ? (
                // Объединение дублей (#277): «было → стало» здесь ничего не говорит.
                <>
                  {titles.merge}: {mergeEventText(event)}
                </>
              ) : (
                <>
                  {titles[event.kind]}: {eventValue(event, event.before, sections)} →{' '}
                  {eventValue(event, event.after, sections)}
                </>
              )}
              <span className={styles.sub}>
                {' '}
                · {dateTime.format(new Date(event.at))} · {event.staffName ?? 'клиент или система'}
              </span>
              {event.note && <div className={styles.sub}>{event.note}</div>}
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
