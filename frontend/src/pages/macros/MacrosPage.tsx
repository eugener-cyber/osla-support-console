import { useState } from 'react';

import { useArchiveMacroMutation, useGetMacrosQuery } from '../../app/api/consoleApi';
import { categoriesOf, findMacros, type Macro } from '../../entities/macro/model';
import { failure, SERVER_DOWN } from '../../shared/lib/failure';
import { dateTime } from '../../shared/lib/format';
import styles from './MacrosPage.module.scss';

function MacroCard({ macro }: { macro: Macro }) {
  const [archive, { isLoading, error }] = useArchiveMacroMutation();
  return (
    <article className={styles.card} aria-label={macro.title}>
      <h2>{macro.title}</h2>
      <p className={styles.sub}>
        {macro.category !== '' && `${macro.category} · `}
        {macro.shared ? 'виден всем' : 'виден только вам'}
        {macro.archived && ' · в архиве'} · автор {macro.author.fullName}, изменён{' '}
        {dateTime.format(new Date(macro.updatedAt))}
      </p>
      <p className={styles.text}>{macro.text}</p>
      <div className={styles.actions}>
        {macro.canEdit && (
          <button
            type="button"
            disabled={isLoading}
            onClick={() => {
              void archive({ id: macro.id, archived: !macro.archived, version: macro.version });
            }}
          >
            {macro.archived ? 'Вернуть из архива' : 'В архив'}
          </button>
        )}
      </div>
      {error && <p role="alert">{failure(error, 'Не удалось изменить макрос.')}</p>}
    </article>
  );
}

/** Макросы — заготовленные ответы (#331, ADR-0026): поиск и архив. */
export function MacrosPage() {
  const { data, isLoading, isError, error } = useGetMacrosQuery(undefined);
  const [query, setQuery] = useState('');
  const [category, setCategory] = useState('');
  const [archived, setArchived] = useState(false);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const macros = data ?? [];
  const categories = categoriesOf(macros);
  const shown = findMacros(macros, query).filter(
    (macro) => macro.archived === archived && (category === '' || macro.category === category),
  );
  // Из всего списка: убранный в архив можно сразу вернуть.
  const selected = macros.find((macro) => macro.id === selectedId);

  return (
    <section aria-label="Макросы">
      <h1>Макросы</h1>
      <p className={styles.sub}>
        Заготовленные ответы на частые вопросы. Общие видят все, кто отвечает на обращения, личные —
        только автор.
      </p>
      {isLoading && <p role="status">Загрузка…</p>}
      {isError && (
        <p role="alert">{failure(error, `Не удалось загрузить макросы: ${SERVER_DOWN}`)}</p>
      )}
      <div className={styles.filters}>
        <input
          type="search"
          aria-label="Поиск макросов"
          placeholder="Название или текст"
          value={query}
          onChange={(e) => {
            setQuery(e.target.value);
          }}
        />
        <select
          aria-label="Категория"
          value={category}
          onChange={(e) => {
            setCategory(e.target.value);
          }}
        >
          <option value="">Все категории</option>
          {categories.map((name) => (
            <option key={name}>{name}</option>
          ))}
        </select>
        <label>
          <input
            type="checkbox"
            checked={archived}
            onChange={(e) => {
              setArchived(e.target.checked);
            }}
          />{' '}
          Архив
        </label>
      </div>
      {data && (
        <div className={styles.layout}>
          {shown.length === 0 ? (
            <p>{archived ? 'В архиве ничего не нашлось.' : 'Макросов не нашлось.'}</p>
          ) : (
            <ul className={styles.list} aria-label="Список макросов">
              {shown.map((macro) => (
                <li key={macro.id}>
                  <button
                    type="button"
                    aria-pressed={macro.id === selectedId}
                    onClick={() => {
                      setSelectedId(macro.id);
                    }}
                  >
                    <span className={styles.name}>{macro.title}</span>
                    <span className={styles.sub}>
                      {[macro.category, macro.shared ? '' : 'личный'].filter(Boolean).join(' · ')}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
          {selected && <MacroCard key={selected.id} macro={selected} />}
        </div>
      )}
    </section>
  );
}
