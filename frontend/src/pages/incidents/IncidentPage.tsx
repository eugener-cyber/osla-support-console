import { type SyntheticEvent, useState } from 'react';
import { Link, useParams } from 'react-router';

import {
  useCancelIncidentMutation,
  useGetIncidentQuery,
  useGetMeQuery,
  usePostIncidentUpdateMutation,
  useResolveIncidentMutation,
  useUpdateIncidentMutation,
} from '../../app/api/consoleApi';
import { managesIncidents } from '../../app/router/access';
import {
  type Incident,
  INCIDENT_ENDED,
  INCIDENT_STATUS_LABELS,
  INCIDENT_STATUS_TONES,
  INCIDENT_TARGETS,
  type IncidentChange,
  type IncidentStatus,
  type IncidentUpdate,
} from '../../entities/incident/model';
import { FINAL_STATUSES, TICKET_STATUS_LABELS } from '../../entities/ticket/model';
import { failure, SERVER_DOWN } from '../../shared/lib/failure';
import { dateTime } from '../../shared/lib/format';
import { StatusChip } from '../../shared/ui/StatusChip';
import { IncidentFields, SeverityMark } from './IncidentsPage';
import styles from './IncidentsPage.module.scss';

/** Предел текста ответа — как у сервера (MAX_TEXT в support/api/tickets.py). */
const REPLY_MAX = 10_000;

const FEED_LABELS: Record<IncidentUpdate['kind'], string> = {
  update: 'Ход работ',
  resolution: 'Итог',
  cancel: 'Отмена',
};

/** Текст, класс, раздел и проблема инцидента. */
function TextForm({ incident }: { incident: Incident }) {
  const initial = {
    severity: incident.severity,
    title: incident.title,
    notice: incident.notice,
    description: incident.description,
    template: incident.template,
    section: incident.section?.code ?? '',
    problem: incident.problem?.id ?? '',
  };
  const [values, setValues] = useState(initial);
  const [update, { isLoading, error }] = useUpdateIncidentMutation();
  const changed = (Object.keys(initial) as (keyof typeof initial)[]).some(
    (key) => values[key] !== initial[key],
  );

  async function submit(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    const change: IncidentChange = { id: incident.id };
    if (values.severity !== initial.severity) change.severity = values.severity;
    if (values.title !== initial.title) change.title = values.title.trim();
    if (values.notice !== initial.notice) change.notice = values.notice.trim();
    if (values.description !== initial.description) change.description = values.description;
    if (values.template !== initial.template) change.template = values.template;
    if (values.section !== initial.section) {
      change.section = values.section === '' ? null : values.section;
    }
    if (values.problem !== initial.problem) {
      change.problem = values.problem === '' ? null : values.problem;
    }
    await update(change);
  }

  return (
    <form
      aria-label="Текст инцидента"
      className={styles.form}
      onSubmit={(event) => void submit(event)}
    >
      <IncidentFields
        values={values}
        currentSection={incident.section?.code}
        currentProblem={incident.problem}
        onChange={(patch) => {
          setValues({ ...values, ...patch });
        }}
      />{' '}
      <button
        type="submit"
        disabled={
          isLoading || !changed || values.title.trim() === '' || values.notice.trim() === ''
        }
      >
        Сохранить
      </button>
      {error && <p role="alert">{failure(error, 'Не удалось сохранить инцидент.')}</p>}
    </form>
  );
}

