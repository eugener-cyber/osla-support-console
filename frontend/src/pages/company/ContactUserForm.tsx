import { type SyntheticEvent, useState } from 'react';

import { useContactUserMutation, useGetCompanyQuery } from '../../app/api/consoleApi';
import styles from './CompanyPage.module.scss';

/** Контакт по инициативе оператора: уведомление в приложении OSLA и письмо на почту. */
export function ContactUserForm({ companyId }: { companyId: string }) {
  const { currentData: card } = useGetCompanyQuery(companyId);
  const [userId, setUserId] = useState('');
  const [text, setText] = useState('');
  const [step, setStep] = useState('');
  const [contactUser, { isLoading, isError }] = useContactUserMutation();
  const users = card?.users ?? [];

  function selectUser(id: string) {
    setUserId(id);
    // Подсказываем шаг, на котором пользователь остановился: оператор может его изменить.
    setStep(users.find((user) => user.id === id)?.progress?.step ?? '');
  }

  async function submit(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    const result = await contactUser({ companyId, userId, text, followUpStep: step });
    if (!('error' in result)) {
      setText('');
      setStep('');
      setUserId('');
    }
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
        Ждём шага (необязательно){' '}
        <input
          value={step}
          onChange={(e) => {
            setStep(e.target.value);
          }}
        />
      </label>
      <button type="submit" disabled={isLoading || userId === '' || text.trim() === ''}>
        Отправить пользователю
      </button>
      {isError && <p role="alert">Не удалось отправить сообщение.</p>}
    </form>
  );
}
