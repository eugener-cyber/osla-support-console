import { type SyntheticEvent, useState } from 'react';
import { Link, useParams } from 'react-router';

import {
  useGetMeQuery,
  useGetProblemQuery,
  useGetSectionsQuery,
  useNotifyProblemMutation,
  useUpdateProblemMutation,
} from '../../app/api/consoleApi';
import {
  type Problem,
  PROBLEM_STATUS_LABELS,
  PROBLEM_STATUS_TONES,
  PROBLEM_TARGETS,
  PROBLEM_TEXT_HINT,
  type ProblemStatus,
} from '../../entities/problem/model';
import { FINAL_STATUSES, TICKET_STATUS_LABELS } from '../../entities/ticket/model';
import { failure, SERVER_DOWN } from '../../shared/lib/failure';
import { dateTime } from '../../shared/lib/format';
import { StatusChip } from '../../shared/ui/StatusChip';
import styles from './ProblemsPage.module.scss';

/** Текст проблемы: правят автор и руководитель. */
function TextForm({ problem }: { problem: Problem }) {
  const { data: sections = [] } = useGetSectionsQuery(undefined);
  const [title, setTitle] = useState(problem.title);
  const [description, setDescription] = useState(problem.description);
  const [section, setSection] = useState(problem.section?.code ?? '');
  const [devTask, setDevTask] = useState(problem.devTask);
  const [update, { isLoading, error }] = useUpdateProblemMutation();
  const changed =
    title.trim() !== problem.title ||
    description !== problem.description ||
    section !== (problem.section?.code ?? '') ||
    devTask.trim() !== problem.devTask;

  async function submit(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    await update({
      id: problem.id,
      title: title.trim(),
      description,
      section: section === '' ? null : section,
      devTask: devTask.trim(),
    });
  }

  return (
    <form aria-label="Текст проблемы" onSubmit={(event) => void submit(event)}>
      <p className={styles.sub}>{PROBLEM_TEXT_HINT}</p>
      <label>
        Заголовок{' '}
        <input
          value={title}
          maxLength={200}
          onChange={(e) => {
            setTitle(e.target.value);
          }}
        />
      </label>
      <div>
        <label>
          Описание
          <textarea
            value={description}
            maxLength={5000}
            rows={3}
            onChange={(e) => {
              setDescription(e.target.value);
            }}
          />
        </label>
      </div>
      <label>
        Раздел продукта{' '}
        <select
          value={section}
          onChange={(e) => {
            setSection(e.target.value);
          }}
        >
          <option value="">Не определён</option>
          {sections
            .filter((row) => row.active || row.code === problem.section?.code)
            .map((row) => (
              <option key={row.code} value={row.code}>
                {row.name}
              </option>
            ))}
        </select>
      </label>{' '}
      <label>
        Задача разработки{' '}
        <input
          value={devTask}
          maxLength={100}
          onChange={(e) => {
            setDevTask(e.target.value);
          }}
        />
      </label>{' '}
      <button type="submit" disabled={isLoading || !changed || title.trim() === ''}>
        Сохранить текст
      </button>
      {error && <p role="alert">{failure(error, 'Не удалось сохранить проблему.')}</p>}
    </form>
  );
}

/** Статус проблемы: только руководитель, только по разрешённым переходам. */
function StatusForm({ problem }: { problem: Problem }) {
  const targets = PROBLEM_TARGETS[problem.status];
  const [target, setTarget] = useState<ProblemStatus | ''>('');
  const [update, { isLoading, error }] = useUpdateProblemMutation();
  return (
    <form
      aria-label="Статус проблемы"
      onSubmit={(event) => {
        event.preventDefault();
        if (target !== '') {
          void update({ id: problem.id, status: target });
        }
      }}
    >
      <label>
        Перевести в{' '}
        <select
          value={target}
          onChange={(e) => {
            setTarget(targets.find((value) => value === e.target.value) ?? '');
          }}
        >
          <option value="">Выберите статус</option>
          {targets.map((value) => (
            <option key={value} value={value}>
              {PROBLEM_STATUS_LABELS[value]}
            </option>
          ))}
        </select>
      </label>{' '}
      <button type="submit" disabled={isLoading || target === ''}>
        Сменить статус
      </button>
      {error && <p role="alert">{failure(error, 'Не удалось сменить статус.')}</p>}
    </form>
  );
}

/** «Сообщить всем затронутым»: руководитель, когда проблема исправлена. */
/** Предел текста ответа — как у сервера (MAX_TEXT в support/api/tickets.py). */
const REPLY_MAX = 10_000;

