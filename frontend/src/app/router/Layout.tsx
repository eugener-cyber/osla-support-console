import { NavLink, Outlet } from 'react-router';

import { useAppDispatch, useAppSelector } from '../store/store';
import { toggleTheme } from '../store/uiSlice';
import styles from './Layout.module.scss';

const SECTIONS = [
  { to: '/portfolio', label: 'Портфель' },
  { to: '/tickets', label: 'Обращения' },
  { to: '/dashboard', label: 'Дашборд' },
  { to: '/admin', label: 'Администрирование' },
] as const;

export function Layout() {
  const dispatch = useAppDispatch();
  const theme = useAppSelector((state) => state.ui.theme);
  return (
    <div className={styles.layout}>
      <nav className={styles.nav} aria-label="Разделы консоли">
        {SECTIONS.map((section) => (
          <NavLink key={section.to} to={section.to} className={styles.link}>
            {section.label}
          </NavLink>
        ))}
        <button type="button" className={styles.theme} onClick={() => dispatch(toggleTheme())}>
          {theme === 'light' ? 'Тёмная тема' : 'Светлая тема'}
        </button>
      </nav>
      <main className={styles.main}>
        <Outlet />
      </main>
    </div>
  );
}
