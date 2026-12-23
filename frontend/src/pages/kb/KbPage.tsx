import { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router';

import { useGetKbArticlesQuery } from '../../app/api/consoleApi';
import { kbNumber, kbPlace } from '../../entities/kb/model';
import { NotConnected, isNotConnected } from '../../shared/ui/NotConnected';
import styles from './KbPage.module.scss';

/**
 * Модули — из загруженных статей (#191); выбранный, но отсутствующий в данных, остаётся в списке.
 * У статей справочного центра модуля нет (#255): пустой в список не попадает.
 */
function modulesOf(all: { module: string }[] | undefined, selected: string | undefined): string[] {
  const found = new Set(all?.map((item) => item.module).filter(Boolean));
  if (selected !== undefined) {
    found.add(selected);
  }
  return [...found].sort((a, b) => a.localeCompare(b, 'ru'));
}

/** Копия адреса с одним изменённым параметром; пустое значение убирает его. */
function withParam(params: URLSearchParams, name: string, value: string | undefined) {
  const next = new URLSearchParams(params);
  if (value === undefined || value === '') {
    next.delete(name);
  } else {
    next.set(name, value);
  }
  return next;
}

/** База знаний (#188): поиск и модуль — в адресе страницы; поиск уходит с задержкой. */
export function KbPage() {
  const [params, setParams] = useSearchParams();
  const query = params.get('query') ?? '';
  const module = params.get('module') ?? undefined;
  const [typed, setTyped] = useState(query);

  // Поиск уходит в адрес через 300 мс после ввода; прочие отборы берутся из текущего адреса,
  // поэтому смена модуля во время задержки не теряется (#191).
  useEffect(() => {
    const value = typed.trim();
    if (value === query) {
      return undefined;
    }
    const timer = window.setTimeout(() => {
      setParams((prev) => withParam(prev, 'query', value), { replace: true });
    }, 300);
    return () => {
      window.clearTimeout(timer);
    };
  }, [typed, query, setParams]);

  function setParam(name: string, value: string | undefined) {
    setParams((prev) => withParam(prev, name, value), { replace: true });
  }

  // Полный список без отборов: из него модули; тот же запрос, что у страницы без отборов.
  const { data: all } = useGetKbArticlesQuery({});
  const modules = modulesOf(all, module);
  const { data, error, isLoading, isFetching, isError } = useGetKbArticlesQuery({
    query: query || undefined,
    module,
  });

  return (
    <>
      <h1>База знаний</h1>
      <div className={styles.filters}>
        <label>
          Поиск{' '}
          <input
            type="search"
            placeholder="Название, вопрос или раздел"
            value={typed}
            onChange={(e) => {
              setTyped(e.target.value);
            }}
          />
        </label>
        {modules.length > 0 && (
          <label>
            Модуль{' '}
            <select
              value={module ?? ''}
              onChange={(e) => {
                setParam('module', e.target.value);
              }}
            >
              <option value="">Все</option>
              {modules.map((value) => (
                <option key={value} value={value}>
                  {value}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>
      {isLoading && <p role="status">Загрузка…</p>}
      {isNotConnected(error) ? (
        <NotConnected section="База знаний" />
      ) : (
        isError && <p role="alert">Не удалось загрузить статьи.</p>
      )}
      {data?.length === 0 && <p>Статей не найдено.</p>}
      {data !== undefined && data.length > 0 && (
        <table className={styles.table} aria-busy={isFetching} aria-label="Статьи">
          <thead>
            <tr>
              <th scope="col">Статья</th>
              <th scope="col">Где в системе или раздел</th>
              <th scope="col">Тип</th>
            </tr>
          </thead>
          <tbody>
            {data.map((item) => (
              <tr key={item.id}>
                <td>
                  <Link to={`/kb/${item.id}`}>{item.title}</Link>
                  {item.flagged && <span className={styles.flag}>на доработке</span>}
                  {kbNumber(item.id) !== undefined && <div className={styles.sub}>{item.id}</div>}
                  {item.tags.length > 0 && <div className={styles.sub}>{item.tags.join(', ')}</div>}
                </td>
                <td>{kbPlace(item)}</td>
                <td>{item.type}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  );
}
