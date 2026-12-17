import { FAILURE_KINDS, type FeedSession } from '../../entities/feed/model';
import { dateTime, time } from '../../shared/lib/format';
import { describe } from './describe';
import styles from './FeedSessions.module.scss';

const PLATFORM_LABELS = { web: 'Web', mobile: 'Mobile', unknown: 'Платформа не видна' } as const;

/** Сессии ленты действий: неудачи выделены цветом и скрытым текстом для экранного диктора. */
export function FeedSessions({
  sessions,
  headingLevel = 2,
}: {
  sessions: FeedSession[];
  /** Уровень заголовка сессии: 2 на странице ленты, 3 внутри раздела карточки обращения. */
  headingLevel?: 2 | 3;
}) {
  const Heading = headingLevel === 2 ? 'h2' : 'h3';
  return (
    <>
      {sessions.map((session) => (
        <section
          key={session.id}
          className={styles.session}
          aria-label={`Сессия ${dateTime.format(new Date(session.startedAt))}`}
        >
          <Heading className={styles.sub}>
            {PLATFORM_LABELS[session.platform ?? 'unknown']} ·{' '}
            {dateTime.format(new Date(session.startedAt))} —{' '}
            {session.endedAt ? time.format(new Date(session.endedAt)) : 'без выхода'}
          </Heading>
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
