import { Fragment, type ReactNode } from 'react';

/**
 * Тело статьи из узкого Markdown (ADR-0017): `#`/`##`, цитата `>`, `**жирный**`, списки `-` и
 * `1.`, абзацы, перенос строки двумя пробелами. Только элементы React из строк: без HTML, без
 * адресов и стилей из текста. Неизвестное показывается как текст.
 */
type Block =
  { kind: 'h1' | 'h2' | 'p' | 'quote'; lines: string[] } | { kind: 'ul' | 'ol'; items: string[] };

const ORDERED = /^\d+\.\s+/;

function blockOf(line: string): Block['kind'] {
  if (line.startsWith('# ')) return 'h1';
  if (line.startsWith('## ')) return 'h2';
  if (line.startsWith('>')) return 'quote';
  if (line.startsWith('- ')) return 'ul';
  if (ORDERED.test(line)) return 'ol';
  return 'p';
}

function content(kind: Block['kind'], line: string): string {
  switch (kind) {
    case 'h1':
      return line.slice(2);
    case 'h2':
      return line.slice(3);
    case 'quote':
      return line.replace(/^>\s?/, '');
    case 'ul':
      return line.slice(2);
    case 'ol':
      return line.replace(ORDERED, '');
    default:
      return line;
  }
}

export function parseBlocks(text: string): Block[] {
  const blocks: Block[] = [];
  for (const raw of text.split('\n')) {
    if (raw.trim() === '') {
      blocks.push({ kind: 'p', lines: [] });
      continue;
    }
    const kind = blockOf(raw);
    const value = content(kind, raw);
    const last = blocks.at(-1);
    if (kind === 'ul' || kind === 'ol') {
      if (last?.kind === kind) {
        last.items.push(value);
      } else {
        blocks.push({ kind, items: [value] });
      }
    } else if ((kind === 'p' || kind === 'quote') && last?.kind === kind && last.lines.length > 0) {
      last.lines.push(value);
    } else {
      blocks.push({ kind, lines: [value] });
    }
  }
  return blocks.filter((block) => !('lines' in block) || block.lines.length > 0);
}

/** `**жирный**`; незакрытые звёздочки остаются текстом. */
export function inline(text: string): ReactNode[] {
  const parts = text.split('**');
  if (parts.length % 2 === 0) {
    // Нечётное число «**»: последнюю пару закрыть нечем — хвост остаётся как есть.
    const tail = parts.splice(-2).join('**');
    parts.push(tail);
  }
  return parts.map((part, index) =>
    index % 2 === 1 ? <strong key={index}>{part}</strong> : <Fragment key={index}>{part}</Fragment>,
  );
}

/** Строки блока: «два пробела в конце» — перенос, иначе пробел, как в Markdown. */
function lines(values: string[]): ReactNode[] {
  return values.map((line, index) => (
    <Fragment key={index}>
      {inline(line.trimEnd())}
      {index < values.length - 1 && (line.endsWith('  ') ? <br /> : ' ')}
    </Fragment>
  ));
}

export function ArticleBody({ text, skipTitle }: { text: string; skipTitle?: string }) {
  const blocks = parseBlocks(text).filter(
    // Заголовок статьи уже в шапке страницы — его копию в начале тела не повторяем.
    (block, index) =>
      !(index === 0 && block.kind === 'h1' && block.lines.join(' ').trim() === skipTitle),
  );
  return (
    <>
      {blocks.map((block, index) => {
        switch (block.kind) {
          case 'h1':
          case 'h2':
            return <h2 key={index}>{lines(block.lines)}</h2>;
          case 'quote':
            return <blockquote key={index}>{lines(block.lines)}</blockquote>;
          case 'ul':
          case 'ol': {
            const List = block.kind;
            return (
              <List key={index}>
                {block.items.map((item, at) => (
                  <li key={at}>{inline(item)}</li>
                ))}
              </List>
            );
          }
          default:
            return <p key={index}>{lines(block.lines)}</p>;
        }
      })}
    </>
  );
}
