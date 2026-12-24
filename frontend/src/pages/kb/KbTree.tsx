import { useId, type ReactNode } from 'react';
import { Link } from 'react-router';

import type { KbListItem } from '../../entities/kb/model';
import { kbNumber } from '../../entities/kb/model';
import { KB_LEVEL, articlesCount, type KbTreeSection } from '../../entities/kb/tree';
import styles from './KbPage.module.scss';

/** Что раскрыто: разделы (`open`) и подразделы «раздел › подраздел» (`opensub`). */
export interface KbTreeOpen {
  open: string[];
  openSub: string[];
}

interface KbTreeProps {
  sections: KbTreeSection[];
  state: KbTreeOpen;
  onChange: (next: KbTreeOpen) => void;
}

function Articles({ items }: { items: KbListItem[] }) {
  return (
    <ul className={styles.articles}>
      {items.map((item) => (
        <li key={item.id}>
          <Link to={`/kb/${item.id}`}>{item.title}</Link>
          {item.flagged && <span className={styles.flag}>на доработке</span>}
          {kbNumber(item.id) !== undefined && <span className={styles.number}>{item.id}</span>}
        </li>
      ))}
    </ul>
  );
}

interface RowProps {
  id: string;
  title: string;
  count: number;
  open: boolean;
  level: 1 | 2;
  onToggle: () => void;
  children: ReactNode;
}

/** Строка раздела — одна кнопка на всю ширину, шеврон справа (#295, R4). */
function Row({ id, title, count, open, level, onToggle, children }: RowProps) {
  const label = articlesCount(count);
  return (
    <li className={level === 1 ? styles.section : styles.subsection}>
      <button
        type="button"
        className={styles.row}
        aria-expanded={open}
        aria-controls={id}
        aria-label={`${title}, ${label}`}
        onClick={onToggle}
      >
        <span className={styles.rowTitle}>{title}</span>
        <span className={styles.count}>{label}</span>
        <svg
          className={styles.chevron}
          aria-hidden="true"
          viewBox="0 0 16 16"
          width="16"
          height="16"
        >
          <path d="M6 3l5 5-5 5" fill="none" stroke="currentColor" strokeWidth="1.8" />
        </svg>
      </button>
      <div id={id} hidden={!open} className={styles.rowBody}>
        {open && children}
      </div>
    </li>
  );
}

function toggled(list: string[], value: string): string[] {
  return list.includes(value) ? list.filter((item) => item !== value) : [...list, value];
}

/** Раскрыт ли раздел: назван в `open` или его подраздел — в `opensub` (тогда раскрыт и родитель). */
function sectionOpen(state: KbTreeOpen, title: string): boolean {
  return (
    state.open.includes(title) || state.openSub.some((key) => key.startsWith(title + KB_LEVEL))
  );
}

/** Дерево разделов базы знаний (#295): раздел → статьи без подраздела, затем подразделы. */
export function KbTree({ sections, state, onChange }: KbTreeProps) {
  const prefix = useId();

  function toggleSection(title: string) {
    if (sectionOpen(state, title)) {
      // Свёрнутый раздел сворачивает и свои подразделы, иначе они раскрыли бы его снова.
      onChange({
        open: state.open.filter((item) => item !== title),
        openSub: state.openSub.filter((key) => !key.startsWith(title + KB_LEVEL)),
      });
    } else {
      onChange({ open: [...state.open, title], openSub: state.openSub });
    }
  }

  return (
    <>
      <div className={styles.treeActions}>
        <button
          type="button"
          onClick={() => {
            onChange({
              open: sections.map((section) => section.title),
              openSub: sections.flatMap((section) => section.subs.map((sub) => sub.key)),
            });
          }}
        >
          Развернуть все
        </button>
        <button
          type="button"
          onClick={() => {
            onChange({ open: [], openSub: [] });
          }}
        >
          Свернуть все
        </button>
      </div>
      <ul className={styles.tree} aria-label="Разделы">
        {sections.map((section, index) => (
          <Row
            key={section.title}
            id={`${prefix}-${String(index)}`}
            title={section.title}
            count={section.count}
            level={1}
            open={sectionOpen(state, section.title)}
            onToggle={() => {
              toggleSection(section.title);
            }}
          >
            {section.items.length > 0 && <Articles items={section.items} />}
            {section.subs.length > 0 && (
              <ul className={styles.subs}>
                {section.subs.map((sub, subIndex) => (
                  <Row
                    key={sub.key}
                    id={`${prefix}-${String(index)}-${String(subIndex)}`}
                    title={sub.title}
                    count={sub.items.length}
                    level={2}
                    open={state.openSub.includes(sub.key)}
                    onToggle={() => {
                      // Родитель закрепляется в `open`: свёрнутый подраздел не сворачивает раздел.
                      onChange({
                        open: state.open.includes(section.title)
                          ? state.open
                          : [...state.open, section.title],
                        openSub: toggled(state.openSub, sub.key),
                      });
                    }}
                  >
                    <Articles items={sub.items} />
                  </Row>
                ))}
              </ul>
            )}
          </Row>
        ))}
      </ul>
    </>
  );
}
