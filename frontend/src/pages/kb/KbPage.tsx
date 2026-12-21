import { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router';

import { useGetKbArticlesQuery } from '../../app/api/consoleApi';
import { NotConnected, isNotConnected } from '../../shared/ui/NotConnected';
import styles from './KbPage.module.scss';

/** Модули — из загруженных статей (#191); выбранный, но отсутствующий в данных, остаётся в списке. */
function modulesOf(all: { module: string }[] | undefined, selected: string | undefined): string[] {
  const found = new Set(all?.map((item) => item.module));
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
        <label>
          Модуль{' '}
          <select
            value={module ?? ''}
            onChange={(e) => {
              setParam('module', e.target.value);
            }}
          >
            <option value="">Все</option>
            {modulesOf(all, module).map((value) => (
              <option key={value} value={value}>
                {value}
              </option>
            ))}
          </select>
        </label>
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
              <th scope="col">Где в системе</th>
              <th scope="col">Тип</th>
            </tr>
          </thead>
          <tbody>
            {data.map((item) => (
              <tr key={item.id}>
                <td>
                  <Link to={`/kb/${item.id}`}>{item.title}</Link>
                  {item.flagged && <span className={styles.flag}>на доработке</span>}
                  <div className={styles.sub}>{item.id}</div>
                </td>
                <td>{item.path}</td>
                <td>{item.type}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  );
}
