import { type SyntheticEvent, useId, useState } from 'react';

import { useCreateMacroMutation, useEditMacroMutation } from '../../app/api/consoleApi';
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
  const listId = useId();
  const error = creating.error ?? editing.error;
  const changedByOther = macro !== undefined && macro.version !== version && !editing.isLoading;
  const conflict = error !== undefined && 'status' in error && error.status === 409;

  function set(change: Partial<MacroFields>) {
    setFields({ ...fields, ...change });
  }

  async function submit(event: SyntheticEvent) {
    event.preventDefault();
    const body = {
      ...fields,
      title: fields.title.trim(),
      category: fields.category.trim(),
      text: fields.text.trim(),
    };
    if (macro !== undefined) {
      setVersion(macro.version);
    }
    const result =
      macro === undefined
        ? await create(body)
        : await edit({ ...body, id: macro.id, version: macro.version });
    if (result.data !== undefined) {
      onSaved(result.data);
    }
  }

  return (
    <form
      className={styles.form}
      aria-label={macro === undefined ? 'Новый макрос' : 'Правка макроса'}
      onSubmit={(event) => void submit(event)}
    >
      <label>
        Название
        <input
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
            Пока вы правили, макрос изменили. Ваш текст не потерян. Сейчас сохранено:{' '}
            <strong>{macro.title}</strong>
          </p>
          <p className={styles.text}>{macro.text}</p>
        </div>
      )}
      {error && !(conflict && changedByOther) && (
        <p role="alert">{failure(error, 'Не удалось сохранить макрос.')}</p>
      )}
      <div className={styles.actions}>
        <button
          type="submit"
          className="primary"
          disabled={
            creating.isLoading ||
            editing.isLoading ||
            fields.title.trim() === '' ||
            fields.text.trim() === ''
          }
        >
          {changedByOther ? 'Сохранить мой вариант' : 'Сохранить'}
        </button>
        <button type="button" onClick={onCancel}>
          Отмена
        </button>
      </div>
    </form>
  );
}
