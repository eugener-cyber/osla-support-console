import { expect, type Locator, type Page, test } from '@playwright/test';

import type { KbListItem } from '../src/entities/kb/model';
import type { Macro } from '../src/entities/macro/model';
import { loginAs, STAFF } from './support/login';
import { clientTicket } from './support/tickets';

// Вёрстка, которую jsdom не считает (#346). Списки подменяются в браузере: на свежем стенде нет
// ни длинного списка макросов, ни длинных названий статей.

const HEADER = 60;

function macro(n: number, fields: Partial<Macro> = {}): Macro {
  return {
    id: `00000000-0000-4000-8000-${String(n).padStart(12, '0')}`,
    title: `Макрос ${String(n).padStart(2, '0')}`,
    category: 'Общие',
    text: 'Здравствуйте!',
    shared: true,
    archived: false,
    version: 1,
    author: { id: '00000000-0000-4000-8000-999999999999', fullName: 'Оператор Ольга' },
    updatedAt: '2026-12-25T12:00:00Z',
    canEdit: true,
    ...fields,
  };
}

/** Открыть «Макросы» с подменённым списком из 30 штук. */
async function openMacros(page: Page, special: Macro[] = []): Promise<Locator> {
  const macros = Array.from({ length: 30 }, (_, i) => macro(i + 1));
  for (const item of special) {
    macros[macros.findIndex(({ id }) => id === item.id)] = item;
  }
  await page.route('**/api/v1/macros/', (route) => route.fulfill({ json: macros }));
  await loginAs(page, STAFF.olga);
  await page.getByRole('link', { name: 'Макросы', exact: true }).click();
  const list = page.getByRole('list', { name: 'Список макросов' });
  await expect(list.getByRole('button')).toHaveCount(30);
  return list;
}

async function edges(locator: Locator) {
  const box = await locator.boundingBox();
  if (box === null) {
    throw new Error('Элемент не виден');
  }
  return { top: box.y, bottom: box.y + box.height, right: box.x + box.width };
}

async function expectNoSideScroll(page: Page): Promise<void> {
  const [content, viewport] = await page.evaluate(() => [
    document.documentElement.scrollWidth,
    document.documentElement.clientWidth,
  ]);
  expect(content).toBe(viewport);
}

test.use({ viewport: { width: 1280, height: 800 } });

test('карточка последнего макроса открывается на виду', async ({ page }) => {
  const list = await openMacros(page);
  await list.getByRole('button').last().click();

  const card = await edges(page.getByRole('article', { name: 'Макрос 30' }));
  expect(card.top).toBeGreaterThanOrEqual(HEADER);
  expect(card.bottom).toBeLessThanOrEqual(800);
});

for (const [place, n] of [
  ['вверху', 1],
  ['внизу', 30],
] as const) {
  test(`длинный макрос ${place} списка читается до конца`, async ({ page }) => {
    const long = macro(n, { text: 'Длинный ответ. '.repeat(667).slice(0, 10_000) });
    const list = await openMacros(page, [long]);
    await list.getByRole('button', { name: long.title }).click();

    const card = page.getByRole('article', { name: long.title });
    const copy = card.getByRole('button', { name: 'Копировать' });
    if (n === 30) {
      const { top, bottom } = await edges(card);
      expect(top).toBeGreaterThanOrEqual(HEADER);
      expect(bottom).toBeLessThanOrEqual(800);
    }
    await copy.scrollIntoViewIfNeeded();
    await expect(copy).toBeInViewport({ ratio: 1 });
    const [button, frame] = [await edges(copy), await edges(card)];
    expect(button.top).toBeGreaterThanOrEqual(frame.top);
    expect(button.bottom).toBeLessThanOrEqual(frame.bottom);
  });
}

test('длинные название и категория макроса не вылезают из списка', async ({ page }) => {
  const list = await openMacros(page, [
    macro(1, { title: 'Длинное название '.repeat(12).slice(0, 199) + 'я' }),
    macro(2, { category: 'Ш'.repeat(60) }),
  ]);

  const { right } = await edges(list);
  for (const button of await list.getByRole('button').all()) {
    expect((await edges(button)).right).toBeLessThanOrEqual(right + 0.5);
  }
  await expectNoSideScroll(page);
});

