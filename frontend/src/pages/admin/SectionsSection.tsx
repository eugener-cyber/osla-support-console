import { type SyntheticEvent, useState } from 'react';

import {
  useCreateSectionMutation,
  useGetSectionsQuery,
  useUpdateSectionMutation,
} from '../../app/api/consoleApi';
import type { ProductSection } from '../../entities/ticket/model';
import { failure, SERVER_DOWN } from '../../shared/lib/failure';
import panel from '../ticket/TicketPage.module.scss';

function SectionRow({ section }: { section: ProductSection }) {
  const [name, setName] = useState(section.name);
  const [position, setPosition] = useState(String(section.position));
  const [update, { isLoading, error }] = useUpdateSectionMutation();
  const order = Number(position);
  const valid =
    name.trim() !== '' && position.trim() !== '' && Number.isInteger(order) && order >= 0;
  const changed = name.trim() !== section.name || order !== section.position;
  return (
    <li>
      <form
        aria-label={`Раздел ${section.name}`}
        onSubmit={(event) => {
          event.preventDefault();
          void update({ code: section.code, name: name.trim(), position: order });
        }}
      >
        <input
          aria-label="Название"
          value={name}
          onChange={(e) => {
            setName(e.target.value);
          }}
        />{' '}
        <input
          aria-label="Порядок"
          type="number"
          min={0}
          value={position}
          onChange={(e) => {
            setPosition(e.target.value);
          }}
        />{' '}
        <button type="submit" disabled={isLoading || !changed || !valid}>
          Сохранить
        </button>{' '}
        <button
          type="button"
          disabled={isLoading}
          onClick={() => {
            void update({ code: section.code, active: !section.active });
          }}
        >
          {section.active ? 'Скрыть' : 'Вернуть'}
        </button>
        <span className={panel.sub}>
          {' '}
          код {section.code}
          {!section.active && ' · скрыт: новым обращениям не выбирается'}
        </span>
      </form>
      {error && <p role="alert">{failure(error, 'Не удалось сохранить раздел.')}</p>}
    </li>
  );
}

function NewSection() {
  const [code, setCode] = useState('');
  const [name, setName] = useState('');
  const [create, { isLoading, error }] = useCreateSectionMutation();

  async function submit(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    const result = await create({ code, name: name.trim(), position: 0, active: true });
    if (!('error' in result)) {
      setCode('');
      setName('');
    }
  }

  return (
    <form aria-label="Новый раздел" onSubmit={(event) => void submit(event)}>
      <input
        aria-label="Код нового раздела"
        placeholder="код, латиницей"
        value={code}
        onChange={(e) => {
          setCode(e.target.value);
        }}
      />{' '}
      <input
        aria-label="Название нового раздела"
        placeholder="название"
        value={name}
        onChange={(e) => {
          setName(e.target.value);
        }}
      />{' '}
      <button type="submit" disabled={isLoading || code === '' || name.trim() === ''}>
        Добавить
      </button>
      {error && <p role="alert">{failure(error, 'Не удалось добавить раздел.')}</p>}
    </form>
  );
}

/**
 * Справочник разделов продукта (#224, ADR-0019): администратор добавляет, переименовывает,
 * меняет порядок и скрывает. Код после создания не меняется, раздел не удаляется.
 */
export function SectionsSection() {
  const { data, isError, error } = useGetSectionsQuery(undefined);
  return (
    <section aria-label="Разделы продукта">
      <h2>Разделы продукта</h2>
      <p className={panel.sub}>
        Раздел оператор ставит у обращения; по разделам считаются частые затруднения.
      </p>
      {isError && (
        <p role="alert">{failure(error, `Не удалось загрузить разделы: ${SERVER_DOWN}`)}</p>
      )}
      {data && (
        <ul className={panel.panel}>
          {data.map((section) => (
            <SectionRow
              key={`${section.code}-${section.name}-${String(section.position)}`}
              section={section}
            />
          ))}
        </ul>
      )}
      <NewSection />
    </section>
  );
}
