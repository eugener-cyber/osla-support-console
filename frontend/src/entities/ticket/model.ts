// Статусы обращения на пилоте. Полный жизненный цикл, тип и норматив — в 9.4.
export const TICKET_STATUSES = [
  'new',
  'in_progress',
  'waiting_user',
  'resolved',
  'closed',
] as const;
export type TicketStatus = (typeof TICKET_STATUSES)[number];

export const TICKET_STATUS_LABELS: Record<TicketStatus, string> = {
  new: 'Новое',
  in_progress: 'В работе',
  waiting_user: 'Ждёт пользователя',
  resolved: 'Решено',
  closed: 'Закрыто',
};

export interface TicketSummary {
  id: string;
  number: number;
  subject: string;
  status: TicketStatus;
  blocking: boolean;
  createdAt: string;
}
