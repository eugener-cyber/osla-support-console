import { Link, useSearchParams } from 'react-router';

import { useGetTicketQueueQuery } from '../../app/api/consoleApi';
import { NormTimer } from '../../entities/ticket/NormTimer';
import {
  TICKET_STATUS_LABELS,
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
  const { data, isLoading, isFetching, isError } = useGetTicketQueueQuery({ status });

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
                <td>{TICKET_STATUS_LABELS[ticket.status]}</td>
                <td>
                  <NormTimer firstResponse={ticket.firstResponse} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  );
}
