import { useState } from 'react';
import { Link } from 'react-router';

import {
  useGetApplicationsQuery,
  useGetMeQuery,
  useGetPortfolioQuery,
} from '../../app/api/consoleApi';
import { ApplicationsTable } from '../../entities/application/ApplicationsTable';
import {
  SIGNAL_LABELS,
  SIGNALS,
  type Signal,
  STAGES,
  type StageIndex,
  needsAttention,
  type PortfolioRow,
} from '../../entities/company/model';
import { SignalBadge } from '../../entities/company/SignalBadge';
import { date } from '../../shared/lib/format';
import styles from './PortfolioPage.module.scss';
import { NotConnected, isNotConnected } from '../../shared/ui/NotConnected';

function parseSignal(value: string): Signal | undefined {
  return SIGNALS.find((signal) => signal === value);
}

function parseStage(value: string): StageIndex | undefined {
  const index = Number(value);
  return value !== '' && index in STAGES ? (index as StageIndex) : undefined;
}

/**
 * Открытые заявки аккаунт-менеджера над компаниями: без первого контакта — первыми (ТЗ,
 * «Портфель аккаунт-менеджера»). Инженеру заявки недоступны — блока нет и запроса тоже.
 */
function OpenApplications() {
  const { data, isError } = useGetApplicationsQuery('open');
  return (
    <section aria-labelledby="open-applications">
      <h2 id="open-applications">Заявки</h2>
      {isError && <p role="alert">Не удалось загрузить заявки.</p>}
      {data?.length === 0 && <p>Открытых заявок нет.</p>}
      {data && data.length > 0 && <ApplicationsTable rows={data} className={styles.table} />}
    </section>
  );
}

const PORTFOLIO_VIEWS = ['all', 'attention', 'substitution'] as const;
type PortfolioView = (typeof PORTFOLIO_VIEWS)[number];

const VIEW_LABELS: Record<PortfolioView, string> = {
  all: 'Все',
  attention: 'Требуют внимания',
  substitution: 'На замещении',
};

const VIEW_TEST: Record<PortfolioView, (row: PortfolioRow) => boolean> = {
  all: () => true,
  attention: needsAttention,
  substitution: (row) => row.onSubstitution,
};

export function PortfolioPage() {
  const { data: me } = useGetMeQuery(undefined);
  const withApplications = me?.role === 'operator' || me?.role === 'lead';
  const [signal, setSignal] = useState<Signal>();
  const [stage, setStage] = useState<StageIndex>();
  const [query, setQuery] = useState('');
  const [view, setView] = useState<PortfolioView>('all');
  const {
    data: all,
    error,
    isFetching,
    isLoading,
    isError,
  } = useGetPortfolioQuery({
    signal,
    stage,
    query,
  });
  // Быстрые отборы (#180) — на клиенте: портфель приходит целиком, без страниц.
  const counts = {
    all: all?.length ?? 0,
    attention: all?.filter(needsAttention).length ?? 0,
    substitution: all?.filter((row) => row.onSubstitution).length ?? 0,
  };
  const data = all?.filter(VIEW_TEST[view]);

  return (
    <>
      <h1>Портфель</h1>
      {withApplications && <OpenApplications />}
      <h2>Компании</h2>
      <div className={styles.views} role="group" aria-label="Быстрый отбор">
        {PORTFOLIO_VIEWS.map((value) => (
          <button
            key={value}
            type="button"
            aria-pressed={view === value}
            onClick={() => {
              setView(value);
            }}
          >
            {VIEW_LABELS[value]} ({counts[value]})
          </button>
        ))}
      </div>
      <div className={styles.filters}>
        <label>
          Сигнал{' '}
          <select
            value={signal ?? ''}
            onChange={(e) => {
              setSignal(parseSignal(e.target.value));
            }}
          >
            <option value="">Все</option>
            {SIGNALS.map((value) => (
              <option key={value} value={value}>
                {SIGNAL_LABELS[value]}
              </option>
            ))}
          </select>
        </label>
        <label>
          Этап{' '}
          <select
            value={stage ?? ''}
            onChange={(e) => {
              setStage(parseStage(e.target.value));
            }}
          >
            <option value="">Все</option>
            {STAGES.map((title, index) => (
              <option key={title} value={index}>
                {title}
              </option>
            ))}
          </select>
        </label>
        <label>
          Поиск{' '}
          <input
            type="search"
            placeholder="Название или ИНН"
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
            }}
          />
        </label>
      </div>
      {isLoading && <p role="status">Загрузка…</p>}
      {isNotConnected(error) ? (
        <NotConnected section="Портфель" />
      ) : (
        isError && <p role="alert">Не удалось загрузить портфель.</p>
      )}
      {data && (
        <table className={styles.table} aria-busy={isFetching} aria-label="Компании">
          <thead>
            <tr>
              <th scope="col">Компания</th>
              <th scope="col">Этап</th>
              <th scope="col">Сигнал</th>
              <th scope="col">Действий за 7 дней</th>
              <th scope="col">Открытые обращения</th>
              <th scope="col">Последний контакт</th>
            </tr>
          </thead>
          <tbody>
            {data.map((row) => (
              <tr key={row.id}>
                <td>
                  <Link className={styles.link} to={`/companies/${row.id}`}>
                    {row.name}
                  </Link>
                  <div className={styles.sub}>{row.inn ? `ИНН ${row.inn}` : 'ИНН не указан'}</div>
                </td>
                <td>
                  {row.stage === null ? '—' : STAGES[row.stage]}
                  {row.daysOnStage !== null && (
                    <div className={styles.sub}>{row.daysOnStage} дн. на этапе</div>
                  )}
                </td>
                <td>
                  <SignalBadge signal={row.signal} />
                  <div className={styles.sub}>{row.signalHint}</div>
                </td>
                <td>{row.actions7d}</td>
                <td>
                  {row.openTickets}
                  {row.hasBlockingTicket && <div className={styles.sub}>есть блокирующее</div>}
                </td>
                <td>{row.lastContact ? date.format(new Date(row.lastContact)) : '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {data?.length === 0 && <p>Ничего не найдено.</p>}
    </>
  );
}
