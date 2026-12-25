// Правила очередей в имитации сервера: те же правила, что в support/routing_rules.py (#285).
import type { TicketRouting, TicketRoutingChange } from '../../../entities/routing/model';
import { TICKET_TYPES, type TicketQueue, type TicketType } from '../../../entities/ticket/model';
import { ForbiddenError, ValidationError } from './errors';
import { operatorLevel } from './session';

function seed(): TicketRouting {
  return {
    routes: [
      { type: 'blocking', queue: 'technical' },
      { type: 'technical', queue: 'technical' },
      { type: 'consultation', queue: 'owner' },
      { type: 'commercial', queue: 'commercial' },
      { type: 'proposal', queue: 'owner' },
    ],
    source: 'default',
    changedAt: null,
    changedBy: null,
  };
}

let routing = seed();

/** Только для тестов: вернуть правила имитации в исходное состояние. */
export function resetRouting(): void {
  routing = seed();
}

/** Как CanChangeTicketRouting на сервере. */
function onlyLeadOrAdmin(): void {
  const level = operatorLevel();
  if (level !== 'lead' && level !== 'admin') {
    throw new ForbiddenError('Правила очередей меняют руководитель и администратор');
  }
}

export function getTicketRouting(): TicketRouting {
  onlyLeadOrAdmin();
  return routing;
}

export function changeTicketRouting(change: TicketRoutingChange): TicketRouting {
  onlyLeadOrAdmin();
  const types = change.routes.map((route) => route.type);
  if (types.length !== TICKET_TYPES.length || new Set(types).size !== types.length) {
    throw new ValidationError('Укажите очередь для каждого типа обращения');
  }
  const queueOf = new Map(change.routes.map((route) => [route.type, route.queue]));
  const next = TICKET_TYPES.map((type) => {
    const queue = queueOf.get(type);
    if (queue === undefined) {
      throw new ValidationError('Укажите очередь для каждого типа обращения');
    }
    return { type, queue };
  });
  if (next.some((route, i) => route.queue !== routing.routes[i]?.queue)) {
    routing = {
      routes: next,
      source: 'console',
      changedAt: new Date().toISOString(),
      changedBy: { id: 'op1', fullName: 'Анна Смирнова' },
    };
  }
  return routing;
}

/** Очередь типа по действующим правилам — для перевода при смене типа (П4). */
export function queueOf(type: TicketType): TicketQueue {
  return routing.routes.find((route) => route.type === type)?.queue ?? 'owner';
}
