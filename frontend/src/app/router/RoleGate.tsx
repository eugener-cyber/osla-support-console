import type { ReactNode } from 'react';
import { Navigate } from 'react-router';

import { useGetMeQuery } from '../api/consoleApi';
import { homeFor, roleLabel, section, type SectionKey } from './access';

function useMe() {
  const { data: me, isError } = useGetMeQuery(undefined);
  if (isError) {
    // 401 уже увёл на вход (serverQuery); остальное — сервер недоступен.
    return { state: 'error' } as const;
  }
  return me === undefined ? ({ state: 'loading' } as const) : ({ state: 'ready', me } as const);
}

/** Страница раздела монтируется, только если раздел доступен роли: иначе — объяснение, без запросов. */
export function RoleGate({ section: key, children }: { section: SectionKey; children: ReactNode }) {
  const me = useMe();
  if (me.state === 'loading') {
    return <p role="status">Загрузка…</p>;
  }
  if (me.state === 'error') {
    return <p role="alert">Не удалось загрузить данные сотрудника.</p>;
  }
  const target = section(key);
  // Выключенный модуль — раздела нет, независимо от роли (как 404 на сервере, ADR-0018).
  if ('module' in target && me.me.modules?.[target.module] !== true) {
    return <p role="alert">Раздел «{target.label}» выключен.</p>;
  }
  if (!(target.roles as readonly string[]).includes(me.me.role)) {
    return (
      <p role="alert">
        Раздел «{target.label}» недоступен для роли «{roleLabel(me.me.role)}».
      </p>
    );
  }
  return children;
}

/** С корня — в стартовый раздел роли (`homeFor`): у инженера «Обращения», у остальных первый доступный. */
export function HomeRedirect() {
  const me = useMe();
  if (me.state === 'loading') {
    return <p role="status">Загрузка…</p>;
  }
  if (me.state === 'error') {
    return <p role="alert">Не удалось загрузить данные сотрудника.</p>;
  }
  const first = homeFor(me.me.role, me.me.modules);
  if (first === undefined) {
    return <p role="alert">Для вашей роли в консоли нет доступных разделов.</p>;
  }
  return <Navigate to={first.to} replace />;
}

/** Замечания (#172) — всем ролям, если модуль включён на сервере; иначе раздела нет. */
export function FeedbackGate({ children }: { children: ReactNode }) {
  const me = useMe();
  if (me.state === 'loading') {
    return <p role="status">Загрузка…</p>;
  }
  if (me.state === 'error') {
    return <p role="alert">Не удалось загрузить данные сотрудника.</p>;
  }
  if (me.me.feedback !== true) {
    return <p role="alert">Раздел «Замечания» выключен.</p>;
  }
  return children;
}
