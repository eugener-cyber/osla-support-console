import { type RefObject, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router';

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
  managesTicketsInBulk,
  section as accessSection,
  seesCompanies,
} from '../../app/router/access';
import { BulkBar, BulkOutcome } from './BulkBar';
import {
  BULK_LIMIT,
  type BulkResult,
  FINAL_STATUSES,
  QUEUE_CREATED,
  QUEUE_MAX_LIMIT,
  QUEUE_PAGE,
  QUEUE_VIEW_LABELS,
  QUEUE_VIEWS,
  type QueueCreated,
  type QueueView,
  TICKET_QUEUE_LABELS,
  TICKET_QUEUES,
  TICKET_STATUS_LABELS,
  TICKET_STATUS_TONES,
  TICKET_STATUSES,
  TICKET_TYPE_LABELS,
  type TicketQueue,
  type TicketQueueItem,
  type TicketStatus,
  type TransferNotice,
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
  const { data } = useGetTicketAssigneesQuery(undefined, { refetchOnMountOrArgChange: true });
  const working = data?.filter((person) => person.active) ?? [];
  const left = data?.filter((person) => !person.active) ?? [];
  // Последнее обращение ушедшего передали — в списке его больше нет, а отбор в адресе остался.
  // Без этого варианта поле показало бы «Все».
  const missing =
    data !== undefined &&
    value !== '' &&
    value !== 'none' &&
    !data.some((person) => person.id === value);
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
        {working.map((person) => (
          <option key={person.id} value={person.id}>
            {person.fullName}
          </option>
        ))}
        {left.map((person) => (
          <option key={person.id} value={person.id}>
            {person.fullName} (не работает с обращениями)
          </option>
        ))}
        {missing && <option value={value}>Сотрудник без открытых обращений</option>}
      </select>
    </label>
  );
}

/** Флажок «выбрать все на странице» с промежуточным состоянием. */
function SelectAll({
  checked,
  mixed,
  onChange,
  ref,
}: {
  checked: boolean;
  mixed: boolean;
  onChange: () => void;
  ref: RefObject<HTMLInputElement | null>;
}) {
  useEffect(() => {
    if (ref.current) {
      ref.current.indeterminate = mixed;
    }
  }, [mixed, ref]);
  return (
    <input
      ref={ref}
      type="checkbox"
      aria-label={`Выбрать все на странице (не больше ${String(BULK_LIMIT)})`}
      checked={checked}
      onChange={onChange}
    />
  );
}

function parseCreated(value: string | null): QueueCreated | undefined {
  return QUEUE_CREATED.find((option) => option === value);
}

function parseQueue(value: string | null): TicketQueue | undefined {
  return TICKET_QUEUES.find((queue) => queue === value);
}

