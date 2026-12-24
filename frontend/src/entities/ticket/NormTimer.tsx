import { dateTime, time, workDuration } from '../../shared/lib/format';
import type { FirstResponse } from './model';
import styles from './NormTimer.module.scss';

export type NormLevel = 'ok' | 'warning' | 'danger';

/**
 * Насколько горит норматив (#265). Доля p = осталось / всего рабочих минут:
 * p > 0,5 — спокойно; 0,25 < p ≤ 0,5 — предупреждение; p ≤ 0,25 или просрочено — опасность.
 * Границы — в более тревожный уровень. Без длины норматива уровень только по состоянию.
 * null — норматив не идёт (ответ дан или срок не рассчитан).
 */
export function normLevel(firstResponse: FirstResponse): NormLevel | null {
  if (firstResponse.state === 'overdue') return 'danger';
  if (firstResponse.state !== 'running') return null;
  const share = progressShare(firstResponse.workMinutesLeft, firstResponse.workMinutesTotal);
  if (share === null || share > 0.5) return 'ok';
  return share > 0.25 ? 'warning' : 'danger';
}

function progressShare(left: number | null, total: number | null): number | null {
  if (left === null || total === null || total <= 0) return null;
  return Math.min(1, Math.max(0, left / total));
}

/**
 * Норматив первого ответа. Состояние и рабочие минуты считает сервер; браузер не тикает:
 * ночь и выходные в нормативе не идут. `asOf` — когда получен ответ сервера, для подсказки.
 */
export function NormTimer({
  firstResponse,
  asOf,
}: {
  firstResponse: FirstResponse;
  asOf?: number;
}) {
  const due = (at: string) => dateTime.format(new Date(at));
  const stamp = asOf === undefined ? '' : ` (на ${time.format(new Date(asOf))})`;
  switch (firstResponse.state) {
    case 'unknown':
      return <span>Срок не рассчитан: нет производственного календаря</span>;
    case 'running': {
      const { workMinutesLeft: left, workMinutesTotal: total } = firstResponse;
      if (left === null) return <span>Ответить до {due(firstResponse.dueAt)}</span>;
      return (
        <Timed level={normLevel(firstResponse)} share={progressShare(left, total)}>
          <span title={`Ответить до ${due(firstResponse.dueAt)}${stamp}`}>
            осталось {workDuration(left)}
            <span className="visually-hidden">
              , ответить до {due(firstResponse.dueAt)}
              {stamp}
            </span>
          </span>
        </Timed>
      );
    }
    case 'overdue': {
      const left = firstResponse.workMinutesLeft;
      const text =
        left === null || left >= 0
          ? `Просрочено: срок был ${due(firstResponse.dueAt)}`
          : `Просрочено на ${workDuration(-left)}`;
      return (
        <Timed level="danger" share={0}>
          <strong title={`Срок был ${due(firstResponse.dueAt)}${stamp}`}>
            {text}
            {left !== null && left < 0 && (
              <span className="visually-hidden">
                , срок был {due(firstResponse.dueAt)}
                {stamp}
              </span>
            )}
          </strong>
        </Timed>
      );
    }
    case 'met': {
      const { dueAt, respondedAt, workMinutesSpent: spent } = firstResponse;
      const late = dueAt !== null && Date.parse(respondedAt) > Date.parse(dueAt);
      const title = `Ответ дан ${due(respondedAt)}${dueAt === null ? '' : `, срок ${due(dueAt)}`}`;
      if (spent === null) {
        return (
          <span>
            Ответ дан {due(respondedAt)}
            {dueAt === null ? '' : ` (срок ${due(dueAt)})`}
          </span>
        );
      }
      return (
        <span title={title}>
          Ответ дан за {workDuration(spent)}
          {late && ', позже срока'}
        </span>
      );
    }
  }
}

/** Цветное кольцо доли оставшегося времени: только украшение, смысл — в тексте рядом. */
function Timed({
  level,
  share,
  children,
}: {
  level: NormLevel | null;
  share: number | null;
  children: React.ReactNode;
}) {
  return (
    <span className={styles.timed}>
      {share !== null && (
        <span
          aria-hidden="true"
          className={[styles.ring, styles[level ?? 'ok']].join(' ')}
          style={{ '--share': String(share) } as React.CSSProperties}
        />
      )}
      {children}
    </span>
  );
}
