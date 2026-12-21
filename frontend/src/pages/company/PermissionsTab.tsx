import { useState } from 'react';

import { useGetCompanyPermissionsQuery } from '../../app/api/consoleApi';
import styles from './CompanyPage.module.scss';
import { dateTime } from '../../shared/lib/format';
import { NotConnected, isNotConnected } from '../../shared/ui/NotConnected';

const ACTIONS: Record<string, string> = {
  read: 'просмотр',
  create: 'создание',
  update: 'изменение',
  delete: 'удаление',
};

const SCOPES: Record<string, string> = {
  SELF: 'свои',
  ORGANIZATION: 'организация',
  COMPANY: 'компания',
  ALL: 'все',
};

/** Право одной строкой: «Задачи (компания): просмотр, создание, approve». */
function describe(grant: {
  module: string;
  name?: string;
  scope?: string | null;
  actions: string[];
}): string {
  const scope = grant.scope ? ` (${SCOPES[grant.scope] ?? grant.scope})` : '';
  const actions = grant.actions.map((action) => ACTIONS[action] ?? action).join(', ');
  return `${grant.name ?? grant.module}${scope}: ${actions}`;
}

export function PermissionsTab({ companyId }: { companyId: string }) {
  const [shown, setShown] = useState({ companyId, offset: 0 });
  const offset = shown.companyId === companyId ? shown.offset : 0;
  const { currentData, error, isFetching } = useGetCompanyPermissionsQuery({ companyId, offset });

  if (isFetching && !currentData) {
    return <p role="status">Загрузка…</p>;
  }
  if (isNotConnected(error)) {
    return <NotConnected section="Права" />;
  }
  if (!currentData) {
    return <p role="alert">Не удалось загрузить права.</p>;
  }
  return (
    <>
      <section aria-labelledby="roles">
        <h2 id="roles">Роли и права</h2>
        <p className={styles.sub}>Только чтение: права меняет администратор клиента.</p>
        {currentData.users.length === 0 ? (
          <p>Данных о правах пока нет.</p>
        ) : (
          <table className={styles.table}>
            <thead>
              <tr>
                <th scope="col">Пользователь</th>
                <th scope="col">Роли</th>
                <th scope="col">Права</th>
              </tr>
            </thead>
            <tbody>
              {currentData.users.map((user) => (
                <tr key={user.userId}>
                  <td>{user.name}</td>
                  <td>{user.roles === null ? 'нет данных' : user.roles.join(', ')}</td>
                  <td>
                    {user.granted.length === 0
                      ? 'нет прав'
                      : user.granted.map((grant) => (
                          <div key={`${grant.module}-${grant.name ?? ''}`}>{describe(grant)}</div>
                        ))}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {currentData.nextOffset != null && (
          <button
            type="button"
            disabled={isFetching}
            onClick={() => {
              setShown({ companyId, offset: currentData.nextOffset ?? 0 });
            }}
          >
            Показать ещё (показано {currentData.users.length} из {currentData.total})
          </button>
        )}
      </section>
      <section aria-labelledby="denials">
        <h2 id="denials">Почему отказано</h2>
        {currentData.denials === null ? (
          <p>Данных об отказах пока нет: раздел заработает, когда ASU начнёт передавать отказы.</p>
        ) : currentData.denials.length === 0 ? (
          <p>Отказов по правам не было.</p>
        ) : (
          <ul className={styles.list}>
            {currentData.denials.map((denial) => (
              <li key={`${denial.userId}-${denial.at}`}>
                <strong>
                  {denial.userName}: {denial.action}
                </strong>{' '}
                <span className={styles.sub}>{dateTime.format(new Date(denial.at))}</span>
                <div>Не хватило права «{denial.missingPermission}».</div>
                <div className={styles.sub}>
                  {denial.lastChange
                    ? `Права меняли ${dateTime.format(new Date(denial.lastChange.at))}, кто: ${denial.lastChange.by}.`
                    : 'Права пользователя не менялись.'}
                </div>
                {denial.mayNotBeApplied && (
                  <div>
                    Права сменили меньше чем за 2 минуты до отказа: они могли ещё не примениться.
                    Перезаход не нужен — пусть пользователь повторит действие.
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>
    </>
  );
}
