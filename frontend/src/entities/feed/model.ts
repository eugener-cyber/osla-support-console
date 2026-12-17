import type { Platform } from '../company/model';

// Виды событий совпадают с бэкендом: support.services.events.EventType.
export type FeedEvent =
  | { kind: 'user_login'; id: string; at: string; method: 'password' | 'oidc' }
  | { kind: 'user_logout'; id: string; at: string }
  | { kind: 'screen_viewed'; id: string; at: string; screen: string }
  | {
      kind: 'scenario_step';
      id: string;
      at: string;
      scenario: string;
      step: string;
      status: 'started' | 'completed';
    }
  | {
      kind: 'permission_denied';
      id: string;
      at: string;
      module: string;
      permission: string;
      action: string | null;
    }
  | {
      kind: 'action_failed';
      id: string;
      at: string;
      module: string;
      /** Объект — только тип и номер: названий и содержимого в консоли нет. */
      objectType: string;
      objectNumber: string | null;
      httpStatus: number;
      errorCode: string;
    }
  | {
      kind: 'client_error';
      id: string;
      at: string;
      screen: string;
      action: string;
      errorKind: 'validation' | 'offline' | 'upload_failed' | 'silent_redirect';
    };

export const FAILURE_KINDS: ReadonlySet<FeedEvent['kind']> = new Set([
  'permission_denied',
  'action_failed',
  'client_error',
]);

export interface FeedSession {
  id: string;
  /** null — в сессии только серверные события (отказ, сбой), вход не виден. */
  platform: Platform | null;
  startedAt: string;
  /** null — сессия не закрыта выходом. */
  endedAt: string | null;
  events: FeedEvent[];
}

export interface UserFeed {
  companyId: string;
  userId: string;
  userName: string;
  companyName: string;
  /** Показаны не все события окна, а только последние (ADR-0011). */
  truncated: boolean;
  sessions: FeedSession[];
}

export interface UserFeedQuery {
  companyId: string;
  userId: string;
  failuresOnly?: boolean | undefined;
}
