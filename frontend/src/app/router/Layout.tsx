import { NavLink, Outlet } from 'react-router';

import {
  useGetApplicationsCounterQuery,
  useGetFeedbackAttentionQuery,
  useGetMeQuery,
  useLogoutMutation,
} from '../api/consoleApi';
import { goToLogin } from '../api/navigation';
import { useAppDispatch, useAppSelector } from '../store/store';
import { toggleTheme } from '../store/uiSlice';
import { roleLabel, type Section, sectionsFor } from './access';
import styles from './Layout.module.scss';
import { FeedbackButton } from '../../widgets/feedback/FeedbackButton';

function Account() {
  const { data: me } = useGetMeQuery(undefined);
  const [logout, { isLoading }] = useLogoutMutation();
  if (me === undefined) {
    return null;
  }
  return (
    <div className={styles.account}>
      <span>
        {me.fullName}, {roleLabel(me.role)}
      </span>
      <button
        type="button"
        disabled={isLoading}
        onClick={() => {
          void logout(undefined).then(() => {
            goToLogin();
          });
        }}
      >
        Выйти
      </button>
    </div>
  );
}

/**
 * Пункт «Заявки» с числом заявок без первого контакта (ADR-0015). Число обновляется раз в
 * минуту и сразу после действий с заявками; 0 и ошибка — без числа. Рисуется только тем, кому
 * виден раздел, поэтому инженер не запрашивает счётчик.
 */
function ApplicationsLink({ section }: { section: Section }) {
  const { data } = useGetApplicationsCounterQuery(undefined, { pollingInterval: 60_000 });
  const waiting = data?.waiting ?? 0;
  return (
    <NavLink
      to={section.to}
      className={styles.link}
      aria-label={
        waiting > 0 ? `${section.label}, ждут первого контакта: ${String(waiting)}` : undefined
      }
    >
      {section.label}
      {waiting > 0 && (
        <span className={styles.badge} aria-hidden="true">
          {waiting}
        </span>
      )}
    </NavLink>
  );
}

/** Пункт «Замечания» (#172) с числом ждущих внимания: исправленные свои, вопросы, новые — разбирающему. */
function FeedbackLink() {
  const { data } = useGetFeedbackAttentionQuery(undefined, { pollingInterval: 60_000 });
  const waiting = data?.badge ?? 0;
  return (
    <NavLink
      to="/feedback"
      className={styles.link}
      aria-label={waiting > 0 ? `Замечания, ждут внимания: ${String(waiting)}` : undefined}
    >
      Замечания
      {waiting > 0 && (
        <span className={styles.badge} aria-hidden="true">
          {waiting}
        </span>
      )}
    </NavLink>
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
        {sections.map((section) =>
          section.key === 'applications' ? (
            <ApplicationsLink key={section.to} section={section} />
          ) : (
            <NavLink key={section.to} to={section.to} className={styles.link}>
              {section.label}
            </NavLink>
          ),
        )}
        {me?.feedback === true && <FeedbackLink />}
        <button type="button" className={styles.theme} onClick={() => dispatch(toggleTheme())}>
          {theme === 'light' ? 'Тёмная тема' : 'Светлая тема'}
        </button>
        <Account />
      </nav>
      <main className={styles.main}>
        <Outlet />
      </main>
      {me?.feedback === true && <FeedbackButton />}
    </div>
  );
}
