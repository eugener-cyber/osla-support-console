import {
  cancelIncident,
  createIncident,
  getActiveIncidents,
  getIncident,
  getIncidents,
  postIncidentUpdate,
  resolveIncident,
  setTicketIncident,
  updateIncident,
} from './incidents';
import { createProblem, setTicketProblem } from './problems';
import { setOperatorLevel } from './session';
import { TICKETS } from './tickets';

const draft = (title = 'Не открываются файлы Диска') => ({
  severity: 2 as const,
  title,
  notice: 'Файлы Диска временно не открываются. Мы уже исправляем.',
  description: '',
  template: 'Мы знаем о сбое и исправляем его.',
  section: 'disk',
  problem: null,
});

afterEach(() => {
  setOperatorLevel('L2');
});

describe('имитация инцидентов повторяет правила сервера (#249)', () => {
  it('объявляют и правят руководитель и L3, оператор только читает', () => {
    expect(() => createIncident(draft())).toThrow('руководитель и инженер L3');
    setOperatorLevel('admin');
    expect(() => getIncidents({})).toThrow('Нет доступа');
    setOperatorLevel('L3');
    const incident = createIncident(draft());
    expect(incident).toMatchObject({ status: 'investigating', section: { code: 'disk' } });
    expect(() => createIncident({ ...draft(), notice: ' ' })).toThrow('плашки');
    expect(() => createIncident({ ...draft(), notice: 'x'.repeat(501) })).toThrow('500');
    expect(() => createIncident({ ...draft(), title: '' })).toThrow('заголовок');
    expect(() => createIncident({ ...draft(), problem: 'missing' })).toThrow('проблемы нет');
    expect(() => updateIncident({ id: incident.id, status: 'investigating' })).not.toThrow();
    expect(() => updateIncident({ id: incident.id, status: 'monitoring', title: '' })).toThrow(
      'заголовок',
    );
    expect(getIncident(incident.id)?.status).toBe('investigating');
    updateIncident({ id: incident.id, status: 'identified', severity: 1, section: null });
    expect(() => updateIncident({ id: incident.id, status: 'investigating' })).toThrow(
      'Нельзя перевести',
    );
    expect(updateIncident({ id: 'missing', title: 'x' })).toBeNull();
    setOperatorLevel('L2');
    expect(() => updateIncident({ id: incident.id, severity: 3 })).toThrow('L3');
    expect(getIncident(incident.id)).toMatchObject({ severity: 1, section: null });
    expect(getIncident('missing')).toBeNull();
  });

  it('привязка, исключение проблемы и свежий шаблон в обращении', () => {
    setOperatorLevel('lead');
    const incident = createIncident(draft());
    const problem = createProblem({ title: 'Дефект', description: '', section: null, devTask: '' });
    const linked = setTicketIncident({ id: 't1', incident: incident.id });
    expect(linked).toMatchObject({ status: 'waiting_staff', incident: { number: 1 } });
    expect(linked?.history.map((e) => [e.kind, e.after])).toEqual([
      ['incident', 'INC-1'],
      ['status', 'waiting_staff'],
    ]);
    expect(setTicketIncident({ id: 't1', incident: incident.id })?.history).toHaveLength(2);
    expect(() => setTicketProblem({ id: 't1', problem: problem.id })).toThrow('инциденту');
    setTicketProblem({ id: 't3', problem: problem.id });
    expect(() => setTicketIncident({ id: 't3', incident: incident.id })).toThrow('проблеме');
    const other = createIncident(draft('Второй'));
    expect(() => setTicketIncident({ id: 't1', incident: other.id })).toThrow('другому');
    expect(setTicketIncident({ id: 't1', incident: 'missing' })).toBeNull();
    expect(setTicketIncident({ id: 'missing', incident: null })).toBeNull();
    updateIncident({ id: incident.id, template: 'Новый шаблон' });
    expect(TICKETS.find((t) => t.id === 't1')?.incident?.template).toBe('Новый шаблон');
    expect(getIncident(incident.id)?.tickets.map((t) => t.id)).toEqual(['t1']);
    const unlinked = setTicketIncident({ id: 't1', incident: null });
    expect(unlinked).toMatchObject({ status: 'in_progress', incident: null });
    expect(setTicketIncident({ id: 't1', incident: null })?.history).toHaveLength(4);
  });

  it('ход работ, итог и отмена', () => {
    setOperatorLevel('lead');
    const incident = createIncident(draft());
    setTicketIncident({ id: 't1', incident: incident.id });
    const update = postIncidentUpdate({ id: incident.id, message: 'Нашли причину.' });
    expect(update?.updates.map((u) => [u.kind, u.sent])).toEqual([['update', 1]]);
    expect(TICKETS.find((t) => t.id === 't1')?.status).toBe('waiting_staff');
    expect(() => postIncidentUpdate({ id: incident.id, message: ' ' })).toThrow('текст');
    expect(() => resolveIncident({ id: incident.id, message: 'x', verified: true })).toThrow(
      'проверки восстановления',
    );
    updateIncident({ id: incident.id, status: 'monitoring' });
    expect(() => resolveIncident({ id: incident.id, message: 'x', verified: false })).toThrow(
      'проверив',
    );
    expect(() => cancelIncident({ id: incident.id, reason: 'x' })).toThrow('отвяжите');
    const done = resolveIncident({ id: incident.id, message: 'Исправили.', verified: true });
    expect(done).toMatchObject({ status: 'resolved' });
    expect(TICKETS.find((t) => t.id === 't1')).toMatchObject({
      status: 'resolved',
      closeReason: 'Исправлено',
    });
    expect(() => postIncidentUpdate({ id: incident.id, message: 'Ещё' })).toThrow('завершён');
    expect(() => updateIncident({ id: incident.id, title: 'x' })).toThrow('завершён');
    expect(() => setTicketIncident({ id: 't2', incident: incident.id })).toThrow('завершён');
    expect(postIncidentUpdate({ id: 'missing', message: 'x' })).toBeNull();

    const wrong = createIncident(draft('Ложный'));
    expect(() => cancelIncident({ id: wrong.id, reason: ' ' })).toThrow('причина');
    expect(cancelIncident({ id: wrong.id, reason: 'Ложная тревога' })?.status).toBe('cancelled');
    expect(() => cancelIncident({ id: wrong.id, reason: 'x' })).toThrow('уже завершён');
    expect(cancelIncident({ id: 'missing', reason: 'x' })).toBeNull();
    expect(() => setTicketIncident({ id: 't3', incident: incident.id })).toThrow();
  });

  it('баннер и список: активные, сначала серьёзнее', () => {
    setOperatorLevel('lead');
    const low = createIncident({ ...draft('Медленно'), severity: 3 });
    const high = createIncident({ ...draft('Недоступен вход'), severity: 1 });
    const gone = createIncident(draft('Ложный'));
    cancelIncident({ id: gone.id, reason: 'Ошибка' });
    expect(getActiveIncidents().map((row) => row.id)).toEqual([high.id, low.id]);
    expect(getIncidents({ active: true }).map((row) => row.id)).toEqual([high.id, low.id]);
    expect(getIncidents({ status: 'cancelled' }).map((row) => row.id)).toEqual([gone.id]);
    expect(getIncidents({})).toHaveLength(3);
  });
});
