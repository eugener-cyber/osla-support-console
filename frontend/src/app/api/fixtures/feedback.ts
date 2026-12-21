import {
  TEXT_MAX,
  TEXT_MIN,
  type FeedbackItem,
  type NewFeedback,
} from '../../../entities/feedback/model';
import { ValidationError } from './errors';

/** Замечания имитации сервера (#172): в памяти, как их принял бы сервер. */
const ITEMS: FeedbackItem[] = [];

export function resetFeedback(): void {
  ITEMS.length = 0;
}

export function feedbackItems(): readonly FeedbackItem[] {
  return ITEMS;
}

export function createFeedback(draft: NewFeedback, at: Date = new Date()): FeedbackItem {
  const text = draft.text.trim();
  if (text.length < TEXT_MIN || text.length > TEXT_MAX) {
    throw new ValidationError(`Текст — от ${String(TEXT_MIN)} до ${String(TEXT_MAX)} символов`);
  }
  const item: FeedbackItem = {
    id: `fb${String(ITEMS.length + 1)}`,
    number: ITEMS.length + 1,
    kind: draft.kind,
    status: 'new',
    priority: 'normal',
    text,
    author: { id: 'op1', fullName: 'Оператор Анна' },
    route: draft.route,
    hasScreenshot: draft.screenshot !== null,
    createdAt: at.toISOString(),
    updatedAt: at.toISOString(),
  };
  ITEMS.push(item);
  return item;
}
