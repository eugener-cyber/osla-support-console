import { Link, NavLink, Outlet, useLocation } from 'react-router';

import {
  useGetActiveIncidentsQuery,
  useGetApplicationsCounterQuery,
  useGetFeedbackAttentionQuery,
  useGetMeQuery,
  useGetWorkHoursNowQuery,
  useLogoutMutation,
} from '../api/consoleApi';
import { goToLogin } from '../api/navigation';
import { useAppDispatch, useAppSelector } from '../store/store';
import { setTheme } from '../store/uiSlice';
import { type Role, roleLabel, type Section, section, SECTIONS, sectionsFor } from './access';
import { zoneLabel } from '../../entities/workHours/model';
import { ExitIcon, MoonIcon, SectionIcon, SunIcon } from './icons';
import styles from './Layout.module.scss';
import logo from '../../shared/assets/osla-logo.svg';
import { FeedbackButton } from '../../widgets/feedback/FeedbackButton';

/** Инициалы для кружка в шапке: «Руководитель Лидия» → «РЛ». */
export function initials(fullName: string): string {
  return fullName
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((word) => word.charAt(0).toUpperCase())
    .join('');
}

/** Название раздела для шапки по адресу; вне разделов — пусто. */
export function sectionTitle(pathname: string): string {
  if (pathname.startsWith('/feedback')) {
    return 'Замечания';
  }
  return SECTIONS.find((item) => pathname.startsWith(item.to))?.label ?? '';
}

/**
 * Часы службы и идёт ли сейчас рабочее время (#180): от этого зависит, тикает ли норматив.
 * Обновляется раз в 5 минут; ошибка — строки нет. Запрос — только после загрузки сотрудника.
 */
function WorkHoursLine() {
  const { data } = useGetWorkHoursNowQuery(undefined, { pollingInterval: 300_000 });
  if (data === undefined) {
    return null;
  }
  const state =
    data.workingNow === null
      ? ''
      : data.workingNow
        ? ' · сейчас рабочее время'
        : ' · сейчас нерабочее время';
  return (
    <span className={styles.hours} data-working={String(data.workingNow)}>
      Рабочие часы {data.dayStart}–{data.dayEnd} {zoneLabel(data.timezone)}
      {state}
    </span>
  );
}

/**
 * Баннер активного инцидента (#249): «Идёт инцидент INC-N · SEV-1 · заголовок» со ссылкой на
 * карточку. Самый тяжёлый — первым, остальные числом. SEV-1 и SEV-2 — срочные. Обновляется раз
 * в минуту и сразу после действий с инцидентами; ошибка — баннера нет.
 */
function IncidentBanner() {
  const { data = [] } = useGetActiveIncidentsQuery(undefined, { pollingInterval: 60_000 });
  const [first] = data;
  if (first === undefined) {
    return null;
  }
  const more = data.length - 1;
  // Область status объявляет новый инцидент скринридеру, ссылка внутри остаётся ссылкой.
  return (
    <span role="status" className={styles.incidentArea}>
      <Link
        to={`/incidents/${first.id}`}
        className={styles.incident}
        data-urgent={String(first.severity <= 2)}
      >
        Идёт инцидент INC-{first.number} · SEV-{first.severity} · {first.title}
        {more > 0 && ` · и ещё ${String(more)}`}
      </Link>
    </span>
  );
}

/** Баннер видят те, кому доступны инциденты: остальным сервер ответит отказом. */
function seesIncidents(role: Role): boolean {
  return (section('incidents').roles as readonly Role[]).includes(role);
}

function ThemeSwitch() {
  const dispatch = useAppDispatch();
  const theme = useAppSelector((state) => state.ui.theme);
  return (
    <div className={styles.themeSwitch} role="group" aria-label="Тема">
      <button
        type="button"
        aria-label="Светлая тема"
        title="Светлая тема"
        aria-pressed={theme === 'light'}
        onClick={() => dispatch(setTheme('light'))}
      >
        <SunIcon />
      </button>
      <button
        type="button"
        aria-label="Тёмная тема"
        title="Тёмная тема"
        aria-pressed={theme === 'dark'}
        onClick={() => dispatch(setTheme('dark'))}
      >
        <MoonIcon />
      </button>
    </div>
  );
}

