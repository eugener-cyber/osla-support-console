import { Link, useSearchParams } from 'react-router';

import { useGetDealAnalyticsQuery } from '../../app/api/consoleApi';
import {
  PERIODS,
  PERIOD_LABELS,
  PIPELINES,
  PIPELINE_LABELS,
  dueLabel,
  formatAmount,
  isPipeline,
  lossLabel,
  metric,
  stageLabel,
  type Period,
} from '../../entities/deal/model';
import list from '../portfolio/PortfolioPage.module.scss';

function periodOf(value: string | null): Period {
  return PERIODS.find((item) => item === value) ?? 'month';
}

/**
 * Аналитика продаж (#193): когорта сделок, созданных за период, по истории переходов.
 * Воронка и период — в адресе. «—» — выборка пуста, а не ноль.
 */
export function AnalyticsPage() {
  const [params, setParams] = useSearchParams();
  const raw = params.get('pipeline') ?? '';
  const pipeline = isPipeline(raw) ? raw : 'workspace';
  const period = periodOf(params.get('period'));
  const { currentData: data, isFetching, isError } = useGetDealAnalyticsQuery({ pipeline, period });

  function choose(key: string, value: string) {
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        next.set(key, value);
        return next;
      },
      { replace: true },
    );
  }

  return (
    <>
      <p>
        <Link to="/sales">← Продажи</Link>
      </p>
      <h1>Аналитика продаж</h1>
      <div className={list.views} role="group" aria-label="Воронка">
        {PIPELINES.map((item) => (
          <button
            key={item}
            type="button"
            aria-pressed={item === pipeline}
            onClick={() => {
              choose('pipeline', item);
            }}
          >
            {PIPELINE_LABELS[item]}
          </button>
        ))}
      </div>
      <div className={list.views} role="group" aria-label="Период">
        {PERIODS.map((item) => (
          <button
            key={item}
            type="button"
            aria-pressed={item === period}
            onClick={() => {
              choose('period', item);
            }}
          >
            {PERIOD_LABELS[item]}
          </button>
        ))}
      </div>
      {isFetching && data === undefined && <p role="status">Загрузка…</p>}
      {isError && <p role="alert">Не удалось загрузить аналитику.</p>}
      {data && (
        <>
          <p className={list.sub}>
            Сделки, созданные с {dueLabel(data.period.start)} по {dueLabel(data.period.end)}.
            Считается по истории переходов, а не по текущей доске. «Вошло» — только фактические
            переходы: стадию, через которую сделку перевели, не заходя в неё, сделка не проходила,
            поэтому числа по стадиям могут не убывать.
          </p>
          <dl aria-label="Итог">
            <dt>Сделок</dt>
            <dd>{data.total.deals}</dd>
            <dt>Выиграно</dt>
            <dd>{data.total.won}</dd>
            <dt>Сумма выигранных</dt>
            <dd>{formatAmount(data.total.wonAmount)}</dd>
            <dt>Конверсия в оплату</dt>
            <dd>{metric(data.total.conversion, ' %')}</dd>
            <dt>Медиана цикла</dt>
            <dd>{metric(data.total.medianCycleDays, ' дн.')}</dd>
          </dl>
          <h2>Стадии</h2>
          <table className={list.table} aria-label="Стадии">
            <thead>
              <tr>
                <th>Стадия</th>
                <th>Вошло</th>
                <th>Дальше</th>
                <th>Отказ</th>
                <th>Конверсия</th>
                <th>Медиана в стадии</th>
                <th>Открыто сейчас</th>
              </tr>
            </thead>
            <tbody>
              {data.stages.map((row) => (
                <tr key={row.stage}>
                  <td>{stageLabel(pipeline, row.stage)}</td>
                  <td>{row.entered}</td>
                  <td>{row.advanced}</td>
                  <td>{row.lost}</td>
                  <td>{metric(row.conversion, ' %')}</td>
                  <td>{metric(row.medianDays, ' дн.')}</td>
                  <td>{row.open}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <h2>Причины отказа</h2>
          {data.lossReasons.length === 0 ? (
            <p>Отказов нет.</p>
          ) : (
            <ul>
              {data.lossReasons.map((row) => (
                <li key={row.reason}>
                  {lossLabel(row.reason)}: {row.count}
                </li>
              ))}
            </ul>
          )}
          <h2>Менеджеры</h2>
          {data.managers.length === 0 ? (
            <p>Сделок за период нет.</p>
          ) : (
            <table className={list.table} aria-label="Менеджеры">
              <thead>
                <tr>
                  <th>Ответственный</th>
                  <th>Сделок</th>
                  <th>Выиграно</th>
                  <th>Отказ</th>
                  <th>В работе</th>
                  <th>Простаивают &gt; 7 дн.</th>
                </tr>
              </thead>
              <tbody>
                {data.managers.map((row) => (
                  <tr key={row.id}>
                    <td>{row.name}</td>
                    <td>{row.deals}</td>
                    <td>{row.won}</td>
                    <td>{row.lost}</td>
                    <td>{row.open}</td>
                    <td>{row.stale}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </>
      )}
    </>
  );
}
