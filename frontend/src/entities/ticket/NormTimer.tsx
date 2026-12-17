import { dateTime } from '../../shared/lib/format';
import type { FirstResponse } from './model';

/** Норматив первого ответа. Состояние считает сервер; интерфейс только показывает срок. */
export function NormTimer({ firstResponse }: { firstResponse: FirstResponse }) {
  const due = (at: string) => dateTime.format(new Date(at));
  switch (firstResponse.state) {
    case 'unknown':
      return <span>Срок не рассчитан: нет производственного календаря</span>;
    case 'running':
      return <span>Ответить до {due(firstResponse.dueAt)}</span>;
    case 'overdue':
      return <strong>Просрочено: срок был {due(firstResponse.dueAt)}</strong>;
    case 'met':
      return (
        <span>
          Ответ дан {due(firstResponse.respondedAt)}
          {firstResponse.dueAt === null ? '' : ` (срок ${due(firstResponse.dueAt)})`}
        </span>
      );
  }
}
