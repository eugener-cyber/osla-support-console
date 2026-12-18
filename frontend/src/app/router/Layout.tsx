import { NavLink, Outlet } from 'react-router';

import { useGetMeQuery, useLogoutMutation } from '../api/consoleApi';
import { goToLogin } from '../api/navigation';
import { useAppDispatch, useAppSelector } from '../store/store';
import { toggleTheme } from '../store/uiSlice';
import { ROLE_LABELS, sectionsFor } from './access';
import styles from './Layout.module.scss';

function Account() {
  const { data: me } = useGetMeQuery(undefined);
  const [logout, { isLoading }] = useLogoutMutation();
  if (me === undefined) {
    return null;
  }
  return (
    <div className={styles.account}>
      <span>
        {me.fullName}, {ROLE_LABELS[me.role]}
      </span>
      <button
        type="button"
        disabled={isLoading}
        onClick={() => {
          void logout(undefined).then(goToLogin);
        }}
      >
        Выйти
      </button>
    </div>
  );
}

export function Layout() {
  const dispatch = useAppDispatch();
  const { data: me } = useGetMeQuery(undefined);
  // Пока сотрудник не загружен, пунктов нет: лишние не мелькают.
  const sections = me === undefined ? [] : sectionsFor(me.role);
  const theme = useAppSelector((state) => state.ui.theme);
  return (
    <div className={styles.layout}>
      <nav className={styles.nav} aria-label="Разделы консоли">
        {sections.map((section) => (
          <NavLink key={section.to} to={section.to} className={styles.link}>
            {section.label}
          </NavLink>
        ))}
        <button type="button" className={styles.theme} onClick={() => dispatch(toggleTheme())}>
          {theme === 'light' ? 'Тёмная тема' : 'Светлая тема'}
        </button>
        <Account />
      </nav>
      <main className={styles.main}>
        <Outlet />
      </main>
    </div>
  );
}
