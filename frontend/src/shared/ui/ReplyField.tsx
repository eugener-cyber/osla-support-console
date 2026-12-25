import { type Ref, useId } from 'react';

import styles from './ReplyField.module.scss';

/** Поле ответа клиенту с кнопкой отправки (#317, #319); отправляет форма, в которой оно стоит. */
export function ReplyField({
  label,
  text,
  setText,
  rows,
  maxLength,
  sending,
  hideSend = false,
  fieldRef,
}: {
  label: string;
  text: string;
  setText: (text: string) => void;
  rows: number;
  maxLength?: number;
  sending: boolean;
  /** Кнопку заменяет другая, например подтверждение. */
  hideSend?: boolean;
  /** Само поле: чтобы вставить текст туда, где курсор. */
  fieldRef?: Ref<HTMLTextAreaElement>;
}) {
  const id = useId();
  return (
    <>
      <label htmlFor={id}>{label}</label>
      <div className={styles.field}>
        <textarea
          id={id}
          ref={fieldRef}
          value={text}
          rows={rows}
          maxLength={maxLength}
          onChange={(e) => {
            setText(e.target.value);
          }}
        />
        {!hideSend && (
          <button
            type="submit"
            className="primary"
            aria-label="Отправить ответ"
            title="Отправить ответ"
            disabled={sending || text.trim() === ''}
          >
            <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
              <path d="M21 3L10 14M21 3l-7 18-4-7-7-4z" />
            </svg>
          </button>
        )}
      </div>
    </>
  );
}
