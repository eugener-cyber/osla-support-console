import { useGetCompanyPermissionsQuery } from '../../app/api/consoleApi';
import styles from './CompanyPage.module.scss';
import { dateTime } from '../../shared/lib/format';
import { NotConnected, isNotConnected } from '../../shared/ui/NotConnected';

export function PermissionsTab({ companyId }: { companyId: string }) {
  const { currentData, error, isFetching } = useGetCompanyPermissionsQuery(companyId);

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
                  <td>{user.roles.join(', ')}</td>
                  <td>
                    {user.granted.map((grant) => (
                      <div key={grant.module}>
                        {grant.module}: {grant.actions.join(', ')}
                      </div>
                    ))}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
      <section aria-labelledby="denials">
        <h2 id="denials">Почему отказано</h2>
        {currentData.denials.length === 0 ? (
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
