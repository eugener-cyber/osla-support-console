import { Link } from 'react-router';

import type { KbListItem } from '../../entities/kb/model';
import { kbNumber } from '../../entities/kb/model';
import { articlesCount, kbSectionUrl, type KbTreeSection } from '../../entities/kb/tree';
import styles from './KbPage.module.scss';
import { KbSectionIcon } from './sectionIcons';

/** Карточки разделов на входе в базу знаний (#360, #364): пиктограмма, название и число статей — одна ссылка. */
export function KbBlocks({ sections }: { sections: KbTreeSection[] }) {
  return (
    <ul className={styles.blocks} aria-label="Разделы">
      {sections.map((section) => (
        <li key={section.title}>
          <Link
            to={kbSectionUrl(section.title)}
            className={styles.block}
            aria-label={`${section.title}, ${articlesCount(section.count)}`}
          >
            <span className={styles.blockIcon}>
              <KbSectionIcon title={section.title} />
            </span>
            <span className={styles.blockTitle}>{section.title}</span>
            <span className={styles.blockCount}>{articlesCount(section.count)}</span>
          </Link>
        </li>
      ))}
    </ul>
  );
}

function Articles({ items, label }: { items: KbListItem[]; label: string }) {
  return (
    <ul className={styles.articles} aria-label={label}>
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

/** Статьи раздела (#360): сначала без подраздела, затем подразделы. Всё видно сразу. */
export function KbSectionList({ section }: { section: KbTreeSection }) {
  return (
    <div className={styles.sectionList}>
      {section.items.length > 0 && <Articles items={section.items} label={section.title} />}
      {section.subs.map((sub) => (
        <section key={sub.key}>
          <h2>{sub.title}</h2>
          <Articles items={sub.items} label={sub.title} />
        </section>
      ))}
    </div>
  );
}
