import { useGetMeQuery } from '../../app/api/consoleApi';
import { StaffingSection } from './StaffingSection';
import { StaffSection } from './StaffSection';

/**
 * Администрирование (#21): администратор — сотрудники и роли (#124); руководитель —
 * закрепления и замещения (#128), аудитор — журнал доступа (следующая часть #21).
 */
export function AdminPage() {
  const { data: me } = useGetMeQuery(undefined);

  return (
    <>
      <h1>Администрирование</h1>
      {me?.role === 'admin' && <StaffSection selfId={me.id} />}
      {me?.role === 'lead' && <StaffingSection />}
      {me?.role === 'auditor' && <p>Журнал доступа появится здесь в следующей части.</p>}
    </>
  );
}
