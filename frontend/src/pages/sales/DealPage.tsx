import { type SyntheticEvent, useState } from 'react';
import { Link, useParams } from 'react-router';

import {
  useGetDealOwnersQuery,
  useGetDealQuery,
  useGetMeQuery,
  useLazyGetDealContactQuery,
  useLoseDealMutation,
  useMoveDealMutation,
  useReassignDealMutation,
  useUpdateDealMutation,
} from '../../app/api/consoleApi';
import {
  type DealCard,
  type DealChanges,
  FINAL_STAGES,
  LOSS_REASONS,
  PIPELINE_LABELS,
  STAGES,
  eventText,
  formatAmount,
  lossLabel,
  stageLabel,
  validInn,
} from '../../entities/deal/model';
import { failure } from '../../shared/lib/failure';
import { dateTime } from '../../shared/lib/format';
import styles from '../ticket/TicketPage.module.scss';
import { DealCompany } from './DealCompany';
import { DealTasks } from './DealTasks';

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

const EDITABLE = [
  ['title', 'Название'],
  ['inn', 'ИНН'],
  ['contactName', 'Контактное лицо'],
  ['contactPhone', 'Телефон'],
  ['contactEmail', 'Почта'],
  ['amount', 'Сумма, ₽'],
  ['source', 'Источник'],
  ['utm', 'UTM'],
] as const;

type Editable = (typeof EDITABLE)[number][0];

/** Правка: уходят только заполненные поля; телефон и почту пустыми не затираем по ошибке. */
function EditForm({ deal }: { deal: DealCard }) {
  const [form, setForm] = useState<Record<Editable, string>>({
    title: deal.title,
    inn: deal.inn,
    contactName: deal.contactName,
    contactPhone: '',
    contactEmail: '',
    amount: deal.amount ?? '',
    source: deal.source,
    utm: deal.utm,
  });
  const [save, { isLoading, error, isSuccess }] = useUpdateDealMutation();
  const innError = form.inn !== '' && !validInn(form.inn);

  async function submit(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    const { contactPhone, contactEmail, amount, ...rest } = form;
    const changes: DealChanges = {
      ...rest,
      amount: amount === '' ? null : amount.replace(',', '.'),
      ...(contactPhone === '' ? {} : { contactPhone }),
      ...(contactEmail === '' ? {} : { contactEmail }),
    };
    await save({ id: deal.id, changes });
  }

  return (
    <form onSubmit={(event) => void submit(event)} className={styles.panel} aria-label="Правка">
      <h2>Правка</h2>
      {EDITABLE.map(([name, label]) => (
        <label key={name}>
          {label}{' '}
          <input
            value={form[name]}
            placeholder={
              name === 'contactPhone' ? deal.phone : name === 'contactEmail' ? deal.email : ''
            }
            onChange={(e) => {
              setForm({ ...form, [name]: e.target.value });
            }}
          />
        </label>
      ))}
      <p className={styles.sub}>
        Телефон и почту меняйте, только если нужен новый: пустое поле их не трогает.
      </p>
      {innError && <p role="alert">ИНН — 10 или 12 цифр.</p>}
      <button type="submit" disabled={isLoading || innError || form.title.trim() === ''}>
        Сохранить
      </button>
      {isSuccess && <p role="status">Сохранено.</p>}
      {error && <p role="alert">{failure(error, 'Не удалось сохранить сделку.')}</p>}
    </form>
  );
}

/** Только вперёд по воронке или сразу «выиграно»; отказ — отдельной формой. */
function MoveForm({ deal }: { deal: DealCard }) {
  const keys = STAGES[deal.pipeline];
  const at = keys.findIndex(([key]) => key === deal.stage);
  const next = keys.filter(([key], index) => key === 'won' || (index > at && key !== 'lost'));
  const [stage, setStage] = useState('');
  const [move, { isLoading, error }] = useMoveDealMutation();

  return (
    <form
      className={styles.panel}
      onSubmit={(event) => {
        event.preventDefault();
        void move({ id: deal.id, stage }).then(() => {
          setStage('');
        });
      }}
    >
      <label>
        Перевести на стадию{' '}
        <select
          value={stage}
          onChange={(e) => {
            setStage(e.target.value);
          }}
        >
          <option value="">— выберите —</option>
          {next.map(([key, label]) => (
            <option key={key} value={key}>
              {label}
            </option>
          ))}
        </select>
      </label>
      <button type="submit" disabled={isLoading || stage === ''}>
        Перевести
      </button>
      {error && <p role="alert">{failure(error, 'Не удалось перевести сделку.')}</p>}
    </form>
  );
}

