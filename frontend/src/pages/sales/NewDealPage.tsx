import { type SyntheticEvent, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router';

import {
  useCreateDealMutation,
  useGetDealOwnersQuery,
  useGetMeQuery,
} from '../../app/api/consoleApi';
import {
  type NewDeal,
  PIPELINE_LABELS,
  PIPELINES,
  isPipeline,
  validInn,
} from '../../entities/deal/model';
import { failure } from '../../shared/lib/failure';
import styles from '../ticket/TicketPage.module.scss';

type Field = Exclude<keyof NewDeal, 'pipeline' | 'ownerId'>;

/**
 * Новая сделка (#193). Менеджер продаж ведёт её сам; руководитель может сразу поручить другому.
 * Название, ИНН и сумму проверяет сервер, здесь — только подсказки при вводе.
 */
export function NewDealPage() {
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const fromList = params.get('pipeline') ?? '';
  const [pipeline, setPipeline] = useState(isPipeline(fromList) ? fromList : 'workspace');
  const [form, setForm] = useState<Record<Field, string>>({
    title: '',
    inn: '',
    contactName: '',
    contactPhone: '',
    contactEmail: '',
    amount: '',
    source: '',
  });
  const [ownerId, setOwnerId] = useState('');
  const { data: me } = useGetMeQuery(undefined);
  const lead = me?.role === 'lead';
  const { data: owners } = useGetDealOwnersQuery(undefined, { skip: !lead });
  const [create, { isLoading, error }] = useCreateDealMutation();
  const innError = form.inn !== '' && !validInn(form.inn);
  const amountError = form.amount !== '' && !/^\d+([.,]\d{1,2})?$/.test(form.amount);

  function field(name: Field, label: string, max: number, type = 'text') {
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
      pipeline,
      ...form,
      amount: form.amount.replace(',', '.'),
      ownerId: ownerId === '' ? undefined : ownerId,
    });
    if ('data' in result && result.data) {
      void navigate(`/sales/deals/${result.data.id}`);
    }
  }

  return (
    <>
      <h1>Новая сделка</h1>
      <form onSubmit={(event) => void submit(event)} className={styles.panel}>
        <label>
          Воронка{' '}
          <select
            value={pipeline}
            onChange={(e) => {
              setPipeline(PIPELINES.find((item) => item === e.target.value) ?? pipeline);
            }}
          >
            {PIPELINES.map((item) => (
              <option key={item} value={item}>
                {PIPELINE_LABELS[item]}
              </option>
            ))}
          </select>
        </label>
        {field('title', 'Название', 255)}
        <p className={styles.sub}>Для ИП не указывайте ФИО в названии.</p>
        {field('inn', 'ИНН', 12)}
        {innError && <p role="alert">ИНН — 10 или 12 цифр.</p>}
        {field('contactName', 'Контактное лицо', 150)}
        {field('contactPhone', 'Телефон', 32, 'tel')}
        {field('contactEmail', 'Почта', 254, 'email')}
        {field('amount', 'Сумма, ₽', 17)}
        {amountError && <p role="alert">Сумма — число, до двух знаков после запятой.</p>}
        {field('source', 'Источник', 100)}
        {lead && (
          <label>
            Ответственный{' '}
            <select
              value={ownerId}
              onChange={(e) => {
                setOwnerId(e.target.value);
              }}
            >
              <option value="">Я</option>
              {owners
                ?.filter((item) => item.id !== me.id)
                .map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.fullName}
                  </option>
                ))}
            </select>
          </label>
        )}
        <button
          type="submit"
          className="primary"
          disabled={isLoading || form.title.trim() === '' || innError || amountError}
        >
          Завести сделку
        </button>
        {error && (
          <p role="alert">
            {failure(error, 'Не удалось завести сделку: сервер недоступен, попробуйте ещё раз.')}
          </p>
        )}
      </form>
    </>
  );
}
