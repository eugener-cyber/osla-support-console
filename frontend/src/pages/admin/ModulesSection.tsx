import { useGetModulesQuery, useToggleModuleMutation } from '../../app/api/consoleApi';
import type { ConsoleModule } from '../../entities/modules/model';
import { failure, SERVER_DOWN } from '../../shared/lib/failure';
import { dateTime } from '../../shared/lib/format';
import panel from '../ticket/TicketPage.module.scss';

function ModuleRow({ module }: { module: ConsoleModule }) {
  const [toggle, { isLoading, error }] = useToggleModuleMutation();
  return (
    <li>
      <label>
        <input
          type="checkbox"
          checked={module.enabled}
          disabled={isLoading}
          onChange={(event) => {
            void toggle({ key: module.key, enabled: event.target.checked });
          }}
        />{' '}
        {module.name}
      </label>
      <p className={panel.sub}>
        {module.changedAt !== null && module.changedBy !== null
          ? `${module.enabled ? 'Включил' : 'Выключил'} ${module.changedBy.fullName}, ${dateTime.format(new Date(module.changedAt))}.`
          : 'Выключен с установки SupDesk.'}
      </p>
      {error && <p role="alert">{failure(error, `Не удалось переключить: ${SERVER_DOWN}`)}</p>}
    </li>
  );
}

/**
 * Модули консоли (#193, ADR-0018): администратор включает разделы, которых нет в пилоте.
 * Выключенный модуль пропадает из меню у всех; его данные сохраняются.
 */
export function ModulesSection() {
  const { data, isError, error } = useGetModulesQuery(undefined);
  return (
    <section aria-label="Модули">
      <h2>Модули</h2>
      {isError && (
        <p role="alert">{failure(error, `Не удалось загрузить модули: ${SERVER_DOWN}`)}</p>
      )}
      {data && (
        <ul className={panel.panel}>
          {data.map((module) => (
            <ModuleRow key={module.key} module={module} />
          ))}
        </ul>
      )}
    </section>
  );
}
