import { type SyntheticEvent, useState } from 'react';
import { Link, useParams } from 'react-router';

import {
  useChangeFeedbackMutation,
  useCommentFeedbackMutation,
  useGetFeedbackQuery,
} from '../../app/api/consoleApi';
import {
  type FeedbackCard,
  type FeedbackEvent,
  type FeedbackPriority,
  type FeedbackStatus,
  KIND_LABEL,
  PRIORITIES,
  PRIORITY_LABEL,
  screenshotUrl,
  STATUS_LABEL,
  STATUSES,
  TEXT_MAX,
} from '../../entities/feedback/model';
import { failure, SERVER_DOWN } from '../../shared/lib/failure';
import { dateTime } from '../../shared/lib/format';
import styles from './FeedbackPage.module.scss';

function label(kind: FeedbackEvent['kind'], value: string | null): string {
  if (value === null) {
    return '—';
  }
  return kind === 'status'
    ? STATUS_LABEL[value as FeedbackStatus]
    : PRIORITY_LABEL[value as FeedbackPriority];
}

function History({ events }: { events: FeedbackEvent[] }) {
  if (events.length === 0) {
    return <p className={styles.sub}>Истории пока нет.</p>;
  }
  return (
    <ol className={styles.events} aria-label="История">
      {events.map((event, index) => (
        <li
          key={index}
          className={`${styles.event ?? ''} ${event.kind === 'comment' ? (styles.comment ?? '') : ''}`}
        >
          <span className={styles.sub}>
            {event.staff.fullName}, {dateTime.format(new Date(event.at))}
          </span>
          <div className={styles.body}>
            {event.kind === 'comment'
              ? event.text
              : `${event.kind === 'status' ? 'Статус' : 'Приоритет'}: ${label(event.kind, event.from)} → ${label(event.kind, event.to)}`}
          </div>
        </li>
      ))}
    </ol>
  );
}

/** Разбор: статус, приоритет, заметка — руководителю и администратору. */
function Manage({ item }: { item: FeedbackCard }) {
  const [status, setStatus] = useState(item.status);
  const [priority, setPriority] = useState(item.priority);
  const [note, setNote] = useState(item.note);
  const [change, { isLoading, error }] = useChangeFeedbackMutation();
  const same = status === item.status && priority === item.priority && note === item.note;

  function submit(event: SyntheticEvent) {
    event.preventDefault();
    // Только изменённые поля: каждое пишется в журнал отдельным событием (#186).
    void change({
      id: item.id,
      ...(status !== item.status && { status }),
      ...(priority !== item.priority && { priority }),
      ...(note !== item.note && { note }),
    });
  }

  return (
    <form
      className={`${styles.panel ?? ''} ${styles.form ?? ''}`}
      aria-label="Разбор"
      onSubmit={submit}
    >
      <label>
        Статус{' '}
        <select
          value={status}
          onChange={(e) => {
            setStatus(e.target.value as FeedbackStatus);
          }}
        >
          {STATUSES.map((value) => (
            <option key={value} value={value}>
              {STATUS_LABEL[value]}
            </option>
          ))}
        </select>
      </label>
      <label>
        Приоритет{' '}
        <select
          value={priority}
          onChange={(e) => {
            setPriority(e.target.value as FeedbackPriority);
          }}
        >
          {PRIORITIES.map((value) => (
            <option key={value} value={value}>
              {PRIORITY_LABEL[value]}
            </option>
          ))}
        </select>
      </label>
      <label>
        Заметка для автора
        <textarea
          value={note}
          maxLength={TEXT_MAX}
          rows={3}
          onChange={(e) => {
            setNote(e.target.value);
          }}
        />
      </label>
      <button type="submit" className="primary" disabled={isLoading || same}>
        Сохранить
      </button>
      {error && <p role="alert">{failure(error, `Не удалось сохранить: ${SERVER_DOWN}`)}</p>}
    </form>
  );
}

