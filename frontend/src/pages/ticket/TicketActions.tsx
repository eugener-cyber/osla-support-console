import { type SyntheticEvent, useState } from 'react';

import { failure } from '../../shared/lib/failure';
import { useReplyTicketMutation, useUpdateTicketMutation } from '../../app/api/consoleApi';
import {
  CLOSE_REASONS,
  FINAL_STATUSES,
  OPERATOR_TARGETS,
  WAITING_NOTE_MAX,
  type Ticket,
  TICKET_STATUS_LABELS,
  TICKET_TYPE_LABELS,
  TICKET_TYPES,
  type TicketStatus,
  type TicketType,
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
      <label htmlFor="reply-text">Ответ пользователю</label>
      <div className={styles.reply}>
        <textarea
          id="reply-text"
          value={text}
          onChange={(e) => {
            setText(e.target.value);
          }}
          rows={4}
        />
        <button
          type="submit"
          className="primary"
          aria-label="Отправить ответ"
          title="Отправить ответ"
          disabled={isLoading || text.trim() === ''}
        >
          <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
            <path d="M21 3L10 14M21 3l-7 18-4-7-7-4z" />
          </svg>
        </button>
      </div>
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
  onStatusSaved,
}: {
  ticket: Ticket;
  /** Статус сменился этим сохранением: после итогового доступ может пропасть (#285). */
  onStatusSaved: (status: TicketStatus) => void;
}) {
  const [status, setStatus] = useState<TicketStatus>(ticket.status);
  const [type, setType] = useState<TicketType>(ticket.type);
  const [reason, setReason] = useState('');
  const [note, setNote] = useState('');
  const [update, { isLoading, error }] = useUpdateTicketMutation();
  const options = [ticket.status, ...OPERATOR_TARGETS[ticket.status]];
  const statusChanged = status !== ticket.status;
  const typeChanged = type !== ticket.type;
  const needsReason = statusChanged && FINAL_STATUSES.has(status);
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
    });
    if (statusChanged && 'data' in result && result.data) {
      onStatusSaved(result.data.status);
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
      <button
        type="submit"
        className="primary"
        disabled={
          isLoading ||
          (!statusChanged && !typeChanged) ||
          (needsReason && reason === '') ||
          (needsNote && note.trim() === '')
        }
      >
        Сохранить
      </button>
      {error && (
        <p role="alert">
          {failure(error, 'Не удалось сохранить: сервер недоступен, попробуйте ещё раз.')}
        </p>
      )}
    </form>
  );
}
