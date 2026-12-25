import { useEffect, useRef, useState } from 'react';

import {
  useGetMacroHistoryQuery,
  useGetMacrosQuery,
  useRestoreMacroMutation,
} from '../../app/api/consoleApi';
import {
  changeOf,
  type Macro,
  MACRO_OP_LABELS,
  type MacroVersion,
} from '../../entities/macro/model';
import { failure, SERVER_DOWN } from '../../shared/lib/failure';
import { dateTime } from '../../shared/lib/format';
import styles from './MacrosPage.module.scss';

const FIELDS = [
  ['title', 'Название'],
  ['category', 'Категория'],
  ['text', 'Текст'],
] as const;

/** Изменённые поля: удалённое зачёркнуто, добавленное подчёркнуто. */
function Changes({ before, after }: { before: MacroVersion; after: MacroVersion }) {
  return FIELDS.filter(([key]) => before[key] !== after[key]).map(([key, label]) => {
    const change = changeOf(before[key], after[key]);
    return (
      <div key={key}>
        <span className={styles.sub}>{label}</span>
        <p className={styles.text}>
          {change.start}
          {change.before !== '' && <del>{change.before}</del>}
          {change.before !== '' && change.after !== '' && ' '}
          {change.after !== '' && <ins>{change.after}</ins>}
          {change.end}
        </p>
      </div>
    );
  });
}

/** История общего макроса для руководителя: кто, когда, что изменил, и возврат версии (#331). */
export function MacroHistory({ macro }: { macro: Macro }) {
  const { data, isLoading, isError, error } = useGetMacroHistoryQuery(macro.id, {
    refetchOnMountOrArgChange: true,
  });
  // Список перечитывается вместе с историей: возврат идёт от той версии, что видна в ней.
  useGetMacrosQuery(undefined, { refetchOnMountOrArgChange: true });
  const [restore, restoring] = useRestoreMacroMutation();
  const [confirming, setConfirming] = useState<number | null>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const confirm = useRef<HTMLButtonElement>(null);

  // Нажатая кнопка исчезает: фокус — на подтверждение, после него — к началу истории.
  useEffect(() => {
    if (confirming !== null) {
      confirm.current?.focus();
    } else if (document.activeElement === document.body) {
      heading.current?.focus();
    }
  }, [confirming]);

  return (
    <section aria-label="История изменений">
      <h3 ref={heading} tabIndex={-1}>
        История изменений
      </h3>
      {isLoading && <p role="status">Загрузка…</p>}
      {isError && (
        <p role="alert">{failure(error, `Не удалось загрузить историю: ${SERVER_DOWN}`)}</p>
      )}
      {restoring.error && (
        <p role="alert">{failure(restoring.error, 'Не удалось вернуть версию.')}</p>
      )}
      <ol className={styles.history}>
        {data?.map((row, index) => {
          const before = data[index + 1];
          const differs = FIELDS.some(([key]) => row[key] !== macro[key]);
          return (
            <li key={row.version} aria-label={`Версия ${String(row.version)}`}>
              <strong>
                {MACRO_OP_LABELS[row.op]}
                {row.restoredFrom !== null && ` ${String(row.restoredFrom)}`}
              </strong>
              <div className={styles.sub}>
                Версия {row.version} · {row.changedBy.fullName},{' '}
                {dateTime.format(new Date(row.changedAt))}
              </div>
              {before && <Changes before={before} after={row} />}
              {(before === undefined || differs) && (
                <details>
                  <summary>Текст этой версии</summary>
                  <p>{row.title}</p>
                  <p className={styles.sub}>Категория: {row.category || 'не указана'}</p>
                  <p className={styles.text}>{row.text}</p>
                </details>
              )}
              {differs && !macro.archived && confirming !== row.version && (
                <button
                  type="button"
                  onClick={() => {
                    setConfirming(row.version);
                  }}
                >
                  Вернуть эту версию
                </button>
              )}
              {confirming === row.version && (
                <p role="group" aria-label="Подтверждение">
                  Название, категория и текст станут как в версии {row.version}. Нынешние останутся
                  в истории.{' '}
                  <button
                    ref={confirm}
                    type="button"
                    className="primary"
                    disabled={restoring.isLoading}
                    onClick={() => {
                      setConfirming(null);
                      void restore({ id: macro.id, to: row.version, version: macro.version });
                    }}
                  >
                    Вернуть
                  </button>{' '}
                  <button
                    type="button"
                    onClick={() => {
                      setConfirming(null);
                    }}
                  >
                    Отмена
                  </button>
                </p>
              )}
            </li>
          );
        })}
      </ol>
      {macro.archived && (
        <p className={styles.sub}>
          Чтобы вернуть прежнюю версию, сначала верните макрос из архива.
        </p>
      )}
    </section>
  );
}
