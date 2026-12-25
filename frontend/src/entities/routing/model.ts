import { TICKET_QUEUE_LABELS, type TicketQueue, type TicketType } from '../ticket/model';

export type { TicketQueue };

export interface TicketRoute {
  type: TicketType;
  queue: TicketQueue;
}

/** Правила «тип → очередь» (GET/PUT /api/v1/ticket-routing/). */
export interface TicketRouting {
  routes: TicketRoute[];
  /** default — правила по умолчанию, в консоли их ещё не меняли. */
  source: 'default' | 'console';
  changedAt: string | null;
  changedBy: { id: string; fullName: string } | null;
}

export interface TicketRoutingChange {
  routes: TicketRoute[];
}

/** Очереди для выбора на экране правил. */
export const QUEUE_CHOICES: { value: TicketQueue; label: string }[] = [
  { value: 'owner', label: TICKET_QUEUE_LABELS.owner },
  { value: 'technical', label: TICKET_QUEUE_LABELS.technical },
  { value: 'commercial', label: TICKET_QUEUE_LABELS.commercial },
];
