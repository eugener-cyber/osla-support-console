import {
  type FeedbackAttention,
  type FeedbackCard,
  type FeedbackChange,
  type FeedbackItem,
  type FeedbackList,
  type FeedbackStatus,
  type NewFeedback,
  STATUSES,
  TEXT_MAX,
  TEXT_MIN,
} from '../../../entities/feedback/model';
import { ForbiddenError, ValidationError } from './errors';
import { operatorLevel } from './session';

/**
 * Замечания имитации сервера (#172): в памяти, по правилам сервера (support/feedback.py).
 * Автор имитации — текущий сотрудник; руководитель и администратор разбирают все.
 */
const ITEMS: FeedbackCard[] = [];
const ME = { id: 'op1', fullName: 'Оператор Анна' };

function manages(): boolean {
  const level = operatorLevel();
  return level === 'lead' || level === 'admin';
}

function view(item: FeedbackCard): FeedbackCard {
  return { ...item, manage: manages(), mine: item.author.id === ME.id, events: [...item.events] };
}

function visible(): FeedbackCard[] {
  return manages() ? ITEMS : ITEMS.filter((item) => item.author.id === ME.id);
}

export function resetFeedback(): void {
  ITEMS.length = 0;
}

export function feedbackItems(): readonly FeedbackItem[] {
  return ITEMS;
}

/** Замечание другого сотрудника — для проверок разбора. */
export function seedFeedback(text: string, author = { id: 'op2', fullName: 'Оператор Борис' }) {
  createFeedback({
    kind: 'bug',
    text,
    route: '/tickets',
    appVersion: '',
    platform: '',
    clientLog: '',
    screenshot: null,
  });
  const item = ITEMS[ITEMS.length - 1];
  if (item !== undefined) {
    item.author = author;
  }
}

export function createFeedback(draft: NewFeedback, at: Date = new Date()): FeedbackCard {
  const text = draft.text.trim();
  if (text.length < TEXT_MIN || text.length > TEXT_MAX) {
    throw new ValidationError(`Текст — от ${String(TEXT_MIN)} до ${String(TEXT_MAX)} символов`);
  }
  const item: FeedbackCard = {
    id: `fb${String(ITEMS.length + 1)}`,
    number: ITEMS.length + 1,
    kind: draft.kind,
    status: 'new',
    priority: 'normal',
    text,
    author: ME,
    route: draft.route,
    hasScreenshot: draft.screenshot !== null,
    createdAt: at.toISOString(),
    updatedAt: at.toISOString(),
    note: '',
    appVersion: draft.appVersion,
    platform: draft.platform,
    clientLog: draft.clientLog,
    events: [],
    manage: manages(),
    mine: true,
  };
  ITEMS.push(item);
  return view(item);
}

export function getFeedbackList(status?: FeedbackStatus): FeedbackList {
  const items = visible();
  const counts = Object.fromEntries(
    STATUSES.map((s) => [s, items.filter((item) => item.status === s).length]),
  ) as Record<FeedbackStatus, number>;
  const shown = [...items]
    .reverse()
    .filter((item) => status === undefined || item.status === status);
  return { items: shown, total: shown.length, counts, manage: manages() };
}

export function getFeedback(id: string): FeedbackCard | null {
  const item = visible().find((candidate) => candidate.id === id);
  return item === undefined ? null : view(item);
}

export function changeFeedback(change: FeedbackChange, at: Date = new Date()): FeedbackCard | null {
  const item = visible().find((candidate) => candidate.id === change.id);
  if (item === undefined) {
    return null;
  }
  const comment = change.comment?.trim() ?? '';
  const staff = ME;
  if (change.status !== undefined && change.status !== item.status) {
    if (!manages()) {
      const accepts = item.status === 'testing' && ['done', 'work'].includes(change.status);
      if (!accepts) {
        throw new ForbiddenError('Статус меняет руководитель или администратор');
      }
      if (change.status === 'work' && comment === '') {
        throw new ValidationError('Напишите, что осталось не так');
      }
    }
    item.events.push({
      kind: 'status',
      at: at.toISOString(),
      staff,
      from: item.status,
      to: change.status,
      text: null,
    });
    item.status = change.status;
  }
  if (change.priority !== undefined && change.priority !== item.priority) {
    if (!manages()) {
      throw new ForbiddenError('Приоритет меняет руководитель или администратор');
    }
    item.events.push({
      kind: 'priority',
      at: at.toISOString(),
      staff,
      from: item.priority,
      to: change.priority,
      text: null,
    });
    item.priority = change.priority;
  }
  if (change.note !== undefined) {
    if (!manages()) {
      throw new ForbiddenError('Заметку пишет руководитель или администратор');
    }
    item.note = change.note.trim();
  }
  if (comment !== '') {
    item.events.push({
      kind: 'comment',
      at: at.toISOString(),
      staff,
      from: null,
      to: null,
      text: comment,
    });
  }
  item.updatedAt = at.toISOString();
  return view(item);
}

export function commentFeedback(id: string, text: string): FeedbackCard | null {
  if (text.trim() === '') {
    throw new ValidationError('Напишите комментарий');
  }
  return changeFeedback({ id, comment: text });
}

/** Что ждёт сотрудника — по правилам support/feedback.attention (#186). */
export function getFeedbackAttention(): FeedbackAttention {
  const own = ITEMS.filter(
    (item) => item.author.id === ME.id && item.status !== 'done' && item.status !== 'reject',
  ).flatMap((item): { item: FeedbackCard; kind: 'fixed' | 'question' }[] => {
    const last = item.events.at(-1);
    if (item.status === 'testing') {
      return [{ item, kind: 'fixed' }];
    }
    return last?.kind === 'comment' && last.staff.id !== ME.id ? [{ item, kind: 'question' }] : [];
  });
  const fresh = manages()
    ? ITEMS.filter((item) => item.status === 'new' && item.author.id !== ME.id).map((item) => ({
        item,
        kind: 'new' as const,
      }))
    : [];
  const items = [...own, ...fresh].map(({ item, kind }) => ({
    id: item.id,
    number: item.number,
    kind,
    text: item.text.slice(0, 140),
  }));
  return { items, badge: items.length };
}
