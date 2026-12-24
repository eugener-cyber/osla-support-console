import { useState } from 'react';
import { Link, useSearchParams } from 'react-router';

import {
  useGetMeQuery,
  useGetCompanyOptionsQuery,
  useGetSectionsQuery,
  useGetTicketAssigneesQuery,
  useGetTicketQueueQuery,
} from '../../app/api/consoleApi';
import { StatusChip } from '../../shared/ui/StatusChip';
import { NormTimer, normLevel } from '../../entities/ticket/NormTimer';
import { StaleNote, useStale } from '../../entities/ticket/StaleNote';
import {
  FINAL_STATUSES,
  QUEUE_CREATED,
  QUEUE_MAX_LIMIT,
  QUEUE_PAGE,
  QUEUE_VIEW_LABELS,
  QUEUE_VIEWS,
  type QueueCreated,
  type QueueView,
  TICKET_STATUS_LABELS,
  TICKET_STATUS_TONES,
  TICKET_STATUSES,
  TICKET_TYPE_LABELS,
  type TicketQueueItem,
  type TicketStatus,
} from '../../entities/ticket/model';
import styles from './TicketsPage.module.scss';

/**
 * Подсветка строки очереди (#266): уровень — как у кольца норматива (#265). Решённые и
 * закрытые не подсвечиваются: норматив у них уже не идёт. Спокойные строки — без атрибута.
 */
export function rowNorm(ticket: TicketQueueItem): 'danger' | 'warning' | undefined {
  if (FINAL_STATUSES.has(ticket.status)) return undefined;
  const level = normLevel(ticket.firstResponse);
  return level === 'danger' || level === 'warning' ? level : undefined;
}

function parseStatus(value: string | null): TicketStatus | undefined {
  return TICKET_STATUSES.find((status) => status === value);
}

function parseView(value: string | null): QueueView | undefined {
  return QUEUE_VIEWS.find((view) => view === value);
}

/** Отбор по исполнителю — только руководителю: список исполнителей видит он один (#180). */
function AssigneeSelect({ value, onChange }: { value: string; onChange: (next: string) => void }) {
  const { data } = useGetTicketAssigneesQuery(undefined);
  return (
    <label>
      Исполнитель{' '}
      <select
        value={value}
        onChange={(e) => {
          onChange(e.target.value);
        }}
      >
        <option value="">Все</option>
        <option value="none">Не назначен</option>
        {data?.map((person) => (
          <option key={person.id} value={person.id}>
            {person.fullName}
          </option>
        ))}
      </select>
    </label>
  );
}

function parseCreated(value: string | null): QueueCreated | undefined {
  return QUEUE_CREATED.find((option) => option === value);
}

