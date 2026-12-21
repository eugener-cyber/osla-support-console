import { type SyntheticEvent, useState } from 'react';

import { useAddNoteMutation, useGetCompanyContactsQuery } from '../../app/api/consoleApi';
import { CONTACT_CHANNEL_LABELS, type ContactEntry } from '../../entities/company/model';
import { TICKET_STATUS_LABELS, TICKET_STATUS_TONES } from '../../entities/ticket/model';
import { StatusChip } from '../../shared/ui/StatusChip';
import styles from './CompanyPage.module.scss';
import { ContactUserForm } from './ContactUserForm';
import { dateTime } from '../../shared/lib/format';

function FollowUp({ followUp }: { followUp: NonNullable<ContactEntry['followUp']> }) {
  return followUp.doneAt ? (
    <div className={styles.followDone}>
      ✓ После контакта: {followUp.step} — {dateTime.format(new Date(followUp.doneAt))}
    </div>
  ) : (
    <div className={styles.sub}>Ждём шага: {followUp.step}</div>
  );
}

function NoteForm({ companyId }: { companyId: string }) {
  const [text, setText] = useState('');
  const [addNote, { isLoading, isError }] = useAddNoteMutation();

  async function submit(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    const result = await addNote({ companyId, text });
    if (!('error' in result)) {
      setText('');
    }
  }

  return (
    <form onSubmit={(event) => void submit(event)}>
      <label>
        Новая заметка
        <textarea
          value={text}
          onChange={(e) => {
            setText(e.target.value);
          }}
          rows={3}
        />
      </label>
      <button type="submit" className="primary" disabled={isLoading || text.trim() === ''}>
        Сохранить заметку
      </button>
      {isError && <p role="alert">Не удалось сохранить заметку.</p>}
    </form>
  );
}

export function ContactsTab({ companyId }: { companyId: string }) {
  const { currentData, isFetching } = useGetCompanyContactsQuery(companyId);

  if (isFetching && !currentData) {
    return <p role="status">Загрузка…</p>;
  }
  if (!currentData) {
    return <p role="alert">Не удалось загрузить обращения и заметки.</p>;
  }
  return (
    <>
      <section aria-labelledby="tickets">
        <h2 id="tickets">Обращения</h2>
        {currentData.tickets.length === 0 ? (
          <p>Обращений нет.</p>
        ) : (
          <table className={styles.table}>
            <thead>
              <tr>
                <th scope="col">Номер</th>
                <th scope="col">Тема</th>
                <th scope="col">Статус</th>
                <th scope="col">Создано</th>
              </tr>
            </thead>
            <tbody>
              {currentData.tickets.map((ticket) => (
                <tr key={ticket.id}>
                  <td>№ {ticket.number}</td>
                  <td>
                    {ticket.subject}
                    {ticket.blocking && <div className={styles.sub}>блокирующее</div>}
                  </td>
                  <td>
                    <StatusChip
                      label={TICKET_STATUS_LABELS[ticket.status]}
                      tone={TICKET_STATUS_TONES[ticket.status]}
                    />
                  </td>
                  <td>{dateTime.format(new Date(ticket.createdAt))}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
      <section aria-labelledby="contacts">
        <h2 id="contacts">Заметки и контакты</h2>
        <ContactUserForm companyId={companyId} />
        <NoteForm companyId={companyId} />
        {currentData.entries.length === 0 ? (
          <p>Заметок и контактов пока нет.</p>
        ) : (
          <ul className={styles.list}>
            {currentData.entries.map((entry) => (
              <li key={entry.id}>
                <strong>{CONTACT_CHANNEL_LABELS[entry.channel]}</strong>{' '}
                <span className={styles.sub}>
                  {dateTime.format(new Date(entry.at))} · {entry.author}
                  {entry.recipient && ` → ${entry.recipient}`}
                </span>
                <div>{entry.text}</div>
                {entry.followUp && <FollowUp followUp={entry.followUp} />}
              </li>
            ))}
          </ul>
        )}
      </section>
    </>
  );
}
