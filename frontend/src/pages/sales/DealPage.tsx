import { Link, useParams } from 'react-router';

import { useGetDealQuery, useLazyGetDealContactQuery } from '../../app/api/consoleApi';
import {
  type DealCard,
  PIPELINE_LABELS,
  eventText,
  formatAmount,
  lossLabel,
  stageLabel,
} from '../../entities/deal/model';
import { failure } from '../../shared/lib/failure';
import { dateTime } from '../../shared/lib/format';
import styles from '../ticket/TicketPage.module.scss';

/** Телефон и почта полностью — по кнопке: сервер пишет каждый показ в журнал (ADR-0018). */
function Contact({ deal }: { deal: DealCard }) {
  const [load, { data, isFetching, error }] = useLazyGetDealContactQuery();
  if (data) {
    return (
      <>
        <div>{data.contactPhone || 'без телефона'}</div>
        <div>{data.contactEmail || 'без почты'}</div>
      </>
    );
  }
  return (
    <>
      <div>
        {deal.phone || 'без телефона'} · {deal.email || 'без почты'}
      </div>
      {(deal.phone || deal.email) && (
        <button type="button" disabled={isFetching} onClick={() => void load(deal.id)}>
          Показать контакт
        </button>
      )}
      <div className={styles.sub}>Показ контакта записывается в журнал доступа.</div>
      {error && <p role="alert">{failure(error, 'Не удалось показать контакт.')}</p>}
    </>
  );
}

/** Карточка сделки (#193): данные и история. Действия со сделкой — следующей частью. */
export function DealPage() {
  const { dealId = '' } = useParams();
  const { data: deal, isLoading, error } = useGetDealQuery(dealId);

  if (isLoading) {
    return <p role="status">Загрузка…</p>;
  }
  if (deal === undefined) {
    const missing = error !== undefined && 'status' in error && error.status === 404;
    return <p role="alert">{missing ? 'Сделка не найдена.' : 'Не удалось загрузить сделку.'}</p>;
  }

  return (
    <>
      <p>
        <Link to={`/sales?view=${deal.pipeline}`}>← Продажи</Link>
      </p>
      <h1>
        D-{deal.number}: {deal.title}
      </h1>
      <div>
        <section aria-labelledby="deal-data">
          <h2 id="deal-data">Сделка</h2>
          <dl>
            <dt>Стадия</dt>
            <dd>
              {PIPELINE_LABELS[deal.pipeline]} · {stageLabel(deal.pipeline, deal.stage)}
            </dd>
            {deal.lossReason && (
              <>
                <dt>Отказ</dt>
                <dd>
                  {lossLabel(deal.lossReason)}
                  {deal.lossText && `. ${deal.lossText}`}
                </dd>
              </>
            )}
            <dt>ИНН</dt>
            <dd>{deal.inn || '—'}</dd>
            <dt>Сумма</dt>
            <dd>{formatAmount(deal.amount)}</dd>
            <dt>Контакт</dt>
            <dd>
              {deal.anonymized ? (
                'Стёрт по сроку хранения'
              ) : (
                <>
                  {deal.contactName || '—'}
                  <Contact deal={deal} />
                </>
              )}
            </dd>
            <dt>Источник</dt>
            <dd>
              {deal.source || '—'}
              {deal.utm && ` · ${deal.utm}`}
            </dd>
            <dt>Ответственный</dt>
            <dd>
              {deal.owner.fullName}
              {!deal.owner.active && ' — не работает, сделку нужно передать'}
            </dd>
          </dl>
          <h2>История</h2>
          <ol className={styles.messages}>
            {[...deal.events].reverse().map((event, index) => (
              <li key={index} className={styles.message}>
                <div className={styles.sub}>
                  {dateTime.format(new Date(event.at))}
                  {event.staff && ` · ${event.staff}`}
                </div>
                <div>{eventText(deal.pipeline, event)}</div>
              </li>
            ))}
          </ol>
        </section>
      </div>
    </>
  );
}