export function TicketsPage() {
  const [params, setParams] = useSearchParams();
  const status = parseStatus(params.get('status'));
  const view = parseView(params.get('view'));
  const assignee = params.get('assignee') ?? undefined;
  const section = params.get('section') ?? undefined;
  const created = parseCreated(params.get('created'));
  const { data: me } = useGetMeQuery(undefined);
  // Без доступа к компаниям отбора нет: параметр из чужой ссылки сузил бы очередь без возврата.
  const byCompany = seesCompanies(me?.role);
  const company = byCompany ? (params.get('company') ?? undefined) : undefined;
  // Коммерческий специалист видит только свои обращения: отбор по очереди ему не нужен.
  const byQueue = me !== undefined && me.role !== 'commercial';
  const queue = byQueue ? parseQueue(params.get('queue')) : undefined;
  const { data: sections } = useGetSectionsQuery(undefined);
  const { data: companies } = useGetCompanyOptionsQuery(undefined, { skip: !byCompany });
  // Сколько первых обращений показать; смена фильтра начинает с одной страницы.
  const key = params.toString();
  // Пришли из карточки переданного обращения (#285, П4): сообщение — один раз, до смены отбора.
  // Состояние живёт в истории браузера, поэтому гасим его: иначе «назад» покажет сообщение снова.
  const location = useLocation();
  const navigate = useNavigate();
  const [arrival, setArrival] = useState({ key, notice: location.state as TransferNotice | null });
  if (arrival.notice !== null && arrival.key !== key) {
    // Отбор сменили: при возврате к прежнему сообщение не оживёт.
    setArrival({ key, notice: null });
  }
  const { notice } = arrival;
  const noticeRef = useRef<HTMLParagraphElement>(null);
  // Не useEffect: он сработал бы уже после показа. Сообщение несколько миллисекунд было бы без
  // фокуса (#342), а при уходе в этот миг осталось бы в истории, и замена попала бы на следующую
  // страницу (#362).
  useLayoutEffect(() => {
    if (location.state !== null) {
      noticeRef.current?.focus();
      void navigate({ search: location.search }, { replace: true, state: null });
    }
  }, [location, navigate]);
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
    { status, view, company, assignee, section, created, queue, limit },
    // Остаток норматива считается на момент ответа сервера (#265): при каждом заходе
    // на страницу берём свежий список, а не кеш. Опроса нет — каждый GET пишется в журнал.
    { refetchOnMountOrArgChange: true },
  );
  const stale = useStale(fulfilledTimeStamp);
  const data = page?.results;
  const more = page === undefined ? 0 : page.count - page.results.length;
  // Групповой выбор (#267): только среди показанных строк. Смена фильтра сбрасывает выбор,
  // строки, пропавшие после перезапроса очереди, из выбора выпадают — и в состоянии тоже (#280),
  // чтобы вернувшаяся позже строка не оказалась выбранной сама.
  const [picked, setPicked] = useState<{ key: string; ids: string[] }>({ key, ids: [] });
  const [outcome, setOutcome] = useState<{ key: string; result: BulkResult } | null>(null);
  const [seenData, setSeenData] = useState(data);
  const outcomeRef = useRef<HTMLDivElement>(null);
  const selectAllRef = useRef<HTMLInputElement>(null);
  const rows = data ?? [];
  const shownIds = new Set(rows.map((ticket) => ticket.id));
  if (picked.key !== key && picked.ids.length > 0) {
    // Смена фильтра сбрасывает выбор и в состоянии: при возврате к прежнему отбору он не оживёт.
    setPicked({ key, ids: [] });
  }
  if (data !== undefined && data !== seenData) {
    setSeenData(data);
    if (picked.ids.some((id) => !shownIds.has(id))) {
      setPicked({ key: picked.key, ids: picked.ids.filter((id) => shownIds.has(id)) });
    }
  }
  // Новый итог — фокус на постоянный контейнер (#280): панель с нажатой кнопкой исчезает.
  useEffect(() => {
    if (outcome !== null) {
      outcomeRef.current?.focus();
    }
  }, [outcome]);
  const selected = picked.key === key ? picked.ids.filter((id) => shownIds.has(id)) : [];
  const chosen = new Set(selected);
  const role = me?.role;
  const allowedTo = (name: 'incidents' | 'problems') =>
    role !== undefined && (accessSection(name).roles as readonly string[]).includes(role);
  const canBulk = managesTicketsInBulk(role);
  const full = selected.length >= BULK_LIMIT;
  const selectable = Math.min(rows.length, BULK_LIMIT);

  function toggle(id: string) {
    if (chosen.has(id)) {
      setPicked({ key, ids: selected.filter((value) => value !== id) });
    } else if (!full) {
      setPicked({ key, ids: [...selected, id] });
    }
  }

  function toggleAll() {
    const all = selected.length === selectable;
    setPicked({ key, ids: all ? [] : rows.slice(0, BULK_LIMIT).map((ticket) => ticket.id) });
  }

  function finished(result: BulkResult) {
    // Отказавшие остаются выбранными: их можно поправить и повторить.
    const failed = new Set(result.failed.map((row) => row.id));
    setPicked({ key, ids: selected.filter((id) => failed.has(id)) });
    setOutcome({ key, result });
  }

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
      {notice && (
        <p role="status" tabIndex={-1} ref={noticeRef}>
          Обращение передано: {TICKET_QUEUE_LABELS[notice.transferredTo]}.
        </p>
      )}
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
        {byCompany && (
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
        )}
        {byQueue && (
          <label>
            Очередь{' '}
            <select
              value={queue ?? ''}
              onChange={(e) => {
                setParam('queue', e.target.value);
              }}
            >
              <option value="">Все</option>
              {TICKET_QUEUES.map((value) => (
                <option key={value} value={value}>
                  {TICKET_QUEUE_LABELS[value]}
                </option>
              ))}
            </select>
          </label>
        )}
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
      {canBulk && selected.length > 0 && (
        <BulkBar
          ids={selected}
          rows={selected.flatMap((id) => rows.filter((ticket) => ticket.id === id))}
          canLink={{ incident: allowedTo('incidents'), problem: allowedTo('problems') }}
          canAssign={role === 'lead'}
          onDone={finished}
          onRun={() => {
            setOutcome(null);
          }}
          onClear={() => {
            setPicked({ key, ids: [] });
            setOutcome(null);
            // Кнопка «Снять выбор» исчезает вместе с панелью — фокус на «Выбрать все» (#280).
            selectAllRef.current?.focus();
          }}
        />
      )}
      {canBulk && full && rows.length > BULK_LIMIT && (
        <p role="status" className={styles.sub}>
          Выбрано {BULK_LIMIT} из {rows.length} на странице — больше за раз нельзя.
        </p>
      )}
      {canBulk && (
        // Живая область есть всегда (#280): итог, вставленный в уже существующий контейнер,
        // дикторы зачитывают; пустой контейнер только без отступов, не скрыт.
        <div role="status" tabIndex={-1} ref={outcomeRef} className={styles.outcome}>
          {outcome?.key === key && (
            <BulkOutcome
              result={outcome.result}
              onClose={() => {
                setOutcome(null);
                outcomeRef.current?.focus();
              }}
            />
          )}
        </div>
      )}
      {data && data.length > 0 && (
        <table className={styles.table} aria-busy={isFetching}>
          <thead>
            <tr>
              {canBulk && (
                <th scope="col" className={styles.select}>
                  <SelectAll
                    checked={selected.length > 0 && selected.length === selectable}
                    mixed={selected.length > 0 && selected.length < selectable}
                    onChange={toggleAll}
                    ref={selectAllRef}
                  />
                </th>
              )}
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
                {canBulk && (
                  <td data-select className={styles.select}>
                    <input
                      type="checkbox"
                      aria-label={`Выбрать № ${String(ticket.number)}`}
                      checked={chosen.has(ticket.id)}
                      disabled={full && !chosen.has(ticket.id)}
                      title={
                        full && !chosen.has(ticket.id)
                          ? `Больше ${String(BULK_LIMIT)} за раз выбрать нельзя`
                          : undefined
                      }
                      onChange={() => {
                        toggle(ticket.id);
                      }}
                    />
                  </td>
                )}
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
