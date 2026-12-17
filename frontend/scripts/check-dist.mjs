// Имитация сервера не должна попасть в production-сборку (ревью #76, п. 4): ищем в dist/
// строки, которые есть только в фикстурах.
import { readFileSync, readdirSync } from 'node:fs';
import { join } from 'node:path';

const MARKERS = ['СтройМонтаж-Север', 'Оператор Анна', 'ValidationError'];

function files(dir) {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) =>
    entry.isDirectory() ? files(join(dir, entry.name)) : [join(dir, entry.name)],
  );
}

const leaks = files('dist').flatMap((file) => {
  const text = readFileSync(file, 'utf8');
  return MARKERS.filter((marker) => text.includes(marker)).map((marker) => `${file}: ${marker}`);
});

if (leaks.length > 0) {
  console.error(`Фикстуры в production-сборке:\n${leaks.join('\n')}`);
  process.exit(1);
}
console.log('dist/ без фикстур');
