import { type SyntheticEvent, useEffect, useId, useRef, useState } from 'react';

import {
  useArchiveMacroMutation,
  useCreateMacroMutation,
  useEditMacroMutation,
} from '../../app/api/consoleApi';
import {
  type Macro,
  MACRO_HINT,
  MACRO_TEXT_MAX,
  type MacroFields,
} from '../../entities/macro/model';
import { failure } from '../../shared/lib/failure';
import styles from './MacrosPage.module.scss';

/**
 * Новый макрос или правка существующего (#331). Пока форма открыта, макрос могли изменить: тогда
 * введённое остаётся, рядом виден новый текст, и сохранить можно только явно.
 */
export function MacroForm({
  macro,
  initial,
  categories,
  onSaved,
  onCancel,
}: {
  /** Что правим; без него создаётся новый. */
  macro?: Macro;
  initial: MacroFields;
  categories: string[];
  onSaved: (macro: Macro) => void;
  onCancel: () => void;
}) {
  const [fields, setFields] = useState<MacroFields>({
    title: initial.title,
    category: initial.category,
    text: initial.text,
    shared: initial.shared,
  });
  const [version, setVersion] = useState(macro?.version ?? 0);
  const [create, creating] = useCreateMacroMutation();
  const [edit, editing] = useEditMacroMutation();
  const [archive, archiving] = useArchiveMacroMutation();
  const listId = useId();
  const title = useRef<HTMLInputElement>(null);
  const saving = creating.isLoading || editing.isLoading || archiving.isLoading;
  const error = creating.error ?? editing.error ?? archiving.error;
  const changedByOther = macro !== undefined && macro.version !== version && !saving;
  const conflict = error !== undefined && 'status' in error && error.status === 409;
  // Макрос могли сделать общим, пока форма открыта: личным он уже не станет.
  const shared = fields.shared || macro?.shared === true;
  const empty = fields.title.trim() === '' || fields.text.trim() === '';

  useEffect(() => {
    title.current?.focus();
  }, []);

  // После отказа нажатой кнопки уже нет: фокус возвращается в форму, а не в начало страницы.
  useEffect(() => {
    if (!saving && document.activeElement === document.body) {
      title.current?.focus();
    }
  }, [saving, changedByOther, macro?.archived]);

  function set(change: Partial<MacroFields>) {
    setFields({ ...fields, ...change });
  }

  /** `seen` — версия, которую сотрудник видел: по ней сервер узнаёт о чужой правке. */
  async function save(seen: number) {
    setVersion(seen);
    archiving.reset();
    const body = {
      title: fields.title.trim(),
      category: fields.category.trim(),
      text: fields.text.trim(),
      shared,
    };
    const result =
      macro === undefined
        ? await create(body)
        : await edit({ ...body, id: macro.id, version: seen });
    if (result.data !== undefined) {
      onSaved(result.data);
    }
  }

  function submit(event: SyntheticEvent) {
    event.preventDefault();
    // Enter в поле не должен затереть чужую правку: её заменяет только отдельная кнопка.
    if (!changedByOther && !saving && !empty) {
      void save(version);
    }
  }

  return (
    <form
      className={styles.form}
      aria-label={macro === undefined ? 'Новый макрос' : 'Правка макроса'}
      onSubmit={submit}
    >
      <label>
        Название
        <input
          ref={title}
          value={fields.title}
          maxLength={200}
          onChange={(e) => {
            set({ title: e.target.value });
          }}
        />
      </label>
      <label>
        Категория
        <input
          value={fields.category}
          maxLength={60}
          list={listId}
          placeholder="например, Вход"
          onChange={(e) => {
            set({ category: e.target.value });
          }}
        />
      </label>
      <datalist id={listId}>
        {categories.map((category) => (
          <option key={category} value={category} />
        ))}
      </datalist>
      <label>
        Текст
        <textarea
          value={fields.text}
          maxLength={MACRO_TEXT_MAX}
          rows={10}
          onChange={(e) => {
            set({ text: e.target.value });
          }}
        />
      </label>
      <p className={styles.sub}>{MACRO_HINT}</p>
      {macro?.shared === true ? (
        <p className={styles.sub}>Общий макрос: его видят все. Сделать личным нельзя.</p>
      ) : (
        <fieldset className={styles.visibility}>
          <legend>Кому виден</legend>
          {[true, false].map((shared) => (
            <label key={String(shared)}>
              <input
                type="radio"
                name={`${listId}-shared`}
                checked={fields.shared === shared}
                onChange={() => {
                  set({ shared });
                }}
              />{' '}
              {shared ? 'Всем' : 'Только мне'}
            </label>
          ))}
        </fieldset>
      )}
      {changedByOther && (
        <div role="alert" className={styles.conflict}>
          <p>
            {macro.archived
              ? 'Пока вы правили, макрос убрали в архив. Ваш текст не потерян: верните макрос, чтобы сохранить.'
              : 'Пока вы правили, макрос изменили. Ваш текст не потерян. Сейчас сохранено:'}
          </p>
          {!macro.archived && (
            <>
              <p>
                <strong>{macro.title}</strong>
                {macro.category !== '' && ` · ${macro.category}`}
              </p>
              <p className={styles.text}>{macro.text}</p>
            </>
          )}
        </div>
      )}
      {error && !(conflict && changedByOther) && (
        <p role="alert">{failure(error, 'Не удалось сохранить макрос.')}</p>
      )}
      <div className={styles.actions}>
        {!changedByOther && (
          <button type="submit" className="primary" disabled={saving || empty}>
            Сохранить
          </button>
        )}
        {changedByOther && !macro.archived && (
          <button
            type="button"
            className="primary"
            disabled={empty}
            onClick={() => void save(macro.version)}
          >
            Сохранить мой вариант
          </button>
        )}
        {changedByOther && macro.archived && (
          <button
            type="button"
            className="primary"
            onClick={() => {
              editing.reset();
              void archive({ id: macro.id, archived: false, version: macro.version });
            }}
          >
            Вернуть из архива
          </button>
        )}
        <button type="button" onClick={onCancel}>
          Отмена
        </button>
      </div>
    </form>
  );
}