function NotifyForm({ problem }: { problem: Problem }) {
  const [text, setText] = useState('');
  const [confirming, setConfirming] = useState(false);
  const [notify, { data, isLoading, error }] = useNotifyProblemMutation();
  // Открытые видимые плюс невидимые: среди невидимых могут быть и решённые, поэтому «до».
  const open = problem.tickets.filter((ticket) => !FINAL_STATUSES.has(ticket.status)).length;
  const upTo = open + problem.hiddenTickets;
  return (
    <form
      aria-label="Сообщить всем затронутым"
      onSubmit={(event) => {
        event.preventDefault();
        if (!confirming) {
          setConfirming(true);
          return;
        }
        setConfirming(false);
        void notify({ id: problem.id, text: text.trim() });
      }}
    >
      <h2>Сообщить всем затронутым</h2>
      <p className={styles.sub}>
        Один ответ уйдёт во все открытые связанные обращения, и они перейдут в «Решено» с причиной
        «Исправлено». Пользователь подтвердит решение или откроет обращение снова.
      </p>
      <textarea
        aria-label="Текст ответа"
        value={text}
        rows={3}
        maxLength={REPLY_MAX}
        onChange={(e) => {
          setText(e.target.value);
          setConfirming(false);
        }}
      />
      {confirming ? (
        <p role="group" aria-label="Подтверждение">
          Ответ уйдёт клиентам, обращений: {problem.hiddenTickets > 0 ? 'до ' : ''}
          {upTo}. Отменить это нельзя.{' '}
          <button type="submit" className="primary" disabled={isLoading}>
            Подтвердить отправку
          </button>{' '}
          <button
            type="button"
            onClick={() => {
              setConfirming(false);
            }}
          >
            Отмена
          </button>
        </p>
      ) : (
        <button type="submit" className="primary" disabled={isLoading || text.trim() === ''}>
          Отправить ответ
        </button>
      )}
      {data && (
        <p role="status">
          Ответ ушёл в {data.notified} обращ.
          {data.skipped > 0 &&
            `; пропущено ${String(data.skipped)}: компания удалена или автор заблокирован`}
          .
        </p>
      )}
      {error && <p role="alert">{failure(error, 'Не удалось отправить ответ.')}</p>}
    </form>
  );
}

/** Карточка проблемы (#226): текст, статус, связанные обращения и ответ всем затронутым. */
export function ProblemPage() {
  const { problemId = '' } = useParams();
  const { data: me } = useGetMeQuery(undefined);
  const { data: problem, isError, error } = useGetProblemQuery(problemId);

  if (isError) {
    return <p role="alert">{failure(error, `Не удалось загрузить проблему: ${SERVER_DOWN}`)}</p>;
  }
  if (!problem) {
    return <p>Загрузка…</p>;
  }
  const lead = me?.role === 'lead';
  const editable = problem.status !== 'closed';
  return (
    <section aria-label={`Проблема P-${String(problem.number)}`}>
      <p>
        <Link to="/problems">← Проблемы</Link>
      </p>
      <h1>
        P-{problem.number} · {problem.title}
      </h1>
      <p>
        <StatusChip
          label={PROBLEM_STATUS_LABELS[problem.status]}
          tone={PROBLEM_STATUS_TONES[problem.status]}
        />{' '}
        <span className={styles.sub}>
          {problem.section?.name ?? 'раздел не определён'} · задача разработки{' '}
          {problem.devTask || '—'} · завёл {problem.authorName},{' '}
          {dateTime.format(new Date(problem.createdAt))}
        </span>
      </p>
      {problem.description && <p>{problem.description}</p>}
      {editable && (lead || me?.id === problem.authorId) && (
        <TextForm
          key={[problem.title, problem.description, problem.devTask, problem.section?.code].join(
            '|',
          )}
          problem={problem}
        />
      )}
      {editable && lead && <StatusForm key={problem.status} problem={problem} />}

      <h2>Связанные обращения</h2>
      {problem.tickets.length === 0 ? (
        <p className={styles.sub}>Видимых вам обращений нет.</p>
      ) : (
        <table className={styles.table}>
          <thead>
            <tr>
              <th>Обращение</th>
              <th>Компания</th>
              <th>Статус</th>
            </tr>
          </thead>
          <tbody>
            {problem.tickets.map((ticket) => (
              <tr key={ticket.id}>
                <td>
                  <Link to={`/tickets/${ticket.id}`}>
                    № {ticket.number} · {ticket.subject}
                  </Link>
                </td>
                <td>{ticket.companyName}</td>
                <td>{TICKET_STATUS_LABELS[ticket.status]}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {problem.hiddenTickets > 0 && (
        <p className={styles.sub}>
          И ещё {problem.hiddenTickets} обращ. в {problem.hiddenCompanies} комп. — не из вашего
          портфеля.
        </p>
      )}
      {lead && problem.status === 'fixed' && <NotifyForm problem={problem} />}
    </section>
  );
}
