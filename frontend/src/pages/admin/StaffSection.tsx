import { type SyntheticEvent, useState } from 'react';

import {
  useCreateStaffMutation,
  useGetStaffQuery,
  useSetStaffBlockedMutation,
  useUpdateStaffMutation,
} from '../../app/api/consoleApi';
import { type Role, roleLabel } from '../../app/router/access';
import {
  STAFF_ROLES,
  type StaffMember,
  type StaffUpdate,
  validLogin,
} from '../../entities/staff/model';
import type { ApiError } from '../../app/api/consoleApi';
import { dateTime } from '../../shared/lib/format';
import styles from '../portfolio/PortfolioPage.module.scss';
import panel from '../ticket/TicketPage.module.scss';

const SERVER_DOWN = 'Сервер недоступен, попробуйте ещё раз.';

/** Объяснение сервера на 400 и 403 (правила и права), иначе общий текст (ревью #127). */
function failure(error: unknown, fallback: string): string {
  const api = error as Partial<ApiError> | undefined;
  if (api?.status === 400 || api?.status === 403) {
    return api.message ?? 'Недостаточно прав';
  }
  return fallback;
}

function RoleSelect({
  value,
  onChange,
  disabled = false,
}: {
  value: Role;
  onChange: (role: Role) => void;
  disabled?: boolean;
}) {
  return (
    <label>
      Роль{' '}
      <select
        value={value}
        disabled={disabled}
        onChange={(e) => {
          onChange(STAFF_ROLES.find((role) => role === e.target.value) ?? value);
        }}
      >
        {STAFF_ROLES.map((role) => (
          <option key={role} value={role}>
            {roleLabel(role)}
          </option>
        ))}
      </select>
    </label>
  );
}

/** Новый сотрудник: вход привяжется к аккаунту Яндекса при первом входе (ADR-0002). */
function NewStaffForm() {
  const [create, { isLoading, error, reset }] = useCreateStaffMutation();
  const [fullName, setFullName] = useState('');
  const [login, setLogin] = useState('');
  const [role, setRole] = useState<Role>('operator');
  const badLogin = login !== '' && !validLogin(login);

  async function submit(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    const result = await create({ fullName, yandexLogin: login, role });
    if ('data' in result) {
      setFullName('');
      setLogin('');
      setRole('operator');
    }
  }

  return (
    <form
      onSubmit={(event) => void submit(event)}
      className={panel.panel}
      aria-label="Новый сотрудник"
    >
      <h2>Новый сотрудник</h2>
      <label>
        ФИО{' '}
        <input
          value={fullName}
          maxLength={200}
          onChange={(e) => {
            setFullName(e.target.value);
            reset();
          }}
        />
      </label>{' '}
      <label>
        Логин Яндекс 360{' '}
        <input
          type="email"
          value={login}
          maxLength={254}
          placeholder="имя@домен"
          onChange={(e) => {
            setLogin(e.target.value);
            reset();
          }}
        />
      </label>{' '}
      <RoleSelect value={role} onChange={setRole} />{' '}
      <button type="submit" disabled={isLoading || fullName.trim() === '' || !validLogin(login)}>
        Завести
      </button>
      {badLogin && <p className={panel.sub}>Логин — адрес в домене организации: имя@домен.</p>}
      {error && (
        <p role="alert">{failure(error, `Не удалось завести сотрудника: ${SERVER_DOWN}`)}</p>
      )}
    </form>
  );
}

