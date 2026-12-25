import type { SectionKey } from './access';

/** Пиктограммы меню по образцу прототипа консоли (контур 1,8, без заливки). Только JSX: CSP. */
const PATHS: Record<SectionKey | 'feedback', string[]> = {
  tickets: ['M6 3h9l4 4v14H6z', 'M9 11h7M9 15h7'],
  // Проблема продукта: треугольник предупреждения (#226).
  problems: ['M12 3l10 18H2z', 'M12 10v5M12 17.5v.5'],
  // Инцидент SEV: молния (#249).
  incidents: ['M13 2L4 14h7l-1 8 9-12h-7z'],
  portfolio: [
    'M3 9a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z',
    'M8 7V5a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2',
  ],
  applications: ['M5 4h14v16H5z', 'M9 4v3h6V4', 'M9 12h6M9 16h4'],
  dashboard: ['M5 20V11M10 20V5M15 20v-7M20 20V9'],
  admin: [
    'M12 9a3 3 0 1 0 0 6a3 3 0 1 0 0-6',
    'M12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9l2.1 2.1M17 17l2.1 2.1M4.9 19.1L7 17M17 7l2.1-2.1',
  ],
  feedback: ['M4 5h16v11H9l-5 4z', 'M12 8v3M12 13.5v.5'],
  // Воронка продаж (#193).
  sales: ['M3 4h18l-7 8v6l-4 2v-8z'],
  // Два листа и строки: заготовленный текст.
  macros: ['M8 4h12v13H8z', 'M8 8H4v12h12v-3', 'M11 8h6M11 12h6'],
  kb: ['M4 5a2 2 0 0 1 2-2h5v16H6a2 2 0 0 0-2 2z', 'M20 5a2 2 0 0 0-2-2h-5v16h5a2 2 0 0 1 2 2z'],
};

export function SectionIcon({ name }: { name: SectionKey | 'feedback' }) {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
      {PATHS[name].map((d) => (
        <path key={d} d={d} />
      ))}
    </svg>
  );
}

export function SunIcon() {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
      <path d="M12 8a4 4 0 1 0 0 8a4 4 0 1 0 0-8" />
      <path d="M12 2v2M12 20v2M2 12h2M20 12h2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" />
    </svg>
  );
}

export function MoonIcon() {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
      <path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z" />
    </svg>
  );
}

export function ExitIcon() {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
      <path d="M14 4h5v16h-5M10 8l-4 4 4 4M6 12h10" />
    </svg>
  );
}
