import { Link, useParams, useSearchParams } from 'react-router';

import { useGetCompanyQuery } from '../../app/api/consoleApi';
import {
  type CompanyCard,
  INVITE_LABELS,
  STAGES,
  type StageThreshold,
} from '../../entities/company/model';
import { SignalBadge } from '../../entities/company/SignalBadge';
import { REASON_LABELS } from '../../entities/user-progress/model';
import { NotFoundPage } from '../not-found/NotFoundPage';
import styles from './CompanyPage.module.scss';
import { ContactsTab } from './ContactsTab';
import { date, dateTime } from '../../shared/lib/format';
import { PermissionsTab } from './PermissionsTab';
import { Escalations } from './Escalations';
import { StageMarks } from './StageMarks';
import { NotConnected, isNotConnected } from '../../shared/ui/NotConnected';

const TABS = [
  ['overview', 'Обзор'],
  ['contacts', 'Обращения и заметки'],
  ['permissions', 'Права'],
] as const;
type Tab = (typeof TABS)[number][0];

/** Стрелки, Home и End по шаблону WAI-ARIA Tabs; иначе null. */
function nextTab(current: Tab, key: string): Tab | null {
  const index = TABS.findIndex(([id]) => id === current);
  const target: Record<string, number> = {
    ArrowRight: (index + 1) % TABS.length,
    ArrowLeft: (index - 1 + TABS.length) % TABS.length,
    Home: 0,
    End: TABS.length - 1,
  };
  const next = target[key];
  return next === undefined ? null : (TABS[next]?.[0] ?? null);
}

function parseTab(value: string | null): Tab {
  return TABS.find(([id]) => id === value)?.[0] ?? 'overview';
}

function thresholdText(stage: CompanyCard['stage'], threshold: StageThreshold): string {
  if (stage === null) {
    return 'Этап не определён: нет дат этапов';
  }
  switch (threshold.kind) {
    case 'none':
      return 'Порога «застрял» у этапа нет';
    case 'not_calculated':
      return 'Порог не рассчитан: нет даты опорного этапа';
    case 'due':
      return `${threshold.isStuck ? 'Порог превышен' : 'Порог'}: ${dateTime.format(new Date(threshold.dueAt))}`;
  }
}

function Funnel({ card }: { card: CompanyCard }) {
  const stuck = card.threshold.kind === 'due' && card.threshold.isStuck;
  return (
    <section aria-labelledby="funnel">
      <h2 id="funnel">Воронка подключения</h2>
      <ol className={styles.funnel}>
        {STAGES.map((title, index) => {
          const reachedAt = card.stageDates[index] ?? null;
          const current = index === card.stage;
          const classes = [
            styles.stage,
            reachedAt && !current && styles.done,
            current && styles.current,
            current && stuck && styles.stuck,
          ];
          return (
            <li
              key={title}
              className={classes.filter(Boolean).join(' ')}
              aria-current={current ? 'step' : undefined}
            >
              {title}
              <div>{reachedAt ? date.format(new Date(reachedAt)) : '—'}</div>
            </li>
          );
        })}
      </ol>
      <p className={styles.sub}>{thresholdText(card.stage, card.threshold)}</p>
    </section>
  );
}

