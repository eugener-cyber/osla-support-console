import { type SyntheticEvent, useEffect, useRef, useState } from 'react';
import { useLocation } from 'react-router';

import { useCreateFeedbackMutation } from '../../app/api/consoleApi';
import {
  type FeedbackKind,
  KIND_LABEL,
  KINDS,
  TEXT_MAX,
  TEXT_MIN,
} from '../../entities/feedback/model';
import {
  captureViewport,
  dataUrlToBlob,
  installLog,
  logLine,
  platform,
  readLog,
  routePattern,
  shrink,
} from './capture';
import styles from './FeedbackButton.module.scss';

const TOO_BIG = 'Снимок слишком большой — отправьте без снимка';

type Shot =
  | { state: 'none' }
  | { state: 'taking' }
  | { state: 'ready'; url: string }
  | {
      state: 'failed';
      reason: string;
    };

export function errorText(error: unknown): string {
  const failure = error as { status?: number; message?: string } | undefined;
  if (failure?.status === 413) {
    return TOO_BIG;
  }
  return failure?.message ?? 'Не удалось отправить. Попробуйте ещё раз.';
}

function Form({ onClose, onSent }: { onClose: () => void; onSent: (number: number) => void }) {
  const location = useLocation();
  const [kind, setKind] = useState<FeedbackKind>('bug');
  const [text, setText] = useState('');
  const [withShot, setWithShot] = useState(true);
  const [shot, setShot] = useState<Shot>({ state: 'taking' });
  const [send, { isLoading, error, reset }] = useCreateFeedbackMutation();
  const field = useRef<HTMLTextAreaElement>(null);

  // Снимок — того, что было на экране до открытия формы: сама форма в него не попадает.
  useEffect(() => {
    let alive = true;
    void captureViewport().then((canvas) => {
      if (!alive) {
        return;
      }
      if (canvas === null) {
        setShot({ state: 'failed', reason: 'Снимок экрана не получился' });
        return;
      }
      const url = shrink(canvas);
      setShot(url === null ? { state: 'failed', reason: TOO_BIG } : { state: 'ready', url });
    });
    field.current?.focus();
    return () => {
      alive = false;
    };
  }, []);

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.key === 'Escape') {
        onClose();
      }
    }
    window.addEventListener('keydown', onKey);
    return () => {
      window.removeEventListener('keydown', onKey);
    };
  }, [onClose]);

  const tooShort = text.trim().length < TEXT_MIN;

  function submit(event: SyntheticEvent) {
    event.preventDefault();
    const screenshot = withShot && shot.state === 'ready' ? dataUrlToBlob(shot.url) : null;
    void send({
      kind,
      text,
      route: routePattern(location.pathname),
      appVersion: import.meta.env.VITE_APP_VERSION ?? '',
      platform: platform(navigator.userAgent, window.innerWidth, window.innerHeight),
      clientLog: readLog(),
      screenshot,
    })
      .unwrap()
      .then(
        (item) => {
          onSent(item.number);
        },
        () => undefined,
      );
  }

  return (
    <form
      className={styles.panel}
      role="dialog"
      aria-label="Сообщить о находке"
      data-feedback-ui=""
      onSubmit={submit}
    >
      <h2 className={styles.title}>Сообщить о находке</h2>
      <fieldset className={styles.kinds}>
        <legend>Что это</legend>
        {KINDS.map((value) => (
          <label key={value} className={styles.kind}>
            <input
              type="radio"
              name="feedback-kind"
              value={value}
              checked={kind === value}
              onChange={() => {
                setKind(value);
              }}
            />
            {KIND_LABEL[value]}
          </label>
        ))}
      </fieldset>
      <label className={styles.text}>
        Что случилось и где
        <textarea
          ref={field}
          value={text}
          maxLength={TEXT_MAX}
          rows={5}
          placeholder="Что делали, что ожидали, что получилось"
          onChange={(event) => {
            reset();
            setText(event.target.value);
          }}
        />
      </label>
      <div className={styles.shot}>
        {shot.state === 'taking' && <p className={styles.sub}>Делаю снимок экрана…</p>}
        {shot.state === 'failed' && (
          <p className={styles.sub}>{shot.reason}. Можно отправить без него.</p>
        )}
        {shot.state === 'ready' && (
          <>
            <label>
              <input
                type="checkbox"
                checked={withShot}
                onChange={(event) => {
                  setWithShot(event.target.checked);
                }}
              />{' '}
              Приложить снимок экрана
            </label>
            {withShot && <img className={styles.preview} src={shot.url} alt="Снимок экрана" />}
          </>
        )}
        <p className={styles.sub}>
          Вместе с текстом уйдут адрес экрана, браузер и последние ошибки страницы.
        </p>
      </div>
      {error && <p role="alert">{errorText(error)}</p>}
      <div className={styles.actions}>
        <button
          type="submit"
          className="primary"
          disabled={isLoading || tooShort || shot.state === 'taking'}
        >
          Отправить
        </button>
        <button type="button" onClick={onClose}>
          Отмена
        </button>
      </div>
    </form>
  );
}

/**
 * Кнопка «Сообщить о находке» на всех экранах после входа (#172, ADR-0016). Показывается,
 * только если модуль включён на сервере (флаг приходит в /me).
 */
export function FeedbackButton() {
  const location = useLocation();
  const [open, setOpen] = useState(false);
  const [sent, setSent] = useState<number | null>(null);

  useEffect(() => {
    installLog();
  }, []);

  useEffect(() => {
    logLine('nav', routePattern(location.pathname));
  }, [location.pathname]);

  return (
    <div data-feedback-ui="">
      {open ? (
        <Form
          onClose={() => {
            setOpen(false);
          }}
          onSent={(number) => {
            setOpen(false);
            setSent(number);
          }}
        />
      ) : (
        <button
          type="button"
          className={styles.fab}
          onClick={() => {
            setSent(null);
            setOpen(true);
          }}
        >
          Идея / Проблема
        </button>
      )}
      {sent !== null && !open && (
        <p role="status" className={styles.sent}>
          Спасибо! Замечание №{sent} сохранено.
        </p>
      )}
    </div>
  );
}
