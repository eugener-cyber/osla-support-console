import { type SyntheticEvent, useState } from 'react';

import {
  useAssignCompanyMutation,
  useCreateSubstitutionMutation,
  useEndSubstitutionMutation,
  useGetAssignmentsQuery,
  useGetEngineersQuery,
  useGetSpecialistsQuery,
  useGetManagersQuery,
  useGetSubstitutionsQuery,
} from '../../app/api/consoleApi';
import type { CompanyAssignment, Person, Substitution } from '../../entities/staffing/model';
import { dateTime, fromMoscowInput } from '../../shared/lib/format';
import styles from '../portfolio/PortfolioPage.module.scss';
import panel from '../ticket/TicketPage.module.scss';
import { failure, SERVER_DOWN } from '../../shared/lib/failure';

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
  const [assign, { isLoading, error, reset }] = useAssignCompanyMutation();
  const [notice, setNotice] = useState('');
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
    // Текст — на момент отправки: после обновления списка компания уже не свободна (ревью #132).
    const wasTransfer = transfer;
    void assign({ company: row.companyId, operator }).then((result) => {
      if (result.data !== undefined) {
        setOperator('');
        setNotice(
          wasTransfer
            ? `Передано. Обращений перешло: ${String(result.data.movedTickets)}`
            : 'Закреплено',
        );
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
          setNotice('');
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
      {notice && <p role="status">{notice}</p>}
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
              <th scope="col">Компания</th>
              <th scope="col">ИНН</th>
              <th scope="col">Аккаунт-менеджер</th>
              <th scope="col">С</th>
              <th scope="col">Действие</th>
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

type SubstitutedRole = 'operator' | 'engineer' | 'commercial';

/**
 * Новое замещение: время по Москве, как все даты консоли; не задним числом. Замещают внутри
 * роли — аккаунт-менеджеры, инженеры или коммерческие специалисты (#285): пару разных ролей с
 * формы не собрать.
 */
function NewSubstitutionForm({ managers }: { managers: Person[] }) {
  const [create, { isLoading, error, reset }] = useCreateSubstitutionMutation();
  const [role, setRole] = useState<SubstitutedRole>('operator');
  const { data: engineers = [] } = useGetEngineersQuery(undefined, { skip: role !== 'engineer' });
  const { data: specialists = [] } = useGetSpecialistsQuery(undefined, {
    skip: role !== 'commercial',
  });
  const people = { operator: managers, engineer: engineers, commercial: specialists }[role];
  const [form, setForm] = useState({ absent: '', substitute: '', startsAt: '', endsAt: '' });
  const ready = Object.values(form).every((value) => value !== '');

  function change(field: keyof typeof form, value: string) {
    setForm({ ...form, [field]: value });
    reset();
  }

  function pickRole(next: SubstitutedRole) {
    setRole(next);
    setForm({ ...form, absent: '', substitute: '' });
    reset();
  }

  async function submit(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    const result = await create({
      absent: form.absent,
      substitute: form.substitute,
      startsAt: fromMoscowInput(form.startsAt).toISOString(),
      endsAt: fromMoscowInput(form.endsAt).toISOString(),
    });
    if ('data' in result) {
      setForm({ absent: '', substitute: '', startsAt: '', endsAt: '' });
    }
  }

  return (
    <form
      onSubmit={(event) => void submit(event)}
      className={panel.panel}
      aria-label="Новое замещение"
    >
      <h3>Новое замещение</h3>
      <div role="radiogroup" aria-label="Кого замещаем">
        {(
          [
            ['operator', 'Аккаунт-менеджера'],
            ['engineer', 'Инженера'],
            ['commercial', 'Коммерческого специалиста'],
          ] as const
        ).map(([value, label]) => (
          <label key={value}>
            <input
              type="radio"
              name="substituted-role"
              checked={role === value}
              onChange={() => {
                pickRole(value);
              }}
            />{' '}
            {label}
          </label>
        ))}
      </div>
      <ManagerSelect
        label="Отсутствует"
        managers={people}
        value={form.absent}
        onChange={(id) => {
          change('absent', id);
        }}
      />{' '}
      <ManagerSelect
        label="Замещает"
        managers={people}
        value={form.substitute}
        onChange={(id) => {
          change('substitute', id);
        }}
      />{' '}
      <label>
        С (МСК){' '}
        <input
          type="datetime-local"
          value={form.startsAt}
          onChange={(e) => {
            change('startsAt', e.target.value);
          }}
        />
      </label>{' '}
      <label>
        По (МСК){' '}
        <input
          type="datetime-local"
          value={form.endsAt}
          onChange={(e) => {
            change('endsAt', e.target.value);
          }}
        />
      </label>{' '}
      <button type="submit" className="primary" disabled={isLoading || !ready}>
        Назначить
      </button>
      {error && (
        <p role="alert">{failure(error, `Не удалось назначить замещение: ${SERVER_DOWN}`)}</p>
      )}
    </form>
  );
}

/** Идущее завершается сейчас, будущее отменяется — вторым нажатием. */
function EndButton({ row }: { row: Substitution }) {
  const [end, { isLoading, error }] = useEndSubstitutionMutation();
  const [confirming, setConfirming] = useState(false);
  // Идёт ли замещение — на момент показа строки; окончательно решает сервер.
  const [running] = useState(() => Date.parse(row.startsAt) < Date.now());
  const action = running ? 'Завершить' : 'Отменить';

  return (
    <>
      <button
        type="button"
        disabled={isLoading}
        onClick={() => {
          if (confirming) {
            setConfirming(false);
            void end(row.id);
          } else {
            setConfirming(true);
          }
        }}
      >
        {confirming ? `Нажмите ещё раз: ${action.toLowerCase()}` : action}
      </button>
      {error && <p role="alert">{failure(error, `Не удалось: ${SERVER_DOWN}`)}</p>}
    </>
  );
}

function SubstitutionsTab({ managers }: { managers: Person[] }) {
  const { data, isLoading, isError, error } = useGetSubstitutionsQuery(undefined);

  return (
    <section aria-label="Замещения">
      <NewSubstitutionForm managers={managers} />
      {isLoading && <p>Загрузка…</p>}
      {isError && (
        <p role="alert">{failure(error, `Не удалось загрузить замещения: ${SERVER_DOWN}`)}</p>
      )}
      {data?.length === 0 && <p>Идущих и будущих замещений нет.</p>}
      {data && data.length > 0 && (
        <table className={styles.table}>
          <thead>
            <tr>
              <th scope="col">Отсутствует</th>
              <th scope="col">Замещает</th>
              <th scope="col">С</th>
              <th scope="col">По</th>
              <th scope="col">Действие</th>
            </tr>
          </thead>
          <tbody>
            {data.map((row) => (
              <tr key={row.id}>
                <td>{row.absent.fullName}</td>
                <td>{row.substitute.fullName}</td>
                <td>{dateTime.format(new Date(row.startsAt))}</td>
                <td>{dateTime.format(new Date(row.endsAt))}</td>
                <td>
                  <EndButton row={row} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

type Tab = 'assignments' | 'substitutions';

/** Раздел руководителя: закрепления компаний и замещения (#21, часть 2; #128). */
export function StaffingSection() {
  const [tab, setTab] = useState<Tab>('assignments');
  const { data: managers = [] } = useGetManagersQuery(undefined);

  return (
    <>
      <div role="group" aria-label="Раздел">
        <button
          type="button"
          aria-pressed={tab === 'assignments'}
          onClick={() => {
            setTab('assignments');
          }}
        >
          Закрепления
        </button>{' '}
        <button
          type="button"
          aria-pressed={tab === 'substitutions'}
          onClick={() => {
            setTab('substitutions');
          }}
        >
          Замещения
        </button>
      </div>
      {tab === 'assignments' ? (
        <AssignmentsTab managers={managers} />
      ) : (
        <SubstitutionsTab managers={managers} />
      )}
    </>
  );
}
