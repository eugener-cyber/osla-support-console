import { useRef, useState } from 'react';
import { Link, Navigate, useParams } from 'react-router';

import {
  useGetCompanyQuery,
  useGetMeQuery,
  useGetTicketQuery,
  useGetUserFeedQuery,
} from '../../app/api/consoleApi';
import { seesCompanies } from '../../app/router/access';
import { STAGES } from '../../entities/company/model';
import { SignalBadge } from '../../entities/company/SignalBadge';
import { NormTimer } from '../../entities/ticket/NormTimer';
import {
  FINAL_STATUSES,
  FIRST_RESPONSE_NORM,
  type Ticket,
  TICKET_STATUS_LABELS,
  TICKET_TYPE_LABELS,
  type TicketCompanyCard,
  type TicketQueue,
  type TicketStatus,
  type TransferNotice,
} from '../../entities/ticket/model';
import { dateTime } from '../../shared/lib/format';
import { describe } from '../../widgets/feed-sessions/describe';
import { FeedSessions } from '../../widgets/feed-sessions/FeedSessions';
import { NotFoundPage } from '../not-found/NotFoundPage';
import { KbSuggestions } from './KbSuggestions';
import { ReplyForm, StatusForm } from './TicketActions';
import { AssigneeForm } from './TicketAssignee';
import { TicketIncident } from './TicketIncident';
import { TicketMerge } from './TicketMerge';
import { TicketProblem } from './TicketProblem';
import { History, SectionForm } from './TicketSection';
import styles from './TicketPage.module.scss';

function Conversation({ ticket }: { ticket: Ticket }) {
  return (
    <section aria-labelledby="conversation">
      <h2 id="conversation">Переписка</h2>
      <ol className={styles.messages}>
        {ticket.messages.map((message) => (
          <li
            key={message.id}
            className={[styles.message, message.from !== 'user' && styles[message.from]]
              .filter(Boolean)
              .join(' ')}
          >
            <div className={styles.sub}>
              {message.author} · {dateTime.format(new Date(message.at))}
            </div>
            {message.text}
          </li>
        ))}
      </ol>
    </section>
  );
}

