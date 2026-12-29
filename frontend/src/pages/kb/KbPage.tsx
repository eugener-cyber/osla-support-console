import { useEffect, useMemo, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router';

import { useGetKbArticlesQuery } from '../../app/api/consoleApi';
import { kbNumber, kbPlace } from '../../entities/kb/model';
import { articlesCount, buildKbTree, kbSection } from '../../entities/kb/tree';
import { NotConnected, isNotConnected } from '../../shared/ui/NotConnected';
import styles from './KbPage.module.scss';
import { KbBlocks, KbSectionList } from './KbSections';
import { useScrollTop } from './useScrollTop';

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

/**
 * База знаний (#188, #360): на входе — блоки разделов, `?module=X` — статьи раздела X,
 * с поиском — плоский список найденного. Поиск уходит с задержкой.
 */
export function KbPage() {
  const [params] = useSearchParams();
  const module = params.get('module') ?? '';
  // Ключ — раздел: поле поиска не переносит набранное с одной страницы на другую.
  return <KbView key={module} module={module} />;
}

function KbView({ module }: { module: string }) {
  const [params, setParams] = useSearchParams();
  const query = params.get('query') ?? '';
  const [typed, setTyped] = useState(query);
  const sent = useRef(query);
  useScrollTop(module);

  // Запрос сменился не вводом, а переходом (меню, «Назад») — поле показывает то, что в адресе.
  useEffect(() => {
    if (query !== sent.current) {
      sent.current = query;
      setTyped(query);
    }
  }, [query]);

  // Поиск уходит в адрес через 300 мс после ввода (#191).
  useEffect(() => {
    const value = typed.trim();
    if (value === query) {
      return undefined;
    }
    const timer = window.setTimeout(() => {
      sent.current = value;
      setParams((prev) => withParam(prev, 'query', value), { replace: true });
    }, 300);
    return () => {
      window.clearTimeout(timer);
    };
  }, [typed, query, setParams]);

  const all = useGetKbArticlesQuery({});
  const search = useGetKbArticlesQuery({ query }, { skip: query === '' });
  const { error, isLoading, isFetching, isError } = query === '' ? all : search;
  const sections = useMemo(() => buildKbTree(all.data ?? []), [all.data]);
  const section = sections.find((item) => item.title === module);
  // Раздел отбирается здесь: сервер не знает категорий справочного центра и «Прочего» (#360).
  const found =
    query === ''
      ? undefined
      : search.data?.filter((item) => module === '' || kbSection(item) === module);

  if (module !== '' && all.isSuccess && section === undefined) {
    return (
      <>
        <p role="alert">Раздел не найден.</p>
        <Link to="/kb">К разделам базы знаний</Link>
      </>
    );
  }
  return (
    <>
      {module !== '' && (
        <p>
          <Link to="/kb">← База знаний</Link>
        </p>
      )}
      <h1>{module || 'База знаний'}</h1>
      {section !== undefined && <p className={styles.sub}>{articlesCount(section.count)}</p>}
      <div className={styles.filters}>
        <label>
          {module === '' ? 'Поиск' : 'Поиск в разделе'}{' '}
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
      {query !== '' && module !== '' && (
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
      {(found?.length === 0 || (query === '' && all.data?.length === 0)) && (
        <p>Статей не найдено.</p>
      )}
      {query === '' && module === '' && sections.length > 0 && <KbBlocks sections={sections} />}
      {query === '' && section !== undefined && <KbSectionList section={section} />}
      {found !== undefined && found.length > 0 && (
        <>
          <p className={styles.sub}>Найдено: {found.length}</p>
          <table className={styles.table} aria-busy={isFetching} aria-label="Статьи">
            <thead>
              <tr>
                <th scope="col">Статья</th>
                <th scope="col">Где в системе или раздел</th>
                <th scope="col">Тип</th>
              </tr>
            </thead>
            <tbody>
              {found.map((item) => (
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
