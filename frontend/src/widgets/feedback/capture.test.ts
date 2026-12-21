import {
  clearLog,
  dataUrlBytes,
  dataUrlToBlob,
  installLog,
  logLine,
  platform,
  readLog,
  routePattern,
  SCREENSHOT_MAX,
  scrub,
  shrink,
} from './capture';

afterEach(() => {
  clearLog();
  vi.restoreAllMocks();
});

describe('журнал браузера', () => {
  it('вырезает строку запроса, почты и длинные номера', () => {
    expect(scrub('GET /tickets?id=secret anna@example.test 1234567 ok 12345')).toBe(
      'GET /tickets?… <email> <num> ok 12345',
    );
  });

  // Тот же список — в src/tests/integration/test_feedback.py (PHONE_CASES).
  it.each([
    ['звонить +7 999 123-45-67', 'звонить <phone>'],
    ['тел. 8 (999) 123-45-67.', 'тел. <phone>.'],
    ['+7(999)1234567', '<phone>'],
    ['+7 999 1234567', '<phone>'],
    ['2026-12-21 13:12:21', '2026-12-21 13:12:21'],
    ['v1.2.3', 'v1.2.3'],
    ['id 8 123', 'id 8 123'],
    ['18 999 123-45-67', '18 999 123-45-67'],
  ])('телефон с разделителями: %s', (line, expected) => {
    expect(scrub(line)).toBe(expected);
  });

  it('строка не длиннее 300 символов', () => {
    expect(scrub('x'.repeat(500))).toHaveLength(300);
  });

  it('хранит последние 40 строк и не пишет объекты', () => {
    for (let i = 0; i < 45; i += 1) {
      logLine('nav', `/p${String(i)}`);
    }
    logLine('error', { secret: 'x' }, new Error('boom'), 1, true);
    const lines = readLog().split('\n');
    expect(lines).toHaveLength(40);
    expect(lines[0]).toContain('/p6');
    expect(lines[39]).toMatch(/error \[object\] Error: boom 1 true$/);
  });

  it('перехватывает console.error и необработанные ошибки', () => {
    vi.spyOn(console, 'error').mockImplementation(() => undefined);
    installLog();
    installLog();
    console.error('сломалось', 'anna@example.test');
    window.dispatchEvent(new ErrorEvent('error', { message: 'Uncaught boom' }));
    const rejection = new Event('unhandledrejection') as Event & { reason?: unknown };
    rejection.reason = new Error('promise');
    window.dispatchEvent(rejection);
    expect(readLog()).toMatch(/error сломалось <email>/);
    expect(readLog()).toMatch(/error Uncaught boom/);
    expect(readLog()).toMatch(/unhandled rejection Error: promise/);
  });
});

describe('путь и платформа', () => {
  it('номера и ключи заменяются на :id, лишние знаки убираются', () => {
    expect(routePattern('/companies/3f2a9c1e-77aa-4b1e-9d2c-1a2b3c4d5e6f/users/42')).toBe(
      '/companies/:id/users/:id',
    );
    expect(routePattern('/tickets')).toBe('/tickets');
    expect(routePattern('/a b?c')).toBe('/abc');
    expect(routePattern('/' + 'ab/'.repeat(100))).toHaveLength(200);
  });

  it.each([
    [
      'Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit Version/17 Safari/605',
      'macOS · Safari',
    ],
    ['Mozilla/5.0 (Windows NT 10.0) Chrome/130 Safari/537 Edg/130', 'Windows · Edge'],
    ['Mozilla/5.0 (X11; Linux x86_64) Chrome/130 YaBrowser/24 Safari/537', 'Linux · Яндекс'],
    ['Mozilla/5.0 (X11; Linux x86_64) Chrome/130 Safari/537', 'Linux · Chrome'],
    ['Mozilla/5.0 (Android 14) Firefox/130', 'Android · Firefox'],
    ['Mozilla/5.0 (iPhone) Safari/605', 'iOS · Safari'],
    ['curl/8', 'другая ОС · браузер'],
  ])('%s', (ua, expected) => {
    expect(platform(ua, 1280, 800)).toBe(`${expected} · 1280×800`);
  });
});

function canvas(sizes: number[], width = 2000, height = 1000): HTMLCanvasElement {
  const calls = [...sizes];
  const fake = {
    width,
    height,
    getContext: () => ({ drawImage: vi.fn() }),
    toDataURL: vi.fn(() => {
      const bytes = calls.shift() ?? 10;
      return `data:image/jpeg;base64,${'A'.repeat(Math.ceil((bytes * 4) / 3 / 4) * 4)}`;
    }),
  };
  return fake as unknown as HTMLCanvasElement;
}

describe('снимок под лимит', () => {
  beforeEach(() => {
    const create = document.createElement.bind(document);
    vi.spyOn(document, 'createElement').mockImplementation((tag: string) => {
      if (tag !== 'canvas') {
        return create(tag);
      }
      return canvas(scaledSizes.splice(0, 3));
    });
  });

  let scaledSizes: number[] = [];

  it('понижает качество, пока снимок не уложится в 900 КБ', () => {
    scaledSizes = [SCREENSHOT_MAX + 10, SCREENSHOT_MAX - 10];
    const url = shrink(canvas([]));
    expect(url).not.toBeNull();
    expect(dataUrlBytes(url ?? '')).toBeLessThanOrEqual(SCREENSHOT_MAX);
  });

  it('затем уменьшает сторону до 1200 px', () => {
    scaledSizes = [SCREENSHOT_MAX * 3, SCREENSHOT_MAX * 2, SCREENSHOT_MAX + 1, 1000];
    expect(shrink(canvas([]))).not.toBeNull();
  });

  it('не уложился — null', () => {
    scaledSizes = Array(6).fill(SCREENSHOT_MAX * 2) as number[];
    expect(shrink(canvas([]))).toBeNull();
  });

  it('маленький снимок не масштабируется', () => {
    expect(shrink(canvas([100], 800, 600))).not.toBeNull();
  });
});

describe('data:-адрес', () => {
  it('размер считается с учётом выравнивания', () => {
    expect(dataUrlBytes('data:image/jpeg;base64,QUJD')).toBe(3);
    expect(dataUrlBytes('data:image/jpeg;base64,QUI=')).toBe(2);
    expect(dataUrlBytes('data:image/jpeg;base64,QQ==')).toBe(1);
  });

  it('превращается в JPEG-файл', async () => {
    const blob = dataUrlToBlob('data:image/jpeg;base64,/9j/');
    expect(blob.type).toBe('image/jpeg');
    expect(new Uint8Array(await blob.arrayBuffer())).toEqual(new Uint8Array([0xff, 0xd8, 0xff]));
  });
});
