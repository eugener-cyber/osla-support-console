import { useState } from 'react';
import { Link } from 'react-router';

import {
  useGetMeQuery,
  useGetProblemsQuery,
  useSetTicketProblemMutation,
} from '../../app/api/consoleApi';
import { PROBLEM_STATUS_LABELS } from '../../entities/problem/model';
import { FINAL_STATUSES, type Ticket } from '../../entities/ticket/model';
import { failure } from '../../shared/lib/failure';
import { NewProblemForm } from '../problems/ProblemsPage';
import styles from './TicketPage.module.scss';

const PROBLEM_ROLES = new Set(['operator', 'engineer', 'lead']);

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
  const { data: problems = [] } = useGetProblemsQuery(
    {},
    { skip: !allowed || ticket.problem !== null || !open },
  );

  if (!allowed) {
    return null;
  }
  const needle = query.trim().toLowerCase();
  const found = problems
    .filter((row) => row.status !== 'closed')
    .filter(
      (row) =>
        needle === '' ||
        row.title.toLowerCase().includes(needle) ||
        `p-${String(row.number)}`.includes(needle),
    )
    .slice(0, 5);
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
          {found.length === 0 ? (
            <p className={styles.sub}>Подходящих открытых проблем нет.</p>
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
