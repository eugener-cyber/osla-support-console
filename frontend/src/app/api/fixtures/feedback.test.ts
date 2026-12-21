import type { FeedbackCard } from '../../../entities/feedback/model';
import { setOperatorLevel } from './session';
import {
  changeFeedback,
  createFeedback,
  feedbackItems,
  getFeedbackAttention,
  resetFeedback,
  seedFeedback,
} from './feedback';

const DRAFT = {
  kind: 'bug' as const,
  route: '/tickets',
  appVersion: '',
  platform: '',
  clientLog: '',
  screenshot: null,
};

function kinds(): Record<string, string> {
  return Object.fromEntries(getFeedbackAttention().items.map((item) => [item.text, item.kind]));
}

afterEach(() => {
  resetFeedback();
  setOperatorLevel('L2');
});

/** Признак «ждёт вас» — по правилам support/feedback.attention (#186). */
describe('имитация: что ждёт сотрудника', () => {
  it('автору — его «Исправлено» и вопросы к нему; свой комментарий вопросом не считается', () => {
    const fixed = createFeedback({ ...DRAFT, text: 'Исправленное' });
    const asked = createFeedback({ ...DRAFT, text: 'С вопросом' });
    createFeedback({ ...DRAFT, text: 'Со своим комментарием' });
    const [, , own] = feedbackItems();
    setOperatorLevel('lead');
    changeFeedback({ id: fixed.id, status: 'testing' });
    changeFeedback({ id: asked.id, comment: 'Уточните браузер' });
    // В имитации все действия от одного сотрудника: вопрос задаёт «другой».
    // Хранилище имитации держит полные карточки, с событиями.
    const question = (feedbackItems()[1] as FeedbackCard | undefined)?.events.at(-1);
    if (question !== undefined) {
      question.staff = { id: 'lead1', fullName: 'Руководитель' };
    }
    setOperatorLevel('L2');
    changeFeedback({ id: own?.id ?? '', comment: 'Добавлю: в Chrome' });

    expect(kinds()).toEqual({ Исправленное: 'fixed', 'С вопросом': 'question' });
    expect(getFeedbackAttention().badge).toBe(2);
  });

  it('разбирающему — новые чужие и своё «Исправлено»', () => {
    setOperatorLevel('lead');
    const mine = createFeedback({ ...DRAFT, text: 'Моё' });
    createFeedback({ ...DRAFT, text: 'Моё новое' });
    seedFeedback('Чужое новое');
    changeFeedback({ id: mine.id, status: 'testing' });

    expect(kinds()).toEqual({ Моё: 'fixed', 'Чужое новое': 'new' });
  });
});
