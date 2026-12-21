import { type SyntheticEvent, useState } from 'react';

import {
  useAddDealTaskMutation,
  useGetDealTasksQuery,
  useSetDealTaskDoneMutation,
} from '../../app/api/consoleApi';
import { dueLabel, dueMark, moscowToday } from '../../entities/deal/model';
import { failure } from '../../shared/lib/failure';
import styles from '../ticket/TicketPage.module.scss';

function AddTask({ dealId, today }: { dealId: string; today: string }) {
  const [text, setText] = useState('');
  const [dueDate, setDueDate] = useState(today);
  const [add, { isLoading, error }] = useAddDealTaskMutation();

  async function submit(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    const result = await add({ id: dealId, text, dueDate });
    if (!('error' in result)) {
      setText('');
    }
  }

  return (
    <form onSubmit={(event) => void submit(event)} aria-label="Новая задача">
      <label>
        Задача{' '}
        <input
          value={text}
          maxLength={500}
          onChange={(e) => {
            setText(e.target.value);
          }}
        />
      </label>{' '}
      <label>
        Срок{' '}
        <input
          type="date"
          value={dueDate}
          min={today}
          onChange={(e) => {
            setDueDate(e.target.value);
          }}
        />
      </label>{' '}
      <button type="submit" disabled={isLoading || text.trim() === '' || dueDate < today}>
        Добавить
      </button>
      {error && <p role="alert">{failure(error, 'Не удалось добавить задачу.')}</p>}
    </form>
  );
}

/**
 * Задачи по сделке (#193): срок по Москве, отметка «выполнена». Напоминание ответственному
 * приходит письмом за день до срока и в день срока; в письме только номер сделки и ссылка.
 */
export function DealTasks({ dealId, open }: { dealId: string; open: boolean }) {
  const { data, isError } = useGetDealTasksQuery(dealId);
  const [setDone, { error }] = useSetDealTaskDoneMutation();
  const today = moscowToday();
  // Число — только после загрузки: «(0)» до ответа сервера было бы неправдой.
  const left = data?.filter((task) => task.doneAt === null).length ?? 0;

  return (
    <section className={styles.panel} aria-labelledby="deal-tasks">
      <h2 id="deal-tasks">{data ? `Задачи (${String(left)})` : 'Задачи'}</h2>
      {isError && <p role="alert">Не удалось загрузить задачи.</p>}
      {data?.length === 0 && <p className={styles.sub}>Задач нет.</p>}
      <ul className={styles.messages}>
        {data?.map((task) => {
          const mark = dueMark(task, today);
          return (
            <li key={task.id}>
              <label>
                <input
                  type="checkbox"
                  checked={task.doneAt !== null}
                  disabled={!open}
                  onChange={(e) => void setDone({ taskId: task.id, done: e.target.checked })}
                />{' '}
                {task.doneAt === null ? task.text : <s>{task.text}</s>}
              </label>{' '}
              <span className={styles.sub}>
                до {dueLabel(task.dueDate)}
                {mark && ` · ${mark}`}
              </span>
            </li>
          );
        })}
      </ul>
      {error && <p role="alert">{failure(error, 'Не удалось отметить задачу.')}</p>}
      {open && <AddTask dealId={dealId} today={today} />}
      <p className={styles.sub}>
        Напоминание приходит ответственному письмом за день до срока и в день срока.
      </p>
    </section>
  );
}
