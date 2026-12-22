// Справочник разделов продукта в имитации сервера (#224): читают все, правит администратор.
import type { ProductSection } from '../../../entities/ticket/model';
import { ForbiddenError, ValidationError } from './errors';
import { operatorLevel } from './session';

const INITIAL: readonly ProductSection[] = [
  ['disk', 'Диск'],
  ['cde', 'СОД'],
  ['tasks', 'Задачник'],
  ['messenger', 'Мессенджер'],
  ['company-admin', 'Администрирование компании'],
  ['access', 'Вход и доступ'],
  ['billing', 'Подписка и оплата'],
  ['other', 'Другое'],
].map(([code = '', name = ''], index) => ({
  code,
  name,
  position: (index + 1) * 10,
  active: true,
}));

let sections: ProductSection[] = [...INITIAL];

/** Только для тестов: исходный справочник. */
export function resetSections(): void {
  sections = [...INITIAL];
}

function sorted(): ProductSection[] {
  return [...sections].sort((a, b) => a.position - b.position || a.name.localeCompare(b.name));
}

export function getSections(): ProductSection[] {
  return sorted();
}

/** Раздел по коду для обращения; скрытый — только если он уже стоит у обращения. */
export function sectionFor(code: string, current: string | null): ProductSection {
  const section = sections.find((row) => row.code === code);
  if (section === undefined || (!section.active && section.code !== current)) {
    throw new ValidationError('Такого раздела нет или он скрыт');
  }
  return section;
}

function mustBeAdmin(): void {
  if (operatorLevel() !== 'admin') {
    throw new ForbiddenError('Справочник разделов правит администратор');
  }
}

function uniqueName(name: string, code: string): string {
  const trimmed = name.trim();
  if (trimmed === '') {
    throw new ValidationError('Нужно название');
  }
  if (sections.some((row) => row.name === trimmed && row.code !== code)) {
    throw new ValidationError('Раздел с таким названием уже есть');
  }
  return trimmed;
}

export function createSection(draft: ProductSection): ProductSection {
  mustBeAdmin();
  // Как SlugField сервера: латиница, цифры, дефис и подчёркивание.
  if (!/^[-a-zA-Z0-9_]{1,32}$/.test(draft.code)) {
    throw new ValidationError('Код — латиница, цифры, дефис и подчёркивание, до 32 символов');
  }
  if (sections.some((row) => row.code === draft.code)) {
    throw new ValidationError('Раздел с таким кодом уже есть');
  }
  const made = { ...draft, name: uniqueName(draft.name, draft.code) };
  sections = [...sections, made];
  return made;
}

/** Код не меняется: правятся название, порядок и видимость. */
export function updateSection({
  code,
  ...change
}: Partial<ProductSection> & { code: string }): ProductSection | null {
  mustBeAdmin();
  const current = sections.find((row) => row.code === code);
  if (current === undefined) {
    return null;
  }
  const next = {
    ...current,
    ...change,
    code,
    name: change.name === undefined ? current.name : uniqueName(change.name, code),
  };
  sections = sections.map((row) => (row.code === code ? next : row));
  return next;
}
