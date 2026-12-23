import { useEffect, useState } from 'react';
import { Link } from 'react-router';

import {
  useGetKbArticleQuery,
  useGetKbArticlesQuery,
  useGetKbSuggestionsQuery,
} from '../../app/api/consoleApi';
import { ArticleBody } from '../../entities/kb/ArticleBody';
import { kbCaption, type KbListItem } from '../../entities/kb/model';
import styles from './TicketPage.module.scss';

const SEARCH_LIMIT = 10;

function ArticleText({ id, title }: { id: string; title: string }) {
  const { data, isError, isLoading } = useGetKbArticleQuery(id);
  if (isLoading) {
    return <p role="status">Загрузка статьи…</p>;
  }
  if (isError || data === undefined) {
    return <p role="alert">Не удалось загрузить статью.</p>;
  }
  return (
    <>
      <ArticleBody text={data.body} skipTitle={title} />
      <Link to={`/kb/${id}`}>Открыть в базе знаний</Link>
    </>
  );
}

function Article({ item }: { item: KbListItem }) {
  const [open, setOpen] = useState(false);
  return (
    <li>
      <button
        type="button"
        className={styles.articleTitle}
        aria-expanded={open}
        onClick={() => {
          setOpen(!open);
        }}
      >
        {item.title}
      </button>
      <div className={styles.sub}>
        {[kbCaption({ ...item, type: '' }), item.flagged && 'на доработке']
          .filter(Boolean)
          .join(' · ')}
      </div>
      {open && <ArticleText id={item.id} title={item.title} />}
    </li>
  );
}

function Articles({ items, empty }: { items: KbListItem[]; empty: string }) {
  if (items.length === 0) {
    return <p className={styles.sub}>{empty}</p>;
  }
  return (
    <ul className={styles.articles}>
      {items.map((item) => (
        <Article key={item.id} item={item} />
      ))}
    </ul>
  );
}

/**
 * Статьи по теме обращения (#196): до 5 подсказок по теме и первому сообщению и поиск по базе
 * знаний, не уходя из обращения. Статья раскрывается прямо в панели.
 */
export function KbSuggestions({ ticketId }: { ticketId: string }) {
  const [typed, setTyped] = useState('');
  const [query, setQuery] = useState('');
  useEffect(() => {
    const timer = window.setTimeout(() => {
      setQuery(typed.trim());
    }, 300);
    return () => {
      window.clearTimeout(timer);
    };
  }, [typed]);
  const suggestions = useGetKbSuggestionsQuery(ticketId);
  const search = useGetKbArticlesQuery({ query }, { skip: query === '' });

  let content;
  if (query !== '') {
    content = search.isError ? (
      <p role="alert">Не удалось выполнить поиск.</p>
    ) : (
      search.data && (
        <Articles items={search.data.slice(0, SEARCH_LIMIT)} empty="Ничего не найдено." />
      )
    );
  } else {
    content = suggestions.isError ? (
      <p role="alert">Не удалось подобрать статьи.</p>
    ) : (
      suggestions.data && <Articles items={suggestions.data} empty="Подходящих статей нет." />
    );
  }

  return (
    <section aria-labelledby="kb-suggestions" className={styles.panel}>
      <h2 id="kb-suggestions">Статьи по теме</h2>
      <input
        type="search"
        aria-label="Поиск по базе знаний"
        placeholder="Поиск по базе знаний"
        value={typed}
        onChange={(event) => {
          setTyped(event.target.value);
        }}
      />
      {content}
    </section>
  );
}
