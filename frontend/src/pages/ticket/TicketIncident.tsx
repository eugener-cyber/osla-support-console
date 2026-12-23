import { Link } from 'react-router';

import {
  useGetActiveIncidentsQuery,
  useGetMeQuery,
  useSetTicketIncidentMutation,
} from '../../app/api/consoleApi';
import { section } from '../../app/router/access';
import { INCIDENT_ENDED, INCIDENT_STATUS_LABELS } from '../../entities/incident/model';
import { FINAL_STATUSES, type Ticket } from '../../entities/ticket/model';
import { failure } from '../../shared/lib/failure';
import { SeverityMark } from '../incidents/IncidentsPage';
import styles from './TicketPage.module.scss';

/**
 * Инцидент SEV у обращения (#249, ADR-0021). Привязка переводит обращение в «Ждём специалиста»,
 * отвязка возвращает в работу. Обращение относится либо к проблеме, либо к инциденту. У
 * привязанного обращения виден шаблон ответа: его можно вставить в ответ пользователю.
 */
export function TicketIncident({
  ticket,
  onInsert,
}: {
  ticket: Ticket;
  onInsert: (template: string) => void;
}) {
  const { data: me } = useGetMeQuery(undefined);
  const allowed =
    me !== undefined && (section('incidents').roles as readonly string[]).includes(me.role);
  const open = !FINAL_STATUSES.has(ticket.status);
  const offer = allowed && ticket.incident === null && ticket.problem === null && open;
  // Тот же запрос, что у баннера в шапке: второго запроса нет.
  const { data: active = [] } = useGetActiveIncidentsQuery(undefined, { skip: !offer });
  const [save, { isLoading, error }] = useSetTicketIncidentMutation();

  if (!allowed) {
    return null;
  }
  const link = (incident: string | null) => {
    void save({ id: ticket.id, incident });
  };
  const { incident } = ticket;

  return (
    <section aria-labelledby="incident" className={styles.panel}>
      <h2 id="incident">Инцидент</h2>
      {incident !== null ? (
        <>
          <p>
            <Link to={`/incidents/${incident.id}`}>
              INC-{incident.number} · {incident.title}
            </Link>{' '}
            <SeverityMark severity={incident.severity} /> ·{' '}
            {INCIDENT_STATUS_LABELS[incident.status]}{' '}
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
          {INCIDENT_ENDED.has(incident.status) ? (
            open && (
              <p className={styles.sub}>
                Инцидент завершён, а обращение снова открыто. Отвяжите его, чтобы работать с ним
                отдельно или привязать к проблеме.
              </p>
            )
          ) : incident.template === '' ? (
            <p className={styles.sub}>Шаблона ответа у инцидента пока нет.</p>
          ) : (
            <>
              <p className={styles.sub}>Шаблон ответа:</p>
              <p className={styles.template}>{incident.template}</p>
              <button
                type="button"
                onClick={() => {
                  onInsert(incident.template);
                }}
              >
                Вставить шаблон в ответ
              </button>
            </>
          )}
        </>
      ) : ticket.problem !== null ? (
        <p className={styles.sub}>
          Обращение привязано к проблеме P-{ticket.problem.number}: обращение относится либо к
          проблеме, либо к инциденту. Чтобы привязать к инциденту, сначала отвяжите от проблемы.
        </p>
      ) : !open ? (
        <p className={styles.sub}>Решённое или закрытое обращение к инциденту не привязывается.</p>
      ) : active.length === 0 ? (
        <p className={styles.sub}>Активных инцидентов нет.</p>
      ) : (
        <>
          <p className={styles.sub}>
            Если обращение — из-за идущего сбоя, привяжите его: оно перейдёт в «Ждём специалиста», а
            клиент получит сообщения о ходе работ и итог.
          </p>
          <ul aria-label="Активные инциденты">
            {active.map((row) => (
              <li key={row.id}>
                INC-{row.number} · <SeverityMark severity={row.severity} /> · {row.title}{' '}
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
        </>
      )}
      {error && <p role="alert">{failure(error, 'Не удалось изменить привязку.')}</p>}
    </section>
  );
}
