import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router';

import { DENIAL_TEXT, LoginPage } from './LoginPage';

function renderAt(path: string) {
  render(
    <MemoryRouter initialEntries={[path]}>
      <LoginPage />
    </MemoryRouter>,
  );
}

describe('страница входа', () => {
  it.each(Object.entries(DENIAL_TEXT))('причина %s', (reason, text) => {
    renderAt(`/login?error=${reason}`);
    expect(screen.getByRole('alert')).toHaveTextContent(text);
  });

  it.each(['strange', '__proto__', 'constructor', 'toString'])(
    'неизвестная причина %s — общий текст',
    (reason) => {
      renderAt(`/login?error=${reason}`);
      expect(screen.getByRole('alert')).toHaveTextContent('Войти не удалось');
    },
  );

  it('без ошибки — только кнопка входа', () => {
    renderAt('/login');
    expect(screen.queryByRole('alert')).toBeNull();
    expect(screen.getByRole('link', { name: 'Войти через Яндекс' })).toBeInTheDocument();
  });
});
