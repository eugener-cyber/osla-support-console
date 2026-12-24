import { useGetMeQuery } from '../../app/api/consoleApi';
import { AuditSection } from './AuditSection';
import { ModulesSection } from './ModulesSection';
import { RoutingSection } from './RoutingSection';
import { SectionsSection } from './SectionsSection';
import { StaffingSection } from './StaffingSection';
import { StaffSection } from './StaffSection';
import { WorkHoursSection } from './WorkHoursSection';

/**
 * Администрирование (#21): администратор — сотрудники и роли (#124); руководитель —
 * закрепления и замещения (#128), аудитор — журнал доступа (#136). Рабочие часы службы —
 * руководителю и администратору (#139), правила очередей обращений — им же (#285). Модули
 * консоли — администратору (#193).
 */
export function AdminPage() {
  const { data: me } = useGetMeQuery(undefined);

  return (
    <>
      <h1>Администрирование</h1>
      {me?.role === 'admin' && <StaffSection selfId={me.id} />}
      {me?.role === 'lead' && <StaffingSection />}
      {(me?.role === 'lead' || me?.role === 'admin') && <WorkHoursSection />}
      {(me?.role === 'lead' || me?.role === 'admin') && <RoutingSection />}
      {me?.role === 'admin' && <ModulesSection />}
      {me?.role === 'admin' && <SectionsSection />}
      {me?.role === 'auditor' && <AuditSection />}
    </>
  );
}