test('длинные названия статей не растягивают обращение', async ({ page }) => {
  const words = 'Добавление плана на раздел сметы с указанием процента или суммы к закрытию';
  const solid = 'я'.repeat(300);
  const articles = [words, solid].map((title, i): KbListItem => ({
    id: `OSLA-KB-90${String(i)}`,
    title,
    type: 'howto',
    module: 'Управление',
    path: 'Проекты',
    category: '',
    tags: [],
    flagged: false,
  }));
  await page.route('**/kb-suggestions/', (route) => route.fulfill({ json: articles }));
  const { id } = await clientTicket('smirnova', 'monolit', 'Сквозной: длинные статьи');
  await loginAs(page, STAFF.olga);
  await expect(page.getByRole('link', { name: 'Обращения', exact: true })).toBeVisible();

  for (const width of [1280, 1400]) {
    await page.setViewportSize({ width, height: 800 });
    await page.goto(`/tickets/${id}`);
    for (const title of [words, solid]) {
      const lines = await page.getByRole('button', { name: title }).evaluate((button) => {
        const range = document.createRange();
        range.selectNodeContents(button);
        return new Set(Array.from(range.getClientRects(), ({ top }) => top)).size;
      });
      expect(lines).toBeGreaterThan(1);
    }
    await expectNoSideScroll(page);
  }
});

for (const incident of [false, true]) {
  test(`шапка помещается в окно${incident ? ' с баннером инцидента' : ''} (#366)`, async ({
    page,
  }) => {
    const active = {
      id: '00000000-0000-4000-8000-000000000001',
      number: 12,
      severity: 2,
      title: 'Не открываются документы в разделе «Закупки» у всех заказчиков',
    };
    await page.route('**/api/v1/incidents/active/', (route) =>
      route.fulfill({ json: incident ? [active] : [] }),
    );
    await loginAs(page, STAFF.olga);
    // База знаний: на ней нет широких таблиц, ширину страницы задаёт только шапка.
    await page.getByRole('link', { name: 'База знаний', exact: true }).click();
    await expect(page.getByRole('heading', { level: 1, name: 'База знаний' })).toBeVisible();
    const bar = page.getByRole('banner');
    const link = bar.getByRole('link', { name: /Идёт инцидент INC-12/ });
    await expect(link).toHaveCount(incident ? 1 : 0);

    for (const width of [1920, 1500, 1360, 1280, 900, 768, 420, 360]) {
      await page.setViewportSize({ width, height: 800 });
      await expectNoSideScroll(page);
      // Перенос строки в плашке делает её выше: в одну строку все элементы не выше логотипа.
      const heights = await bar
        .locator('*')
        .evaluateAll((items) => items.map((item) => item.getBoundingClientRect().height));
      expect(Math.max(...heights)).toBeLessThanOrEqual(44);
      await expect(bar.getByRole('button', { name: 'Выйти' })).toBeInViewport({ ratio: 1 });
      // Текст не заходит на соседей: рамка элемента этого не показывает.
      const spilled = await bar
        .locator('span, button')
        .evaluateAll((items) =>
          items
            .filter((item) => item.clientWidth > 1 && item.scrollWidth > item.clientWidth + 1)
            .map((item) => item.textContent),
        );
      expect(spilled).toEqual([]);
      if (incident) {
        // Баннер сокращается многоточием (до 21 точки с отступом), но номер инцидента виден целиком.
        const hidden = await link.evaluate((item) => {
          const text = document.createTreeWalker(item, NodeFilter.SHOW_TEXT);
          const range = document.createRange();
          let node = text.nextNode();
          while (node !== null && node.textContent !== '12') {
            node = text.nextNode();
          }
          if (node === null) {
            throw new Error('Номера инцидента нет');
          }
          range.selectNodeContents(node);
          return range.getBoundingClientRect().right - item.getBoundingClientRect().right;
        });
        expect(hidden).toBeLessThan(-21);
      }
    }
  });
}