/** Правка в строке: логин — только до первого входа, свою роль сменить нельзя. */
function EditRow({
  member,
  self,
  onDone,
}: {
  member: StaffMember;
  self: boolean;
  onDone: () => void;
}) {
  const [update, { isLoading, error }] = useUpdateStaffMutation();
  const [fullName, setFullName] = useState(member.fullName);
  const [login, setLogin] = useState(member.yandexLogin);
  const [role, setRole] = useState<Role>(member.role);

  async function submit(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    const changes: StaffUpdate = { id: member.id };
    if (fullName !== member.fullName) changes.fullName = fullName;
    if (login !== member.yandexLogin) changes.yandexLogin = login;
    if (role !== member.role) changes.role = role;
    const result = await update(changes);
    if ('data' in result) {
      onDone();
    }
  }

  return (
    <tr>
      <td colSpan={6}>
        <form onSubmit={(event) => void submit(event)} aria-label={`Изменить: ${member.fullName}`}>
          <label>
            ФИО{' '}
            <input
              value={fullName}
              maxLength={200}
              onChange={(e) => {
                setFullName(e.target.value);
              }}
            />
          </label>{' '}
          <label>
            Логин{' '}
            <input
              type="email"
              value={login}
              maxLength={254}
              disabled={member.bound}
              onChange={(e) => {
                setLogin(e.target.value);
              }}
            />
          </label>{' '}
          <RoleSelect value={role} onChange={setRole} disabled={self} />{' '}
          <button
            type="submit"
            disabled={isLoading || fullName.trim() === '' || !validLogin(login)}
          >
            Сохранить
          </button>{' '}
          <button type="button" onClick={onDone}>
            Отмена
          </button>
          {member.bound && <p className={panel.sub}>Вход привязан: логин больше не меняется.</p>}
          {self && <p className={panel.sub}>Свою роль сменить нельзя.</p>}
          {error && <p role="alert">{failure(error, `Не удалось сохранить: ${SERVER_DOWN}`)}</p>}
        </form>
      </td>
    </tr>
  );
}

/** Блокировка — вторым нажатием: доступ закрывается со следующего запроса сотрудника. */
function BlockButton({ member, self }: { member: StaffMember; self: boolean }) {
  const [setBlocked, { isLoading, error }] = useSetStaffBlockedMutation();
  const [confirming, setConfirming] = useState(false);

  if (member.isBlocked) {
    return (
      <>
        <button
          type="button"
          disabled={isLoading}
          onClick={() => void setBlocked({ id: member.id, blocked: false })}
        >
          Разблокировать
        </button>
        {error && <p role="alert">{failure(error, `Не удалось разблокировать: ${SERVER_DOWN}`)}</p>}
      </>
    );
  }
  if (self) {
    return null;
  }
  return (
    <>
      <button
        type="button"
        disabled={isLoading}
        onClick={() => {
          if (confirming) {
            setConfirming(false);
            void setBlocked({ id: member.id, blocked: true });
          } else {
            setConfirming(true);
          }
        }}
      >
        {confirming ? 'Нажмите ещё раз, чтобы заблокировать' : 'Заблокировать'}
      </button>
      {error && <p role="alert">{failure(error, `Не удалось заблокировать: ${SERVER_DOWN}`)}</p>}
    </>
  );
}

/** Вкладка «Сотрудники» администратора: заведение, правка, роль, блокировка (#124). */
export function StaffSection({ selfId }: { selfId: string }) {
  const { data, isLoading, isError, error } = useGetStaffQuery(undefined);
  const [editing, setEditing] = useState<string | null>(null);

  return (
    <section aria-label="Сотрудники">
      <h2>Сотрудники</h2>
      <NewStaffForm />
      {isLoading && <p>Загрузка…</p>}
      {isError && (
        <p role="alert">{failure(error, `Не удалось загрузить сотрудников: ${SERVER_DOWN}`)}</p>
      )}
      {data && (
        <table className={styles.table}>
          <thead>
            <tr>
              <th>ФИО</th>
              <th>Логин</th>
              <th>Роль</th>
              <th>Вход</th>
              <th>Статус</th>
              <th>Действия</th>
            </tr>
          </thead>
          <tbody>
            {data.map((member) =>
              editing === member.id ? (
                <EditRow
                  key={member.id}
                  member={member}
                  self={member.id === selfId}
                  onDone={() => {
                    setEditing(null);
                  }}
                />
              ) : (
                <tr key={member.id}>
                  <td>{member.fullName}</td>
                  <td>{member.yandexLogin}</td>
                  <td>{roleLabel(member.role)}</td>
                  <td>{member.bound ? 'привязан' : 'ждёт первого входа'}</td>
                  <td>
                    {member.isBlocked
                      ? `заблокирован${member.blockedAt ? ` ${dateTime.format(new Date(member.blockedAt))}` : ''}`
                      : 'действует'}
                  </td>
                  <td>
                    <button
                      type="button"
                      onClick={() => {
                        setEditing(member.id);
                      }}
                    >
                      Изменить
                    </button>{' '}
                    <BlockButton member={member} self={member.id === selfId} />
                  </td>
                </tr>
              ),
            )}
          </tbody>
        </table>
      )}
    </section>
  );
}
