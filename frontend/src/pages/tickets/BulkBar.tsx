import { useState } from 'react';

import {
  useBulkTicketsMutation,
  useGetActiveIncidentsQuery,
  useGetProblemsQuery,
} from '../../app/api/consoleApi';
import {
  BULK_LIMIT,
  type BulkRequest,
  type BulkResult,
  CLOSE_REASONS,
  FINAL_STATUSES,
  TICKET_STATUS_LABELS,
  TICKET_STATUSES,
  type TicketStatus,
  WAITING_NOTE_MAX,
} from '../../entities/ticket/model';
import { failure } from '../../shared/lib/failure';
import { ticketsCount } from '../../shared/lib/format';
import styles from './TicketsPage.module.scss';

type Action = 'status' | 'incident' | 'problem';

const ACTION_LABELS: Record<Action, string> = {
  status: 'Сменить статус',
  incident: 'Привязать к инциденту',
  problem: 'Привязать к проблеме',
};

/** В «Новое» не возвращается ничто — как на сервере. */
const TARGETS = TICKET_STATUSES.filter((status) => status !== 'new');

/**
 * Панель групповых действий (#267, ADR-0023): видна, когда в очереди что-то выбрано. Действие
 * применяется после подтверждения с числом обращений; итог — сколько сделано и почему отказали.
 * Привязка к инциденту и проблеме — только ролям, которым она доступна в карточке.
 */
