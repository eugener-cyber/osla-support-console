import { useRef, useState } from 'react';

import { useGetTicketAssigneesQuery, useReassignTicketMutation } from '../../app/api/consoleApi';
import { roleLabel } from '../../app/router/access';
import { ASSIGNEE_NOTE_MAX, type Ticket } from '../../entities/ticket/model';
import { failure } from '../../shared/lib/failure';
import styles from './TicketPage.module.scss';

/**
 * Исполнитель обращения (#285, П5): меняет только руководитель. В списке — те, кого примет
 * сервер именно для этого обращения; тип и очередь при этом не меняются.
 */
export function AssigneeForm({
  ticket,
  refreshing,
  onSaved,
}: {
  ticket: Ticket;
  /** Карточка перечитывается: назначать по прежним данным нельзя. */
  refreshing: boolean;
  onSaved: () => void;
}) {
  const current = useRef<HTMLParagraphElement>(null);
  const form = useRef<HTMLFormElement>(null);
  const [choice, setChoice] = useState('');
  const [note, setNote] = useState('');
  const closed = ticket.status === 'closed';
  const {
    data: people,
    isError,
    refetch,
  } = useGetTicketAssigneesQuery(ticket.id, { skip: closed, refetchOnMountOrArgChange: true });
  const [reassign, { isLoading, error }] = useReassignTicketMutation();
  const others = (people ?? []).filter((person) => person.id !== ticket.assigneeId);
  // Выбранный мог выпасть из списка: например, обращение привязали к проблеме.
  const chosen = others.find((person) => person.id === choice);

  async function submit(assignee: string) {
    const result = await reassign({ id: ticket.id, assignee, assigneeNote: note.trim() });
    if (!('error' in result)) {
      setChoice('');
      setNote('');
      onSaved();
      // Кнопка станет неактивной и потеряет фокус. Если руководитель уже работает в другом поле,
      // например пишет ответ, фокус не отбираем.
      const active = document.activeElement;
      if (active === null || active === document.body || form.current?.contains(active)) {
        current.current?.focus();
      }
    }
  }

  return (
    <form
      ref={form}
      className={styles.panel}
      onSubmit={(event) => {
        event.preventDefault();
        if (chosen) {
          void submit(chosen.id);
        }
      }}
    >
      {/* Живая область: после назначения экранный диктор зачитает нового исполнителя. */}
      <p role="status" tabIndex={-1} ref={current}>
        Исполнитель: {ticket.assigneeName ?? 'не назначен'}
      </p>
      {closed ? (
        <p className={styles.sub}>Обращение закрыто: исполнитель не меняется.</p>
      ) : (
        <>
          <label>
            Новый исполнитель{' '}
            <select
              value={chosen?.id ?? ''}
              onChange={(e) => {
                setChoice(e.target.value);
              }}
            >
              <option value="">
                {people && others.length === 0 ? 'Передать некому' : 'Выберите…'}
              </option>
              {others.map((person) => (
                <option key={person.id} value={person.id}>
                  {person.fullName} ({roleLabel(person.role)})
                </option>
              ))}
            </select>
          </label>
          {isError && (
            <div>
              <p role="alert">Не удалось загрузить список сотрудников.</p>
              <button type="button" onClick={() => void refetch()}>
                Загрузить ещё раз
              </button>
            </div>
          )}
          {chosen && (
            <div>
              <label>
                Заметка исполнителю{' '}
                <input
                  value={note}
                  maxLength={ASSIGNEE_NOTE_MAX}
                  onChange={(e) => {
                    setNote(e.target.value);
                  }}
                />
              </label>
              <div className={styles.sub}>
                Необязательно. Увидит новый исполнитель, пользователь — нет. Без номеров проблем и
                инцидентов.
              </div>
            </div>
          )}{' '}
          <button type="submit" disabled={!chosen || isLoading || refreshing}>
            Назначить
          </button>
        </>
      )}
      {error && <p role="alert">{failure(error, 'Не удалось сменить исполнителя.')}</p>}
    </form>
  );
}
