import { useEffect, useRef, useState } from 'react';

import {
  useBulkTicketsMutation,
  useGetActiveIncidentsQuery,
  useGetProblemsQuery,
  useGetTicketAssigneesQuery,
} from '../../app/api/consoleApi';
import { roleLabel } from '../../app/router/access';
import {
  ASSIGNEE_NOTE_MAX,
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
import { duplicatesClosed, ticketsCount } from '../../shared/lib/format';
import styles from './TicketsPage.module.scss';

type Action = 'status' | 'incident' | 'problem' | 'merge' | 'assignee';

const ACTION_LABELS: Record<Action, string> = {
  status: 'Сменить статус',
  incident: 'Привязать к инциденту',
  problem: 'Привязать к проблеме',
  merge: 'Объединить в одно',
  assignee: 'Назначить исполнителя',
};

/** Выбранная строка очереди: для выбора основного при объединении (#277). */
export interface BulkRow {
  id: string;
  number: number;
  createdAt: string;
}

/** Основное по умолчанию — самое раннее обращение; при равном времени — с меньшим номером. */
function earliest(rows: readonly BulkRow[]): BulkRow | undefined {
  return [...rows].sort((a, b) => a.createdAt.localeCompare(b.createdAt) || a.number - b.number)[0];
}

/** В «Новое» не возвращается ничто — как на сервере. */
const TARGETS = TICKET_STATUSES.filter((status) => status !== 'new');

/**
 * Панель групповых действий (#267, ADR-0023): видна, когда в очереди что-то выбрано. Действие
 * применяется после подтверждения с числом обращений; итог — сколько сделано и почему отказали.
 * Привязка к инциденту и проблеме — только ролям, которым она доступна в карточке. Объединение
 * дублей (#277, ADR-0024) — тем же ролям, что смена статуса: из выбранных одно основное, остальные
 * закрываются как дубли; клиенту приходит одно письмо. Исполнителя меняет руководитель (#285, П5).
 */
export function BulkBar({
  ids,
  rows,
  canLink,
  canAssign,
  onDone,
  onRun,
  onClear,
}: {
  ids: string[];
  /** Выбранные строки в порядке `ids`. */
  rows: readonly BulkRow[];
  canLink: { incident: boolean; problem: boolean };
  canAssign: boolean;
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
  const [mainChoice, setMainChoice] = useState('');
  const [assignee, setAssignee] = useState('');
  const [assigneeNote, setAssigneeNote] = useState('');
  const [confirming, setConfirming] = useState(false);
  const [lost, setLost] = useState(false);
  const lostRef = useRef<HTMLParagraphElement>(null);
  const [apply, { isLoading, error }] = useBulkTicketsMutation();
  const { data: incidents = [] } = useGetActiveIncidentsQuery(undefined, {
    skip: action !== 'incident',
  });
  const { data: problems = [] } = useGetProblemsQuery(
    { open: true },
    { skip: action !== 'problem' },
  );
  const {
    data: staff,
    isError: staffFailed,
    refetch: reloadStaff,
  } = useGetTicketAssigneesQuery(undefined, {
    skip: action !== 'assignee',
    refetchOnMountOrArgChange: true,
  });
  // Общий список служит отбору очереди: в нём есть руководители и те, кто обращения больше не
  // ведёт (#326). Передать им нельзя.
  const people = (staff ?? []).filter((person) => person.active && person.role !== 'lead');
  const actions = (['status', 'incident', 'problem', 'merge', 'assignee'] as const).filter(
    (value) =>
      value === 'status' ||
      value === 'merge' ||
      (value === 'assignee' ? canAssign : canLink[value]),
  );
  // Выбор основного живёт, пока основное среди выбранных; иначе — самое раннее.
  const main = rows.find((row) => row.id === mainChoice) ?? earliest(rows);
  const final = FINAL_STATUSES.has(status);
  const chosenIncident = incidents.find((row) => row.id === incident);
  const chosenProblem = problems.find((row) => row.id === problem);
  const chosenPerson = people.find((person) => person.id === assignee);
  const ready =
    action === 'status'
      ? (!final || reason !== '') && (status !== 'waiting_staff' || note.trim() !== '')
      : action === 'incident'
        ? chosenIncident !== undefined
        : action === 'problem'
          ? chosenProblem !== undefined
          : action === 'assignee'
            ? chosenPerson !== undefined
            : main !== undefined && ids.length >= 2;
  if (confirming && !ready) {
    // Выбранное пропало из свежего списка: спрашивать уже не о чем.
    setConfirming(false);
    setLost(true);
  }
  if (lost && ready) {
    setLost(false);
  }
  useEffect(() => {
    // Окно подтверждения закрылось само: фокус с его кнопки пропал — ставим на пояснение.
    if (lost && document.activeElement === document.body) {
      lostRef.current?.focus();
    }
  }, [lost]);

  function request(): BulkRequest {
    if (action === 'incident') {
      return { action, ids, incident };
    }
    if (action === 'problem') {
      return { action, ids, problem };
    }
    if (action === 'merge') {
      // Кнопка без основного неактивна (`ready`); `main` здесь всегда есть.
      const target = main?.id ?? '';
      return { action, ids: ids.filter((id) => id !== target), main: target };
    }
    if (action === 'assignee') {
      return { action, ids, assignee, assigneeNote: assigneeNote.trim() };
    }
    return {
      action: 'status',
      ids,
      status,
      closeReason: final ? reason : undefined,
      waitingNote: status === 'waiting_staff' ? note : undefined,
    };
  }

  function question(): string {
    const count = ticketsCount(ids.length);
    if (action === 'merge' && main) {
      return `Объединить ${count} в № ${String(main.number)}? Основное остаётся, ${duplicatesClosed(ids.length - 1)}, клиенту придёт письмо.`;
    }
    if (action === 'incident' && chosenIncident) {
      const label = `INC-${String(chosenIncident.number)}`;
      return `Привязать ${count} к ${label}? Они перейдут в «Ждём специалиста» с заметкой «Инцидент ${label}».`;
    }
    if (action === 'problem' && chosenProblem) {
      const label = `P-${String(chosenProblem.number)}`;
      return `Привязать ${count} к ${label}? Они перейдут в «Ждём специалиста» с заметкой «Проблема ${label}».`;
    }
    if (action === 'assignee' && chosenPerson) {
      return `Передать ${count}? Новый исполнитель — ${chosenPerson.fullName} (${roleLabel(chosenPerson.role)}).`;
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
        // Любая правка формы: человек уже занялся выбором, пояснение о пропавшем не нужно.
        <div
          className={styles.bulkForm}
          onChange={() => {
            setLost(false);
          }}
        >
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
          {action === 'merge' && main && ids.length >= 2 && (
            <label>
              Основное обращение{' '}
              <select
                value={main.id}
                onChange={(e) => {
                  setMainChoice(e.target.value);
                }}
              >
                {rows.map((row) => (
                  <option key={row.id} value={row.id}>
                    № {row.number}
                  </option>
                ))}
              </select>
            </label>
          )}
          {action === 'merge' && ids.length < 2 && (
            <span className={styles.sub}>Выберите два обращения или больше.</span>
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
          {action === 'assignee' && (
            <>
              <label>
                Новый исполнитель{' '}
                <select
                  value={assignee}
                  onChange={(e) => {
                    setAssignee(e.target.value);
                  }}
                >
                  <option value="">Выберите…</option>
                  {people.map((person) => (
                    <option key={person.id} value={person.id}>
                      {person.fullName} ({roleLabel(person.role)})
                    </option>
                  ))}
                </select>
              </label>
              {staffFailed && (
                <>
                  <span role="alert">Не удалось загрузить список сотрудников.</span>
                  <button type="button" onClick={() => void reloadStaff()}>
                    Загрузить ещё раз
                  </button>
                </>
              )}
              <label>
                Заметка исполнителю, необязательно{' '}
                <input
                  value={assigneeNote}
                  maxLength={ASSIGNEE_NOTE_MAX}
                  onChange={(e) => {
                    setAssigneeNote(e.target.value);
                  }}
                />
              </label>
              <span className={styles.sub}>
                Одна для всех; если обращение уже у этого сотрудника, не запишется. Без номеров
                проблем и инцидентов.
              </span>
            </>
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
      {lost && (
        <p role="alert" tabIndex={-1} ref={lostRef}>
          Выбранного больше нет в списке. Проверьте выбор и примените ещё раз.
        </p>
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
        {unchanged > 0 && ` (из них без изменений: ${String(unchanged)})`}. Не удалось:{' '}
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
