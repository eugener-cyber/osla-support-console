import { useEffect, useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router';

import { useGetKbArticlesQuery } from '../../app/api/consoleApi';
import { kbNumber, kbPlace } from '../../entities/kb/model';
import { buildKbTree } from '../../entities/kb/tree';
import { NotConnected, isNotConnected } from '../../shared/ui/NotConnected';
import styles from './KbPage.module.scss';
import { KbTree, type KbTreeOpen } from './KbTree';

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

/** Копия адреса с новым набором повторяющегося параметра. */
function withList(params: URLSearchParams, name: string, values: string[]) {
  const next = new URLSearchParams(params);
  next.delete(name);
  for (const value of values) {
    next.append(name, value);
  }
  return next;
}

/**
 * База знаний (#188): без поиска — дерево разделов, раскрытое хранится в адресе
 * (`open`, `opensub`, #295); с поиском — плоский список найденного. Поиск уходит с задержкой.
 */
export function KbPage() {
  const [params, setParams] = useSearchParams();
  const query = params.get('query') ?? '';
  const module = params.get('module') ?? undefined;
  const [typed, setTyped] = useState(query);

  // Поиск уходит в адрес через 300 мс после ввода; прочие параметры берутся из текущего адреса,
  // поэтому раскрытие разделов во время задержки не теряется (#191).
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

  // Старый адрес `?module=X` без поиска — дерево с раскрытым разделом X (#295, R5).
  useEffect(() => {
    if (module === undefined || query !== '') {
      return;
    }
    setParams(
      (prev) => {
        const open = prev.getAll('open');
        const next = withList(prev, 'open', open.includes(module) ? open : [...open, module]);
        next.delete('module');
        return next;
      },
      { replace: true },
    );
  }, [module, query, setParams]);

  const tree = useGetKbArticlesQuery({});
  const found = useGetKbArticlesQuery({ query, module }, { skip: query === '' });
  const { data, error, isLoading, isFetching, isError } = query === '' ? tree : found;
  const sections = useMemo(() => buildKbTree(tree.data ?? []), [tree.data]);
  // До замены адреса раздел из `?module=` уже раскрыт: без мелькания свёрнутого дерева.
  const open = params.getAll('open');
  const state: KbTreeOpen = {
    open: module !== undefined && !open.includes(module) ? [...open, module] : open,
    openSub: params.getAll('opensub'),
  };

  function setOpen(next: KbTreeOpen) {
    setParams((prev) => withList(withList(prev, 'open', next.open), 'opensub', next.openSub), {
      replace: true,
    });
  }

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
      </div>
      {isLoading && <p role="status">Загрузка…</p>}
      {isNotConnected(error) ? (
        <NotConnected section="База знаний" />
      ) : (
        isError && <p role="alert">Не удалось загрузить статьи.</p>
      )}
      {query !== '' && module !== undefined && (
        <p className={styles.scope}>
          Только раздел «{module}»{' '}
          <button
            type="button"
            onClick={() => {
              setParams((prev) => withParam(prev, 'module', undefined), { replace: true });
            }}
          >
            Искать везде
          </button>
        </p>
      )}
      {data?.length === 0 && <p>Статей не найдено.</p>}
      {query === '' && data !== undefined && data.length > 0 && (
        <KbTree sections={sections} state={state} onChange={setOpen} />
      )}
      {query !== '' && data !== undefined && data.length > 0 && (
        <>
          <p className={styles.sub}>Найдено: {data.length}</p>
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
                    {item.tags.length > 0 && (
                      <div className={styles.sub}>{item.tags.join(', ')}</div>
                    )}
                  </td>
                  <td>{kbPlace(item)}</td>
                  <td>{item.type}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </>
  );
}
