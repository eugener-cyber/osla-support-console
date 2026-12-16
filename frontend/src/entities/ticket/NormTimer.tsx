import { dateTime } from '../../shared/lib/format';
import type { FirstResponse } from './model';

/** Норматив первого ответа. Состояние считает сервер; интерфейс только показывает срок. */
export function NormTimer({ firstResponse }: { firstResponse: FirstResponse }) {
  const due = dateTime.format(new Date(firstResponse.dueAt));
  switch (firstResponse.state) {
    case 'running':
      return <span>Ответить до {due}</span>;
    case 'overdue':
      return <strong>Просрочено: срок был {due}</strong>;
    case 'met':
      return (
        <span>
          Ответ дан {dateTime.format(new Date(firstResponse.respondedAt))} (срок {due})
        </span>
      );
  }
}
