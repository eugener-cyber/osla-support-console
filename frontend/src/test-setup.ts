import '@testing-library/jest-dom/vitest';

import { afterEach } from 'vitest';

import { resetCompanies } from './app/api/fixtures/companies';
import { resetIncidents } from './app/api/fixtures/incidents';
import { resetMacros } from './app/api/fixtures/macros';
import { resetProblems } from './app/api/fixtures/problems';
import { resetSections } from './app/api/fixtures/sections';
import { resetTickets } from './app/api/fixtures/tickets';

// Связь заявки закрепляет компанию в общей копии Core имитации: тесты не должны видеть чужую (#220).
afterEach(() => {
  resetCompanies();
  resetSections();
  resetProblems();
  resetIncidents();
  resetMacros();
  // Привязка к проблеме меняет обращения имитации (#226): сбрасываем вместе с реестром.
  resetTickets();
});
