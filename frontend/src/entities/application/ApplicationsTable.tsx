import { Link } from 'react-router';

import { dateTime } from '../../shared/lib/format';
import { StatusChip } from '../../shared/ui/StatusChip';
import {
  APPLICATION_STATUS_LABELS,
  APPLICATION_STATUS_TONES,
  type ApplicationItem,
  OPEN_STATUSES,
} from './model';

/** Срок первого контакта: просрочен, не рассчитан (нет календаря) или до какого времени. */
export function DueLabel({ app }: { app: ApplicationItem }) {
  if (app.firstContactAt !== null) {
    return <>контакт {dateTime.format(new Date(app.firstContactAt))}</>;
  }
  if (app.firstContactDueAt === null) {
    return <>срок не рассчитан</>;
  }
  const due = dateTime.format(new Date(app.firstContactDueAt));
  return app.overdue ? <strong>просрочено, срок был {due}</strong> : <>до {due}</>;
}

/**
 * Подсветка строки заявки (#266): только открытая заявка с просроченным первым контактом.
 * Связанные, отклонённые, дубли и спам не подсвечиваются, даже если контакта так и не было.
 */
export function applicationNorm(app: ApplicationItem): 'danger' | undefined {
  return app.overdue && OPEN_STATUSES.has(app.status) ? 'danger' : undefined;
}

/** Таблица заявок: порядок задаёт сервер (без первого контакта — первыми). */
export function ApplicationsTable({
  rows,
  className,
}: {
  rows: ApplicationItem[];
  className?: string;
}) {
  return (
    <table className={className} aria-label="Заявки">
      <thead>
        <tr>
          <th scope="col">Заявка</th>
          <th scope="col">Организация</th>
          <th scope="col">Статус</th>
          <th scope="col">Первый контакт</th>
          <th scope="col">Ответственный</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((app) => (
          <tr key={app.id} data-norm={applicationNorm(app)}>
            <td>
              <Link to={`/applications/${app.id}`}>№{app.number}</Link>
            </td>
            <td>
              {app.organization}
              <div>ИНН {app.inn}</div>
              {app.innElsewhere !== null && <div>ИНН у другого АМ: {app.innElsewhere}</div>}
              {app.companyMatch && app.companyId === null && <div>Есть компания в Core</div>}
            </td>
            <td>
              <StatusChip
                label={APPLICATION_STATUS_LABELS[app.status]}
                tone={APPLICATION_STATUS_TONES[app.status]}
              />
            </td>
            <td>
              <DueLabel app={app} />
            </td>
            <td>{app.assignee?.fullName ?? 'не назначена'}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
