import { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router';

import { useGetDealsQuery, useGetMeQuery } from '../../app/api/consoleApi';
import {
  type DealItem,
  type DealsQuery,
  FINAL_STAGES,
  PIPELINE_LABELS,
  PIPELINES,
  type Pipeline,
  STAGES,
  formatAmount,
  isPipeline,
  stageLabel,
} from '../../entities/deal/model';
import list from '../portfolio/PortfolioPage.module.scss';
import styles from './SalesPage.module.scss';

type View = Pipeline | 'mine' | 'ownerless';

const VIEW_LABELS: Record<View, string> = {
  ...PIPELINE_LABELS,
  mine: 'Мои сделки',
  ownerless: 'Без ответственного',
};

function viewOf(value: string | null): View {
  if (value === 'mine' || value === 'ownerless') {
    return value;
  }
  return value !== null && isPipeline(value) ? value : 'workspace';
}

function queryFor(view: View, query: string): DealsQuery {
  const text = query === '' ? {} : { query };
  if (view === 'mine') {
    return { mine: true, ...text };
  }
  if (view === 'ownerless') {
    return { ownerless: true, ...text };
  }
  return { pipeline: view, ...text };
}

function DealCard({ deal }: { deal: DealItem }) {
  return (
    <article className={styles.card} aria-label={`Сделка D-${String(deal.number)}`}>
      <Link to={`/sales/deals/${deal.id}`}>
        <b>{deal.title}</b>
      </Link>
      <span>{formatAmount(deal.amount)}</span>
      <span className={styles.meta}>
        <span>{deal.phone || 'без телефона'}</span>
        <span className={deal.owner.active ? undefined : styles.warn}>
          {deal.owner.active ? deal.owner.fullName : `${deal.owner.fullName} · не работает`}
        </span>
      </span>
      <span className={styles.meta}>{deal.company ? 'связана с компанией' : 'не привязана'}</span>
    </article>
  );
}

function Board({ pipeline, deals }: { pipeline: Pipeline; deals: DealItem[] }) {
  return (
    <div className={styles.board}>
      {STAGES[pipeline].map(([key, label]) => {
        const here = deals.filter((deal) => deal.stage === key);
        return (
          <section key={key} className={styles.column} aria-label={label}>
            <h2>
              <span>{label}</span>
              <span>{here.length}</span>
            </h2>
            {here.map((deal) => (
              <DealCard key={deal.id} deal={deal} />
            ))}
            {here.length === 0 && <p className={styles.empty}>Нет сделок</p>}
          </section>
        );
      })}
    </div>
  );
}

function Table({ deals }: { deals: DealItem[] }) {
  return (
    <table className={list.table}>
      <thead>
        <tr>
          <th>Сделка</th>
          <th>Воронка</th>
          <th>Стадия</th>
          <th>Сумма</th>
          <th>Ответственный</th>
        </tr>
      </thead>
      <tbody>
        {deals.map((deal) => (
          <tr key={deal.id}>
            <td>
              <Link to={`/sales/deals/${deal.id}`}>{deal.title}</Link>
              <div className={list.sub}>
                D-{deal.number} · {deal.company ? 'связана с компанией' : 'не привязана'}
              </div>
            </td>
            <td>{PIPELINE_LABELS[deal.pipeline]}</td>
            <td>{stageLabel(deal.pipeline, deal.stage)}</td>
            <td>{formatAmount(deal.amount)}</td>
            <td>{deal.owner.fullName}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/**
 * Продажи (CRM, #193, ADR-0018): доска воронки по стадиям, «Мои сделки» и, для руководителя,
 * сделки без действующего ответственного. Вид и поиск — в адресе; поиск уходит с задержкой.
 * Телефон на доске скрыт маской: полностью — в карточке сделки, с записью в журнал.
 */
export function SalesPage() {
  const [params, setParams] = useSearchParams();
  const view = viewOf(params.get('view'));
  const query = params.get('query') ?? '';
  const [typed, setTyped] = useState(query);
  const { data: me } = useGetMeQuery(undefined);
  // currentData, а не data: при смене вида не показывать сделки прежнего вида под новым.
  const {
    currentData: data,
    isLoading,
    isError,
    isFetching,
  } = useGetDealsQuery(queryFor(view, query));
  const views: View[] = [
    ...PIPELINES,
    'mine',
    ...(me?.role === 'lead' ? ['ownerless' as const] : []),
  ];

  useEffect(() => {
    const value = typed.trim();
    if (value === query) {
      return undefined;
    }
    const timer = window.setTimeout(() => {
      setParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          if (value === '') {
            next.delete('query');
          } else {
            next.set('query', value);
          }
          return next;
        },
        { replace: true },
      );
    }, 300);
    return () => {
      window.clearTimeout(timer);
    };
  }, [typed, query, setParams]);

  const closed = data?.filter((deal) => FINAL_STAGES.includes(deal.stage)).length ?? 0;
  const open = (data?.length ?? 0) - closed;

  return (
    <>
      <h1>Продажи</h1>
      <div className={list.views} role="group" aria-label="Вид">
        {views.map((item) => (
          <button
            key={item}
            type="button"
            aria-pressed={item === view}
            onClick={() => {
              setParams(
                (prev) => {
                  const next = new URLSearchParams(prev);
                  next.set('view', item);
                  return next;
                },
                { replace: true },
              );
            }}
          >
            {VIEW_LABELS[item]}
          </button>
        ))}
      </div>
      <div className={list.filters}>
        <label>
          Поиск{' '}
          <input
            type="search"
            placeholder="Компания, ИНН, почта или телефон"
            value={typed}
            onChange={(e) => {
              setTyped(e.target.value);
            }}
          />
        </label>
        <Link to={`/sales/new?pipeline=${isPipeline(view) ? view : 'workspace'}`}>
          Новая сделка
        </Link>
        <Link to="/sales/tasks">Мои задачи</Link>
        <Link to="/sales/analytics">Аналитика</Link>
      </div>
      <p className={list.sub}>
        Открытых: {open}
        {closed > 0 && ` · + ${String(closed)} закрыто`}. Почта и телефон ищутся только целиком; на
        доске телефон скрыт.
      </p>
      {(isLoading || (data === undefined && isFetching)) && <p role="status">Загрузка…</p>}
      {isError && <p role="alert">Не удалось загрузить сделки.</p>}
      {data && isPipeline(view) && <Board pipeline={view} deals={data} />}
      {data && !isPipeline(view) && data.length > 0 && <Table deals={data} />}
      {data && !isPipeline(view) && data.length === 0 && (
        <p>
          {view === 'mine' ? 'За вами нет сделок.' : 'Все сделки при действующих ответственных.'}
        </p>
      )}
      {isFetching && data !== undefined && <p role="status">Обновление…</p>}
    </>
  );
}
