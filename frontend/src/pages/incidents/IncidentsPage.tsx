import { type SyntheticEvent, useState } from 'react';
import { Link, useNavigate } from 'react-router';

import {
  useCreateIncidentMutation,
  useGetIncidentsQuery,
  useGetMeQuery,
  useGetProblemsQuery,
  useGetSectionsQuery,
} from '../../app/api/consoleApi';
import { managesIncidents } from '../../app/router/access';
import {
  INCIDENT_NOTICE_HINT,
  INCIDENT_STATUS_LABELS,
  INCIDENT_STATUS_TONES,
  INCIDENT_STATUSES,
  INCIDENT_TEXT_HINT,
  type IncidentStatus,
  NOTICE_MAX,
  type Severity,
  SEVERITIES,
} from '../../entities/incident/model';
import { failure, SERVER_DOWN } from '../../shared/lib/failure';
import { dateTime } from '../../shared/lib/format';
import { StatusChip } from '../../shared/ui/StatusChip';
import styles from './IncidentsPage.module.scss';

/** Класс в виде «SEV-1»; SEV-1 и SEV-2 — срочные. */
export function SeverityMark({ severity }: { severity: Severity }) {
  return (
    <span className={styles.sev} data-urgent={String(severity <= 2)}>
      SEV-{severity}
    </span>
  );
}

export const SEVERITY_HINTS: Record<Severity, string> = {
  1: 'SEV-1 — продукт недоступен всем',
  2: 'SEV-2 — не работает важная функция у многих',
  3: 'SEV-3 — частичный сбой, есть обходной путь',
  4: 'SEV-4 — мелкий сбой',
};

/** Поля текста инцидента: общие у объявления и правки. */
export function IncidentFields({
  values,
  onChange,
  currentSection,
  currentProblem,
}: {
  values: {
    severity: Severity;
    title: string;
    notice: string;
    description: string;
    template: string;
    section: string;
    problem: string;
  };
  onChange: (patch: Partial<typeof values>) => void;
  currentSection?: string | undefined;
  currentProblem?: { id: string; number: number; title: string } | null | undefined;
}) {
  const { data: sections = [] } = useGetSectionsQuery(undefined);
  const { data: problems = [] } = useGetProblemsQuery({});
  const openProblems = problems.filter(
    (row) => row.status !== 'closed' && row.id !== currentProblem?.id,
  );
  return (
    <>
      <p className={styles.sub}>{INCIDENT_TEXT_HINT}</p>
      <label>
        Класс{' '}
        <select
          value={values.severity}
          onChange={(e) => {
            onChange({
              severity: SEVERITIES.find((value) => String(value) === e.target.value) ?? 3,
            });
          }}
        >
          {SEVERITIES.map((value) => (
            <option key={value} value={value}>
              {SEVERITY_HINTS[value]}
            </option>
          ))}
        </select>
      </label>{' '}
      <label>
        Раздел продукта{' '}
        <select
          value={values.section}
          onChange={(e) => {
            onChange({ section: e.target.value });
          }}
        >
          <option value="">Не определён</option>
          {sections
            .filter((row) => row.active || row.code === currentSection)
            .map((row) => (
              <option key={row.code} value={row.code}>
                {row.name}
              </option>
            ))}
        </select>
      </label>
      <div>
        <label>
          Заголовок{' '}
          <input
            value={values.title}
            maxLength={200}
            onChange={(e) => {
              onChange({ title: e.target.value });
            }}
          />
        </label>
      </div>
      <div>
        <label>
          Плашка в продукте
          <textarea
            value={values.notice}
            maxLength={NOTICE_MAX}
            rows={2}
            onChange={(e) => {
              onChange({ notice: e.target.value });
            }}
          />
        </label>
        <p className={styles.sub}>{INCIDENT_NOTICE_HINT}</p>
      </div>
      <div>
        <label>
          Описание
          <textarea
            value={values.description}
            maxLength={5000}
            rows={3}
            onChange={(e) => {
              onChange({ description: e.target.value });
            }}
          />
        </label>
      </div>
      <div>
        <label>
          Шаблон ответа для операторов
          <textarea
            value={values.template}
            maxLength={10_000}
            rows={3}
            onChange={(e) => {
              onChange({ template: e.target.value });
            }}
          />
        </label>
      </div>
      <label>
        Проблема продукта{' '}
        <select
          value={values.problem}
          onChange={(e) => {
            onChange({ problem: e.target.value });
          }}
        >
          <option value="">Нет</option>
          {currentProblem && (
            <option value={currentProblem.id}>
              P-{currentProblem.number} · {currentProblem.title}
            </option>
          )}
          {openProblems.map((row) => (
            <option key={row.id} value={row.id}>
              P-{row.number} · {row.title}
            </option>
          ))}
        </select>
      </label>
    </>
  );
}