export function TicketsPage() {
  const [params, setParams] = useSearchParams();
  const status = parseStatus(params.get('status'));
  const view = parseView(params.get('view'));
  const company = params.get('company') ?? undefined;
  const assignee = params.get('assignee') ?? undefined;
  const section = params.get('section') ?? undefined;
  const created = parseCreated(params.get('created'));
  const { data: me } = useGetMeQuery(undefined);
  const { data: sections } = useGetSectionsQuery(undefined);
  const { data: companies } = useGetCompanyOptionsQuery(undefined);
  // Сколько первых обращений показать; смена фильтра начинает с одной страницы.
  const key = params.toString();
  const [shown, setShown] = useState({ key, limit: QUEUE_PAGE });
  const limit = shown.key === key ? shown.limit : QUEUE_PAGE;
  const {
    data: page,
    isLoading,
    isFetching,
    isError,
    fulfilledTimeStamp,
    refetch,
  } = useGetTicketQueueQuery(
    { status, view, company, assignee, section, created, limit },
    // Остаток норматива считается на момент ответа сервера (#265): при каждом заходе
    // на страницу берём свежий список, а не кеш. Опроса нет — каждый GET пишется в журнал.
    { refetchOnMountOrArgChange: true },
  );
  const stale = useStale(fulfilledTimeStamp);
  const data = page?.results;
  const more = page === undefined ? 0 : page.count - page.results.length;

  /** Сменить один отбор, остальные сохранить; пустое значение убирает параметр. */
  function setParam(name: string, value: string | undefined) {
    const next = new URLSearchParams(params);
    if (value === undefined || value === '') {
      next.delete(name);
    } else {
      next.set(name, value);
    }
    setParams(next, { replace: true });
  }

  return (
    <>
      <h1>Обращения</h1>
      <div className={styles.views} role="group" aria-label="Быстрый отбор">
        <button
          type="button"
          aria-pressed={view === undefined}
          onClick={() => {
            setParam('view', undefined);
          }}
        >
          Все
        </button>
        {QUEUE_VIEWS.map((value) => (
          <button
            key={value}
            type="button"
            aria-pressed={view === value}
            onClick={() => {
              setParam('view', value);
            }}
          >
            {QUEUE_VIEW_LABELS[value]} ({page?.counts[value] ?? 0})
          </button>
        ))}
      </div>
      <div className={styles.filters}>
        <label>
          Статус{' '}
          <select
            value={status ?? ''}
            onChange={(e) => {
              setParam('status', parseStatus(e.target.value));
            }}
          >
            <option value="">Все</option>
            {TICKET_STATUSES.map((value) => (
              <option key={value} value={value}>
                {TICKET_STATUS_LABELS[value]}
              </option>
            ))}
          </select>
        </label>
        <label>
          Компания{' '}
          <select
            value={company ?? ''}
            onChange={(e) => {
              setParam('company', e.target.value);
            }}
          >
            <option value="">Все</option>
            {companies?.map((row) => (
              <option key={row.id} value={row.id}>
                {row.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          Раздел{' '}
          <select
            value={section ?? ''}
            onChange={(e) => {
              setParam('section', e.target.value);
            }}
          >
            <option value="">Все</option>
            <option value="none">Не определён</option>
            {sections?.map((row) => (
              <option key={row.code} value={row.code}>
                {row.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          Создано{' '}
          <select
            value={created ?? ''}
            onChange={(e) => {
              setParam('created', e.target.value);
            }}
          >
            <option value="">За всё время</option>
            <option value="7">За 7 дней</option>
            <option value="30">За 30 дней</option>
          </select>
        </label>
        {me?.role === 'lead' && (
          <AssigneeSelect
            value={assignee ?? ''}
            onChange={(next) => {
              setParam('assignee', next);
            }}
          />
        )}
      </div>
      {isLoading && <p role="status">Загрузка…</p>}
      {isError && <p role="alert">Не удалось загрузить обращения.</p>}
      {data && data.length === 0 && <p>Обращений нет.</p>}
      {data && data.length > 0 && stale && fulfilledTimeStamp !== undefined && (
        <StaleNote at={fulfilledTimeStamp} onRefresh={() => void refetch()} />
      )}
      {data && data.length > 0 && (
        <table className={styles.table} aria-busy={isFetching}>
          <thead>
            <tr>
              <th scope="col">Обращение</th>
              <th scope="col">Компания и автор</th>
              <th scope="col">Исполнитель</th>
              <th scope="col">Тип</th>
              <th scope="col">Статус</th>
              <th scope="col">Норматив ответа</th>
            </tr>
          </thead>
          <tbody>
            {data.map((ticket) => (
              <tr key={ticket.id} data-norm={rowNorm(ticket)}>
                <td>
                  <Link to={`/tickets/${ticket.id}`}>
                    № {ticket.number} · {ticket.subject}
                  </Link>
                  {ticket.arrivedAfterHours && (
                    <div className={styles.sub}>пришло ночью, отправлен автоответ</div>
                  )}
                </td>
                <td>
                  {ticket.companyName}
                  <div className={styles.sub}>{ticket.authorName}</div>
                </td>
                <td>{ticket.assigneeName ?? <span className={styles.sub}>не назначен</span>}</td>
                <td>
                  {TICKET_TYPE_LABELS[ticket.type]}
                  {ticket.section && <div className={styles.sub}>{ticket.section.name}</div>}
                </td>
                <td>
                  <StatusChip
                    label={TICKET_STATUS_LABELS[ticket.status]}
                    tone={TICKET_STATUS_TONES[ticket.status]}
                  />
                </td>
                <td>
                  <NormTimer firstResponse={ticket.firstResponse} asOf={fulfilledTimeStamp} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {page && more > 0 && limit < QUEUE_MAX_LIMIT && (
        <button
          type="button"
          disabled={isFetching}
          onClick={() => {
            setShown({ key, limit: Math.min(limit + QUEUE_PAGE, QUEUE_MAX_LIMIT) });
          }}
        >
          Показать ещё (показано {page.results.length} из {page.count})
        </button>
      )}
      {page && more > 0 && limit >= QUEUE_MAX_LIMIT && (
        <p role="status">
          Показаны первые {page.results.length} из {page.count}. Уточните фильтр, чтобы увидеть
          остальные.
        </p>
      )}
    </>
  );
}
