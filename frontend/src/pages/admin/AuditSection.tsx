import { useState } from 'react';

import { useGetAuditViewQuery, useLazyCheckAuditChainQuery } from '../../app/api/consoleApi';
import {
  AUDIT_PAGE,
  type AuditFilter,
  type AuditRow,
  SYSTEM_ACTOR,
} from '../../entities/audit/model';
import { dateTime, fromMoscowInput } from '../../shared/lib/format';
import styles from '../portfolio/PortfolioPage.module.scss';
import panel from '../ticket/TicketPage.module.scss';
import { failure, SERVER_DOWN } from '../../shared/lib/failure';

/** Одна выгрузка CSV — не больше 366 дней (решение Архитектора 20.12.2026, #153). */
const MAX_CSV_DAYS = 366;
const DAY_MS = 24 * 60 * 60 * 1000;

/**
 * Ссылка на CSV-выгрузку за период; выгрузка пишется в журнал как «Выгрузка» (ADR-0003).
 * Без обоих концов или за период длиннее 366 дней сервер откажет — ссылки тогда нет.
 */
export function csvLink(from?: string, to?: string): string | null {
  if (from === undefined || to === undefined) return null;
  const days = (Date.parse(to) - Date.parse(from)) / DAY_MS;
  if (days <= 0 || days > MAX_CSV_DAYS) return null;
  return `/api/v1/audit/entries/?${new URLSearchParams({ output: 'csv', from, to }).toString()}`;
}

/** Значение поля по Москве в ISO; пустое или неполное — без фильтра. */
function iso(value: string): string | undefined {
  const moment = fromMoscowInput(value);
  return Number.isNaN(moment.getTime()) ? undefined : moment.toISOString();
}

/** Проверка цепочки по кнопке: полный проход по журналу, сама проверка тоже пишется в журнал. */
function ChainCheck() {
  const [check, { data, isFetching, error }] = useLazyCheckAuditChainQuery();

  return (
    <p>
      <button type="button" disabled={isFetching} onClick={() => void check(undefined, false)}>
        Проверить цепочку
      </button>{' '}
      {data && !isFetching && (
        <span role="status">
          {data.ok
            ? `Цепочка цела: записей ${String(data.entries)}, последний хеш ${data.last_hash?.slice(0, 12) ?? '—'}…`
            : `Цепочка нарушена на записи №${String(data.broken_seq)}`}
        </span>
      )}
      {error && <span role="alert">{failure(error, `Не удалось проверить: ${SERVER_DOWN}`)}</span>}
    </p>
  );
}

function Row({
  row,
  onActor,
  onCompany,
}: {
  row: AuditRow;
  onActor: (id: string, name: string) => void;
  onCompany: (id: string) => void;
}) {
  const details = JSON.stringify(row.details);
  const company = row.company_id;
  return (
    <tr>
      <td>{row.seq}</td>
      <td>{dateTime.format(new Date(row.occurred_at))}</td>
      <td>
        <button
          type="button"
          title="Только этот сотрудник"
          onClick={() => {
            onActor(row.actor_id ?? SYSTEM_ACTOR, row.actorName);
          }}
        >
          {row.actorName}
        </button>{' '}
        <span className={panel.sub}>{row.actor_role}</span>
      </td>
      <td>{row.actionLabel}</td>
      <td>
        {company && (
          <button
            type="button"
            title="Только эта компания"
            onClick={() => {
              onCompany(company);
            }}
          >
            {company.slice(0, 8)}
          </button>
        )}
      </td>
      <td>{row.object_type ? `${row.object_type} ${row.object_id}` : '—'}</td>
      <td>{details === '{}' ? '—' : details}</td>
    </tr>
  );
}

/**
 * Раздел аудитора ИБ: журнал доступа с фильтрами (#21, часть 3; #136). Каждый просмотр
 * страницы и проверка цепочки пишутся в журнал (решение Архитектора 20.12.2026). Названий
 * компаний нет — только номер: аудитор не видит данных компаний (ADR-0002).
 */