/** Объявить инцидент: руководитель и инженер L3. */
export function NewIncidentForm({ onCreated }: { onCreated: (id: string) => void }) {
  const [values, setValues] = useState({
    severity: 2 as Severity,
    title: '',
    notice: '',
    description: '',
    template: '',
    section: '',
    problem: '',
  });
  const [create, { isLoading, error }] = useCreateIncidentMutation();

  async function submit(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    const result = await create({
      severity: values.severity,
      title: values.title.trim(),
      notice: values.notice.trim(),
      description: values.description,
      template: values.template,
      section: values.section === '' ? null : values.section,
      problem: values.problem === '' ? null : values.problem,
    });
    if ('data' in result && result.data !== undefined) {
      onCreated(result.data.id);
    }
  }

  return (
    <form
      aria-label="Новый инцидент"
      className={styles.form}
      onSubmit={(event) => void submit(event)}
    >
      <IncidentFields
        values={values}
        onChange={(patch) => {
          setValues({ ...values, ...patch });
        }}
      />{' '}
      <button
        type="submit"
        className="primary"
        disabled={isLoading || values.title.trim() === '' || values.notice.trim() === ''}
      >
        Объявить инцидент
      </button>
      {error && <p role="alert">{failure(error, 'Не удалось объявить инцидент.')}</p>}
    </form>
  );
}

type Filter = 'active' | IncidentStatus | 'all';

/**
 * Инциденты SEV (#249, ADR-0021): сбои, затронувшие многих клиентов. Обращения привязываются из
 * карточки обращения; клиентам уходят сообщения о ходе работ и итог.
 */
export function IncidentsPage() {
  const navigate = useNavigate();
  const { data: me } = useGetMeQuery(undefined);
  const [filter, setFilter] = useState<Filter>('active');
  const [adding, setAdding] = useState(false);
  const { data, isError, error } = useGetIncidentsQuery(
    filter === 'active' ? { active: true } : filter === 'all' ? {} : { status: filter },
  );
  const filters: { value: Filter; label: string }[] = [
    { value: 'active', label: 'Активные' },
    ...INCIDENT_STATUSES.map((value) => ({ value, label: INCIDENT_STATUS_LABELS[value] })),
    { value: 'all', label: 'Все' },
  ];

  return (
    <section aria-label="Инциденты">
      <h1>Инциденты</h1>
      <p className={styles.sub}>
        Сбои сервиса, затронувшие нескольких клиентов. Операторы привязывают обращения из карточки
        обращения; руководитель и инженер L3 сообщают о ходе работ и закрывают инцидент.
      </p>
      <div className={styles.filters} role="group" aria-label="Статус">
        {filters.map(({ value, label }) => (
          <button
            key={value}
            type="button"
            aria-pressed={filter === value}
            onClick={() => {
              setFilter(value);
            }}
          >
            {label}
          </button>
        ))}
        {managesIncidents(me?.role) && (
          <button
            type="button"
            onClick={() => {
              setAdding(!adding);
            }}
          >
            {adding ? 'Отмена' : 'Объявить'}
          </button>
        )}
      </div>
      {adding && (
        <NewIncidentForm
          onCreated={(id) => {
            void navigate(`/incidents/${id}`);
          }}
        />
      )}
      {isError && (
        <p role="alert">{failure(error, `Не удалось загрузить инциденты: ${SERVER_DOWN}`)}</p>
      )}
      {data?.length === 0 && <p>Инцидентов нет.</p>}
      {data !== undefined && data.length > 0 && (
        <table className={styles.table}>
          <thead>
            <tr>
              <th>№</th>
              <th>Класс</th>
              <th>Инцидент</th>
              <th>Статус</th>
              <th>Затронуто</th>
              <th>Объявлен</th>
            </tr>
          </thead>
          <tbody>
            {data.map((row) => (
              <tr key={row.id}>
                <td>
                  <Link to={`/incidents/${row.id}`}>INC-{row.number}</Link>
                </td>
                <td>
                  <SeverityMark severity={row.severity} />
                </td>
                <td className={styles.text}>
                  {row.title}
                  <div className={styles.sub}>{row.section?.name ?? 'раздел не определён'}</div>
                </td>
                <td>
                  <StatusChip
                    label={INCIDENT_STATUS_LABELS[row.status]}
                    tone={INCIDENT_STATUS_TONES[row.status]}
                  />
                </td>
                <td>
                  {row.ticketCount} обр. · {row.companyCount} комп.
                </td>
                <td>
                  {dateTime.format(new Date(row.createdAt))}
                  <div className={styles.sub}>{row.declaredByName}</div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}
