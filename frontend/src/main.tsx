import './app/styles/osla-tokens.css';
import './app/styles/global.scss';

import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { createBrowserRouter } from 'react-router';

import { App } from './app/App';
import { routes } from './app/router/routes.config';
import { createStore } from './app/store/store';

const root = document.getElementById('root');
if (!root) {
  throw new Error('Нет элемента #root в index.html');
}

createRoot(root).render(
  <StrictMode>
    <App store={createStore()} router={createBrowserRouter(routes)} />
  </StrictMode>,
);
