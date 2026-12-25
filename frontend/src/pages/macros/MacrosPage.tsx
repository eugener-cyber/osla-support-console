import { type Ref, useEffect, useRef, useState } from 'react';

import {
  useArchiveMacroMutation,
  useGetMacrosQuery,
  useGetMeQuery,
} from '../../app/api/consoleApi';
import { categoriesOf, findMacros, type Macro, type MacroFields } from '../../entities/macro/model';
import { failure, SERVER_DOWN } from '../../shared/lib/failure';
import { dateTime } from '../../shared/lib/format';
import { MacroHistory } from './MacroHistory';
import { MacroForm } from './MacroForm';
import styles from './MacrosPage.module.scss';

const EMPTY: MacroFields = { title: '', category: '', text: '', shared: true };

function MacroCard({
  macro,
  cardRef,
  onEdit,
  onCopy,
}: {
  macro: Macro;
  cardRef: Ref<HTMLElement>;
  onEdit: () => void;
  onCopy: () => void;
}) {
  const [archive, { isLoading, error }] = useArchiveMacroMutation();
  const { data: me } = useGetMeQuery(undefined);
  const [history, setHistory] = useState(false);
  return (
    <article ref={cardRef} tabIndex={-1} className={styles.card} aria-label={macro.title}>
      <h2>{macro.title}</h2>
      <p className={styles.sub}>
        {macro.category !== '' && `${macro.category} · `}
        {macro.shared ? 'виден всем' : 'виден только вам'}
        {macro.archived && ' · в архиве'} · автор {macro.author.fullName}, изменён{' '}
        {dateTime.format(new Date(macro.updatedAt))}
      </p>
      <p className={styles.text}>{macro.text}</p>
      <div className={styles.actions}>
        {macro.canEdit && !macro.archived && (
          <button type="button" onClick={onEdit}>
            Изменить
          </button>
        )}
        <button type="button" onClick={onCopy}>
          Копировать
        </button>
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
        {me?.role === 'lead' && macro.shared && (
          <button
            type="button"
            aria-expanded={history}
            onClick={() => {
              setHistory(!history);
            }}
          >
            История
          </button>
        )}
      </div>
      {error && <p role="alert">{failure(error, 'Не удалось изменить макрос.')}</p>}
      {history && <MacroHistory macro={macro} />}
    </article>
  );
}

type Mode = { kind: 'view' } | { kind: 'edit' } | { kind: 'new'; initial: MacroFields };

/** Макросы — заготовленные ответы (#331, ADR-0026): поиск, правка, архив. */
export function MacrosPage() {
  const { data, isLoading, isError, error } = useGetMacrosQuery(undefined);
  const [query, setQuery] = useState('');
  const [category, setCategory] = useState('');
  const [archived, setArchived] = useState(false);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [mode, setMode] = useState<Mode>({ kind: 'view' });
  const card = useRef<HTMLElement>(null);
  const add = useRef<HTMLButtonElement>(null);
  const formWasOpen = useRef(false);
  const macros = data ?? [];
  const categories = categoriesOf(macros);
  const shown = findMacros(macros, query).filter(
    (macro) => macro.archived === archived && (category === '' || macro.category === category),
  );
  // Из всего списка: открытая форма не должна пропасть, если макрос убрали в архив.
  const selected = macros.find((macro) => macro.id === selectedId);

  // Форма закрылась: фокус — на макрос, из которого её открыли, а не в начало страницы.
  useEffect(() => {
    if (formWasOpen.current && mode.kind === 'view') {
      (card.current ?? add.current)?.focus();
    }
    formWasOpen.current = mode.kind !== 'view';
  }, [mode]);

  function view(id: string | null) {
    setSelectedId(id);
    setMode({ kind: 'view' });
  }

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
      {mode.kind === 'view' && (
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
          <button
            ref={add}
            type="button"
            className="primary"
            onClick={() => {
              setMode({ kind: 'new', initial: EMPTY });
            }}
          >
            Новый макрос
          </button>
        </div>
      )}
      {mode.kind === 'new' && (
        <div className={styles.card}>
          <h2>Новый макрос</h2>
          <MacroForm
            initial={mode.initial}
            categories={categories}
            onSaved={(macro) => {
              view(macro.id);
            }}
            onCancel={() => {
              view(selectedId);
            }}
          />
        </div>
      )}
      {mode.kind === 'edit' && selected && (
        <div className={styles.card}>
          <h2>Правка макроса</h2>
          <MacroForm
            macro={selected}
            initial={selected}
            categories={categories}
            onSaved={(macro) => {
              view(macro.id);
            }}
            onCancel={() => {
              view(selected.id);
            }}
          />
        </div>
      )}
      {mode.kind === 'view' && data && (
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
                      view(macro.id);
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
          {selected && (
            <MacroCard
              key={selected.id}
              cardRef={card}
              macro={selected}
              onEdit={() => {
                setMode({ kind: 'edit' });
              }}
              onCopy={() => {
                const { title, category: from, text } = selected;
                const copy = `${title} (копия)`.slice(0, 200);
                setMode({
                  kind: 'new',
                  initial: { title: copy, category: from, text, shared: false },
                });
              }}
            />
          )}
        </div>
      )}
    </section>
  );
}
