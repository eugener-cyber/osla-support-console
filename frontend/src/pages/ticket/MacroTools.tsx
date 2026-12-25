import {
  type KeyboardEvent,
  type ReactNode,
  type RefObject,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from 'react';
import { flushSync } from 'react-dom';

import { useGetMacrosQuery, useGetMeQuery } from '../../app/api/consoleApi';
import { categoriesOf, findMacros, type Macro, MACRO_TEXT_MAX } from '../../entities/macro/model';
import { readRecent, recentFirst, rememberRecent } from '../../entities/macro/recent';
import { failure, SERVER_DOWN } from '../../shared/lib/failure';
import { MacroForm } from '../macros/MacroForm';
import styles from './MacroTools.module.scss';

/** Окно поверх страницы: фокус на первом поле, ловушка фокуса и Escape — от браузера. */
function Modal({
  label,
  onClose,
  children,
}: {
  label: string;
  onClose: () => void;
  children: ReactNode;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  // Закрывать до удаления из страницы: только тогда браузер вернёт фокус на кнопку, открывшую окно.
  useLayoutEffect(() => {
    const element = dialog.current;
    element?.showModal();
    return () => {
      element?.close();
    };
  }, []);
  // StrictMode закрывает и сразу открывает окно: событие о таком закрытии не в счёт.
  function closed() {
    if (dialog.current?.open !== true) {
      onClose();
    }
  }

  return (
    <dialog ref={dialog} className={styles.dialog} aria-label={label} onClose={closed}>
      {children}
    </dialog>
  );
}

/** Поиск макроса: печатать можно сразу, стрелки выбирают, Enter вставляет. */
function MacroPicker({
  recent,
  problem,
  onPick,
  onClose,
}: {
  recent: string[];
  /** Почему выбранный макрос не вставился. */
  problem: string | null;
  onPick: (macro: Macro) => void;
  onClose: () => void;
}) {
  const { data, isLoading, isError, error } = useGetMacrosQuery(undefined, {
    refetchOnMountOrArgChange: true,
  });
  const [query, setQuery] = useState('');
  const [index, setIndex] = useState(0);
  const active = useRef<HTMLButtonElement>(null);
  const found = recentFirst(
    findMacros(data ?? [], query).filter((macro) => !macro.archived),
    recent,
  );
  const current = found[Math.min(index, found.length - 1)];

  useEffect(() => {
    active.current?.scrollIntoView({ block: 'nearest' });
  }, [current?.id]);

  function onKey(event: KeyboardEvent) {
    if (event.nativeEvent.isComposing || current === undefined) {
      return;
    }
    const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
    if (step !== undefined) {
      event.preventDefault();
      const at = found.indexOf(current) + step;
      setIndex(Math.max(0, Math.min(at, found.length - 1)));
    } else if (event.key === 'Enter') {
      event.preventDefault();
      onPick(current);
    }
  }

  return (
    <>
      <h2>Макросы</h2>
      <input
        type="search"
        role="combobox"
        aria-label="Найти макрос"
        aria-expanded="true"
        aria-controls="macro-options"
        aria-activedescendant={current && `macro-${current.id}`}
        placeholder="Название или текст"
        value={query}
        onKeyDown={onKey}
        onChange={(e) => {
          setQuery(e.target.value);
          setIndex(0);
        }}
      />
      {isLoading && <p role="status">Загрузка…</p>}
      {isError && (
        <p role="alert">{failure(error, `Не удалось загрузить макросы: ${SERVER_DOWN}`)}</p>
      )}
      {problem !== null && <p role="alert">{problem}</p>}
      <div className={styles.picker}>
        {/* Фокус остаётся в поиске, стрелки меняют выбранный вариант (combobox). */}
        <div id="macro-options" role="listbox" aria-label="Найденные макросы">
          {found.map((macro, at) => (
            <button
              key={macro.id}
              id={`macro-${macro.id}`}
              ref={macro === current ? active : undefined}
              type="button"
              role="option"
              tabIndex={-1}
              aria-selected={macro === current}
              onMouseMove={() => {
                setIndex(at);
              }}
              onClick={() => {
                onPick(macro);
              }}
            >
              {macro.title}
              <span className={styles.sub}>
                {[macro.category, macro.shared ? '' : 'личный'].filter(Boolean).join(' · ')}
              </span>
            </button>
          ))}
        </div>
        {current && <p className={styles.preview}>{current.text}</p>}
      </div>
      {data && found.length === 0 && <p>Макросов не нашлось.</p>}
      <div className={styles.footer}>
        <span className={styles.sub}>Enter — вставить, ↑ ↓ — выбрать, Esc — закрыть</span>
        <button type="button" onClick={onClose}>
          Закрыть
        </button>
      </div>
    </>
  );
}

function SaveMacro({
  text,
  onSaved,
  onCancel,
}: {
  text: string;
  onSaved: () => void;
  onCancel: () => void;
}) {
  const { data: macros = [] } = useGetMacrosQuery(undefined);
  return (
    <>
      <h2>Сохранить как макрос</h2>
      <p>Уберите из текста имя, контакты и всё, что относится к этому клиенту.</p>
      <MacroForm
        initial={{ title: '', category: '', text, shared: false }}
        categories={categoriesOf(macros)}
        onSaved={onSaved}
        onCancel={onCancel}
      />
    </>
  );
}

/**
 * Макросы в ответе (#331): вставить туда, где курсор, или сохранить написанное как макрос. Стоит
 * вне формы ответа: Enter в поиске ничего не отправляет.
 */
export function MacroTools({
  text,
  setText,
  field,
}: {
  text: string;
  setText: (text: string) => void;
  field: RefObject<HTMLTextAreaElement | null>;
}) {
  const { data: me } = useGetMeQuery(undefined);
  const [open, setOpen] = useState<'pick' | 'save' | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const staffId = me?.id ?? '';

  function show(what: 'pick' | 'save') {
    setProblem(null);
    setSaved(false);
    setOpen(what);
  }

  function close() {
    setOpen(null);
  }

  function insert(macro: Macro) {
    const area = field.current;
    const start = area?.selectionStart ?? text.length;
    const end = area?.selectionEnd ?? text.length;
    const next = text.slice(0, start) + macro.text + text.slice(end);
    if (next.length > MACRO_TEXT_MAX) {
      setProblem('Макрос не вставлен: ответ станет длиннее 10 000 символов.');
      return;
    }
    rememberRecent(staffId, macro.id);
    // Поле должно получить новый текст и фокус до того, как поставим курсор.
    flushSync(() => {
      setText(next);
      close();
    });
    area?.focus();
    area?.setSelectionRange(start + macro.text.length, start + macro.text.length);
  }

  return (
    <div className={styles.tools}>
      <button
        type="button"
        onClick={() => {
          show('pick');
        }}
      >
        Макросы
      </button>
      <button
        type="button"
        disabled={text.trim() === ''}
        onClick={() => {
          show('save');
        }}
      >
        Сохранить как макрос
      </button>
      {saved && <span role="status">Макрос сохранён.</span>}
      {open === 'pick' && (
        <Modal label="Макросы" onClose={close}>
          <MacroPicker
            recent={readRecent(staffId)}
            problem={problem}
            onPick={insert}
            onClose={close}
          />
        </Modal>
      )}
      {open === 'save' && (
        <Modal label="Сохранить как макрос" onClose={close}>
          <SaveMacro
            text={text}
            onSaved={() => {
              close();
              setSaved(true);
            }}
            onCancel={close}
          />
        </Modal>
      )}
    </div>
  );
}
