import { type SyntheticEvent, useState } from 'react';
import { useNavigate } from 'react-router';

import { useCreateApplicationMutation } from '../../app/api/consoleApi';
import {
  CHANNEL_LABELS,
  MANUAL_CHANNELS,
  type ManualChannel,
  validInn,
} from '../../entities/application/model';
import styles from '../ticket/TicketPage.module.scss';
import { failure } from './failure';

/**
 * Значение поля datetime-local («2026-12-15T10:30» или с секундами) как время по Москве
 * (UTC+3, без перехода на летнее время).
 */
function moscow(value: string): Date {
  const withSeconds = value.length === 16 ? `${value}:00` : value;
  return new Date(`${withSeconds}+03:00`);
}

/**
 * Ручной ввод заявки (звонок, письмо). Заявку аккаунт-менеджера получает он сам и она сразу
 * «В работе»; заявку руководителя консоль распределяет (ADR-0015).
 */
export function NewApplicationPage() {
  const navigate = useNavigate();
  const [create, { isLoading, error }] = useCreateApplicationMutation();
  const [channel, setChannel] = useState<ManualChannel>('phone');
  const [form, setForm] = useState({
    organization: '',
    inn: '',
    contactName: '',
    contactPhone: '',
    contactEmail: '',
    services: '',
  });
  // Когда поступила: пусто — «сейчас» (решит сервер). Время вводится по Москве, как все даты
  // консоли, независимо от часового пояса браузера; не в будущем.
  // «Будущее» проверяется при вводе: в отрисовке часы не читаются.
  const [receivedAt, setReceivedAt] = useState('');
  const [futureReceived, setFutureReceived] = useState(false);
  const receivedDate = receivedAt === '' ? null : moscow(receivedAt);
  const innError = form.inn !== '' && !validInn(form.inn);
  const noContact = form.contactPhone.trim() === '' && form.contactEmail.trim() === '';
  const incomplete =
    form.organization.trim() === '' || form.contactName.trim() === '' || !validInn(form.inn);

  function field(name: keyof typeof form, label: string, max: number, type = 'text') {
    return (
      <label>
        {label}{' '}
        <input
          type={type}
          value={form[name]}
          maxLength={max}
          onChange={(e) => {
            setForm({ ...form, [name]: e.target.value });
          }}
        />
      </label>
    );
  }

  async function submit(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    const result = await create({
      channel,
      ...form,
      receivedAt: receivedDate === null ? undefined : receivedDate.toISOString(),
    });
    if ('data' in result && result.data) {
      void navigate(`/applications/${result.data.id}`);
    }
  }

  return (
    <>
      <h1>Новая заявка</h1>
      <form onSubmit={(event) => void submit(event)} className={styles.panel}>
        <label>
          Откуда{' '}
          <select
            value={channel}
            onChange={(e) => {
              setChannel(MANUAL_CHANNELS.find((c) => c === e.target.value) ?? channel);
            }}
          >
            {MANUAL_CHANNELS.map((value) => (
              <option key={value} value={value}>
                {CHANNEL_LABELS[value]}
              </option>
            ))}
          </select>
        </label>
        <label>
          Когда поступила, МСК{' '}
          <input
            type="datetime-local"
            step={60}
            value={receivedAt}
            onChange={(e) => {
              const value = e.target.value;
              setReceivedAt(value);
              setFutureReceived(value !== '' && moscow(value).getTime() > Date.now());
            }}
          />
        </label>
        {futureReceived && <p role="alert">Время поступления не может быть в будущем.</p>}
        {receivedAt === '' && <p className={styles.sub}>Пусто — сейчас.</p>}
        {field('organization', 'Организация', 255)}
        {field('inn', 'ИНН', 20)}
        {innError && <p role="alert">ИНН: 10 или 12 цифр с верной контрольной суммой.</p>}
        {field('contactName', 'Контактное лицо', 150)}
        {field('contactPhone', 'Телефон', 32, 'tel')}
        {field('contactEmail', 'Почта', 254, 'email')}
        {noContact && <p className={styles.sub}>Нужен телефон или почта.</p>}
        <label>
          Что нужно клиенту
          <textarea
            value={form.services}
            maxLength={2000}
            rows={3}
            onChange={(e) => {
              setForm({ ...form, services: e.target.value });
            }}
          />
        </label>
        <button type="submit" disabled={isLoading || incomplete || noContact || futureReceived}>
          Завести заявку
        </button>
        {error && (
          <p role="alert">
            {failure(error, 'Не удалось завести заявку: сервер недоступен, попробуйте ещё раз.')}
          </p>
        )}
      </form>
    </>
  );
}
