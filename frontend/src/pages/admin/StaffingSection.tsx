import { useState } from 'react';

import {
  useAssignCompanyMutation,
  useGetAssignmentsQuery,
  useGetManagersQuery,
} from '../../app/api/consoleApi';
import type { CompanyAssignment, Person } from '../../entities/staffing/model';
import { dateTime } from '../../shared/lib/format';
import styles from '../portfolio/PortfolioPage.module.scss';
import panel from '../ticket/TicketPage.module.scss';
import { failure, SERVER_DOWN } from './failure';

function ManagerSelect({
  label,
  managers,
  value,
  onChange,
}: {
  label: string;
  managers: Person[];
  value: string;
  onChange: (id: string) => void;
}) {
  return (
    <label>
      {label}{' '}
      <select
        value={value}
        onChange={(e) => {
          onChange(e.target.value);
        }}
      >
        <option value="">— выберите —</option>
        {managers.map((person) => (
          <option key={person.id} value={person.id}>
            {person.fullName}
          </option>
        ))}
      </select>
    </label>
  );
}

/**
 * Закрепить свободную компанию или передать другому АМ — с текущего момента. Передача вторым
 * нажатием: открытые обращения прежнего АМ переходят новому (решение Архитектора 20.12.2026).
 */
function AssignCell({ row, managers }: { row: CompanyAssignment; managers: Person[] }) {
  const [assign, { isLoading, error, data, reset }] = useAssignCompanyMutation();
  const [operator, setOperator] = useState('');
  const [confirming, setConfirming] = useState(false);
  const choices = managers.filter((person) => person.id !== row.operator?.id);
  const transfer = row.operator !== null;

  function submit() {
    if (transfer && !confirming) {
      setConfirming(true);
      return;
    }
    setConfirming(false);
    void assign({ company: row.companyId, operator }).then((result) => {
      if ('data' in result) {
        setOperator('');
      }
    });
  }

  return (
    <>
      <ManagerSelect
        label={transfer ? 'Передать' : 'Закрепить за'}
        managers={choices}
        value={operator}
        onChange={(id) => {
          setOperator(id);
          setConfirming(false);
          reset();
        }}
      />{' '}
      <button type="button" disabled={isLoading || operator === ''} onClick={submit}>
        {confirming
          ? 'Нажмите ещё раз: открытые обращения перейдут новому'
          : transfer
            ? 'Передать'
            : 'Закрепить'}
      </button>
      {data && <p role="status">Передано обращений: {data.movedTickets}</p>}
      {error && <p role="alert">{failure(error, `Не удалось закрепить: ${SERVER_DOWN}`)}</p>}
    </>
  );
}

function AssignmentsTab({ managers }: { managers: Person[] }) {
  const { data, isLoading, isError, error } = useGetAssignmentsQuery(undefined);

  return (
    <section aria-label="Закрепления">
      <p className={panel.sub}>
        Закрепление действует сразу. Снять его нельзя — только передать другому аккаунт-менеджеру.
      </p>
      {isLoading && <p>Загрузка…</p>}
      {isError && (
        <p role="alert">{failure(error, `Не удалось загрузить закрепления: ${SERVER_DOWN}`)}</p>
      )}
      {data && (
        <table className={styles.table}>
          <thead>
            <tr>
              <th>Компания</th>
              <th>ИНН</th>
              <th>Аккаунт-менеджер</th>
              <th>С</th>
              <th>Действие</th>
            </tr>
          </thead>
          <tbody>
            {data.map((row) => (
              <tr key={row.companyId}>
                <td>{row.name}</td>
                <td>{row.inn ?? '—'}</td>
                <td>{row.operator?.fullName ?? 'свободна'}</td>
                <td>{row.since ? dateTime.format(new Date(row.since)) : '—'}</td>
                <td>
                  <AssignCell row={row} managers={managers} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

/** Раздел руководителя: закрепления компаний (#21, часть 2; #128). */
export function StaffingSection() {
  const { data: managers = [] } = useGetManagersQuery(undefined);
  return <AssignmentsTab managers={managers} />;
}
