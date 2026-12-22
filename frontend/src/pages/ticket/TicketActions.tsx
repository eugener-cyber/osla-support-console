import { type SyntheticEvent, useState } from 'react';

import { failure } from '../../shared/lib/failure';
import { useReplyTicketMutation, useUpdateTicketMutation } from '../../app/api/consoleApi';
import {
  CLOSE_REASONS,
  FINAL_STATUSES,
  WAITING_NOTE_MAX,
  type Ticket,
  TICKET_STATUS_LABELS,
  TICKET_STATUSES,
  TICKET_TYPE_LABELS,
  TICKET_TYPES,
  type TicketStatus,
  type TicketType,
} from '../../entities/ticket/model';
import styles from './TicketPage.module.scss';

export function ReplyForm({ ticketId }: { ticketId: string }) {
  const [text, setText] = useState('');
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

export function StatusForm({ ticket }: { ticket: Ticket }) {
  const [status, setStatus] = useState<TicketStatus>(ticket.status);
  const [type, setType] = useState<TicketType>(ticket.type);
  const [reason, setReason] = useState(ticket.closeReason ?? '');
  const [note, setNote] = useState('');
  const [update, { isLoading, error }] = useUpdateTicketMutation();
  const needsReason = FINAL_STATUSES.has(status);
  // Заметка нужна при переходе в «Ждём специалиста» (#225); видят её только сотрудники.
  const needsNote = status === 'waiting_staff' && ticket.status !== 'waiting_staff';
  const unchanged =
    status === ticket.status &&
    type === ticket.type &&
    (!needsReason || reason === (ticket.closeReason ?? ''));

  async function submit(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    await update({
      id: ticket.id,
      status,
      type,
      closeReason: needsReason ? reason : undefined,
      waitingNote: needsNote ? note.trim() : undefined,
    });
  }

  return (
    <form onSubmit={(event) => void submit(event)} className={styles.panel}>
      <label>
        Статус{' '}
        <select
          value={status}
          onChange={(e) => {
            setStatus(TICKET_STATUSES.find((s) => s === e.target.value) ?? status);
          }}
        >
          {TICKET_STATUSES.map((value) => (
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
          unchanged ||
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
