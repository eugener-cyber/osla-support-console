import { type SyntheticEvent, useState } from 'react';
import { Link, useNavigate } from 'react-router';

import {
  useCreateProblemMutation,
  useGetProblemsQuery,
  useGetSectionsQuery,
} from '../../app/api/consoleApi';
import {
  PROBLEM_STATUS_LABELS,
  PROBLEM_STATUS_TONES,
  PROBLEM_STATUSES,
  PROBLEM_TEXT_HINT,
  type ProblemStatus,
} from '../../entities/problem/model';
import { failure, SERVER_DOWN } from '../../shared/lib/failure';
import { dateTime } from '../../shared/lib/format';
import { StatusChip } from '../../shared/ui/StatusChip';
import styles from './ProblemsPage.module.scss';

/** Форма новой проблемы: ничего не подставляет из обращений — текст видят все сотрудники. */
export function NewProblemForm({ onCreated }: { onCreated: (id: string) => void }) {
  const { data: sections = [] } = useGetSectionsQuery(undefined);
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [section, setSection] = useState('');
  const [devTask, setDevTask] = useState('');
  const [create, { isLoading, error }] = useCreateProblemMutation();

  async function submit(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    const result = await create({
      title: title.trim(),
      description,
      section: section === '' ? null : section,
      devTask: devTask.trim(),
    });
    if ('data' in result && result.data !== undefined) {
      onCreated(result.data.id);
    }
  }

  return (
    <form aria-label="Новая проблема" onSubmit={(event) => void submit(event)}>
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
            .filter((row) => row.active)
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
          placeholder="например, DISK-77"
          onChange={(e) => {
            setDevTask(e.target.value);
          }}
        />
      </label>{' '}
      <button type="submit" className="primary" disabled={isLoading || title.trim() === ''}>
        Завести проблему
      </button>
      {error && <p role="alert">{failure(error, 'Не удалось завести проблему.')}</p>}
    </form>
  );
}

/**
 * Проблемы продукта (#226, ADR-0020): дефекты, к которым относятся несколько обращений. В
 * списке нет данных клиентов — только числа затронутых обращений и компаний.
 */
export function ProblemsPage() {
  const navigate = useNavigate();
  const [status, setStatus] = useState<ProblemStatus | undefined>(undefined);
  const [section, setSection] = useState('');
  const [adding, setAdding] = useState(false);
  const { data: sections = [] } = useGetSectionsQuery(undefined);
  const { data, isError, error } = useGetProblemsQuery({
    status,
    section: section === '' ? undefined : section,
  });

  return (
    <section aria-label="Проблемы">
      <h1>Проблемы</h1>
      <p className={styles.sub}>
        Дефекты продукта. Обращения привязываются к проблеме из карточки обращения; когда проблема
        исправлена, руководитель сообщает всем затронутым одним ответом.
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
        {PROBLEM_STATUSES.map((value) => (
          <button
            key={value}
            type="button"
            aria-pressed={status === value}
            onClick={() => {
              setStatus(value);
            }}
          >
            {PROBLEM_STATUS_LABELS[value]}
          </button>
        ))}
        <label>
          Раздел{' '}
          <select
            value={section}
            onChange={(e) => {
              setSection(e.target.value);
            }}
          >
            <option value="">Все</option>
            <option value="none">Не определён</option>
            {sections.map((row) => (
              <option key={row.code} value={row.code}>
                {row.name}
              </option>
            ))}
          </select>
        </label>
        <button
          type="button"
          onClick={() => {
            setAdding(!adding);
          }}
        >
          {adding ? 'Отмена' : 'Новая проблема'}
        </button>
      </div>
      {adding && (
        <NewProblemForm
          onCreated={(id) => {
            void navigate(`/problems/${id}`);
          }}
        />
      )}
      {isError && (
        <p role="alert">{failure(error, `Не удалось загрузить проблемы: ${SERVER_DOWN}`)}</p>
      )}
      {data?.length === 0 && <p>Проблем нет.</p>}
      {data !== undefined && data.length > 0 && (
        <table className={styles.table}>
          <thead>
            <tr>
              <th>№</th>
              <th>Проблема</th>
              <th>Раздел</th>
              <th>Статус</th>
              <th>Затронуто</th>
              <th>Задача</th>
              <th>Заведена</th>
            </tr>
          </thead>
          <tbody>
            {data.map((row) => (
              <tr key={row.id}>
                <td>
                  <Link to={`/problems/${row.id}`}>P-{row.number}</Link>
                </td>
                <td className={styles.text}>{row.title}</td>
                <td>{row.section?.name ?? '—'}</td>
                <td>
                  <StatusChip
                    label={PROBLEM_STATUS_LABELS[row.status]}
                    tone={PROBLEM_STATUS_TONES[row.status]}
                  />
                </td>
                <td>
                  {row.ticketCount} обр. · {row.companyCount} комп.
                </td>
                <td>{row.devTask || '—'}</td>
                <td>
                  {dateTime.format(new Date(row.createdAt))}
                  <div className={styles.sub}>{row.authorName}</div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}
