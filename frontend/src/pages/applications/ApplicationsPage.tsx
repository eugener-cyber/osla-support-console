import { useState } from 'react';
import { Link } from 'react-router';

import { useGetApplicationsQuery } from '../../app/api/consoleApi';
import { ApplicationsTable } from '../../entities/application/ApplicationsTable';
import {
  APPLICATION_STATUS_LABELS,
  APPLICATION_STATUSES,
  type ApplicationsFilter,
} from '../../entities/application/model';
import styles from '../portfolio/PortfolioPage.module.scss';

const FILTERS: ApplicationsFilter[] = ['open', 'all', ...APPLICATION_STATUSES];
const FILTER_LABELS: Record<string, string> = {
  open: 'Открытые',
  all: 'Все',
  ...APPLICATION_STATUS_LABELS,
};

export function ApplicationsPage() {
  const [filter, setFilter] = useState<ApplicationsFilter>('open');
  const { data, isLoading, isError, isFetching } = useGetApplicationsQuery(filter);

  return (
    <>
      <h1>Заявки на подключение</h1>
      <div className={styles.filters}>
        <label>
          Статус{' '}
          <select
            value={filter}
            onChange={(e) => {
              setFilter(FILTERS.find((value) => value === e.target.value) ?? 'open');
            }}
          >
            {FILTERS.map((value) => (
              <option key={value} value={value}>
                {FILTER_LABELS[value]}
              </option>
            ))}
          </select>
        </label>
        <Link to="/applications/new">Новая заявка</Link>
      </div>
      {isLoading && <p role="status">Загрузка…</p>}
      {isError && <p role="alert">Не удалось загрузить заявки.</p>}
      {data && <ApplicationsTable rows={data} className={styles.table} />}
      {data?.length === 0 && <p>Заявок нет.</p>}
      {isFetching && !isLoading && <p role="status">Обновление…</p>}
    </>
  );
}
