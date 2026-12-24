import { Fragment, useState, type ReactNode } from 'react';

import styles from './ArticleBody.module.scss';

/**
 * Тело статьи из узкого Markdown (ADR-0017): `#`/`##`, цитата `>`, `**жирный**`, списки `-` и
 * `1.` с одним уровнем вложенности (#281), экранирование `\*`, абзацы, перенос строки двумя
 * пробелами, снимок `![подпись](img/<имя>)` отдельной строкой (#263). Только элементы React из строк: без HTML, без стилей из текста; адрес снимка строится
 * из имени, совпавшего с шаблоном, а не берётся из текста. Неизвестное показывается как текст.
 */
/** Вложенный список пункта (#281): один уровень, тип — по маркеру первой строки. */
export interface SubList {
  kind: 'ul' | 'ol';
  items: string[];
  start: number;
}

export interface ListItem {
  text: string;
  children?: SubList;
}

type Block =
  | { kind: 'h1' | 'h2' | 'p' | 'quote'; lines: string[] }
  | { kind: 'ul'; items: ListItem[] }
  | { kind: 'ol'; items: ListItem[]; start: number }
  | { kind: 'image'; name: string; caption: string };

type ImageBlock = Extract<Block, { kind: 'image' }>;
/** Текст шага: абзац, цитата или список (заголовки к снимкам не привязываются — см. groupBlocks). */
type TextBlock = Exclude<Block, ImageBlock>;

/** Элемент раскладки: отдельный блок или шаг — текстовый блок со снимками, идущими сразу за ним. */
export type Item =
  { kind: 'block'; block: Block } | { kind: 'step'; text: TextBlock; images: ImageBlock[] };

const ORDERED = /^\d+\.\s+/;
const ORDERED_START = /^(\d{1,4})\.\s/;
/** Пункт вложенного списка: отступ от 2 пробелов (табуляция — не отступ) и маркер `- ` или `N. `. */
const NESTED = /^ {2,}(?:(- )|(\d+)\.\s+)(.*)$/;
/** Тот же шаблон, что `support/kb_images.py:IMAGE_LINE`; сверяется со всей строкой. Флаг `u`:
 * длина подписи — в символах, как на сервере, а не в единицах UTF-16. */
export const IMAGE_LINE =
  /^!\[([^\]\n]{0,300})\]\(img\/([a-z0-9][a-z0-9_-]{0,79}\.(?:png|jpe?g))\)$/u;

function blockOf(line: string): Exclude<Block['kind'], 'image'> {
  if (line.startsWith('# ')) return 'h1';
  if (line.startsWith('## ')) return 'h2';
  if (line.startsWith('>')) return 'quote';
  if (line.startsWith('- ')) return 'ul';
  if (ORDERED.test(line)) return 'ol';
  return 'p';
}

function content(kind: Exclude<Block['kind'], 'image'>, line: string): string {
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
  for (const raw of text.replace(/\r\n/g, '\n').split('\n')) {
    if (raw.trim() === '') {
      blocks.push({ kind: 'p', lines: [] });
      continue;
    }
    const image = IMAGE_LINE.exec(raw);
    if (image) {
      // Снимок — отдельный блок: разрывает абзац, цитату и список.
      blocks.push({ kind: 'image', name: image[2] ?? '', caption: image[1] ?? '' });
      continue;
    }
    const last = blocks.at(-1);
    const nested = NESTED.exec(raw);
    const parent = last?.kind === 'ul' || last?.kind === 'ol' ? last.items.at(-1) : undefined;
    if (nested && parent) {
      // Вложенный пункт — только под пунктом списка; без него строка остаётся абзацем.
      const text = nested[3] ?? '';
      if (parent.children) {
        parent.children.items.push(text);
      } else {
        parent.children = nested[1]
          ? { kind: 'ul', items: [text], start: 1 }
          : { kind: 'ol', items: [text], start: Number(nested[2] ?? 1) };
      }
      continue;
    }
    const kind = blockOf(raw);
    const value = content(kind, raw);
    if (kind === 'ul') {
      if (last?.kind === 'ul') {
        last.items.push({ text: value });
      } else {
        blocks.push({ kind, items: [{ text: value }] });
      }
    } else if (kind === 'ol') {
      if (last?.kind === 'ol') {
        last.items.push({ text: value });
      } else {
        // Список после снимка продолжает счёт шагов: номер — из его первого пункта.
        blocks.push({
          kind,
          items: [{ text: value }],
          start: Number(ORDERED_START.exec(raw)?.[1] ?? 1),
        });
      }
    } else if ((kind === 'p' || kind === 'quote') && last?.kind === kind && last.lines.length > 0) {
      last.lines.push(value);
    } else {
      blocks.push({ kind, lines: [value] });
    }
  }
  return blocks.filter((block) => !('lines' in block) || block.lines.length > 0);
}

