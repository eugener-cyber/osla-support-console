import {
  useGetDealCompanySummaryQuery,
  useLazyGetDealCompanyMatchQuery,
  useLinkDealCompanyMutation,
} from '../../app/api/consoleApi';
import { SIGNAL_LABELS, STAGES } from '../../entities/company/model';
import type { DealCard } from '../../entities/deal/model';
import { failure } from '../../shared/lib/failure';
import styles from '../ticket/TicketPage.module.scss';

/** Сводка связанной компании: только поля плана; каждый показ сервер пишет в журнал. */
function Summary({ deal, open }: { deal: DealCard; open: boolean }) {
  const { data, error } = useGetDealCompanySummaryQuery(deal.id);
  const [link, { isLoading, error: unlinkError }] = useLinkDealCompanyMutation();
  if (error) {
    const missing = 'status' in error && error.status === 404;
    return (
      <p role="alert">
        {missing
          ? 'Сводка недоступна: компания удалена из продукта или её ИНН больше не совпадает со сделкой.'
          : 'Не удалось загрузить сводку компании.'}
      </p>
    );
  }
  return (
    <>
      {data && (
        <dl>
          <dt>Компания</dt>
          <dd>{data.name}</dd>
          <dt>Этап пути</dt>
          <dd>{data.stage === null ? 'нет данных' : STAGES[data.stage]}</dd>
          <dt>Активация</dt>
          <dd>{data.activated ? 'активирована' : 'ещё не активирована'}</dd>
          <dt>Сигнал</dt>
          <dd>{data.signal === null ? 'нет данных' : SIGNAL_LABELS[data.signal]}</dd>
          <dt>Открытых обращений</dt>
          <dd>{data.openTickets}</dd>
          <dt>Аккаунт-менеджер</dt>
          <dd>{data.accountManager ?? 'не закреплён'}</dd>
        </dl>
      )}
      <p className={styles.sub}>Лента действий и пользователи компании в сделке не показываются.</p>
      {open && (
        <button
          type="button"
          disabled={isLoading}
          onClick={() => void link({ id: deal.id, companyId: null })}
        >
          Снять связь
        </button>
      )}
      {unlinkError && <p role="alert">{failure(unlinkError, 'Не удалось снять связь.')}</p>}
    </>
  );
}

/** Поиск по ИНН сделки — только по кнопке: на сервере лимит 30 в час и запись в журнал. */
function Match({ deal }: { deal: DealCard }) {
  const [find, { data, isFetching, error }] = useLazyGetDealCompanyMatchQuery();
  const [link, { isLoading, error: linkError }] = useLinkDealCompanyMutation();
  if (deal.inn === '') {
    return <p className={styles.sub}>Укажите ИНН сделки, чтобы найти компанию.</p>;
  }
  return (
    <>
      <button type="button" disabled={isFetching} onClick={() => void find(deal.id)}>
        Найти компанию по ИНН
      </button>
      {data?.match === null && <p>Компании с ИНН {deal.inn} среди клиентов нет.</p>}
      {data?.match && (
        <p>
          Найдена: <b>{data.match.name}</b>{' '}
          <button
            type="button"
            className="primary"
            disabled={isLoading}
            onClick={() => void link({ id: deal.id, companyId: data.match?.id ?? null })}
          >
            Связать
          </button>
        </p>
      )}
      {error && <p role="alert">{failure(error, 'Не удалось найти компанию.')}</p>}
      {linkError && <p role="alert">{failure(linkError, 'Не удалось связать с компанией.')}</p>}
      <p className={styles.sub}>Связь подтверждает человек; после неё здесь появится сводка.</p>
    </>
  );
}

/** Блок компании в карточке сделки (#193, 3b): связь по точному ИНН и сводка. */
export function DealCompany({ deal, open }: { deal: DealCard; open: boolean }) {
  if (deal.company === null && !open) {
    return null;
  }
  return (
    <section className={styles.panel} aria-label="Компания в продукте">
      <h2>Компания в продукте</h2>
      {deal.company ? <Summary deal={deal} open={open} /> : <Match deal={deal} />}
    </section>
  );
}
