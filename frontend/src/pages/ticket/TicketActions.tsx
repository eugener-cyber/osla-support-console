import { type SyntheticEvent, useState } from 'react';

import { failure } from '../../shared/lib/failure';
import {
  useReplyTicketMutation,
  useGetTicketTransferQuery,
  useUpdateTicketMutation,
} from '../../app/api/consoleApi';
import {
  CLOSE_REASONS,
  FINAL_STATUSES,
  OPERATOR_TARGETS,
  WAITING_NOTE_MAX,
  type Ticket,
  TICKET_QUEUE_LABELS,
  TICKET_STATUS_LABELS,
  TICKET_TYPE_LABELS,
  TICKET_TYPES,
  type TicketQueue,
  type TicketStatus,
  type TicketType,
  TRANSFER_NOTE_MAX,
} from '../../entities/ticket/model';
import styles from './TicketPage.module.scss';

/**
 * Ответ пользователю. Текст хранит карточка: блок инцидента вставляет в него шаблон (#249).
 */
export function ReplyForm({
  ticketId,
  text,
  setText,
}: {
  ticketId: string;
  text: string;
  setText: (text: string) => void;
}) {
  const [reply, { isLoading, isError }] = useReplyTicketMutation();

  async function submit(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    const result = await reply({ id: ticketId, text });
    if (!('error' in result)) {
      setText('');
    }
  }

  return (
    <form onSubmit={(event) => void submit(event)} className={styles.panel}>
      <label>
        Ответ пользователю
        <textarea
          value={text}
          onChange={(e) => {
            setText(e.target.value);
          }}
          rows={4}
        />
      </label>
      <button type="submit" className="primary" disabled={isLoading || text.trim() === ''}>
        Отправить ответ
      </button>
      {isError && <p role="alert">Не удалось отправить ответ.</p>}
    </form>
  );
}

/**
 * Статус и тип обращения (#236). Отправляется только изменённое: сервер не принимает переход в
 * тот же статус. В списке — текущий статус и разрешённые переходы (`OPERATOR_TARGETS`); причина
 * выбирается при переходе в «Решено» или «Закрыто», заметка — при переходе в «Ждём специалиста».
 */
export function StatusForm({
  ticket,
  onSaved,
}: {
  ticket: Ticket;
  /** Что сохранено: после решения и передачи доступ к обращению может пропасть (#285). */
  onSaved: (saved: { status: TicketStatus; movedTo: TicketQueue | null }) => void;
}) {
  const [status, setStatus] = useState<TicketStatus>(ticket.status);
  const [type, setType] = useState<TicketType>(ticket.type);
  const [reason, setReason] = useState('');
  const [note, setNote] = useState('');
  const [transferNote, setTransferNote] = useState('');
  const [update, { isLoading, error }] = useUpdateTicketMutation();
  const options = [ticket.status, ...OPERATOR_TARGETS[ticket.status]];
  const statusChanged = status !== ticket.status;
  const typeChanged = type !== ticket.type;
  const needsReason = statusChanged && FINAL_STATUSES.has(status);
  // Куда уйдёт обращение (П4): спрашиваем заново при каждом выборе типа — правила и нагрузка меняются.
  const preview = useGetTicketTransferQuery(
    { id: ticket.id, type },
    { skip: !typeChanged, refetchOnMountOrArgChange: true },
  );
  const transfer = typeChanged && !preview.isFetching ? preview.currentData : undefined;
  const moves = transfer?.moves === true;
  // Заметка нужна при переходе в «Ждём специалиста» (#225); видят её только сотрудники.
  const needsNote = statusChanged && status === 'waiting_staff';
  // У закрытого обращения тип не меняется: на сервере это отказ.
  const typeLocked = ticket.status === 'closed';

  async function submit(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    const result = await update({
      id: ticket.id,
      status: statusChanged ? status : undefined,
      type: typeChanged ? type : undefined,
      closeReason: needsReason ? reason : undefined,
      waitingNote: needsNote ? note.trim() : undefined,
      transferNote: moves ? transferNote.trim() : undefined,
      transferQueue: transfer?.queue,
    });
    if ('data' in result && result.data) {
      onSaved({ status: result.data.status, movedTo: moves ? result.data.queue : null });
    } else if (typeChanged) {
      // Отказ мог быть из-за сменившихся правил: показать, куда обращение уйдёт теперь.
      void preview.refetch();
    }
  }

  return (
    <form onSubmit={(event) => void submit(event)} className={styles.panel}>
      <label>
        Статус{' '}
        <select
          value={status}
          onChange={(e) => {
            setStatus(options.find((s) => s === e.target.value) ?? status);
          }}
        >
          {options.map((value) => (
            <option key={value} value={value}>
              {TICKET_STATUS_LABELS[value]}
            </option>
          ))}
        </select>
      </label>{' '}
      <label>
        Тип{' '}
        <select
          value={type}
          disabled={typeLocked}
          onChange={(e) => {
            setType(TICKET_TYPES.find((t) => t === e.target.value) ?? type);
          }}
        >
          {TICKET_TYPES.map((value) => (
            <option key={value} value={value}>
              {TICKET_TYPE_LABELS[value]}
            </option>
          ))}
        </select>
      </label>
      {needsReason && (
        <div>
          <label>
            Причина закрытия{' '}
            <select
              value={reason}
              onChange={(e) => {
                setReason(e.target.value);
              }}
              required
            >
              <option value="">Выберите причину</option>
              {CLOSE_REASONS.map((value) => (
                <option key={value} value={value}>
                  {value}
                </option>
              ))}
            </select>
          </label>
        </div>
      )}
      {needsNote && (
        <div>
          <label>
            Кого или чего ждём{' '}
            <input
              value={note}
              maxLength={WAITING_NOTE_MAX}
              placeholder="например: инженер L3, исправление в релизе"
              onChange={(e) => {
                setNote(e.target.value);
              }}
              required
            />
          </label>
          <div className={styles.sub}>Видят только сотрудники; пользователь видит «В работе».</div>
        </div>
      )}
      {typeChanged && preview.isFetching && <p role="status">Проверяем, куда уйдёт обращение…</p>}
      {typeChanged && !preview.isFetching && preview.isError && (
        <p role="alert">
          {failure(preview.error, 'Не удалось узнать, куда уйдёт обращение: выберите тип ещё раз.')}
        </p>
      )}
      {transfer && moves && (
        <div>
          <p role="status">
            Обращение уйдёт: {TICKET_QUEUE_LABELS[transfer.queue]}, исполнитель{' '}
            {transfer.assigneeName ?? 'не назначен'}.
          </p>
          <label>
            Почему передаёте{' '}
            <input
              value={transferNote}
              maxLength={TRANSFER_NOTE_MAX}
              placeholder="например: ошибка при загрузке, а не вопрос о настройке"
              onChange={(e) => {
                setTransferNote(e.target.value);
              }}
              required
            />
          </label>
          <div className={styles.sub}>
            Увидит новый исполнитель, пользователь — нет. Без номеров проблем и инцидентов.
          </div>
        </div>
      )}
      <button
        type="submit"
        className="primary"
        disabled={
          isLoading ||
          (!statusChanged && !typeChanged) ||
          (typeChanged && !transfer) ||
          (moves && transferNote.trim() === '') ||
          (needsReason && reason === '') ||
          (needsNote && note.trim() === '')
        }
      >
        {moves ? 'Сохранить и передать' : 'Сохранить'}
      </button>
      {error && (
        <p role="alert">
          {failure(error, 'Не удалось сохранить: сервер недоступен, попробуйте ещё раз.')}
        </p>
      )}
    </form>
  );
}
