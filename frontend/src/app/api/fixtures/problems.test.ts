import {
  createProblem,
  getProblem,
  getProblems,
  notifyProblem,
  setTicketProblem,
  updateProblem,
} from './problems';
import { updateTicket } from './backend';
import { setOperatorLevel } from './session';
import { resetTickets, TICKETS } from './tickets';

const draft = (title = 'Не загружаются файлы больше 2 ГБ', section: string | null = 'disk') => ({
  title,
  description: '',
  section,
  devTask: '',
});

afterEach(() => {
  resetTickets();
  setOperatorLevel('L2');
});

describe('имитация проблем повторяет правила сервера (#226)', () => {
  it('права, переходы и правка', () => {
    setOperatorLevel('admin');
    expect(() => createProblem(draft())).toThrow('аккаунт-менеджерам');
    setOperatorLevel('L2');
    const problem = createProblem(draft());
    expect(() => createProblem(draft(' '))).toThrow('Нужен заголовок');
    expect(() => updateProblem({ id: problem.id, status: 'fixed' })).toThrow('руководитель');
    expect(() => notifyProblem({ id: problem.id, text: 'x' })).toThrow('руководитель');
    expect(updateProblem({ id: 'missing', title: 'x' })).toBeNull();
    expect(notifyProblem({ id: 'missing', text: 'x' })).toBeNull();
    setOperatorLevel('lead');
    expect(() => notifyProblem({ id: problem.id, text: 'x' })).toThrow('исправлена');
    expect(() => updateProblem({ id: problem.id, status: 'fixed', title: '' })).toThrow(
      'Нужен заголовок',
    );
    expect(getProblem(problem.id)?.status).toBe('open');
    const fixed = updateProblem({
      id: problem.id,
      status: 'fixed',
      devTask: 'DISK-1',
      description: 'd',
      section: null,
    });
    expect(fixed).toMatchObject({ status: 'fixed', devTask: 'DISK-1', section: null });
    expect(() => notifyProblem({ id: problem.id, text: ' ' })).toThrow('Нужен текст');
    expect(() => updateProblem({ id: problem.id, status: 'open' })).toThrow('Нельзя перевести');
    updateProblem({ id: problem.id, status: 'closed' });
    expect(() => updateProblem({ id: problem.id, title: 'x' })).toThrow('закрыта');
    expect(getProblem('missing')).toBeNull();
  });

  it('текст правят автор и руководитель', () => {
    const problem = createProblem(draft());
    setOperatorLevel('L3');
    expect(() => updateProblem({ id: problem.id, title: 'Чужая' })).toThrow('автор и руководитель');
    const own = createProblem(draft('Своя'));
    expect(own.authorName).toBe('Инженер Пётр');
    expect(updateProblem({ id: own.id, title: 'Своя, правка' })?.title).toBe('Своя, правка');
  });

  it('список: отборы и числа затронутых; карточка: чужие — только числами', () => {
    const first = createProblem(draft());
    createProblem(draft('Падает поиск', null));
    setTicketProblem({ id: 't1', problem: first.id });
    setTicketProblem({ id: 't3', problem: first.id });
    const tx = TICKETS.find((row) => row.id === 'tx');
    if (tx) {
      tx.problem = { id: first.id, number: first.number, title: first.title };
    }
    expect(getProblems({}).map((row) => row.title)).toEqual([
      'Падает поиск',
      'Не загружаются файлы больше 2 ГБ',
    ]);
    expect(getProblems({ section: 'none' }).map((row) => row.number)).toEqual([2]);
    expect(getProblems({ section: 'disk' }).map((row) => row.number)).toEqual([1]);
    expect(getProblems({ status: 'fixed' })).toEqual([]);
    expect(getProblems({ section: 'disk' })[0]).toMatchObject({ ticketCount: 3, companyCount: 3 });
    expect(getProblem(first.id)).toMatchObject({ hiddenTickets: 1, hiddenCompanies: 1 });
    expect(getProblem(first.id)?.tickets.map((row) => row.id)).toEqual(['t1', 't3']);
  });

  it('ответ всем затронутым: открытые — в «Решено», повтор — 0', () => {
    setOperatorLevel('lead');
    const problem = createProblem(draft());
    setTicketProblem({ id: 't1', problem: problem.id });
    updateProblem({ id: problem.id, status: 'fixed' });
    expect(notifyProblem({ id: problem.id, text: 'Исправили' })).toEqual({
      notified: 1,
      skipped: 0,
    });
    const ticket = TICKETS.find((row) => row.id === 't1');
    expect(ticket).toMatchObject({ status: 'resolved', closeReason: 'Исправлено' });
    expect(ticket?.messages.at(-1)).toMatchObject({ from: 'operator', text: 'Исправили' });
    expect(notifyProblem({ id: problem.id, text: 'Ещё раз' })).toEqual({ notified: 0, skipped: 0 });
  });

  it('привязка обращения', () => {
    const first = createProblem(draft('Первая'));
    const second = createProblem(draft('Вторая'));
    expect(setTicketProblem({ id: 'tx', problem: first.id })).toBeNull();
    expect(setTicketProblem({ id: 't1', problem: 'missing' })).toBeNull();
    expect(setTicketProblem({ id: 't1', problem: null })?.history).toEqual([]);
    expect(() => setTicketProblem({ id: 't2', problem: first.id })).toThrow('Решённое');
    const linked = setTicketProblem({ id: 't1', problem: first.id });
    expect(linked?.history.map((e) => [e.kind, e.after, e.note])).toEqual([
      ['problem', 'P-1', ''],
      ['status', 'waiting_staff', 'Проблема P-1'],
    ]);
    expect(setTicketProblem({ id: 't1', problem: first.id })?.history).toHaveLength(2);
    expect(() => setTicketProblem({ id: 't1', problem: second.id })).toThrow('сначала отвяжите');
    const unlinked = setTicketProblem({ id: 't1', problem: null });
    expect(unlinked).toMatchObject({ status: 'in_progress', problem: null });
    setOperatorLevel('lead');
    updateProblem({ id: second.id, status: 'closed' });
    expect(() => setTicketProblem({ id: 't3', problem: second.id })).toThrow('закрыта');
    // Уже ждёт специалиста: события статуса нет, номер — в событии проблемы.
    updateTicket({ id: 't4', status: 'waiting_staff', waitingNote: 'L3' });
    const kinds = setTicketProblem({ id: 't4', problem: first.id })?.history.map((e) => e.kind);
    expect(kinds).toEqual(['status', 'problem']);
    setOperatorLevel('admin');
    expect(() => setTicketProblem({ id: 't1', problem: null })).toThrow('аккаунт-менеджерам');
  });

  it('из «Ждём специалиста» — только в работу, «Решено» или «Закрыто» (замечание к #231)', () => {
    updateTicket({ id: 't4', status: 'waiting_staff', waitingNote: 'L3' });
    expect(() => updateTicket({ id: 't4', status: 'waiting_user' })).toThrow('Нельзя перевести');
    expect(() => updateTicket({ id: 't4', status: 'new' })).toThrow('Нельзя перевести');
    expect(() =>
      updateTicket({ id: 't4', status: 'waiting_staff', waitingNote: 'Другой' }),
    ).toThrow('Нельзя перевести');
    expect(updateTicket({ id: 't4', status: 'in_progress' })?.status).toBe('in_progress');
  });
});
