import { Link } from 'react-router';

import { useGetDashboardQuery } from '../../app/api/consoleApi';
import {
  ATTENTION_LABELS,
  type OperatorRow,
  type ServiceSummary,
} from '../../entities/dashboard/model';
import styles from './DashboardPage.module.scss';
import { NotConnected, isNotConnected } from '../../shared/ui/NotConnected';

const SUMMARY_LABELS: [keyof ServiceSummary, string][] = [
  ['openTickets', 'Открытые обращения'],
  ['overdueTickets', 'Просроченные обращения'],
  ['companiesWithoutOwner', 'Компании без ответственного'],
  ['stuckCompanies', 'Застрявшие компании'],
];

function minutes(value: number | null): string {
  if (value === null) {
    return 'ответов не было';
  }
  return value < 60
    ? `${String(value)} мин`
    : `${String(Math.floor(value / 60))} ч ${String(value % 60)} мин`;
}

function rating(row: OperatorRow): string {
  if (row.ratingCount === 0) {
    return 'оценок нет';
  }
  const average = (row.ratingSum / row.ratingCount).toLocaleString('ru-RU', {
    maximumFractionDigits: 1,
  });
  return `${average} (оценок: ${String(row.ratingCount)})`;
}

function OperatorsTable({ rows }: { rows: OperatorRow[] }) {
  return (
    <table className={styles.table}>
      <thead>
        <tr>
          <th scope="col">Оператор</th>
          <th scope="col">Нагрузка</th>
          <th scope="col">Первый ответ</th>
          <th scope="col">Качество</th>
          <th scope="col">Результат для клиента</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((row) => (
          <tr key={row.id}>
            <th scope="row">{row.name}</th>
            <td>
              компаний: {row.companies}
              <div className={styles.sub}>открытых обращений: {row.openTickets}</div>
            </td>
            <td>
              медиана: {minutes(row.firstResponseMedianMinutes)}
              <div className={styles.sub}>
                в норматив: {row.normMet} из {row.normTotal}
              </div>
            </td>
            <td>
              решено с первого раза: {row.resolvedFirstTime}
              <div className={styles.sub}>
                повторно открыто: {row.reopened} · эскалаций: {row.escalated}
              </div>
              <div className={styles.sub}>оценка клиента: {rating(row)}</div>
            </td>
            <td>
              активировано компаний: {row.companiesActivated}
              <div className={styles.sub}>снято блокеров: {row.blockersRemoved}</div>
              <div className={styles.sub}>
                реакция на сигнал: {row.signalsReacted} из {row.signalsTotal}
              </div>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function DashboardPage() {
  const { data, error, isLoading, isError } = useGetDashboardQuery(undefined);

  if (isLoading) {
    return <p role="status">Загрузка…</p>;
  }
  if (isNotConnected(error)) {
    return <NotConnected section="Дашборд" />;
  }
  if (isError || !data) {
    return <p role="alert">Не удалось загрузить дашборд.</p>;
  }
  const own = data.scope === 'own';
  return (
    <>
      <h1>{own ? 'Мои показатели' : 'Дашборд службы'}</h1>
      <p className={styles.sub}>
        Пилот: абсолютные числа и список случаев, без долей и рейтинга операторов.
      </p>
      <section aria-labelledby="summary">
        <h2 id="summary">{own ? 'Итог по моему портфелю' : 'Итог службы'}</h2>
        <dl className={styles.tiles}>
          {SUMMARY_LABELS.map(([key, label]) => (
            <div key={key} className={styles.tile}>
              <dt>{label}</dt>
              <dd>{data.summary[key]}</dd>
            </div>
          ))}
        </dl>
      </section>
      <section aria-labelledby="attention">
        <h2 id="attention">Очередь внимания</h2>
        {data.attention.length === 0 ? (
          <p>Сегодня вмешательства не требуется.</p>
        ) : (
          <ul>
            {data.attention.map((item) => (
              <li key={item.id}>
                <strong>{ATTENTION_LABELS[item.kind]}:</strong>{' '}
                <Link to={item.link}>{item.title}</Link>
                {!own && (
                  <span className={styles.sub}> · {item.operatorName ?? 'никто не закреплён'}</span>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>
      <section aria-labelledby="operators">
        <h2 id="operators">{own ? 'Моя строка' : 'Операторы'}</h2>
        <OperatorsTable rows={data.operators} />
      </section>
    </>
  );
}
