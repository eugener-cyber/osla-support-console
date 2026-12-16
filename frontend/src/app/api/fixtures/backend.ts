import { type PortfolioQuery, type PortfolioRow, SIGNALS } from '../../../entities/company/model';
import { COMPANIES } from './companies';

// Имитация сервера для разработки: фильтр, поиск и порядок портфеля делает «сервер»,
// по тем же правилам, что support.services.funnel.portfolio_sort_key.
const URGENT = new Set(['failed', 'permission', 'stuck']);

function sortKey(row: PortfolioRow): [number, number, number] {
  const group = (row.signal !== null && URGENT.has(row.signal)) || row.hasBlockingTicket ? 0 : 1;
  const rank = row.signal === null ? SIGNALS.length : SIGNALS.indexOf(row.signal);
  return [group, rank, -(row.daysOnStage ?? 0)];
}

function compare(a: PortfolioRow, b: PortfolioRow): number {
  const [ka, kb] = [sortKey(a), sortKey(b)];
  return ka[0] - kb[0] || ka[1] - kb[1] || ka[2] - kb[2];
}

function matches(row: PortfolioRow, query: string): boolean {
  const text = query.trim().toLowerCase();
  const digits = text.replace(/\D/g, '');
  return row.name.toLowerCase().includes(text) || (digits !== '' && row.inn.includes(digits));
}

export function getPortfolio(params: PortfolioQuery): PortfolioRow[] {
  return COMPANIES.filter(
    (row) =>
      (params.signal === undefined || row.signal === params.signal) &&
      (params.stage === undefined || row.stage === params.stage) &&
      (!params.query || matches(row, params.query)),
  ).sort(compare);
}