function Context({ ticket }: { ticket: Ticket }) {
  return (
    <section aria-labelledby="context" className={styles.panel}>
      <h2 id="context">Контекст обращения</h2>
      <p className={styles.sub}>
        Прикреплён автоматически: роль, устройство и действия за 30 минут до обращения.
      </p>
      <div>Роль: {ticket.context.role}</div>
      <div>Устройство: {ticket.context.device}</div>
      {ticket.context.events.length === 0 ? (
        <p>Действий за 30 минут нет.</p>
      ) : (
        <ul>
          {ticket.context.events.map((event) => (
            <li key={event.id}>
              {dateTime.format(new Date(event.at))} — {describe(event)}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function CompanySummary({ companyId }: { companyId: string }) {
  const { currentData: card, isFetching } = useGetCompanyQuery(companyId);
  if (!card) {
    return isFetching ? (
      <p role="status">Загрузка карточки компании…</p>
    ) : (
      <p role="alert">Не удалось загрузить карточку компании.</p>
    );
  }
  return (
    <section aria-labelledby="company" className={styles.panel}>
      <h2 id="company">
        <Link to={`/companies/${card.id}`}>{card.name}</Link>
      </h2>
      <SignalBadge signal={card.signal} />
      <div className={styles.sub}>{card.signalHint}</div>
      <div>Этап: {card.stage === null ? 'не определён' : STAGES[card.stage]}</div>
    </section>
  );
}

/** Кому карточка компании не открыта (#285): без ссылки, сигнала и запроса карточки. */
function ShortCompany({ card }: { card: TicketCompanyCard }) {
  return (
    <section aria-labelledby="company" className={styles.panel}>
      <h2 id="company">{card.name}</h2>
      <div>ИНН: {card.inn === '' ? 'не указан' : card.inn}</div>
      <div>Этап: {card.stage === null ? 'не определён' : STAGES[card.stage]}</div>
      <div>Аккаунт-менеджер: {card.operatorName ?? 'не назначен'}</div>
    </section>
  );
}

/** Что сохранили в этом обращении. */
interface Saved {
  ticketId: string;
  /** Какой запрос карточки был на экране при отправке: другой — значит, карточку перечитали. */
  shown: number | undefined;
  /** null — статус не меняли. */
  status: TicketStatus | null;
  movedTo: TicketQueue | null;
}

/**
 * Своё обращение решено, и вместе с ним закончился доступ (#285, ADR-0025): объяснить, а не
 * показать «не найдено».
 */
function AccessEnded({ status }: { status: TicketStatus }) {
  return (
    <>
      <p role="status">
        {status === 'closed' ? 'Обращение закрыто' : 'Обращение решено'}, доступ к нему закончился.
        {status === 'resolved' && ' Если клиент ответит, оно вернётся в список.'}
      </p>
      <p>
        <Link to="/tickets">← Обращения</Link>
      </p>
    </>
  );
}

function AuthorFeed({ companyId, userId }: { companyId: string; userId: string }) {
  const { currentData: feed, isFetching } = useGetUserFeedQuery({ companyId, userId });
  return (
    <section aria-labelledby="author-feed">
      <h2 id="author-feed">Лента автора</h2>
      {isFetching && !feed && <p role="status">Загрузка…</p>}
      {!isFetching && !feed && <p>Лента автора недоступна.</p>}
      {feed && (
        <>
          <Link to={`/companies/${companyId}/users/${userId}`}>Открыть ленту целиком</Link>
          {feed.sessions.length === 0 ? (
            <p>Событий нет.</p>
          ) : (
            <FeedSessions sessions={feed.sessions.slice(0, 2)} headingLevel={3} />
          )}
        </>
      )}
    </section>
  );
}

export function TicketPage() {
  const { ticketId = '' } = useParams();
  const {
    currentData: ticket,
    error,
    isFetching,
    startedTimeStamp,
    fulfilledTimeStamp,
    refetch,
  } = useGetTicketQuery(ticketId, { refetchOnMountOrArgChange: true });
  // Черновик ответа — своего обращения: при переходе к другому обращению поле пустое.
  const [draft, setDraft] = useState({ ticketId, text: '' });
  const reply = draft.ticketId === ticketId ? draft.text : '';
  const setReply = (text: string) => {
    setDraft({ ticketId, text });
  };
  // Последнее сохранение здесь: объясняет, почему обращение стало недоступно.
  const [saved, setSaved] = useState<Saved | null>(null);
  const progress = useRef<HTMLDivElement>(null);
  if (saved && !error && !isFetching && startedTimeStamp !== saved.shown) {
    // Запрос, начатый после сохранения, вернул обращение: доступ остался, объяснять нечего.
    // Время окончания не годится: так завершается и запрос, начатый до сохранения.
    setSaved(null);
  }
  // Сохранили, а новый ответ ещё не запрошен: перечитывание ждёт остальных запросов страницы.
  const outdated = saved?.ticketId === ticketId && startedTimeStamp === saved.shown;
  const { data: me } = useGetMeQuery(undefined);
  const companyOpen = seesCompanies(me?.role);

  if (isFetching && !ticket) {
    return <p role="status">Загрузка…</p>;
  }
  if (error && 'status' in error && error.status === 404) {
    if (saved?.ticketId !== ticketId) {
      return <NotFoundPage />;
    }
    if (saved.movedTo !== null) {
      // Передача важнее решения: исполнитель уже другой, обращение сюда не вернётся.
      const state: TransferNotice = { transferredTo: saved.movedTo };
      return <Navigate to="/tickets" replace state={state} />;
    }
    return saved.status !== null && FINAL_STATUSES.has(saved.status) ? (
      <AccessEnded status={saved.status} />
    ) : (
      <NotFoundPage />
    );
  }
  if (!ticket) {
    return <p role="alert">Не удалось загрузить обращение.</p>;
  }
  return (
    <>
      <p>
        <Link to="/tickets">← Обращения</Link>
      </p>
      <h1>
        № {ticket.number} · {ticket.subject}
      </h1>
      {/* Живая область: после сохранения экранный диктор зачитает новый тип и статус. */}
      <p aria-live="polite">
        {TICKET_TYPE_LABELS[ticket.type]} · {TICKET_STATUS_LABELS[ticket.status]} · норматив{' '}
        {FIRST_RESPONSE_NORM[ticket.type]}:{' '}
        <NormTimer firstResponse={ticket.firstResponse} asOf={fulfilledTimeStamp} />
      </p>
      <p className={styles.sub}>
        Оценка пользователя: {ticket.rating === null ? 'ещё нет' : `${String(ticket.rating)} из 5`}
        {ticket.closeReason && ` · причина закрытия: ${ticket.closeReason}`}
      </p>
      <div className={styles.layout}>
        <div>
          <TicketMerge ticket={ticket} />
          <Conversation ticket={ticket} />
          <ReplyForm ticketId={ticket.id} text={reply} setText={setReply} />
          {/* Живая область есть всегда: пояснение, почему кнопки ниже ждут. */}
          <div role="status" tabIndex={-1} ref={progress}>
            {outdated && 'Сохранено, обновляем карточку…'}
          </div>
          {error && !isFetching && !outdated && (
            <div className={styles.panel}>
              <p role="alert">
                {saved?.ticketId === ticketId && 'Сохранено. '}
                Карточку обновить не удалось: на экране прежние данные.
              </p>
              <button
                type="button"
                onClick={() => {
                  // Кнопка исчезнет на время запроса — фокус остаётся на этом месте страницы.
                  progress.current?.focus();
                  void refetch();
                }}
              >
                Обновить карточку
              </button>
            </div>
          )}
          <StatusForm
            key={`${ticket.status}-${ticket.type}`}
            ticket={ticket}
            refreshing={isFetching || outdated}
            onSaved={(result) => {
              setSaved({ ticketId, shown: startedTimeStamp, ...result });
            }}
          />
          {me?.role === 'lead' && (
            <AssigneeForm
              key={ticket.id}
              ticket={ticket}
              refreshing={isFetching || outdated}
              onSaved={() => {
                setSaved({ ticketId, shown: startedTimeStamp, status: null, movedTo: null });
              }}
            />
          )}
          {/* Коммерческий специалист видит только свои обращения: строка ему не нужна. */}
          {(me?.role === 'operator' || me?.role === 'engineer') && (
            <p className={styles.panel}>Исполнитель: {ticket.assigneeName ?? 'не назначен'}</p>
          )}
          <SectionForm key={ticket.section?.code ?? ''} ticket={ticket} />
          <TicketIncident
            ticket={ticket}
            onInsert={(template) => {
              setReply(reply.trim() === '' ? template : `${reply.trimEnd()}\n\n${template}`);
            }}
          />
          <TicketProblem ticket={ticket} />
          {companyOpen && <Context ticket={ticket} />}
          <History ticket={ticket} />
        </div>
        <div>
          <KbSuggestions ticketId={ticket.id} />
          {companyOpen ? (
            <>
              <CompanySummary companyId={ticket.companyId} />
              <AuthorFeed companyId={ticket.companyId} userId={ticket.authorId} />
            </>
          ) : (
            <ShortCompany card={ticket.companyCard} />
          )}
        </div>
      </div>
    </>
  );
}
