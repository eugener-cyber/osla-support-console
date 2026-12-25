import { Link, useParams, useSearchParams } from 'react-router';

import { useGetUserFeedQuery } from '../../app/api/consoleApi';
import { NotFoundPage } from '../not-found/NotFoundPage';
import { FeedSessions } from '../../widgets/feed-sessions/FeedSessions';
import styles from './UserFeedPage.module.scss';
import { NotConnected, isNotConnected } from '../../shared/ui/NotConnected';

export function UserFeedPage() {
  const { companyId = '', userId = '' } = useParams();
  const [params, setParams] = useSearchParams();
  const failuresOnly = params.get('failures') === '1';
  const { data, currentData, error, isFetching } = useGetUserFeedQuery({
    companyId,
    userId,
    failuresOnly,
  });
  // Пока сервер пересчитывает фильтр, страница остаётся на месте (и фокус на флажке):
  // показываем прежний ответ того же пользователя. Ответ про другого пользователя не берём.
  const feed = data?.companyId === companyId && data.userId === userId ? data : undefined;
  const sessions = currentData?.sessions ?? feed?.sessions ?? [];

  if (error && 'status' in error && error.status === 404) {
    return <NotFoundPage />;
  }
  if (isNotConnected(error)) {
    return <NotConnected section="Лента пользователя" />;
  }
  if (!feed) {
    return isFetching ? (
      <p role="status">Загрузка…</p>
    ) : (
      <p role="alert">Не удалось загрузить ленту.</p>
    );
  }
  return (
    <>
      <p>
        <Link to={`/companies/${companyId}`}>← {feed.companyName}</Link>
      </p>
      <h1>Лента действий: {feed.userName}</h1>
      <p className={styles.sub}>
        Объекты показаны только типом и номером: названий и содержимого в SupDesk нет.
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
      <div aria-busy={isFetching}>
        {error ? (
          <p role="alert">Не удалось обновить ленту.</p>
        ) : (
          sessions.length === 0 && !isFetching && <p>Событий нет.</p>
        )}
        {feed.truncated && (
          <p role="status">Показаны последние события: более ранние за 30 дней не поместились.</p>
        )}
        <FeedSessions sessions={sessions} />
      </div>
    </>
  );
}
