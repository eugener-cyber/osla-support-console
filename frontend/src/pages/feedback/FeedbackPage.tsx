import { useState } from 'react';
import { Link } from 'react-router';

import { useGetFeedbackListQuery } from '../../app/api/consoleApi';
import {
  type FeedbackStatus,
  KIND_LABEL,
  PRIORITY_LABEL,
  STATUS_LABEL,
  STATUS_TONE,
  STATUSES,
} from '../../entities/feedback/model';
import { failure, SERVER_DOWN } from '../../shared/lib/failure';
import { dateTime } from '../../shared/lib/format';
import { StatusChip } from '../../shared/ui/StatusChip';
import styles from './FeedbackPage.module.scss';

/**
 * Замечания о консоли (#172, ADR-0016): руководитель и администратор видят все, остальные —
 * свои. Новые первыми; отбор по статусу со счётчиками.
 */
export function FeedbackPage() {
  const [status, setStatus] = useState<FeedbackStatus | undefined>(undefined);
  const { data, isError, error, isFetching } = useGetFeedbackListQuery(status);

  return (
    <section aria-label="Замечания">
      <h1>Замечания</h1>
      <p className={styles.sub}>
        {data?.manage === true
          ? 'Все замечания сотрудников о консоли. Новые — первыми.'
          : 'Ваши замечания о консоли. Новое — кнопкой «Идея / Проблема» внизу справа.'}
      </p>
      <div className={styles.filters} role="group" aria-label="Статус">
        <button
          type="button"
          aria-pressed={status === undefined}
          onClick={() => {
            setStatus(undefined);
          }}
        >
          Все
        </button>
        {STATUSES.map((value) => (
          <button
            key={value}
            type="button"
            aria-pressed={status === value}
            onClick={() => {
              setStatus(value);
            }}
          >
            {STATUS_LABEL[value]} ({data?.counts[value] ?? 0})
          </button>
        ))}
      </div>
      {isError && (
        <p role="alert">{failure(error, `Не удалось загрузить замечания: ${SERVER_DOWN}`)}</p>
      )}
      {data !== undefined && data.items.length === 0 && !isFetching && <p>Замечаний нет.</p>}
      {data !== undefined && data.items.length > 0 && (
        <table className={styles.table}>
          <thead>
            <tr>
              <th>№</th>
              <th>Вид</th>
              <th>Текст</th>
              <th>Статус</th>
              <th>Приоритет</th>
              <th>Автор</th>
              <th>Создано</th>
            </tr>
          </thead>
          <tbody>
            {data.items.map((item) => (
              <tr key={item.id}>
                <td>
                  <Link to={`/feedback/${item.id}`}>№{item.number}</Link>
                </td>
                <td>{KIND_LABEL[item.kind]}</td>
                <td className={styles.text}>{item.text}</td>
                <td>
                  <StatusChip label={STATUS_LABEL[item.status]} tone={STATUS_TONE[item.status]} />
                </td>
                <td>{PRIORITY_LABEL[item.priority]}</td>
                <td>{item.author.fullName}</td>
                <td>{dateTime.format(new Date(item.createdAt))}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}
