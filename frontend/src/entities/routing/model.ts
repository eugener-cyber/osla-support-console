import type { TicketType } from '../ticket/model';

/** Очередь обращения (#285, ADR-0025). `commercial` разбирают коммерческие специалисты. */
export type TicketQueue = 'owner' | 'technical' | 'commercial';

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
  { value: 'owner', label: 'Аккаунт-менеджер компании' },
  { value: 'technical', label: 'Техническая' },
  { value: 'commercial', label: 'Коммерческая' },
];
