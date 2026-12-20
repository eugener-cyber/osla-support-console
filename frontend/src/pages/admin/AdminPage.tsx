import { useGetMeQuery } from '../../app/api/consoleApi';
import { StaffSection } from './StaffSection';

/**
 * Администрирование (#21): администратор — сотрудники и роли (#124); руководитель —
 * закрепления и замещения, аудитор — журнал доступа (следующие части #21).
 */
export function AdminPage() {
  const { data: me } = useGetMeQuery(undefined);

  return (
    <>
      <h1>Администрирование</h1>
      {me?.role === 'admin' && <StaffSection selfId={me.id} />}
      {me?.role === 'lead' && (
        <p>Закрепления компаний и замещения появятся здесь в следующей части.</p>
      )}
      {me?.role === 'auditor' && <p>Журнал доступа появится здесь в следующей части.</p>}
    </>
  );
}
