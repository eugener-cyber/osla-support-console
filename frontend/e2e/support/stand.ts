import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import { request, type APIRequestContext } from '@playwright/test';

/** Корень репозитория: e2e/support → frontend → корень. */
const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../..');

// uuid.NAMESPACE_URL — как `stand.fake_asu.data.uid`.
const NAMESPACE_URL = '6ba7b811-9dad-11d1-80b4-00c04fd430c8';

/** Постоянный id объекта заглушки: `uid('company:monolit')`, `uid('user:smirnova')`. */
export function uid(name: string): string {
  const namespace = Buffer.from(NAMESPACE_URL.replaceAll('-', ''), 'hex');
  const hash = createHash('sha1').update(namespace).update(`osla-stand:${name}`).digest();
  const bytes = hash.subarray(0, 16);
  bytes[6] = ((bytes[6] ?? 0) & 0x0f) | 0x50;
  bytes[8] = ((bytes[8] ?? 0) & 0x3f) | 0x80;
  const hex = bytes.toString('hex');
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

function envFile(name: string): Record<string, string> {
  const lines = readFileSync(path.join(ROOT, 'stand', name), 'utf8').split('\n');
  const pairs = lines
    .map((line) => line.trim())
    .filter((line) => line !== '' && !line.startsWith('#') && line.includes('='))
    .map((line) => [line.slice(0, line.indexOf('=')), line.slice(line.indexOf('=') + 1)]);
  return Object.fromEntries(pairs) as Record<string, string>;
}

/**
 * Пропуск клиента, подписанный ключом стенда (`stand.client_token`). Нигде не печатается:
 * в нём ключ стенда, а отчёт Playwright может попасть на глаза.
 */
function clientToken(user: string, company: string): string {
  const python = process.env.E2E_PYTHON;
  if (python === undefined || python === '') {
    throw new Error('Нет E2E_PYTHON: запускайте через `make e2e`');
  }
  return execFileSync(
    python,
    [
      '-m',
      'stand.client_token',
      uid(`user:${user}`),
      uid(`company:${company}`),
      '--role',
      'engineer',
    ],
    {
      cwd: ROOT,
      env: { ...process.env, ...envFile('stand.env'), ...envFile('.env.local') },
      encoding: 'utf8',
    },
  ).trim();
}

/** API клиента от имени пользователя заглушки в его компании. */
export async function clientApi(user: string, company: string): Promise<APIRequestContext> {
  return request.newContext({
    baseURL: 'http://localhost:8080/api/v1/client/',
    extraHTTPHeaders: { Authorization: `Bearer ${clientToken(user, company)}` },
  });
}
