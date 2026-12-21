import { useSearchParams } from 'react-router';

import styles from './LoginPage.module.scss';

/** Причины отказа во входе — ADR-0002, раздел «Реализация». */
export const DENIAL_TEXT: Record<string, string> = {
  state: 'Вход прервался. Начните заново.',
  yandex_error: 'Яндекс не подтвердил вход. Попробуйте ещё раз.',
  unavailable: 'Яндекс сейчас недоступен. Попробуйте через несколько минут.',
  not_in_org: 'Этот аккаунт Яндекса не из организации OSLA. Войдите рабочим аккаунтом.',
  blocked_in_360: 'Рабочий аккаунт Яндекса заблокирован. Обратитесь к администратору.',
  no_2fa: 'Включите двухфакторную защиту в рабочем аккаунте Яндекса и войдите снова.',
  not_staff: 'Этот аккаунт не заведён в консоли. Обратитесь к руководителю поддержки.',
  uid_mismatch:
    'Сотрудник уже привязан к другому аккаунту Яндекса. Обратитесь к администратору консоли.',
  blocked: 'Доступ к консоли заблокирован. Обратитесь к администратору консоли.',
  outside_hours: 'Вход вне рабочих часов службы поддержки сейчас закрыт.',
  too_many: 'Слишком много попыток входа. Подождите минуту и попробуйте снова.',
  network: 'Вход в консоль — только из сети OSLA или через VPN.',
};

const UNKNOWN = 'Войти не удалось. Попробуйте ещё раз.';

/** Страница входа: сама API не вызывает, поэтому 401 не может зациклиться (ревью #76, п. 7). */
export function LoginPage() {
  const [params] = useSearchParams();
  const reason = params.get('error');
  return (
    <main className={styles.page}>
      <h1>Консоль поддержки OSLA</h1>
      {reason !== null && (
        <p role="alert" className={styles.error}>
          {Object.hasOwn(DENIAL_TEXT, reason) ? DENIAL_TEXT[reason] : UNKNOWN}
        </p>
      )}
      <a className={styles.button} href="/auth/yandex/login/">
        Войти через Яндекс
      </a>
      <p className={styles.hint}>Рабочим аккаунтом Яндекс 360 с двухфакторной защитой.</p>
    </main>
  );
}