/** Автор принимает «Исправлено» или возвращает в работу с комментарием. */
function Accept({ item }: { item: FeedbackCard }) {
  const [comment, setComment] = useState('');
  const [change, { isLoading, error }] = useChangeFeedbackMutation();
  return (
    <div className={`${styles.panel ?? ''} ${styles.form ?? ''}`} role="group" aria-label="Приёмка">
      <p>Отмечено как исправленное. Проверьте на том экране, где была проблема.</p>
      <button
        type="button"
        disabled={isLoading}
        onClick={() => {
          void change({ id: item.id, status: 'done' });
        }}
      >
        Принять
      </button>
      <label>
        Что осталось не так
        <textarea
          value={comment}
          maxLength={TEXT_MAX}
          rows={3}
          onChange={(e) => {
            setComment(e.target.value);
          }}
        />
      </label>
      <button
        type="button"
        disabled={isLoading || comment.trim() === ''}
        onClick={() => {
          void change({ id: item.id, status: 'work', comment });
        }}
      >
        Вернуть в работу
      </button>
      {error && <p role="alert">{failure(error, `Не удалось сохранить: ${SERVER_DOWN}`)}</p>}
    </div>
  );
}

function Comment({ id }: { id: string }) {
  const [text, setText] = useState('');
  const [send, { isLoading, error }] = useCommentFeedbackMutation();

  function submit(event: SyntheticEvent) {
    event.preventDefault();
    void send({ id, text })
      .unwrap()
      .then(
        () => {
          setText('');
        },
        () => undefined,
      );
  }

  return (
    <form className={styles.form} aria-label="Комментарий" onSubmit={submit}>
      <textarea
        aria-label="Текст комментария"
        value={text}
        maxLength={TEXT_MAX}
        rows={3}
        onChange={(e) => {
          setText(e.target.value);
        }}
      />
      <button type="submit" className="primary" disabled={isLoading || text.trim() === ''}>
        Написать
      </button>
      {error && <p role="alert">{failure(error, `Не удалось отправить: ${SERVER_DOWN}`)}</p>}
    </form>
  );
}

/** Карточка замечания (#172): текст, снимок, технические данные, история и переписка. */
export function FeedbackCardPage() {
  const { feedbackId = '' } = useParams();
  const { data: item, isError, error } = useGetFeedbackQuery(feedbackId);

  if (isError) {
    return (
      <section aria-label="Замечание">
        <p role="alert">{failure(error, `Не удалось загрузить замечание: ${SERVER_DOWN}`)}</p>
        <Link to="/feedback">К списку замечаний</Link>
      </section>
    );
  }
  if (item === undefined) {
    return <p role="status">Загрузка…</p>;
  }
  return (
    <section aria-label="Замечание">
      <Link to="/feedback">← Все замечания</Link>
      <h1>
        Замечание №{item.number}: {KIND_LABEL[item.kind]}
      </h1>
      <p className={styles.sub}>
        {STATUS_LABEL[item.status]} · приоритет {PRIORITY_LABEL[item.priority].toLowerCase()} ·{' '}
        {item.author.fullName}, {dateTime.format(new Date(item.createdAt))} · экран{' '}
        {item.route || '—'}
      </p>
      <div className={styles.layout}>
        <div>
          <div className={`${styles.panel ?? ''} ${styles.body ?? ''}`}>{item.text}</div>
          {item.note !== '' && (
            <div className={styles.panel}>
              <strong>Заметка разбирающего:</strong>{' '}
              <span className={styles.body}>{item.note}</span>
            </div>
          )}
          {item.hasScreenshot && (
            <div className={`${styles.panel ?? ''} ${styles.shot ?? ''}`}>
              <a href={screenshotUrl(item.id)} target="_blank" rel="noreferrer">
                <img
                  src={screenshotUrl(item.id)}
                  alt={`Снимок экрана к замечанию №${String(item.number)}`}
                />
              </a>
            </div>
          )}
          <details className={styles.panel}>
            <summary>Технические данные</summary>
            <p>Браузер: {item.platform || '—'}</p>
            <p>Версия: {item.appVersion || '—'}</p>
            <pre className={styles.log}>{item.clientLog || 'Журнал браузера пуст.'}</pre>
          </details>
        </div>
        <div>
          {item.manage && <Manage key={item.updatedAt} item={item} />}
          {!item.manage && item.mine && item.status === 'testing' && (
            <Accept key={item.updatedAt} item={item} />
          )}
          <h2>История и переписка</h2>
          <History events={item.events} />
          <Comment id={item.id} />
        </div>
      </div>
    </section>
  );
}
