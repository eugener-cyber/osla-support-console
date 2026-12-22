import { type SyntheticEvent, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router';

import {
  useCreateDealFromApplicationMutation,
  useGetDealOwnersQuery,
  useCloseApplicationMutation,
  useContactApplicationMutation,
  useGetApplicationQuery,
  useGetAssigneesQuery,
  useGetMeQuery,
  useReassignApplicationMutation,
} from '../../app/api/consoleApi';
import { DueLabel } from '../../entities/application/ApplicationsTable';
import {
  APPLICATION_STATUS_LABELS,
  type ApplicationCard,
  CHANNEL_LABELS,
  NO_DEAL_STATUSES,
  dealNumberOf,
  CLOSE_STATUSES,
  type CloseStatus,
  EVENT_LABELS,
  MANUAL_CHANNELS,
  type ManualChannel,
  OPEN_STATUSES,
  REJECT_REASON_LABELS,
  REJECT_REASONS,
  type RejectReason,
} from '../../entities/application/model';
import { dateTime } from '../../shared/lib/format';
import { CompanyLink } from './CompanyLink';
import { failure } from '../../shared/lib/failure';
import styles from '../ticket/TicketPage.module.scss';

function ContactForm({ id }: { id: string }) {
  const [channel, setChannel] = useState<ManualChannel>('phone');
  const [text, setText] = useState('');
  const [save, { isLoading, error }] = useContactApplicationMutation();

  async function submit(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    const result = await save({ id, channel, text });
    if (!('error' in result)) {
      setText('');
    }
  }

  return (
    <form onSubmit={(event) => void submit(event)} className={styles.panel}>
      <label>
        Канал{' '}
        <select
          value={channel}
          onChange={(e) => {
            setChannel(MANUAL_CHANNELS.find((c) => c === e.target.value) ?? channel);
          }}
        >
          {MANUAL_CHANNELS.map((value) => (
            <option key={value} value={value}>
              {CHANNEL_LABELS[value]}
            </option>
          ))}
        </select>
      </label>
      <label>
        О чём договорились
        <textarea
          value={text}
          maxLength={2000}
          rows={3}
          onChange={(e) => {
            setText(e.target.value);
          }}
        />
      </label>
      <button type="submit" className="primary" disabled={isLoading}>
        Записать контакт
      </button>
      {error && <p role="alert">{failure(error, 'Не удалось записать контакт.')}</p>}
    </form>
  );
}

const CLOSE_LABELS: Record<CloseStatus, string> = {
  rejected: 'Отказ',
  duplicate: 'Дубль',
  spam: 'Спам',
};

function CloseForm({ id }: { id: string }) {
  const [status, setStatus] = useState<CloseStatus>('rejected');
  const [reason, setReason] = useState<RejectReason | ''>('');
  const [original, setOriginal] = useState('');
  const [close, { isLoading, error }] = useCloseApplicationMutation();
  const incomplete =
    (status === 'rejected' && reason === '') || (status === 'duplicate' && !/^\d+$/.test(original));

  async function submit(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    await close({
      id,
      status,
      rejectReason: status === 'rejected' && reason !== '' ? reason : undefined,
      duplicateOf: status === 'duplicate' ? Number(original) : undefined,
    });
  }

  return (
    <form onSubmit={(event) => void submit(event)} className={styles.panel}>
      <label>
        Закрыть как{' '}
        <select
          value={status}
          onChange={(e) => {
            setStatus(CLOSE_STATUSES.find((s) => s === e.target.value) ?? status);
          }}
        >
          {CLOSE_STATUSES.map((value) => (
            <option key={value} value={value}>
              {CLOSE_LABELS[value]}
            </option>
          ))}
        </select>
      </label>{' '}
      {status === 'rejected' && (
        <label>
          Причина{' '}
          <select
            value={reason}
            required
            onChange={(e) => {
              setReason(REJECT_REASONS.find((r) => r === e.target.value) ?? '');
            }}
          >
            <option value="">Выберите причину</option>
            {REJECT_REASONS.map((value) => (
              <option key={value} value={value}>
                {REJECT_REASON_LABELS[value]}
              </option>
            ))}
          </select>
        </label>
      )}
      {status === 'duplicate' && (
        <label>
          Номер основной заявки{' '}
          <input
            inputMode="numeric"
            value={original}
            onChange={(e) => {
              setOriginal(e.target.value.trim());
            }}
          />
        </label>
      )}
      <button type="submit" className="primary" disabled={isLoading || incomplete}>
        Закрыть заявку
      </button>
      {error && <p role="alert">{failure(error, 'Не удалось закрыть заявку.')}</p>}
    </form>
  );
}

function ReassignForm({ app }: { app: ApplicationCard }) {
  const { data: people } = useGetAssigneesQuery(undefined);
  const [target, setTarget] = useState('');
  const [reassign, { isLoading, error }] = useReassignApplicationMutation();

  async function submit(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    await reassign({ id: app.id, assignee: target });
  }

  return (
    <form onSubmit={(event) => void submit(event)} className={styles.panel}>
      <label>
        Переназначить{' '}
        <select
          value={target}
          onChange={(e) => {
            setTarget(e.target.value);
          }}
        >
          <option value="">Выберите аккаунт-менеджера</option>
          {people
            ?.filter((person) => person.id !== app.assignee?.id)
            .map((person) => (
              <option key={person.id} value={person.id}>
                {person.fullName} — в работе {person.load}
              </option>
            ))}
        </select>
      </label>
      <button type="submit" className="primary" disabled={isLoading || target === ''}>
        Переназначить
      </button>
      {error && <p role="alert">{failure(error, 'Не удалось переназначить заявку.')}</p>}
    </form>
  );
}

/**
 * Сделка из заявки (#212): только руководитель и только при включённом модуле «Продажи».
 * Ответственный — менеджер продаж или руководитель; после создания — переход в сделку.
 */
function DealFromApplication({ app }: { app: ApplicationCard }) {
  const navigate = useNavigate();
  const { data: owners } = useGetDealOwnersQuery(undefined);
  const [ownerId, setOwnerId] = useState('');
  const [create, { isLoading, error }] = useCreateDealFromApplicationMutation();
  const existing = dealNumberOf(app);

  if (existing !== null) {
    return <p>По заявке создана сделка D-{existing}.</p>;
  }
  if (NO_DEAL_STATUSES.has(app.status)) {
    return null;
  }

  async function submit(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    const result = await create({ applicationId: app.id, ...(ownerId ? { ownerId } : {}) });
    if ('data' in result && result.data) {
      void navigate(`/sales/deals/${result.data.id}`);
    }
  }

  return (
    <form onSubmit={(event) => void submit(event)} aria-label="Сделка из заявки">
      <h2>Продажи</h2>
      <label>
        Ответственный{' '}
        <select
          value={ownerId}
          onChange={(e) => {
            setOwnerId(e.target.value);
          }}
        >
          <option value="">я</option>
          {owners?.map((owner) => (
            <option key={owner.id} value={owner.id}>
              {owner.fullName}
            </option>
          ))}
        </select>
      </label>{' '}
      <button type="submit" disabled={isLoading}>
        Создать сделку
      </button>
      <p className={styles.sub}>
        В сделку перейдут организация, ИНН и контакт; дальше они хранятся по правилам сделки.
      </p>
      {error && <p role="alert">{failure(error, 'Не удалось создать сделку.')}</p>}
    </form>
  );
}

function Journal({ app }: { app: ApplicationCard }) {
  return (
    <ol className={styles.messages}>
      {app.events.map((event, index) => (
        <li key={index} className={styles.message}>
          <div className={styles.sub}>
            {dateTime.format(new Date(event.at))} · {EVENT_LABELS[event.kind] ?? event.kind}
            {event.channel && ` · ${CHANNEL_LABELS[event.channel]}`}
            {event.staff && ` · ${event.staff.fullName}`}
            {event.kind === 'deal' && typeof event.details.deal === 'string' && (
              <> · D-{event.details.deal}</>
            )}
          </div>
          {event.text && <div>{event.text}</div>}
        </li>
      ))}
    </ol>
  );
}

export function ApplicationPage() {
  const { applicationId = '' } = useParams();
  const { data: app, isLoading, error } = useGetApplicationQuery(applicationId);
  const { data: me } = useGetMeQuery(undefined);

  if (isLoading) {
    return <p role="status">Загрузка…</p>;
  }
  if (app === undefined) {
    const missing = error !== undefined && 'status' in error && error.status === 404;
    return <p role="alert">{missing ? 'Заявка не найдена.' : 'Не удалось загрузить заявку.'}</p>;
  }
  const open = OPEN_STATUSES.has(app.status);

  return (
    <>
      <p>
        <Link to="/applications">← Заявки</Link>
      </p>
      <h1>
        Заявка №{app.number}: {app.organization}
      </h1>
      <div className={styles.layout}>
        <section aria-labelledby="application-data">
          <h2 id="application-data">Данные</h2>
          <dl>
            <dt>Статус</dt>
            <dd>
              {APPLICATION_STATUS_LABELS[app.status]}
              {app.rejectReason && ` — ${REJECT_REASON_LABELS[app.rejectReason]}`}
              {app.duplicateOf !== null && ` основной заявки №${String(app.duplicateOf)}`}
            </dd>
            <dt>ИНН</dt>
            <dd>{app.inn}</dd>
            <dt>Контактное лицо</dt>
            <dd>
              {app.contactName}
              {app.contactPhone && <div>{app.contactPhone}</div>}
              {app.contactEmail && <div>{app.contactEmail}</div>}
            </dd>
            <dt>Что нужно</dt>
            <dd>{app.services || '—'}</dd>
            <dt>Поступила</dt>
            <dd>
              {dateTime.format(new Date(app.receivedAt))} · {CHANNEL_LABELS[app.channel]}
            </dd>
            <dt>Первый контакт</dt>
            <dd>
              <DueLabel app={app} />
            </dd>
            <dt>Ответственный</dt>
            <dd>{app.assignee?.fullName ?? 'не назначена — очередь руководителя'}</dd>
            {app.consent !== null && (
              <>
                <dt>Согласие на обработку данных</dt>
                <dd>
                  версия {app.consent.version}, {dateTime.format(new Date(app.consent.at))}
                </dd>
              </>
            )}
          </dl>
          <h2>Журнал</h2>
          <Journal app={app} />
        </section>
        <section aria-label="Действия">
          {(open || app.company !== null) && <CompanyLink app={app} lead={me?.role === 'lead'} />}
          {me?.role === 'lead' && me.modules?.crm === true && <DealFromApplication app={app} />}
          {open ? (
            <>
              <ContactForm id={app.id} />
              <CloseForm id={app.id} />
              {me?.role === 'lead' && <ReassignForm app={app} />}
            </>
          ) : (
            <p>
              {app.status === 'linked'
                ? 'Заявка связана с компанией: дальше клиент ведётся в карточке компании.'
                : 'Заявка закрыта, действий нет.'}
            </p>
          )}
        </section>
      </div>
    </>
  );
}