export function AuditSection() {
  // Период в полях — черновик; в запрос он идёт только по «Показать»: иначе каждая цифра
  // года при вводе давала бы запрос и запись о просмотре в журнале (ревью #138).
  const [draft, setDraft] = useState({ from: '', to: '' });
  const [period, setPeriod] = useState({ from: '', to: '' });
  const [action, setAction] = useState('');
  const [actor, setActor] = useState<{ id: string; name: string } | null>(null);
  const [company, setCompany] = useState<string | null>(null);
  const [offset, setOffset] = useState(0);
  const from = iso(period.from);
  const to = iso(period.to);
  const csv = csvLink(from, to);
  const filter: AuditFilter = {
    from,
    to,
    action: action || undefined,
    actor: actor?.id,
    company: company ?? undefined,
    offset,
  };
  const { data, isFetching, isError, error } = useGetAuditViewQuery(filter);

  function narrow(apply: () => void) {
    apply();
    setOffset(0);
  }

  return (
    <section aria-label="Журнал доступа">
      <h2>Журнал доступа</h2>
      <ChainCheck />
      <form
        className={panel.panel}
        aria-label="Фильтры журнала"
        onSubmit={(event) => {
          event.preventDefault();
          narrow(() => {
            setPeriod(draft);
          });
        }}
      >
        <label>
          С (МСК){' '}
          <input
            type="datetime-local"
            value={draft.from}
            onChange={(e) => {
              setDraft({ ...draft, from: e.target.value });
            }}
          />
        </label>{' '}
        <label>
          По (МСК){' '}
          <input
            type="datetime-local"
            value={draft.to}
            onChange={(e) => {
              setDraft({ ...draft, to: e.target.value });
            }}
          />
        </label>{' '}
        <button type="submit" className="primary">
          Показать
        </button>{' '}
        <label>
          Действие{' '}
          <select
            value={action}
            onChange={(e) => {
              narrow(() => {
                setAction(e.target.value);
              });
            }}
          >
            <option value="">все</option>
            {data?.actions.map((item) => (
              <option key={item.value} value={item.value}>
                {item.label}
              </option>
            ))}
          </select>
        </label>{' '}
        {actor && (
          <button
            type="button"
            onClick={() => {
              narrow(() => {
                setActor(null);
              });
            }}
          >
            Сотрудник: {actor.name} ✕
          </button>
        )}{' '}
        {company && (
          <button
            type="button"
            onClick={() => {
              narrow(() => {
                setCompany(null);
              });
            }}
          >
            Компания: {company.slice(0, 8)} ✕
          </button>
        )}
        <p className={panel.sub}>
          Нажмите на сотрудника или номер компании в строке, чтобы оставить только их записи.{' '}
          {csv ? (
            <>
              <a href={csv} download>
                Выгрузить CSV
              </a>{' '}
              — за выбранный период, без остальных фильтров.
            </>
          ) : (
            'Для выгрузки CSV задайте период не длиннее 366 дней.'
          )}
        </p>
      </form>
      {isError && (
        <p role="alert">{failure(error, `Не удалось загрузить журнал: ${SERVER_DOWN}`)}</p>
      )}
      {data && (
        <>
          <p>
            Записей: {data.count}
            {isFetching && ' (обновляется…)'}
          </p>
          <table className={styles.table}>
            <thead>
              <tr>
                <th scope="col">№</th>
                <th scope="col">Когда (МСК)</th>
                <th scope="col">Кто</th>
                <th scope="col">Действие</th>
                <th scope="col">Компания</th>
                <th scope="col">Объект</th>
                <th scope="col">Подробности</th>
              </tr>
            </thead>
            <tbody>
              {data.results.map((row) => (
                <Row
                  key={row.seq}
                  row={row}
                  onActor={(id, name) => {
                    narrow(() => {
                      setActor({ id, name });
                    });
                  }}
                  onCompany={(id) => {
                    narrow(() => {
                      setCompany(id);
                    });
                  }}
                />
              ))}
            </tbody>
          </table>
          <p>
            <button
              type="button"
              disabled={offset === 0}
              onClick={() => {
                setOffset(Math.max(0, offset - AUDIT_PAGE));
              }}
            >
              ← Новее
            </button>{' '}
            <button
              type="button"
              disabled={offset + AUDIT_PAGE >= data.count}
              onClick={() => {
                setOffset(offset + AUDIT_PAGE);
              }}
            >
              Старее →
            </button>
          </p>
        </>
      )}
    </section>
  );
}
