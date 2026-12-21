import { type SyntheticEvent, useState } from 'react';
import { Link } from 'react-router';

import {
  useGetApplicationCompaniesQuery,
  useLinkApplicationMutation,
} from '../../app/api/consoleApi';
import type { ApplicationCard, CompanyOption } from '../../entities/application/model';
import styles from '../ticket/TicketPage.module.scss';
import { failure } from '../../shared/lib/failure';

interface Props {
  app: ApplicationCard;
  lead: boolean;
}

/**
 * Связь заявки с компанией Core (ADR-0015): совпадения по ИНН и поиск среди свободных компаний.
 * Связь окончательная, поэтому подтверждается вторым нажатием. Компанию другого АМ связывает
 * только руководитель; аккаунт-менеджер видит у неё лишь имя АМ.
 */
export function CompanyLink({ app, lead }: Props) {
  const [query, setQuery] = useState('');
  const [search, setSearch] = useState<string | undefined>(undefined);
  const [chosen, setChosen] = useState<string | null>(null);
  const matches = useGetApplicationCompaniesQuery({ id: app.id });
  const found = useGetApplicationCompaniesQuery(
    { id: app.id, q: search },
    { skip: search === undefined },
  );
  const [link, { data: linked, isLoading, error }] = useLinkApplicationMutation();

  if (app.company !== null) {
    return (
      <section aria-labelledby="application-company" className={styles.panel}>
        <h2 id="application-company">Компания</h2>
        <p>
          Связана: <Link to={`/companies/${app.company.id}`}>{app.company.name}</Link>
        </p>
        {linked !== undefined && linked.movedTickets > 0 && (
          <p role="status">Передано обращений прежнего аккаунт-менеджера: {linked.movedTickets}</p>
        )}
      </section>
    );
  }

  function row(company: CompanyOption, index: number) {
    if (company.id === null) {
      return (
        <li key={`owner-${String(index)}`}>
          Компания с этим ИНН у другого аккаунт-менеджера: {company.owner}. Связать может
          руководитель.
        </li>
      );
    }
    const id = company.id;
    const label = `${company.name ?? ''}, ИНН ${company.inn ?? '—'}`;
    const blocked = company.owner !== null && !company.mine && !lead;
    return (
      <li key={id}>
        {label}
        {company.owner !== null && !company.mine && ` · у ${company.owner}`}{' '}
        {chosen === id ? (
          <button
            type="button"
            disabled={isLoading}
            onClick={() => {
              void link({ id: app.id, company: id });
            }}
          >
            Подтвердить связь с «{company.name}»
          </button>
        ) : (
          <button
            type="button"
            disabled={blocked}
            onClick={() => {
              setChosen(id);
            }}
          >
            Связать
          </button>
        )}
      </li>
    );
  }

  function submit(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    setSearch(query.trim());
  }

  return (
    <section aria-labelledby="application-company" className={styles.panel}>
      <h2 id="application-company">Компания</h2>
      {chosen !== null && (
        <p className={styles.sub}>Связь отменить нельзя: проверьте, что это та компания.</p>
      )}
      <h3>По ИНН {app.inn}</h3>
      {matches.data?.length === 0 && <p>В Core пока нет компании с этим ИНН.</p>}
      <ul>{matches.data?.map(row)}</ul>
      <form onSubmit={submit}>
        <label>
          Найти среди компаний без ответственного{' '}
          <input
            value={query}
            maxLength={100}
            onChange={(e) => {
              setQuery(e.target.value);
            }}
          />
        </label>{' '}
        <button type="submit" className="primary" disabled={query.trim().length < 2}>
          Найти
        </button>
      </form>
      {found.data?.length === 0 && <p>Ничего не найдено.</p>}
      <ul>{found.data?.map(row)}</ul>
      {error && <p role="alert">{failure(error, 'Не удалось связать заявку.')}</p>}
    </section>
  );
}
