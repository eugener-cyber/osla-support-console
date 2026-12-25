import { type SyntheticEvent, useState } from 'react';

import { useChangeTicketRoutingMutation, useGetTicketRoutingQuery } from '../../app/api/consoleApi';
import {
  QUEUE_CHOICES,
  type TicketQueue,
  type TicketRoute,
  type TicketRouting,
} from '../../entities/routing/model';
import { TICKET_TYPE_LABELS } from '../../entities/ticket/model';
import { failure, SERVER_DOWN } from '../../shared/lib/failure';
import { dateTime } from '../../shared/lib/format';
import panel from '../ticket/TicketPage.module.scss';

function Source({ routing }: { routing: TicketRouting }) {
  if (routing.changedAt === null || routing.changedBy === null) {
    return <p className={panel.sub}>Правила по умолчанию, в SupDesk их ещё не меняли.</p>;
  }
  return (
    <p className={panel.sub}>
      Изменил {routing.changedBy.fullName}, {dateTime.format(new Date(routing.changedAt))}.
    </p>
  );
}

function RoutesForm({
  routing,
  onSaved,
  onEdit,
}: {
  routing: TicketRouting;
  onSaved: () => void;
  onEdit: () => void;
}) {
  const [routes, setRoutes] = useState<TicketRoute[]>(routing.routes);
  const [change, { isLoading, error, reset }] = useChangeTicketRoutingMutation();
  const unchanged = routes.every((route, i) => route.queue === routing.routes[i]?.queue);

  function pick(index: number, queue: TicketQueue) {
    reset();
    onEdit();
    setRoutes(routes.map((route, i) => (i === index ? { ...route, queue } : route)));
  }

  function submit(event: SyntheticEvent) {
    event.preventDefault();
    void change({ routes })
      .unwrap()
      .then(onSaved, () => undefined);
  }

  return (
    <form className={panel.panel} aria-label="Изменить правила очередей" onSubmit={submit}>
      <table>
        <thead>
          <tr>
            <th scope="col">Тип обращения</th>
            <th scope="col">Очередь</th>
          </tr>
        </thead>
        <tbody>
          {routes.map((route, index) => (
            <tr key={route.type}>
              <td>{TICKET_TYPE_LABELS[route.type]}</td>
              <td>
                <select
                  aria-label={`Очередь: ${TICKET_TYPE_LABELS[route.type]}`}
                  value={route.queue}
                  onChange={(e) => {
                    pick(index, e.target.value as TicketQueue);
                  }}
                >
                  {QUEUE_CHOICES.map((choice) => (
                    <option key={choice.value} value={choice.value}>
                      {choice.label}
                    </option>
                  ))}
                </select>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <button type="submit" className="primary" disabled={isLoading || unchanged}>
        Сохранить
      </button>
      <p className={panel.sub}>
        Новые правила применяются к обращениям, поступившим после сохранения. Исполнители уже
        поступивших не меняются.
      </p>
      <p className={panel.sub}>
        Коммерческую очередь разбирают коммерческие специалисты. Пока их нет, обращения попадают
        руководителю в «Не назначен».
      </p>
      {error && (
        <p role="alert">{failure(error, `Не удалось сохранить правила: ${SERVER_DOWN}`)}</p>
      )}
    </form>
  );
}

/**
 * Правила очередей обращений (#285, ADR-0025): руководитель и администратор. Какой очереди
 * достаётся новое обращение каждого типа; история изменений и журнал — на сервере.
 */
export function RoutingSection() {
  const { data, isError, error } = useGetTicketRoutingQuery(undefined);
  // Как у рабочих часов: форма после сохранения пересоздаётся по новым правилам (#159).
  const [saved, setSaved] = useState(false);

  return (
    <section aria-label="Очереди обращений">
      <h2>Очереди обращений</h2>
      {isError && (
        <p role="alert">{failure(error, `Не удалось загрузить правила: ${SERVER_DOWN}`)}</p>
      )}
      {data && (
        <>
          <Source routing={data} />
          <RoutesForm
            key={data.routes.map((route) => route.queue).join()}
            routing={data}
            onSaved={() => {
              setSaved(true);
            }}
            onEdit={() => {
              setSaved(false);
            }}
          />
          {saved && <p role="status">Сохранено.</p>}
        </>
      )}
    </section>
  );
}