function LoseForm({ id }: { id: string }) {
  const [reason, setReason] = useState('');
  const [text, setText] = useState('');
  const [lose, { isLoading, error }] = useLoseDealMutation();

  return (
    <form
      className={styles.panel}
      aria-label="Отказ"
      onSubmit={(event) => {
        event.preventDefault();
        void lose({ id, reason, text });
      }}
    >
      <h2>Закрыть отказом</h2>
      <label>
        Причина{' '}
        <select
          value={reason}
          onChange={(e) => {
            setReason(e.target.value);
          }}
        >
          <option value="">— из справочника —</option>
          {LOSS_REASONS.map(([key, label]) => (
            <option key={key} value={key}>
              {label}
            </option>
          ))}
        </select>
      </label>
      <label>
        Пояснение
        <textarea
          value={text}
          maxLength={2000}
          rows={3}
          placeholder="Что сказал клиент, ваша гипотеза"
          onChange={(e) => {
            setText(e.target.value);
          }}
        />
      </label>
      <p className={styles.sub}>Пояснение стирается через год после отказа вместе с контактом.</p>
      <button type="submit" disabled={isLoading || reason === '' || text.trim() === ''}>
        Закрыть сделку
      </button>
      {error && <p role="alert">{failure(error, 'Не удалось закрыть сделку.')}</p>}
    </form>
  );
}

/** Руководитель передаёт любую сделку; менеджер продаж — свою другому или чужую себе. */
function OwnerForm({ deal, meId, lead }: { deal: DealCard; meId: string; lead: boolean }) {
  const { data: owners } = useGetDealOwnersQuery(undefined);
  const [ownerId, setOwnerId] = useState('');
  const [reassign, { isLoading, error }] = useReassignDealMutation();
  const choices = (owners ?? []).filter(
    (item) => item.id !== deal.owner.id && (lead || deal.owner.id === meId || item.id === meId),
  );
  if (choices.length === 0) {
    return null;
  }
  return (
    <form
      className={styles.panel}
      onSubmit={(event) => {
        event.preventDefault();
        void reassign({ id: deal.id, ownerId });
      }}
    >
      <label>
        Передать{' '}
        <select
          value={ownerId}
          onChange={(e) => {
            setOwnerId(e.target.value);
          }}
        >
          <option value="">— кому —</option>
          {choices.map((item) => (
            <option key={item.id} value={item.id}>
              {item.id === meId ? 'Себе' : item.fullName}
            </option>
          ))}
        </select>
      </label>
      <button type="submit" disabled={isLoading || ownerId === ''}>
        Передать
      </button>
      {error && <p role="alert">{failure(error, 'Не удалось передать сделку.')}</p>}
    </form>
  );
}

/** Карточка сделки (#193): данные, история и действия; закрытая сделка — только чтение. */
export function DealPage() {
  const { dealId = '' } = useParams();
  const { data: deal, isLoading, error } = useGetDealQuery(dealId);
  const { data: me } = useGetMeQuery(undefined);

  if (isLoading) {
    return <p role="status">Загрузка…</p>;
  }
  if (deal === undefined) {
    const missing = error !== undefined && 'status' in error && error.status === 404;
    return <p role="alert">{missing ? 'Сделка не найдена.' : 'Не удалось загрузить сделку.'}</p>;
  }
  const open = !FINAL_STAGES.includes(deal.stage);

  return (
    <>
      <p>
        <Link to={`/sales?view=${deal.pipeline}`}>← Продажи</Link>
      </p>
      <h1>
        D-{deal.number}: {deal.title}
      </h1>
      <div className={styles.layout}>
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
            {deal.application && (
              <>
                <dt>Заявка</dt>
                <dd>
                  {/* Заявки видит только руководитель: остальным — номер без ссылки (#212). */}
                  {me?.role === 'lead' ? (
                    <Link to={`/applications/${deal.application.id}`}>
                      Из заявки №{deal.application.number}
                    </Link>
                  ) : (
                    `Из заявки №${String(deal.application.number)}`
                  )}
                </dd>
              </>
            )}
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
        <section aria-label="Действия">
          <DealTasks dealId={deal.id} open={open} />
          <DealCompany deal={deal} open={open} />
          {open && me ? (
            <>
              <MoveForm deal={deal} />
              <OwnerForm deal={deal} meId={me.id} lead={me.role === 'lead'} />
              <EditForm key={deal.events.length} deal={deal} />
              <LoseForm id={deal.id} />
            </>
          ) : (
            <p>Сделка закрыта, действий нет.</p>
          )}
        </section>
      </div>
    </>
  );
}
