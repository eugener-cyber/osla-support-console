import { type SyntheticEvent, useState } from 'react';

import {
  useCloseEscalationMutation,
  useExtendEscalationMutation,
  useGetCompanyEscalationsQuery,
  useGetEngineersQuery,
  useGetMeQuery,
  useOpenEscalationMutation,
} from '../../app/api/consoleApi';
import {
  type Escalation,
  MAX_DAYS,
  escalationStatus,
  toMoscowInput,
} from '../../entities/escalation/model';
import { failure } from '../../shared/lib/failure';
import { dateTime, fromMoscowInput } from '../../shared/lib/format';
import styles from './CompanyPage.module.scss';

const DAY = 24 * 60 * 60 * 1000;

function limits() {
  const now = Date.now();
  return {
    min: toMoscowInput(new Date(now + 60 * 1000)),
    max: toMoscowInput(new Date(now + MAX_DAYS * DAY)),
    initial: toMoscowInput(new Date(now + 3 * DAY)),
  };
}

function OpenForm({ companyId }: { companyId: string }) {
  const { data: engineers } = useGetEngineersQuery(undefined);
  const [{ min, max, initial }] = useState(limits);
  const [engineerId, setEngineerId] = useState('');
  const [due, setDue] = useState(initial);
  const [open, { isLoading, error }] = useOpenEscalationMutation();

  async function submit(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    const dueAt = fromMoscowInput(due).toISOString();
    const result = await open({ companyId, engineerId, dueAt });
    if (!('error' in result)) {
      setEngineerId('');
    }
  }

  return (
    <form
      onSubmit={(event) => void submit(event)}
      className={styles.form}
      aria-label="Эскалировать"
    >
      <label>
        Инженер{' '}
        <select
          value={engineerId}
          required
          onChange={(e) => {
            setEngineerId(e.target.value);
          }}
        >
          <option value="">— выберите —</option>
          {engineers?.map((person) => (
            <option key={person.id} value={person.id}>
              {person.fullName}
            </option>
          ))}
        </select>
      </label>{' '}
      <label>
        Срок (МСК){' '}
        <input
          type="datetime-local"
          value={due}
          min={min}
          max={max}
          required
          onChange={(e) => {
            setDue(e.target.value);
          }}
        />
      </label>{' '}
      <button type="submit" className="primary" disabled={isLoading || engineerId === ''}>
        Эскалировать
      </button>
      {error && <p role="alert">{failure(error, 'Не удалось эскалировать.')}</p>}
    </form>
  );
}

function Row({ item, manage }: { item: Escalation; manage: boolean }) {
  const [{ min, max, initial }] = useState(limits);
  const [due, setDue] = useState(initial);
  const [extend, extending] = useExtendEscalationMutation();
  const [close, closing] = useCloseEscalationMutation();
  const status = escalationStatus(item);
  const error = extending.error ?? closing.error;

  return (
    <li>
      {item.engineer.fullName} — {status}, срок {dateTime.format(new Date(item.dueAt))}
      <span className={styles.sub}> · открыл {item.openedBy.fullName}</span>
      {item.closedAt === null && (
        <div>
          {manage && (
            <>
              <label>
                Новый срок{' '}
                <input
                  type="datetime-local"
                  value={due}
                  min={min}
                  max={max}
                  onChange={(e) => {
                    setDue(e.target.value);
                  }}
                />
              </label>{' '}
              <button
                type="button"
                disabled={extending.isLoading || due === ''}
                onClick={() =>
                  void extend({ id: item.id, dueAt: fromMoscowInput(due).toISOString() })
                }
              >
                Продлить
              </button>{' '}
            </>
          )}
          <button type="button" disabled={closing.isLoading} onClick={() => void close(item.id)}>
            Закрыть
          </button>
        </div>
      )}
      {error && <p role="alert">{failure(error, 'Не удалось изменить эскалацию.')}</p>}
    </li>
  );
}

/**
 * Эскалации на L3 (#210): инженер видит компанию, пока эскалация открыта и срок не вышел.
 * Открывают и продлевают руководитель и аккаунт-менеджер, закрывает и сам инженер.
 */
export function Escalations({ companyId }: { companyId: string }) {
  const { data: me } = useGetMeQuery(undefined);
  const { data, isError } = useGetCompanyEscalationsQuery(companyId);
  const manage = me?.role === 'lead' || me?.role === 'operator';

  return (
    <section aria-labelledby="escalations">
      <h2 id="escalations">Эскалации на L3</h2>
      {isError && <p role="alert">Не удалось загрузить эскалации.</p>}
      {data?.length === 0 && <p className={styles.sub}>Эскалаций не было.</p>}
      <ul>
        {data?.map((item) => (
          <Row key={item.id} item={item} manage={manage} />
        ))}
      </ul>
      {manage && <OpenForm companyId={companyId} />}
      <p className={styles.sub}>
        Инженер видит компанию, пока эскалация открыта и срок не вышел. Срок — не дальше {MAX_DAYS}{' '}
        дней; инженеру уходит письмо со сроком и ссылкой.
      </p>
    </section>
  );
}
