import { useState } from 'react';
import { Link, useSearchParams } from 'react-router';

import { useGetTicketQueueQuery } from '../../app/api/consoleApi';
import { StatusChip } from '../../shared/ui/StatusChip';
import { NormTimer } from '../../entities/ticket/NormTimer';
import {
  QUEUE_MAX_LIMIT,
  QUEUE_PAGE,
  TICKET_STATUS_LABELS,
  TICKET_STATUS_TONES,
  TICKET_STATUSES,
  TICKET_TYPE_LABELS,
  type TicketStatus,
} from '../../entities/ticket/model';
import styles from './TicketsPage.module.scss';

function parseStatus(value: string | null): TicketStatus | undefined {
  return TICKET_STATUSES.find((status) => status === value);
}

export function TicketsPage() {
  const [params, setParams] = useSearchParams();
  const status = parseStatus(params.get('status'));
  // Сколько первых обращений показать; смена фильтра начинает с одной страницы.
  const [shown, setShown] = useState({ status, limit: QUEUE_PAGE });
  const limit = shown.status === status ? shown.limit : QUEUE_PAGE;
  const { data: page, isLoading, isFetching, isError } = useGetTicketQueueQuery({ status, limit });
  const data = page?.results;
  const more = page === undefined ? 0 : page.count - page.results.length;

  return (
    <>
      <h1>Обращения</h1>
      <div className={styles.filters}>
        <label>
          Статус{' '}
          <select
            value={status ?? ''}
            onChange={(e) => {
              const next = parseStatus(e.target.value);
              setParams(next ? { status: next } : {}, { replace: true });
            }}
          >
            <option value="">Все</option>
            {TICKET_STATUSES.map((value) => (
              <option key={value} value={value}>
                {TICKET_STATUS_LABELS[value]}
              </option>
            ))}
          </select>
        </label>
      </div>
      {isLoading && <p role="status">Загрузка…</p>}
      {isError && <p role="alert">Не удалось загрузить обращения.</p>}
      {data && data.length === 0 && <p>Обращений нет.</p>}
      {data && data.length > 0 && (
        <table className={styles.table} aria-busy={isFetching}>
          <thead>
            <tr>
              <th scope="col">Обращение</th>
              <th scope="col">Компания и автор</th>
              <th scope="col">Тип</th>
              <th scope="col">Статус</th>
              <th scope="col">Норматив ответа</th>
            </tr>
          </thead>
          <tbody>
            {data.map((ticket) => (
              <tr key={ticket.id}>
                <td>
                  <Link to={`/tickets/${ticket.id}`}>
                    № {ticket.number} · {ticket.subject}
                  </Link>
                  {ticket.arrivedAfterHours && (
                    <div className={styles.sub}>пришло ночью, отправлен автоответ</div>
                  )}
                </td>
                <td>
                  {ticket.companyName}
                  <div className={styles.sub}>{ticket.authorName}</div>
                </td>
                <td>{TICKET_TYPE_LABELS[ticket.type]}</td>
                <td>
                  <StatusChip
                    label={TICKET_STATUS_LABELS[ticket.status]}
                    tone={TICKET_STATUS_TONES[ticket.status]}
                  />
                </td>
                <td>
                  <NormTimer firstResponse={ticket.firstResponse} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {page && more > 0 && limit < QUEUE_MAX_LIMIT && (
        <button
          type="button"
          disabled={isFetching}
          onClick={() => {
            setShown({ status, limit: Math.min(limit + QUEUE_PAGE, QUEUE_MAX_LIMIT) });
          }}
        >
          Показать ещё (показано {page.results.length} из {page.count})
        </button>
      )}
      {page && more > 0 && limit >= QUEUE_MAX_LIMIT && (
        <p role="status">
          Показаны первые {page.results.length} из {page.count}. Уточните фильтр, чтобы увидеть
          остальные.
        </p>
      )}
    </>
  );
}
