// Значения совпадают с бэкендом: support.services.funnel (Stage, Signal).
export const STAGES = [
  'Заявка подана',
  'Организация проверена',
  'Пространство готово',
  'Администратор вошёл',
  'Первая ценность',
  'Приглашения отправлены',
  'Команда подключена',
  'Активирована',
  'Регулярная работа',
] as const;

export type StageIndex = 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8;

export const SIGNALS = ['failed', 'permission', 'stuck', 'ok'] as const;
export type Signal = (typeof SIGNALS)[number];

export const SIGNAL_LABELS: Record<Signal, string> = {
  failed: 'Попытка не удалась',
  permission: 'Нет прав',
  stuck: 'Застрял',
  ok: 'В норме',
};

export const NO_DATA_LABEL = 'Нет данных';

export interface PortfolioRow {
  id: string;
  name: string;
  inn: string;
  stage: StageIndex | null;
  daysOnStage: number | null;
  /** null — у компании нет данных для оценки. */
  signal: Signal | null;
  signalHint: string;
  actions7d: number;
  openTickets: number;
  hasBlockingTicket: boolean;
  lastContact: string | null;
}

export interface PortfolioQuery {
  signal?: Signal | undefined;
  stage?: StageIndex | undefined;
  query?: string | undefined;
}
