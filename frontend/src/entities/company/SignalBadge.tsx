import { NO_DATA_LABEL, SIGNAL_LABELS, type Signal } from './model';
import styles from './SignalBadge.module.scss';

export function SignalBadge({ signal }: { signal: Signal | null }) {
  const tone = signal ?? 'none';
  return (
    <span className={`${styles.badge ?? ''} ${styles[tone] ?? ''}`}>
      {signal ? SIGNAL_LABELS[signal] : NO_DATA_LABEL}
    </span>
  );
}
