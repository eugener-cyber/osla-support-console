import { useEffect, useState } from 'react';
import { Link } from 'react-router';

import {
  useGetMeQuery,
  useGetProblemsQuery,
  useSetTicketProblemMutation,
} from '../../app/api/consoleApi';
import { PROBLEM_SEARCH_LIMIT, PROBLEM_STATUS_LABELS } from '../../entities/problem/model';
import { FINAL_STATUSES, type Ticket } from '../../entities/ticket/model';
import { failure } from '../../shared/lib/failure';
import { NewProblemForm } from '../problems/ProblemsPage';
import styles from './TicketPage.module.scss';

const PROBLEM_ROLES = new Set(['operator', 'engineer', 'lead']);
/** Пауза после ввода перед запросом поиска, мс. */
const SEARCH_DELAY = 300;

/**
 * Проблема продукта у обращения (#226, ADR-0020). Привязка переводит обращение в «Ждём
 * специалиста»; отвязка возвращает в работу. Новая проблема заводится пустой: данные обращения в
 * неё не подставляются — её текст видят сотрудники всех компаний.
 */
export function TicketProblem({ ticket }: { ticket: Ticket }) {
  const { data: me } = useGetMeQuery(undefined);
  const allowed = me !== undefined && PROBLEM_ROLES.has(me.role);
  const [query, setQuery] = useState('');
  const [adding, setAdding] = useState(false);
  const [save, { isLoading, error }] = useSetTicketProblemMutation();
  const open = !FINAL_STATUSES.has(ticket.status);
  // Поиск на сервере (#245): пока поле пустое, запроса нет — весь список не грузится.
  const [term, setTerm] = useState('');
  useEffect(() => {
    const timer = setTimeout(() => {
      setTerm(query.trim());
    }, SEARCH_DELAY);
    return () => {
      clearTimeout(timer);
    };
  }, [query]);
  const { data: found = [], isFetching } = useGetProblemsQuery(
    { search: term, open: true },
    {
      skip: !allowed || ticket.problem !== null || ticket.incident !== null || !open || term === '',
    },
  );

  if (!allowed) {
    return null;
  }
  const link = (problem: string | null) => {
    void save({ id: ticket.id, problem });
  };

  return (
    <section aria-labelledby="problem" className={styles.panel}>
      <h2 id="problem">Проблема продукта</h2>
      {ticket.problem !== null ? (
        <p>
          <Link to={`/problems/${ticket.problem.id}`}>
            P-{ticket.problem.number} · {ticket.problem.title}
          </Link>{' '}
          <button
            type="button"
            disabled={isLoading}
            onClick={() => {
              link(null);
            }}
          >
            Отвязать
          </button>
        </p>
      ) : ticket.incident !== null ? (
        <p className={styles.sub}>
          Обращение привязано к инциденту INC-{ticket.incident.number}: обращение относится либо к
          проблеме, либо к инциденту. Чтобы привязать к проблеме, сначала отвяжите от инцидента.
        </p>
      ) : !open ? (
        <p className={styles.sub}>Решённое или закрытое обращение к проблеме не привязывается.</p>
      ) : (
        <>
          <p className={styles.sub}>
            Если это известный дефект, привяжите обращение: оно перейдёт в «Ждём специалиста», а
            когда проблему исправят, руководитель ответит всем затронутым сразу.
          </p>
          <label>
            Найти проблему{' '}
            <input
              type="search"
              value={query}
              placeholder="номер или слова из заголовка"
              onChange={(e) => {
                setQuery(e.target.value);
              }}
            />
          </label>
          {term === '' ? (
            <p className={styles.sub}>Начните вводить название или номер проблемы.</p>
          ) : found.length === 0 ? (
            <p className={styles.sub}>
              {isFetching ? 'Поиск…' : 'Подходящих открытых проблем нет.'}
            </p>
          ) : (
            <ul aria-label="Найденные проблемы">
              {found.map((row) => (
                <li key={row.id}>
                  P-{row.number} · {row.title} · {PROBLEM_STATUS_LABELS[row.status]}{' '}
                  <button
                    type="button"
                    disabled={isLoading}
                    onClick={() => {
                      link(row.id);
                    }}
                  >
                    Привязать
                  </button>
                </li>
              ))}
              {found.length === PROBLEM_SEARCH_LIMIT && (
                <li className={styles.sub}>
                  Показаны первые {PROBLEM_SEARCH_LIMIT} — уточните запрос.
                </li>
              )}
            </ul>
          )}
          <button
            type="button"
            onClick={() => {
              setAdding(!adding);
            }}
          >
            {adding ? 'Отмена' : 'Новая проблема'}
          </button>
          {adding && (
            <NewProblemForm
              onCreated={(id) => {
                setAdding(false);
                link(id);
              }}
            />
          )}
        </>
      )}
      {error && <p role="alert">{failure(error, 'Не удалось изменить привязку.')}</p>}
    </section>
  );
}
