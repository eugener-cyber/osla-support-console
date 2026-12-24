import type { TicketType } from '../ticket/model';

/** Очередь обращения (#285, ADR-0025). `commercial` — с ролью «Коммерческий специалист» (П3). */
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

/** Очереди, которые сейчас можно выбрать: у коммерческой пока нет исполнителей. */
export const QUEUE_CHOICES: { value: TicketQueue; label: string }[] = [
  { value: 'owner', label: 'Аккаунт-менеджер компании' },
  { value: 'technical', label: 'Техническая' },
];