export function BulkBar({
  ids,
  canLink,
  onDone,
  onRun,
  onClear,
}: {
  ids: string[];
  canLink: { incident: boolean; problem: boolean };
  onDone: (result: BulkResult) => void;
  /** Перед новым применением: страница убирает итог прошлого (#280). */
  onRun: () => void;
  onClear: () => void;
}) {
  const [action, setAction] = useState<Action>('status');
  const [status, setStatus] = useState<TicketStatus>('resolved');
  const [reason, setReason] = useState('');
  const [note, setNote] = useState('');
  const [incident, setIncident] = useState('');
  const [problem, setProblem] = useState('');
  const [confirming, setConfirming] = useState(false);
  const [apply, { isLoading, error }] = useBulkTicketsMutation();
  const { data: incidents = [] } = useGetActiveIncidentsQuery(undefined, {
    skip: action !== 'incident',
  });
  const { data: problems = [] } = useGetProblemsQuery(
    { open: true },
    { skip: action !== 'problem' },
  );
  const actions = (['status', 'incident', 'problem'] as const).filter(
    (value) => value === 'status' || canLink[value],
  );
  const final = FINAL_STATUSES.has(status);
  const chosenIncident = incidents.find((row) => row.id === incident);
  const chosenProblem = problems.find((row) => row.id === problem);
  const ready =
    action === 'status'
      ? (!final || reason !== '') && (status !== 'waiting_staff' || note.trim() !== '')
      : action === 'incident'
        ? chosenIncident !== undefined
        : chosenProblem !== undefined;

  function request(): BulkRequest {
    if (action === 'incident') {
      return { action, ids, incident };
    }
    if (action === 'problem') {
      return { action, ids, problem };
    }
    return {
      action,
      ids,
      status,
      closeReason: final ? reason : undefined,
      waitingNote: status === 'waiting_staff' ? note : undefined,
    };
  }

  function question(): string {
    const count = ticketsCount(ids.length);
    if (action === 'incident' && chosenIncident) {
      const label = `INC-${String(chosenIncident.number)}`;
      return `Привязать ${count} к ${label}? Они перейдут в «Ждём специалиста» с заметкой «Инцидент ${label}».`;
    }
    if (action === 'problem' && chosenProblem) {
      const label = `P-${String(chosenProblem.number)}`;
      return `Привязать ${count} к ${label}? Они перейдут в «Ждём специалиста» с заметкой «Проблема ${label}».`;
    }
    const tail = final ? ` с причиной «${reason}»` : '';
    return `Перевести ${count} в «${TICKET_STATUS_LABELS[status]}»${tail}?`;
  }

  async function run() {
    onRun();
    const outcome = await apply(request());
    setConfirming(false);
    if (outcome.data) {
      onDone(outcome.data);
    }
  }

  return (
    <section className={styles.bulk} aria-label="Групповое действие">
      <p>
        <strong>
          Выбрано: {ids.length} из {BULK_LIMIT}
        </strong>{' '}
        <button type="button" onClick={onClear}>
          Снять выбор
        </button>
      </p>
      {ids.length > 0 && !confirming && (
        <div className={styles.bulkForm}>
          <label>
            Действие{' '}
            <select
              value={action}
              onChange={(e) => {
                setAction(e.target.value as Action);
              }}
            >
              {actions.map((value) => (
                <option key={value} value={value}>
                  {ACTION_LABELS[value]}
                </option>
              ))}
            </select>
          </label>
          {action === 'status' && (
            <>
              <label>
                Новый статус{' '}
                <select
                  value={status}
                  onChange={(e) => {
                    setStatus(e.target.value as TicketStatus);
                  }}
                >
                  {TARGETS.map((value) => (
                    <option key={value} value={value}>
                      {TICKET_STATUS_LABELS[value]}
                    </option>
                  ))}
                </select>
              </label>
              {final && (
                <label>
                  Причина{' '}
                  <select
                    value={reason}
                    onChange={(e) => {
                      setReason(e.target.value);
                    }}
                  >
                    <option value="">Выберите…</option>
                    {CLOSE_REASONS.map((value) => (
                      <option key={value} value={value}>
                        {value}
                      </option>
                    ))}
                  </select>
                </label>
              )}
              {status === 'waiting_staff' && (
                <label>
                  Заметка, кого ждём, — одна для всех выбранных{' '}
                  <input
                    value={note}
                    maxLength={WAITING_NOTE_MAX}
                    onChange={(e) => {
                      setNote(e.target.value);
                    }}
                  />
                </label>
              )}
            </>
          )}
          {action === 'incident' && (
            <label>
              Инцидент{' '}
              <select
                value={incident}
                onChange={(e) => {
                  setIncident(e.target.value);
                }}
              >
                <option value="">
                  {incidents.length === 0 ? 'Активных инцидентов нет' : 'Выберите…'}
                </option>
                {incidents.map((row) => (
                  <option key={row.id} value={row.id}>
                    INC-{row.number} · {row.title}
                  </option>
                ))}
              </select>
            </label>
          )}
          {action === 'problem' && (
            <label>
              Проблема{' '}
              <select
                value={problem}
                onChange={(e) => {
                  setProblem(e.target.value);
                }}
              >
                <option value="">
                  {problems.length === 0 ? 'Открытых проблем нет' : 'Выберите…'}
                </option>
                {problems.map((row) => (
                  <option key={row.id} value={row.id}>
                    P-{row.number} · {row.title}
                  </option>
                ))}
              </select>
            </label>
          )}
          <button
            type="button"
            disabled={!ready}
            onClick={() => {
              setConfirming(true);
            }}
          >
            Применить к {ticketsCount(ids.length)}
          </button>
        </div>
      )}
      {confirming && (
        <div role="alertdialog" aria-label="Подтверждение" className={styles.bulkForm}>
          <p>{question()}</p>
          <button type="button" disabled={isLoading} onClick={() => void run()}>
            Да, применить
          </button>
          <button
            type="button"
            disabled={isLoading}
            onClick={() => {
              setConfirming(false);
            }}
          >
            Отмена
          </button>
        </div>
      )}
      {error !== undefined && (
        <p role="alert">{failure(error, 'Не удалось применить действие.')}</p>
      )}
    </section>
  );
}

/**
 * Итог группового действия: сколько сделано и почему отказали остальные. Выводится в постоянную
 * живую область страницы (#280), поэтому своей роли не имеет.
 */
export function BulkOutcome({ result, onClose }: { result: BulkResult; onClose: () => void }) {
  const unchanged = result.done.filter((row) => row.unchanged).length;
  return (
    <div className={styles.bulk}>
      <p>
        Сделано: {result.done.length}
        {unchanged > 0 && ` (уже были привязаны: ${String(unchanged)})`}. Не удалось:{' '}
        {result.failed.length}.
      </p>
      {result.failed.length > 0 && (
        <ul aria-label="Отказы">
          {result.failed.map((row) => (
            <li key={row.id}>
              {row.number === null ? 'Обращение' : `№ ${String(row.number)}`}: {row.reason}
            </li>
          ))}
        </ul>
      )}
      <button type="button" onClick={onClose}>
        Скрыть итог
      </button>
    </div>
  );
}
