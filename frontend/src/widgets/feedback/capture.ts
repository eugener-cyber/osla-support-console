/**
 * Что форма «Сообщить о находке» берёт из браузера (#172, ADR-0016): журнал последних
 * переходов и ошибок без данных форм и объектов, шаблон пути, платформу и снимок видимой
 * части экрана. Сервер всё это проверяет и очищает заново.
 */

const MAX_LINES = 40;
const MAX_LINE = 300;
/** Снимок с полями формы должен уложиться в 1 МБ, который пропускает nginx образа. */
export const SCREENSHOT_MAX = 900 * 1024;
const QUALITIES = [0.85, 0.7, 0.55];
const SIDES = [1600, 1200];

const lines: string[] = [];
let installed = false;

/** Российский номер с разделителями: +7/8 и группы 3-3-2-2; то же правило — в support/feedback.py. */
const PHONE = /(?<!\d)(?:\+7|8)[ (-]*\d{3}[ )-]*\d{3}[ -]*\d{2}[ -]*\d{2}(?!\d)/g;

/** Строка журнала без строки запроса, почт, телефонов и номеров от 6 цифр. */
export function scrub(line: string): string {
  return (
    line
      .replace(/\?\S*/g, '?…')
      .replace(/[\w.+-]+@[\w-]+\.[\w.]+/g, '<email>')
      // Телефон до номеров: иначе его хвост станет <num>.
      .replace(PHONE, '<phone>')
      .replace(/\d{6,}/g, '<num>')
      .slice(0, MAX_LINE)
  );
}

function describe(value: unknown): string {
  if (typeof value === 'string') {
    return value;
  }
  if (value instanceof Error) {
    return `${value.name}: ${value.message}`;
  }
  if (typeof value === 'number' || typeof value === 'boolean') {
    return String(value);
  }
  return '[object]';
}

export function logLine(level: 'nav' | 'warn' | 'error', ...parts: unknown[]): void {
  const time = new Date().toISOString().slice(11, 19);
  lines.push(scrub(`${time} ${level} ${parts.map(describe).join(' ')}`.replace(/\s+/g, ' ')));
  if (lines.length > MAX_LINES) {
    lines.shift();
  }
}

export function readLog(): string {
  return lines.join('\n');
}

export function clearLog(): void {
  lines.length = 0;
}

/** Перехват console.warn/error и необработанных ошибок; повторный вызов ничего не делает. */
export function installLog(): void {
  if (installed) {
    return;
  }
  installed = true;
  for (const level of ['warn', 'error'] as const) {
    const original = console[level].bind(console);
    console[level] = (...args: unknown[]) => {
      logLine(level, ...args);
      original(...args);
    };
  }
  window.addEventListener('error', (event) => {
    logLine('error', event.message);
  });
  window.addEventListener('unhandledrejection', (event) => {
    logLine('error', 'unhandled rejection', event.reason);
  });
}

/** Путь без номеров и ключей: /companies/3f2a…/users/… → /companies/:id/users/:id. */
export function routePattern(path: string): string {
  const pattern = path
    .split('/')
    .map((part) => (/^(\d+|[A-Za-z0-9_-]{16,})$/.test(part) ? ':id' : part))
    .join('/')
    .replace(/[^A-Za-z0-9/:_-]/g, '')
    .slice(0, 200);
  return pattern.startsWith('/') ? pattern : `/${pattern}`;
}

export function platform(ua: string, width: number, height: number): string {
  const os = /iPhone|iPad/.test(ua)
    ? 'iOS'
    : /Android/.test(ua)
      ? 'Android'
      : /Mac OS/.test(ua)
        ? 'macOS'
        : /Windows/.test(ua)
          ? 'Windows'
          : /Linux/.test(ua)
            ? 'Linux'
            : 'другая ОС';
  const browser = /Edg\//.test(ua)
    ? 'Edge'
    : /YaBrowser/.test(ua)
      ? 'Яндекс'
      : /Chrome\//.test(ua)
        ? 'Chrome'
        : /Firefox\//.test(ua)
          ? 'Firefox'
          : /Safari\//.test(ua)
            ? 'Safari'
            : 'браузер';
  return `${os} · ${browser} · ${String(width)}×${String(height)}`;
}

/** Снимок видимой части страницы; элементы с data-feedback-ui (сама форма) не попадают. */
export async function captureViewport(): Promise<HTMLCanvasElement | null> {
  try {
    const { default: html2canvas } = await import('html2canvas-pro');
    return await html2canvas(document.body, {
      logging: false,
      backgroundColor: getComputedStyle(document.body).backgroundColor || '#ffffff',
      scale: 1,
      x: window.scrollX,
      y: window.scrollY,
      width: window.innerWidth,
      height: window.innerHeight,
      windowWidth: window.innerWidth,
      windowHeight: window.innerHeight,
      ignoreElements: (element) => element.hasAttribute('data-feedback-ui'),
    });
  } catch {
    return null;
  }
}

function resized(canvas: HTMLCanvasElement, side: number): HTMLCanvasElement {
  const ratio = Math.min(1, side / Math.max(canvas.width, canvas.height));
  if (ratio === 1) {
    return canvas;
  }
  const scaled = document.createElement('canvas');
  scaled.width = Math.round(canvas.width * ratio);
  scaled.height = Math.round(canvas.height * ratio);
  scaled.getContext('2d')?.drawImage(canvas, 0, 0, scaled.width, scaled.height);
  return scaled;
}

/** Длина данных в data:-адресе base64 — без декодирования. */
export function dataUrlBytes(url: string): number {
  const base64 = url.slice(url.indexOf(',') + 1);
  const padding = base64.endsWith('==') ? 2 : base64.endsWith('=') ? 1 : 0;
  return (base64.length * 3) / 4 - padding;
}

/**
 * Снимок как data:-адрес JPEG не больше SCREENSHOT_MAX: сначала понижается качество, потом
 * сторона 1600 → 1200 px. Не уложился — null: форма предложит отправить без снимка.
 * Превью идёт через data:, а не blob: — CSP консоли blob: не пускает.
 */
export function shrink(canvas: HTMLCanvasElement): string | null {
  for (const side of SIDES) {
    const scaled = resized(canvas, side);
    for (const quality of QUALITIES) {
      const url = scaled.toDataURL('image/jpeg', quality);
      if (url.startsWith('data:image/jpeg') && dataUrlBytes(url) <= SCREENSHOT_MAX) {
        return url;
      }
    }
  }
  return null;
}

export function dataUrlToBlob(url: string): Blob {
  const binary = atob(url.slice(url.indexOf(',') + 1));
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) {
    bytes[i] = binary.charCodeAt(i);
  }
  return new Blob([bytes], { type: 'image/jpeg' });
}
