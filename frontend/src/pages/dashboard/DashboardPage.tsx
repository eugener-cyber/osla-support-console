import { Link } from 'react-router';

import { useGetDashboardQuery } from '../../app/api/consoleApi';
import {
  ATTENTION_LABELS,
  type OperatorRow,
  type Quality,
  type ServiceSummary,
  type Share,
} from '../../entities/dashboard/model';
import styles from './DashboardPage.module.scss';

const SUMMARY_LABELS: [keyof ServiceSummary, string][] = [
  ['openTickets', 'Открытые обращения'],
  ['overdueTickets', 'Просроченные обращения'],
  ['companiesWithoutOwner', 'Компании без ответственного'],
  ['stuckCompanies', 'Застрявшие компании'],
  ['applicationsWithoutContact', 'Заявки без первого контакта'],
];

function minutes(value: number | null): string {
  if (value === null) {
    return 'ответов не было';
  }
  return value < 60
    ? `${String(value)} мин`
    : `${String(Math.floor(value / 60))} ч ${String(value % 60)} мин`;
}

const NO_HISTORY = 'нет истории за период';

/** Длительность по часам: от суток — в днях и часах. */
function span(value: number): string {
  const days = Math.floor(value / 1440);
  return days === 0
    ? minutes(value)
    : `${String(days)} д ${String(Math.floor((value % 1440) / 60))} ч`;
}

/** «x из y (z %)»; без истории или при y = 0 — «—». */
function share(value: Share | null): string {
  if (value === null || value.total === 0) {
    return '—';
  }
  const percent = Math.round((value.count / value.total) * 100);
  return `${String(value.count)} из ${String(value.total)} (${String(percent)} %)`;
}

/**
 * Показатели качества по истории обращений (#227, ADR-0013). Пока история не покрывает период,
 * показатели по ней — «—» с подсказкой: нулём их показывать нельзя.
 */
function QualitySection({ quality }: { quality: Quality }) {
  const hint = quality.handedOver === null ? NO_HISTORY : undefined;
  const ttfv = quality.timeToFirstValue;
  const tiles: [string, string, string?][] = [
    [
      'Время до решения, медиана',
      quality.resolutionMedianMinutes === null ? '—' : minutes(quality.resolutionMedianMinutes),
      quality.resolutionMedianMinutes === null ? (hint ?? 'решений не было') : 'рабочее время',
    ],
    ['Передано специалистам', share(quality.handedOver), hint ?? 'из созданных за период'],
    ['Повторные открытия', share(quality.reopened), hint ?? 'из решённых за период'],
    [
      'Очередь: открыто сейчас',
      String(quality.backlogNow),
      quality.backlogAtStart === null
        ? NO_HISTORY
        : `на начало периода: ${String(quality.backlogAtStart)}`,
    ],
    [
      'Время до первой ценности, медиана',
      ttfv.medianMinutes === null ? '—' : span(ttfv.medianMinutes),
      ttfv.companies === 0 ? 'компаний за период нет' : `компаний: ${String(ttfv.companies)}`,
    ],
  ];
  return (
    <section aria-labelledby="quality">
      <h2 id="quality">Качество за 30 дней</h2>
      <dl className={styles.tiles}>
        {tiles.map(([label, value, sub]) => (
          <div key={label} className={styles.tile}>
            <dt>{label}</dt>
            <dd>{value}</dd>
            {sub && <dd className={styles.sub}>{sub}</dd>}
          </div>
        ))}
      </dl>
      <h3>Частые разделы продукта</h3>
      {quality.sections.length === 0 && quality.noSection === 0 ? (
        <p className={styles.sub}>Обращений за период нет.</p>
      ) : (
        <ol aria-label="Частые разделы">
          {quality.sections.map((row) => (
            <li key={row.code}>
              <Link to={`/tickets?section=${encodeURIComponent(row.code)}&created=30`}>
                {row.name}
              </Link>
              : {row.count}
            </li>
          ))}
        </ol>
      )}
      {quality.noSection > 0 && (
        <p className={styles.sub}>
          <Link to="/tickets?section=none&created=30">Без раздела</Link>: {quality.noSection}
        </p>
      )}
    </section>
  );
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
          <th scope="col">Аккаунт-менеджер</th>
          <th scope="col">Нагрузка</th>
          <th scope="col">Заявки</th>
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
              получено: {row.applicationsReceived}
              <div className={styles.sub}>
                первый контакт в срок: {row.contactOnTime} из {row.contactTotal}
              </div>
              <div className={styles.sub}>дошли до «Активирована»: {row.applicationsActivated}</div>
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
  const { data, isLoading, isError } = useGetDashboardQuery(undefined);

  if (isLoading) {
    return <p role="status">Загрузка…</p>;
  }
  if (isError || !data) {
    return <p role="alert">Не удалось загрузить дашборд.</p>;
  }
  const own = data.scope === 'own';
  return (
    <>
      <h1>{own ? 'Мои показатели' : 'Дашборд службы'}</h1>
      <p className={styles.sub}>
        Пилот: по аккаунт-менеджерам — абсолютные числа, без долей и рейтинга; доли — только в
        качестве службы.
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
      <QualitySection quality={data.quality} />
      <section aria-labelledby="operators">
        <h2 id="operators">{own ? 'Моя строка' : 'Аккаунт-менеджеры'}</h2>
        <OperatorsTable rows={data.operators} />
      </section>
    </>
  );
}