/**
 * Снимки сразу после абзаца, цитаты или списка привязываются к нему (#268): на широкой статье
 * они стоят справа от этого текста; от трёх снимков второй и следующие — уменьшенными по два
 * в ряд (#283, атрибут `data-many`). Снимок после списка из нескольких пунктов — справа от всего
 * списка. Снимок в начале, после заголовка или после снимка без текста остаётся отдельным.
 */
export function groupBlocks(blocks: Block[]): Item[] {
  const items: Item[] = [];
  for (const block of blocks) {
    const last = items.at(-1);
    if (block.kind === 'image') {
      if (last?.kind === 'step') {
        last.images.push(block);
        continue;
      }
      if (
        last?.kind === 'block' &&
        last.block.kind !== 'h1' &&
        last.block.kind !== 'h2' &&
        last.block.kind !== 'image'
      ) {
        items[items.length - 1] = { kind: 'step', text: last.block, images: [block] };
        continue;
      }
    }
    items.push({ kind: 'block', block });
  }
  return items;
}

/** Место экранированной звёздочки на время разбора `**`: символ из области частного пользования. */
const ESCAPED_STAR = '\uE000';

/**
 * `**жирный**`; незакрытые звёздочки остаются текстом. `\*` — буквальная звёздочка (#281): она не
 * открывает и не закрывает жирный. Другие обратные косые остаются как есть.
 */
export function inline(text: string): ReactNode[] {
  const unescape = (part: string) => part.replaceAll(ESCAPED_STAR, '*');
  const parts = text.replaceAll('\\*', ESCAPED_STAR).split('**');
  if (parts.length % 2 === 0) {
    // Нечётное число «**»: последнюю пару закрыть нечем — хвост остаётся как есть.
    const tail = parts.splice(-2).join('**');
    parts.push(tail);
  }
  return parts.map((part, index) =>
    index % 2 === 1 ? (
      <strong key={index}>{unescape(part)}</strong>
    ) : (
      <Fragment key={index}>{unescape(part)}</Fragment>
    ),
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

function ArticleImage({ name, caption }: { name: string; caption: string }) {
  const [failed, setFailed] = useState(false);
  const url = `/api/v1/kb/images/${name}`;
  return (
    <figure className={styles.figure}>
      {failed ? (
        <p className={styles.missing}>Снимок недоступен</p>
      ) : (
        <a href={url} target="_blank" rel="noopener noreferrer">
          <img
            className={styles.image}
            src={url}
            alt={caption || 'Снимок экрана'}
            loading="lazy"
            onError={() => {
              setFailed(true);
            }}
          />
        </a>
      )}
      {caption && <figcaption>{caption}</figcaption>}
    </figure>
  );
}

function subList(list: SubList): ReactNode {
  const items = list.items.map((item, at) => <li key={at}>{inline(item)}</li>);
  return list.kind === 'ul' ? (
    <ul>{items}</ul>
  ) : (
    <ol start={list.start === 1 ? undefined : list.start}>{items}</ol>
  );
}

function listItem(item: ListItem, at: number): ReactNode {
  return (
    <li key={at}>
      {inline(item.text)}
      {item.children && subList(item.children)}
    </li>
  );
}

function renderBlock(block: Block, index: number): ReactNode {
  switch (block.kind) {
    case 'h1':
    case 'h2':
      return <h2 key={index}>{lines(block.lines)}</h2>;
    case 'quote':
      return <blockquote key={index}>{lines(block.lines)}</blockquote>;
    case 'image':
      // Ключ с именем: при переходе к другой статье снимок на том же месте начинает с чистого листа.
      return (
        <ArticleImage
          key={`${String(index)}:${block.name}`}
          name={block.name}
          caption={block.caption}
        />
      );
    case 'ul':
      return <ul key={index}>{block.items.map(listItem)}</ul>;
    case 'ol':
      return (
        <ol key={index} start={block.start === 1 ? undefined : block.start}>
          {block.items.map(listItem)}
        </ol>
      );
    default:
      return <p key={index}>{lines(block.lines)}</p>;
  }
}

export function ArticleBody({ text, skipTitle }: { text: string; skipTitle?: string }) {
  const blocks = parseBlocks(text).filter(
    // Заголовок статьи уже в шапке страницы — его копию в начале тела не повторяем.
    (block, index) =>
      !(index === 0 && block.kind === 'h1' && block.lines.join(' ').trim() === skipTitle),
  );
  return (
    // container-type: inline-size берёт ширину у родителя: родители статьи должны оставаться
    // блочными, иначе статья схлопнется до нуля (ревью плана #268, п. 8).
    <div className={styles.body}>
      {groupBlocks(blocks).map((item, index) =>
        item.kind === 'block' ? (
          renderBlock(item.block, index)
        ) : (
          <div key={index} className={styles.step}>
            <div className={styles.stepText}>{renderBlock(item.text, 0)}</div>
            <div className={styles.stepImages} data-many={item.images.length >= 3 || undefined}>
              {item.images.map((image, at) => renderBlock(image, at))}
            </div>
          </div>
        ),
      )}
    </div>
  );
}
