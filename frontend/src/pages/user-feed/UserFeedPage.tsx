import { Link, useParams, useSearchParams } from 'react-router';

import { useGetUserFeedQuery } from '../../app/api/consoleApi';
import { FAILURE_KINDS } from '../../entities/feed/model';
import { dateTime } from '../company/format';
import { NotFoundPage } from '../not-found/NotFoundPage';
import { describe } from './describe';
import styles from './UserFeedPage.module.scss';

const time = new Intl.DateTimeFormat('ru-RU', { hour: '2-digit', minute: '2-digit' });

export function UserFeedPage() {
  const { companyId = '', userId = '' } = useParams();
  const [params, setParams] = useSearchParams();
  const failuresOnly = params.get('failures') === '1';
  const {
    currentData: feed,
    error,
    isFetching,
  } = useGetUserFeedQuery({
    companyId,
    userId,
    failuresOnly,
  });

  if (isFetching && !feed) {
    return <p role="status">Загрузка…</p>;
  }
  if (error && 'status' in error && error.status === 404) {
    return <NotFoundPage />;
  }
  if (!feed) {
    return <p role="alert">Не удалось загрузить ленту.</p>;
  }
  return (
    <>
      <p>
        <Link to={`/companies/${companyId}`}>← {feed.companyName}</Link>
      </p>
      <h1>Лента действий: {feed.userName}</h1>
      <p className={styles.sub}>
        Объекты показаны только типом и номером: названий и содержимого в консоли нет.
      </p>
      <label>
        <input
          type="checkbox"
          checked={failuresOnly}
          onChange={(e) => {
            setParams(e.target.checked ? { failures: '1' } : {}, { replace: true });
          }}
        />{' '}
        Только неудачные попытки
      </label>
      {feed.sessions.length === 0 && <p>Событий нет.</p>}
      {feed.sessions.map((session) => (
        <section
          key={session.id}
          className={styles.session}
          aria-label={`Сессия ${dateTime.format(new Date(session.startedAt))}`}
        >
          <h2 className={styles.sub}>
            {session.platform === 'web' ? 'Web' : 'Mobile'} ·{' '}
            {dateTime.format(new Date(session.startedAt))} —{' '}
            {session.endedAt ? time.format(new Date(session.endedAt)) : 'без выхода'}
          </h2>
          <ol className={styles.events}>
            {session.events.map((event) => {
              const failed = FAILURE_KINDS.has(event.kind);
              return (
                <li key={event.id} className={styles.event}>
                  <time dateTime={event.at}>{time.format(new Date(event.at))}</time>
                  <span className={failed ? styles.failure : undefined}>
                    {failed && <span className="visually-hidden">Неудача: </span>}
                    {describe(event)}
                  </span>
                </li>
              );
            })}
          </ol>
        </section>
      ))}
    </>
  );
}