function Account() {
  const { data: me } = useGetMeQuery(undefined);
  const [logout, { isLoading }] = useLogoutMutation();
  if (me === undefined) {
    return null;
  }
  return (
    <div className={styles.account}>
      <span className={styles.role}>Роль: {roleLabel(me.role)}</span>
      <span className={styles.avatar} aria-hidden="true">
        {initials(me.fullName)}
      </span>
      <span className={styles.person}>
        {me.fullName}, {roleLabel(me.role)}
      </span>
      <button
        type="button"
        className={styles.exit}
        title="Выйти"
        disabled={isLoading}
        onClick={() => {
          void logout(undefined).then(() => {
            goToLogin();
          });
        }}
      >
        <ExitIcon />
        <span className={styles.exitText}>Выйти</span>
      </button>
    </div>
  );
}

/** Пункт меню: пиктограмма, подпись всплывает при наведении и фокусе, число — красной точкой. */
function RailLink({
  to,
  icon,
  label,
  count,
  countLabel,
}: {
  to: string;
  icon: Section['key'] | 'feedback';
  label: string;
  count?: number;
  countLabel?: string;
}) {
  const waiting = count ?? 0;
  return (
    <NavLink
      to={to}
      className={styles.link}
      aria-label={
        waiting > 0 && countLabel !== undefined
          ? `${label}, ${countLabel}: ${String(waiting)}`
          : undefined
      }
    >
      <SectionIcon name={icon} />
      <span className={styles.tip}>{label}</span>
      {waiting > 0 && (
        <span className={styles.badge} aria-hidden="true">
          {waiting}
        </span>
      )}
    </NavLink>
  );
}

/**
 * Пункт «Заявки» с числом заявок без первого контакта (ADR-0015). Число обновляется раз в
 * минуту и сразу после действий с заявками; 0 и ошибка — без числа. Рисуется только тем, кому
 * виден раздел, поэтому инженер не запрашивает счётчик.
 */
function ApplicationsLink({ section }: { section: Section }) {
  const { data } = useGetApplicationsCounterQuery(undefined, { pollingInterval: 60_000 });
  return (
    <RailLink
      to={section.to}
      icon={section.key}
      label={section.label}
      count={data?.waiting}
      countLabel="ждут первого контакта"
    />
  );
}

/** Пункт «Замечания» (#172) с числом ждущих внимания: исправленные свои, вопросы, новые — разбирающему. */
function FeedbackLink() {
  const { data } = useGetFeedbackAttentionQuery(undefined, { pollingInterval: 60_000 });
  return (
    <RailLink
      to="/feedback"
      icon="feedback"
      label="Замечания"
      count={data?.badge}
      countLabel="ждут внимания"
    />
  );
}

/**
 * Оболочка по прототипу консоли (#176): шапка с логотипом, разделом, темой и сотрудником; синяя
 * полоса меню пиктограммами слева; содержимое раздела.
 */
export function Layout() {
  const { data: me } = useGetMeQuery(undefined);
  const { pathname } = useLocation();
  // Пока сотрудник не загружен, пунктов нет: лишние не мелькают.
  const sections = me === undefined ? [] : sectionsFor(me.role, me.modules);
  return (
    <div className={styles.layout}>
      <header className={styles.bar}>
        <img className={styles.logo} src={logo} alt="OSLA" />
        <span className={styles.product}>SupDesk</span>
        <span className={styles.crumb}>{sectionTitle(pathname)}</span>
        {me !== undefined && seesIncidents(me.role) && <IncidentBanner />}
        <span className={styles.spacer} />
        {me !== undefined && <WorkHoursLine />}
        <ThemeSwitch />
        <Account />
      </header>
      <nav className={styles.rail} aria-label="Разделы SupDesk">
        {sections.map((section) =>
          section.key === 'applications' ? (
            <ApplicationsLink key={section.to} section={section} />
          ) : (
            <RailLink key={section.to} to={section.to} icon={section.key} label={section.label} />
          ),
        )}
        {me?.feedback === true && <FeedbackLink />}
      </nav>
      <main className={styles.main}>
        <Outlet />
      </main>
      {me?.feedback === true && <FeedbackButton />}
    </div>
  );
}
