import { type SyntheticEvent, useState } from 'react';

import {
  useContactUserMutation,
  useGetCompanyQuery,
  type ApiError,
} from '../../app/api/consoleApi';
import styles from './CompanyPage.module.scss';

/** Контакт по инициативе оператора: уведомление в приложении OSLA и письмо на почту. */
/** Текст сервера — для отказа проверки и лимита писем в час (429); иначе общий текст. */
export function sendFailure(error: unknown): string {
  const api = error as Partial<ApiError> | undefined;
  if ((api?.status === 400 || api?.status === 429) && api.message) {
    return api.message;
  }
  return 'Не удалось отправить сообщение.';
}

export function ContactUserForm({ companyId }: { companyId: string }) {
  const { currentData: card, isFetching } = useGetCompanyQuery(companyId);
  const [userId, setUserId] = useState('');
  const [text, setText] = useState('');
  const [awaitStep, setAwaitStep] = useState(false);
  const [contactUser, { isLoading, error }] = useContactUserMutation();
  const users = card?.users ?? [];
  const progress = users.find((user) => user.id === userId)?.progress ?? null;

  function selectUser(id: string) {
    setUserId(id);
    // По умолчанию ждём шага, на котором пользователь остановился, если он есть.
    setAwaitStep(Boolean(users.find((user) => user.id === id)?.progress));
  }

  async function submit(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    // В запрос уходит код шага, а не подпись: по коду сервер сверит событие scenario_step.
    const followUp = awaitStep && progress ? progress.ref : undefined;
    const result = await contactUser({ companyId, userId, text, followUp });
    if (!('error' in result)) {
      setText('');
      setAwaitStep(false);
      setUserId('');
    }
  }

  if (!card) {
    return isFetching ? (
      <p role="status">Загрузка списка пользователей…</p>
    ) : (
      <p role="alert">Не удалось загрузить пользователей: написать пользователю пока нельзя.</p>
    );
  }
  if (users.length === 0) {
    return null;
  }
  return (
    <form onSubmit={(event) => void submit(event)} className={styles.form}>
      <h3>Написать пользователю</h3>
      <p className={styles.sub}>
        Придёт уведомлением в приложении OSLA и письмом на почту. Ответить пользователь сможет через
        обращение.
      </p>
      <label>
        Кому{' '}
        <select
          value={userId}
          onChange={(e) => {
            selectUser(e.target.value);
          }}
        >
          <option value="">Выберите пользователя</option>
          {users.map((user) => (
            <option key={user.id} value={user.id}>
              {user.name}
            </option>
          ))}
        </select>
      </label>
      <label>
        Сообщение
        <textarea
          value={text}
          onChange={(e) => {
            setText(e.target.value);
          }}
          rows={3}
        />
      </label>
      <label>
        Ждём шага{' '}
        <select
          value={awaitStep ? 'current' : ''}
          onChange={(e) => {
            setAwaitStep(e.target.value === 'current');
          }}
        >
          <option value="">без ожидания</option>
          {progress && (
            <option value="current">
              {progress.scenario}: {progress.step}
            </option>
          )}
        </select>
      </label>
      <button
        type="submit"
        className="primary"
        disabled={isLoading || userId === '' || text.trim() === ''}
      >
        Отправить пользователю
      </button>
      {error && <p role="alert">{sendFailure(error)}</p>}
    </form>
  );
}