function Users({ card }: { card: CompanyCard }) {
  // Технические поля сервер присылает только специалисту L3.
  const showTechnical = card.users.some((user) => user.technical);
  return (
    <section aria-labelledby="users">
      <h2 id="users">Пользователи</h2>
      {card.users.length === 0 ? (
        <p>Пользователей пока нет.</p>
      ) : (
        <table className={styles.table}>
          <thead>
            <tr>
              <th scope="col">Пользователь</th>
              <th scope="col">Вход</th>
              <th scope="col">Где остановился</th>
              <th scope="col">Причина</th>
              {showTechnical && <th scope="col">Технические данные</th>}
            </tr>
          </thead>
          <tbody>
            {card.users.map((user) => (
              <tr key={user.id}>
                <td>
                  <Link to={`/companies/${card.id}/users/${user.id}`}>{user.name}</Link>
                  <div className={styles.sub}>
                    {user.role} · приглашение: {INVITE_LABELS[user.invite]}
                  </div>
                </td>
                <td>
                  {user.lastLoginAt ? dateTime.format(new Date(user.lastLoginAt)) : 'не входил'}
                  {user.platform && (
                    <div className={styles.sub}>{user.platform === 'web' ? 'Web' : 'Mobile'}</div>
                  )}
                </td>
                <td>
                  {user.progress ? (
                    <>
                      {user.progress.scenario}: {user.progress.step}
                      {user.progress.lastCompletedStep && (
                        <div className={styles.sub}>
                          последний шаг: {user.progress.lastCompletedStep}
                        </div>
                      )}
                    </>
                  ) : (
                    'нет данных'
                  )}
                </td>
                <td>
                  {user.progress?.reason ? (
                    <>
                      {REASON_LABELS[user.progress.reason]}
                      <div className={styles.sub}>
                        {user.progress.detail} ·{' '}
                        <Link to={`/companies/${card.id}/users/${user.id}?failures=1`}>
                          {user.progress.eventsLabel}
                        </Link>
                      </div>
                    </>
                  ) : (
                    '—'
                  )}
                </td>
                {showTechnical && (
                  <td>
                    {user.technical ? (
                      <>
                        {user.technical.appVersion} · {user.technical.device}
                        <div className={styles.sub}>
                          последняя ошибка: {user.technical.lastError ?? 'нет'}
                        </div>
                      </>
                    ) : (
                      '—'
                    )}
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

function Activity({ card }: { card: CompanyCard }) {
  return (
    <section aria-labelledby="activity">
      <h2 id="activity">Активность</h2>
      <p className={styles.sub}>Только количество действий, без содержимого.</p>
      {card.activity.length === 0 ? (
        <p>Данных об активности пока нет.</p>
      ) : (
        <table className={styles.table}>
          <thead>
            <tr>
              <th scope="col">Модуль</th>
              <th scope="col">7 дней</th>
              <th scope="col">30 дней</th>
            </tr>
          </thead>
          <tbody>
            {card.activity.map((row) => (
              <tr key={row.module}>
                <td>{row.module}</td>
                <td>{row.days7}</td>
                <td>{row.days30}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

export function CompanyPage() {
  const { companyId = '' } = useParams();
  const [params, setParams] = useSearchParams();
  const tab = parseTab(params.get('tab'));
  const selectTab = (id: Tab) => {
    setParams(id === 'overview' ? {} : { tab: id }, { replace: true });
  };
  // currentData, а не data: при смене компании не показываем карточку предыдущей.
  const { currentData: card, error, isFetching } = useGetCompanyQuery(companyId);

  if (isFetching && !card) {
    return <p role="status">Загрузка…</p>;
  }
  if (error && 'status' in error && error.status === 404) {
    return <NotFoundPage />;
  }
  if (isNotConnected(error)) {
    return <NotConnected section="Карточка компании" />;
  }
  if (!card) {
    return <p role="alert">Не удалось загрузить карточку компании.</p>;
  }
  return (
    <>
      <div className={styles.header}>
        <h1>{card.name}</h1>
        <SignalBadge signal={card.signal} />
      </div>
      <p className={styles.sub}>
        {card.inn ? `ИНН ${card.inn}` : 'ИНН не указан'} · {card.signalHint}
      </p>
      {card.applications.length > 0 && (
        <p className={styles.sub}>
          {card.applications.map((app, index) => (
            <span key={app.id}>
              {index > 0 && ', '}
              <Link to={`/applications/${app.id}`}>Заявка №{app.number}</Link>
            </span>
          ))}
        </p>
      )}
      <div className={styles.tabs} role="tablist" aria-label="Разделы карточки">
        {TABS.map(([id, title]) => (
          <button
            key={id}
            type="button"
            role="tab"
            id={`tab-${id}`}
            aria-selected={tab === id}
            aria-controls="tab-panel"
            tabIndex={tab === id ? 0 : -1}
            className={styles.tab}
            onClick={() => {
              selectTab(id);
            }}
            onKeyDown={(event) => {
              const next = nextTab(tab, event.key);
              if (next) {
                event.preventDefault();
                selectTab(next);
                document.getElementById(`tab-${next}`)?.focus();
              }
            }}
          >
            {title}
          </button>
        ))}
      </div>
      <div role="tabpanel" id="tab-panel" aria-labelledby={`tab-${tab}`}>
        {tab === 'overview' && (
          <>
            <Funnel card={card} />
            <StageMarks card={card} />
            <Escalations companyId={card.id} />
            <Users card={card} />
            <Activity card={card} />
          </>
        )}
        {tab === 'contacts' && <ContactsTab companyId={card.id} />}
        {tab === 'permissions' && <PermissionsTab companyId={card.id} />}
      </div>
    </>
  );
}
