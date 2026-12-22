import '@testing-library/jest-dom/vitest';

import { afterEach } from 'vitest';

import { resetCompanies } from './app/api/fixtures/companies';
import { resetSections } from './app/api/fixtures/sections';

// Связь заявки закрепляет компанию в общей копии Core имитации: тесты не должны видеть чужую (#220).
afterEach(() => {
  resetCompanies();
  resetSections();
});
