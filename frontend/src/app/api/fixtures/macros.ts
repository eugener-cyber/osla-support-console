// Макросы в имитации сервера: те же правила, что в support/macros.py (#331).
import type {
  Macro,
  MacroAuthor,
  MacroEdit,
  MacroFields,
  MacroOp,
  MacroVersion,
} from '../../../entities/macro/model';
import { ConflictError, ForbiddenError, ValidationError } from './errors';
import { CURRENT_OPERATOR_ID, operatorLevel } from './session';

type Stored = Omit<Macro, 'canEdit'> & { history: (MacroVersion & { shared: boolean })[] };

const ANNA: MacroAuthor = { id: CURRENT_OPERATOR_ID, fullName: 'Анна Смирнова' };
const BORIS: MacroAuthor = { id: 'op2', fullName: 'Борис Орлов' };

function stored(id: string, author: MacroAuthor, fields: MacroFields): Stored {
  const macro: Stored = {
    ...fields,
    id,
    author,
    archived: false,
    version: 0,
    updatedAt: '',
    history: [],
  };
  return next(macro, 'created', author, {}, '2026-12-20T09:00:00Z');
}

function next(
  macro: Stored,
  op: MacroOp,
  changedBy: MacroAuthor,
  change: Partial<MacroFields & { archived: boolean }>,
  changedAt = new Date().toISOString(),
  restoredFrom: number | null = null,
): Stored {
  const after = { ...macro, ...change, version: macro.version + 1, updatedAt: changedAt };
  const { title, category, text, shared, archived, version } = after;
  const snapshot = { title, category, text, shared, archived, version };
  return {
    ...after,
    history: [{ ...snapshot, op, restoredFrom, changedAt, changedBy }, ...macro.history],
  };
}

function seed(): Stored[] {
  return [
    stored('m1', ANNA, {
      title: 'Не получается войти',
      category: 'Вход',
      text: 'Здравствуйте!\n\nНа странице входа нажмите «Забыли пароль» и укажите почту.',
      shared: true,
    }),
    stored('m2', BORIS, {
      title: 'Запрос данных об ошибке',
      category: 'Технические',
      text: 'Пришлите, пожалуйста, снимок экрана и время, когда появилась ошибка.',
      shared: true,
    }),
    stored('m3', ANNA, {
      title: 'Моя подпись',
      category: '',
      text: 'С уважением, поддержка OSLA',
      shared: false,
    }),
    stored('m4', BORIS, {
      title: 'Личный макрос Бориса',
      category: '',
      text: 'Его не видит никто, кроме автора',
      shared: false,
    }),
  ];
}

let macros = seed();

/** Только для тестов: вернуть макросы имитации в исходное состояние. */
export function resetMacros(): void {
  macros = seed();
}

/** Как IsMacroStaff на сервере. */
function onlyMacroStaff(): void {
  if (!['L2', 'L3', 'commercial', 'lead'].includes(operatorLevel())) {
    throw new ForbiddenError('Макросами пользуются сотрудники, которые отвечают на обращения');
  }
}

function onlyLead(): void {
  if (operatorLevel() !== 'lead') {
    throw new ForbiddenError('История макросов доступна руководителю');
  }
}

const mine = (macro: Stored) => macro.author.id === CURRENT_OPERATOR_ID;
const canEdit = (macro: Stored) => mine(macro) || (macro.shared && operatorLevel() === 'lead');

function view(macro: Stored): Macro {
  const { id, title, category, text, shared, archived, version, author, updatedAt } = macro;
  return {
    id,
    title,
    category,
    text,
    shared,
    archived,
    version,
    author,
    updatedAt,
    canEdit: canEdit(macro),
  };
}

function visible(id: string): Stored | undefined {
  return macros.find((macro) => macro.id === id && (macro.shared || mine(macro)));
}

/** Порядок проверок — как на сервере: видимость, право, версия. */
function toChange(id: string, version: number): Stored | undefined {
  const macro = visible(id);
  if (macro === undefined) {
    return undefined;
  }
  if (!canEdit(macro)) {
    throw new ForbiddenError('Общий макрос меняют его автор и руководитель');
  }
  if (macro.version !== version) {
    throw new ConflictError('Макрос уже изменили. Посмотрите новый текст и повторите');
  }
  return macro;
}

function save(macro: Stored): Macro {
  macros = macros.map((row) => (row.id === macro.id ? macro : row));
  return view(macro);
}

function notArchived(macro: Stored): void {
  if (macro.archived) {
    throw new ValidationError('Макрос в архиве: сначала верните его');
  }
}

export function getMacros(): Macro[] {
  onlyMacroStaff();
  return macros
    .filter((macro) => macro.shared || mine(macro))
    .map(view)
    .sort((a, b) => a.title.localeCompare(b.title, 'ru'));
}

export function createMacro(fields: MacroFields): Macro {
  onlyMacroStaff();
  const macro = stored(`m${String(macros.length + 1)}`, ANNA, fields);
  macros = [...macros, macro];
  return view(macro);
}

export function editMacro({ id, version, ...fields }: MacroEdit): Macro | null {
  onlyMacroStaff();
  const macro = toChange(id, version);
  if (macro === undefined) {
    return null;
  }
  notArchived(macro);
  if (macro.shared && !fields.shared) {
    throw new ValidationError('Общий макрос нельзя сделать личным: он пропадёт у коллег');
  }
  const same = (Object.keys(fields) as (keyof MacroFields)[]).every((k) => fields[k] === macro[k]);
  const op = fields.shared && !macro.shared ? 'shared' : 'edited';
  return same ? view(macro) : save(next(macro, op, ANNA, fields));
}

export function archiveMacro(arg: {
  id: string;
  archived: boolean;
  version: number;
}): Macro | null {
  onlyMacroStaff();
  const macro = toChange(arg.id, arg.version);
  if (macro === undefined) {
    return null;
  }
  const op = arg.archived ? 'archived' : 'unarchived';
  return macro.archived === arg.archived
    ? view(macro)
    : save(next(macro, op, ANNA, { archived: arg.archived }));
}

export function getMacroHistory(id: string): MacroVersion[] | null {
  onlyLead();
  const macro = visible(id);
  return macro === undefined ? null : macro.history.filter((row) => row.shared);
}

export function restoreMacro(arg: { id: string; to: number; version: number }): Macro | null {
  onlyLead();
  const macro = toChange(arg.id, arg.version);
  const old = macro?.history.find((row) => row.version === arg.to && row.shared);
  if (macro === undefined || old === undefined) {
    return null;
  }
  notArchived(macro);
  const { title, category, text } = old;
  // Как на сервере: то же содержимое новой версии не создаёт.
  const same = title === macro.title && category === macro.category && text === macro.text;
  return same
    ? view(macro)
    : save(next(macro, 'restored', ANNA, { title, category, text }, undefined, arg.to));
}
