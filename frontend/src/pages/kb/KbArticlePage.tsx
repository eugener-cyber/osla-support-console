import { useLayoutEffect } from 'react';
import { Link, useLocation, useNavigate, useParams } from 'react-router';

import { useGetKbArticleQuery } from '../../app/api/consoleApi';
import { ArticleBody } from '../../entities/kb/ArticleBody';
import { KB_ID, kbNumber } from '../../entities/kb/model';
import { kbSection, kbSectionUrl } from '../../entities/kb/tree';
import { NotConnected, isNotConnected } from '../../shared/ui/NotConnected';
import styles from './KbPage.module.scss';
import { useScrollTop } from './useScrollTop';

/**
 * Статья (#188). Тело выводится как есть: «Где в системе», роли и «Как спрашивают» уже в нём,
 * поэтому из полей они не повторяются. Номер не по шаблону — без запроса. Пустые поля статьи
 * справочного центра (тип, модуль, путь) не выводятся (#255). Раздел — ссылка сверху (#360). Адрес статьи-дубля открывает
 * основную (#290): адрес меняется на её, а строка «объединена» переживает переход через state.
 */
export function KbArticlePage() {
  const { articleId = '' } = useParams();
  const valid = KB_ID.test(articleId);
  const { data, error, isLoading, isError } = useGetKbArticleQuery(articleId, { skip: !valid });
  const status = (error as { status?: number } | undefined)?.status;
  useScrollTop(articleId);
  const navigate = useNavigate();
  const location = useLocation();
  const replacedFrom =
    data?.replacedFrom ??
    (location.state as { replacedFrom?: string } | null)?.replacedFrom ??
    null;
  // Не useEffect: статья-дубль из кэша показалась бы раньше замены адреса, и при уходе в этот миг
  // замена вернула бы на статью (#366, как #362).
  useLayoutEffect(() => {
    if (data?.replacedFrom) {
      void navigate(`/kb/${data.id}`, {
        replace: true,
        state: { replacedFrom: data.replacedFrom },
      });
    }
  }, [data, navigate]);

  if (isNotConnected(error)) {
    return <NotConnected section="База знаний" />;
  }
  if (isError && status !== 404) {
    return (
      <>
        <p role="alert">Не удалось загрузить статью.</p>
        <Link to="/kb">К списку статей</Link>
      </>
    );
  }
  // Номер не по шаблону или 404 (#191).
  if (!valid || isError) {
    return (
      <>
        <p role="alert">Статья не найдена.</p>
        <Link to="/kb">К списку статей</Link>
      </>
    );
  }
  if (isLoading || data === undefined) {
    return <p role="status">Загрузка…</p>;
  }
  const section = kbSection(data);
  const caption = [kbNumber(data.id), data.path, data.type].filter(Boolean).join(' · ');
  const related = data.related.filter((item) => KB_ID.test(item.id));
  return (
    <>
      <nav className={styles.crumbs} aria-label="Где статья">
        <Link to="/kb">← База знаний</Link>
        <span aria-hidden="true">/</span>
        <Link to={kbSectionUrl(section)}>{section}</Link>
      </nav>
      <h1>{data.title}</h1>
      {replacedFrom !== null && KB_ID.test(replacedFrom) && (
        <p role="note" className={styles.sub}>
          Статья {replacedFrom} объединена с этой.
        </p>
      )}
      {caption !== '' && <p className={styles.sub}>{caption}</p>}
      {data.tags.length > 0 && <p className={styles.sub}>Теги: {data.tags.join(', ')}</p>}
      {data.reviewFlags.length > 0 && (
        <section className={styles.flags} aria-label="На доработке">
          <strong>На доработке</strong>
          <ul>
            {data.reviewFlags.map((flag) => (
              <li key={flag}>{flag}</li>
            ))}
          </ul>
        </section>
      )}
      <article className={styles.article}>
        <ArticleBody text={data.body} skipTitle={data.title} />
      </article>
      {related.length > 0 && (
        <section aria-label="Похожие статьи">
          <h2>Похожие статьи</h2>
          <ul>
            {related.map((item) => (
              <li key={item.id}>
                <Link to={`/kb/${item.id}`}>{item.title}</Link>
              </li>
            ))}
          </ul>
        </section>
      )}
    </>
  );
}
