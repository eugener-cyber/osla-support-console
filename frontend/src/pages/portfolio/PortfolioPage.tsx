import { useState } from 'react';
import { Link } from 'react-router';

import { useGetPortfolioQuery } from '../../app/api/consoleApi';
import {
  SIGNAL_LABELS,
  SIGNALS,
  type Signal,
  STAGES,
  type StageIndex,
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

export function PortfolioPage() {
  const [signal, setSignal] = useState<Signal>();
  const [stage, setStage] = useState<StageIndex>();
  const [query, setQuery] = useState('');
  const { data, error, isFetching, isLoading, isError } = useGetPortfolioQuery({
    signal,
    stage,
    query,
  });

  return (
    <>
      <h1>Портфель</h1>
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
        <table className={styles.table} aria-busy={isFetching}>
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
