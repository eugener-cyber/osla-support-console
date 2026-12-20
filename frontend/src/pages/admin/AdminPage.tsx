import { useGetMeQuery } from '../../app/api/consoleApi';
import { AuditSection } from './AuditSection';
import { StaffingSection } from './StaffingSection';
import { StaffSection } from './StaffSection';

/**
 * Администрирование (#21): администратор — сотрудники и роли (#124); руководитель —
 * закрепления и замещения (#128), аудитор — журнал доступа (#136).
 */
export function AdminPage() {
  const { data: me } = useGetMeQuery(undefined);

  return (
    <>
      <h1>Администрирование</h1>
      {me?.role === 'admin' && <StaffSection selfId={me.id} />}
      {me?.role === 'lead' && <StaffingSection />}
      {me?.role === 'auditor' && <AuditSection />}
    </>
  );
}
