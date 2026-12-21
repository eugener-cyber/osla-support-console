import { Link } from 'react-router';

import { useGetMyDealTasksQuery } from '../../app/api/consoleApi';
import { dueLabel, dueMark, moscowToday, stageLabel } from '../../entities/deal/model';
import list from '../portfolio/PortfolioPage.module.scss';

/** Мои задачи (#193): невыполненные задачи по моим открытым сделкам, по сроку. */
export function MyTasksPage() {
  const { data, isLoading, isError } = useGetMyDealTasksQuery(undefined);
  const today = moscowToday();

  return (
    <>
      <p>
        <Link to="/sales">← Продажи</Link>
      </p>
      <h1>Мои задачи</h1>
      {isLoading && <p role="status">Загрузка…</p>}
      {isError && <p role="alert">Не удалось загрузить задачи.</p>}
      {data?.length === 0 && <p>Открытых задач нет.</p>}
      {data && data.length > 0 && (
        <table className={list.table}>
          <thead>
            <tr>
              <th>Задача</th>
              <th>Сделка</th>
              <th>Срок</th>
            </tr>
          </thead>
          <tbody>
            {data.map((task) => {
              const mark = dueMark(task, today);
              return (
                <tr key={task.id}>
                  <td>{task.text}</td>
                  <td>
                    <Link to={`/sales/deals/${task.dealId}`}>
                      D-{task.deal.number}: {task.deal.title}
                    </Link>
                    <div className={list.sub}>
                      {stageLabel(task.deal.pipeline, task.deal.stage)}
                    </div>
                  </td>
                  <td>
                    {dueLabel(task.dueDate)}
                    {mark && <div className={list.sub}>{mark}</div>}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
      <p className={list.sub}>
        Напоминание о сроке приходит письмом за день до срока и в день срока.
      </p>
    </>
  );
}