/** Статус по разрешённым переходам; «Завершён» — только через «Закрыть». */
function StatusForm({ incident }: { incident: Incident }) {
  const targets = INCIDENT_TARGETS[incident.status];
  const [target, setTarget] = useState<IncidentStatus | ''>('');
  const [update, { isLoading, error }] = useUpdateIncidentMutation();
  if (targets.length === 0) {
    return null;
  }
  return (
    <form
      aria-label="Статус инцидента"
      onSubmit={(event) => {
        event.preventDefault();
        if (target === 'investigating' || target === 'identified' || target === 'monitoring') {
          void update({ id: incident.id, status: target });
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
              {INCIDENT_STATUS_LABELS[value]}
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

/** Сколько открытых обращений получат сообщение: видимые плюс невидимые, поэтому «до». */
function recipients(incident: Incident): string {
  const open = incident.tickets.filter((ticket) => !FINAL_STATUSES.has(ticket.status)).length;
  return `${incident.hiddenTickets > 0 ? 'до ' : ''}${String(open + incident.hiddenTickets)}`;
}

/** «Сообщить о ходе работ»: ответ во все открытые обращения, статусы не меняются. */
function ProgressForm({ incident }: { incident: Incident }) {
  const [text, setText] = useState('');
  const [confirming, setConfirming] = useState(false);
  const [post, { data, isLoading, error }] = usePostIncidentUpdateMutation();
  const last = data?.updates.at(-1);
  return (
    <form
      aria-label="Сообщить о ходе работ"
      className={styles.form}
      onSubmit={(event) => {
        event.preventDefault();
        if (!confirming) {
          setConfirming(true);
          return;
        }
        setConfirming(false);
        void post({ id: incident.id, message: text.trim() }).then((result) => {
          if ('data' in result) {
            setText('');
          }
        });
      }}
    >
      <h2>Сообщить о ходе работ</h2>
      <p className={styles.sub}>
        Ответ уйдёт во все открытые привязанные обращения. Их статусы не изменятся.
      </p>
      <textarea
        aria-label="Текст сообщения"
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
          Сообщение уйдёт клиентам, обращений: {recipients(incident)}. Отменить это нельзя.{' '}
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
        <div>
          <button type="submit" className="primary" disabled={isLoading || text.trim() === ''}>
            Отправить сообщение
          </button>
        </div>
      )}
      {last && (
        <p role="status">
          Сообщение ушло в {last.sent} обращ.
          {last.skipped > 0 &&
            `; пропущено ${String(last.skipped)}: компания удалена или автор заблокирован`}
          .
        </p>
      )}
      {error && <p role="alert">{failure(error, 'Не удалось отправить сообщение.')}</p>}
    </form>
  );
}

/** «Закрыть»: только из «Восстановлено, проверяем» и с отметкой проверки. */
function ResolveForm({ incident }: { incident: Incident }) {
  const [text, setText] = useState('');
  const [verified, setVerified] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [resolve, { isLoading, error }] = useResolveIncidentMutation();
  return (
    <form
      aria-label="Закрыть инцидент"
      className={styles.form}
      onSubmit={(event) => {
        event.preventDefault();
        if (!confirming) {
          setConfirming(true);
          return;
        }
        setConfirming(false);
        void resolve({ id: incident.id, message: text.trim(), verified });
      }}
    >
      <h2>Закрыть инцидент</h2>
      <p className={styles.sub}>
        Итоговый ответ уйдёт во все открытые привязанные обращения, и они перейдут в «Решено» с
        причиной «Исправлено».
      </p>
      <textarea
        aria-label="Итоговый текст"
        value={text}
        rows={3}
        maxLength={REPLY_MAX}
        onChange={(e) => {
          setText(e.target.value);
          setConfirming(false);
        }}
      />
      <label>
        <input
          type="checkbox"
          checked={verified}
          onChange={(e) => {
            setVerified(e.target.checked);
            setConfirming(false);
          }}
        />{' '}
        Восстановление проверено
      </label>
      {confirming ? (
        <p role="group" aria-label="Подтверждение">
          Итог уйдёт клиентам, обращений: {recipients(incident)}. Инцидент закроется, отменить это
          нельзя.{' '}
          <button type="submit" className="primary" disabled={isLoading}>
            Подтвердить закрытие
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
        <div>
          <button
            type="submit"
            className="primary"
            disabled={isLoading || text.trim() === '' || !verified}
          >
            Закрыть инцидент
          </button>
        </div>
      )}
      {error && <p role="alert">{failure(error, 'Не удалось закрыть инцидент.')}</p>}
    </form>
  );
}

/** Отменить ошибочно объявленный инцидент: без сообщений клиентам и без открытых обращений. */
function CancelForm({ incident }: { incident: Incident }) {
  const [reason, setReason] = useState('');
  const [cancel, { isLoading, error }] = useCancelIncidentMutation();
  return (
    <form
      aria-label="Отменить инцидент"
      className={styles.form}
      onSubmit={(event) => {
        event.preventDefault();
        void cancel({ id: incident.id, reason: reason.trim() });
      }}
    >
      <h2>Отменить инцидент</h2>
      <p className={styles.sub}>
        Если инцидент объявлен по ошибке. Клиентам ничего не уйдёт; открытые обращения нужно сначала
        отвязать.
      </p>
      <label>
        Причина{' '}
        <input
          value={reason}
          maxLength={500}
          onChange={(e) => {
            setReason(e.target.value);
          }}
        />
      </label>{' '}
      <button type="submit" disabled={isLoading || reason.trim() === ''}>
        Отменить инцидент
      </button>
      {error && <p role="alert">{failure(error, 'Не удалось отменить инцидент.')}</p>}
    </form>
  );
}

/** Карточка инцидента (#249): текст, статус, обращения, лента и сообщения клиентам. */
export function IncidentPage() {
  const { incidentId = '' } = useParams();
  const { data: me } = useGetMeQuery(undefined);
  const { data: incident, isError, error } = useGetIncidentQuery(incidentId);

  if (isError) {
    return <p role="alert">{failure(error, `Не удалось загрузить инцидент: ${SERVER_DOWN}`)}</p>;
  }
  if (!incident) {
    return <p>Загрузка…</p>;
  }
  const manager = managesIncidents(me?.role) && !INCIDENT_ENDED.has(incident.status);
  return (
    <section aria-label={`Инцидент INC-${String(incident.number)}`}>
      <p>
        <Link to="/incidents">← Инциденты</Link>
      </p>
      <h1>
        INC-{incident.number} · {incident.title}
      </h1>
      <p>
        <SeverityMark severity={incident.severity} />{' '}
        <StatusChip
          label={INCIDENT_STATUS_LABELS[incident.status]}
          tone={INCIDENT_STATUS_TONES[incident.status]}
        />{' '}
        <span className={styles.sub}>
          {incident.section?.name ?? 'раздел не определён'} · объявил {incident.declaredByName},{' '}
          {dateTime.format(new Date(incident.createdAt))}
          {incident.endedAt && ` · завершён ${dateTime.format(new Date(incident.endedAt))}`}
        </span>
      </p>
      {incident.problem && (
        <p>
          Причина в продукте:{' '}
          <Link to={`/problems/${incident.problem.id}`}>
            P-{incident.problem.number} · {incident.problem.title}
          </Link>
        </p>
      )}
      <p>
        <strong>Плашка в продукте:</strong> {incident.notice}
      </p>
      {incident.description && <p>{incident.description}</p>}
      {incident.template && (
        <>
          <h2>Шаблон ответа</h2>
          <p className={styles.pre}>{incident.template}</p>
        </>
      )}
      {manager && (
        <>
          <TextForm
            key={[
              incident.severity,
              incident.title,
              incident.notice,
              incident.description,
              incident.template,
              incident.section?.code,
              incident.problem?.id,
            ].join('|')}
            incident={incident}
          />
          <StatusForm key={incident.status} incident={incident} />
        </>
      )}

      <h2>Связанные обращения</h2>
      {incident.tickets.length === 0 ? (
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
            {incident.tickets.map((ticket) => (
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
      {incident.hiddenTickets > 0 && (
        <p className={styles.sub}>
          И ещё {incident.hiddenTickets} обращ. в {incident.hiddenCompanies} комп. — не из вашего
          портфеля.
        </p>
      )}

      <h2>Лента</h2>
      {incident.updates.length === 0 ? (
        <p className={styles.sub}>Сообщений пока не было.</p>
      ) : (
        <ul className={styles.feed} aria-label="Лента инцидента">
          {incident.updates.map((update, index) => (
            // Лента только дополняется (триггер на сервере): порядковый номер — устойчивый ключ.
            <li key={index}>
              <strong>{FEED_LABELS[update.kind]}</strong>{' '}
              <span className={styles.sub}>
                {update.authorName}, {dateTime.format(new Date(update.createdAt))}
                {update.kind !== 'cancel' &&
                  ` · отправлено ${String(update.sent)}, пропущено ${String(update.skipped)}`}
              </span>
              <p>{update.text}</p>
            </li>
          ))}
        </ul>
      )}

      {manager && <ProgressForm incident={incident} />}
      {manager && incident.status === 'monitoring' && <ResolveForm incident={incident} />}
      {manager && <CancelForm incident={incident} />}
    </section>
  );
}
