import { FAILURE_KINDS, type FeedSession } from '../../entities/feed/model';
import { dateTime } from '../../shared/lib/format';
import { describe } from './describe';
import styles from './FeedSessions.module.scss';

const time = new Intl.DateTimeFormat('ru-RU', { hour: '2-digit', minute: '2-digit' });

/** Сессии ленты действий: неудачи выделены цветом и скрытым текстом для экранного диктора. */
export function FeedSessions({ sessions }: { sessions: FeedSession[] }) {
  return (
    <>
      {sessions.map((session) => (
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
