import { useState } from 'react';
import { Link } from 'react-router';

import { useGetMeQuery, useUnmergeTicketMutation } from '../../app/api/consoleApi';
import type { Ticket } from '../../entities/ticket/model';
import { failure } from '../../shared/lib/failure';
import styles from './TicketPage.module.scss';

/**
 * Объединение дублей в карточке (#277, ADR-0024): у дубля — ссылка на основное, у основного —
 * присоединённые. Сообщения дублей сюда не подмешиваются, только ссылки. Отсоединить дубль может
 * руководитель: дубль вернётся «В работе», в основном появится системное сообщение.
 */
export function TicketMerge({ ticket }: { ticket: Ticket }) {
  const { data: me } = useGetMeQuery(undefined);
  const [confirming, setConfirming] = useState(false);
  const [unmerge, { isLoading, error }] = useUnmergeTicketMutation();
  const main = ticket.mergedInto;
  if (main === null && ticket.merged.length === 0) {
    return null;
  }
  const lead = me?.role === 'lead';

  return (
    <section aria-labelledby="merge" className={styles.panel}>
      <h2 id="merge">Объединение</h2>
      {main !== null && (
        <>
          <p>
            Объединено с <Link to={`/tickets/${main.id}`}>№ {main.number}</Link>: переписка по этому
            вопросу идёт там.
          </p>
          {lead && !confirming && (
            <button
              type="button"
              onClick={() => {
                setConfirming(true);
              }}
            >
              Отсоединить
            </button>
          )}
          {lead && confirming && (
            <div role="alertdialog" aria-label="Подтверждение">
              <p>
                Отсоединить № {ticket.number} от № {main.number}? Обращение вернётся «В работе», в №{' '}
                {main.number} появится сообщение для клиента.
              </p>
              <button
                type="button"
                disabled={isLoading}
                onClick={() => {
                  void unmerge({ id: ticket.id, mainId: main.id }).then(() => {
                    setConfirming(false);
                  });
                }}
              >
                Да, отсоединить
              </button>
              <button
                type="button"
                disabled={isLoading}
                onClick={() => {
                  setConfirming(false);
                }}
              >
                Отмена
              </button>
            </div>
          )}
          {error !== undefined && (
            <p role="alert">{failure(error, 'Не удалось отсоединить обращение.')}</p>
          )}
        </>
      )}
      {ticket.merged.length > 0 && (
        <>
          <p>Присоединены — дубли этого обращения, закрытые с причиной «Дубликат»:</p>
          <ul aria-label="Присоединённые обращения">
            {ticket.merged.map((row) => (
              <li key={row.id}>
                <Link to={`/tickets/${row.id}`}>№ {row.number}</Link> · {row.subject}
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}
