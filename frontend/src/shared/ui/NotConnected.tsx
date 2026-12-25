import { NOT_CONNECTED } from '../../app/api/consoleApi';

/** Ответ 501: у сервера этого раздела ещё нет (#76, часть 3) — говорим прямо, без «ошибки». */
export function isNotConnected(error: unknown): boolean {
  return typeof error === 'object' && error !== null && 'status' in error && error.status === 501;
}

export function NotConnected({ section }: { section: string }) {
  return (
    <p role="status">
      {section}: {NOT_CONNECTED.toLowerCase()}. Появится в следующей версии SupDesk.
    </p>
  );
}
