import styles from './StatusChip.module.scss';

/** Тон плашки: цвет точки и фона по образцу прототипа консоли (#176). */
export type Tone = 'new' | 'work' | 'wait' | 'done' | 'muted' | 'danger';

/** Плашка статуса: точка и подпись. Цвет — подсказка, смысл несёт текст. */
export function StatusChip({ label, tone }: { label: string; tone: Tone }) {
  return (
    <span className={`${styles.chip ?? ''} ${styles[tone] ?? ''}`}>
      <span className={styles.dot} aria-hidden="true" />
      {label}
    </span>
  );
}
