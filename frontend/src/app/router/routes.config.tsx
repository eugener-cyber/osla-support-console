import { Navigate, type RouteObject } from 'react-router';

import { AdminPage } from '../../pages/admin/AdminPage';
import { CompanyPage } from '../../pages/company/CompanyPage';
import { UserFeedPage } from '../../pages/user-feed/UserFeedPage';
import { LoginPage } from '../../pages/login/LoginPage';
import { DashboardPage } from '../../pages/dashboard/DashboardPage';
import { NotFoundPage } from '../../pages/not-found/NotFoundPage';
import { PortfolioPage } from '../../pages/portfolio/PortfolioPage';
import { TicketPage } from '../../pages/ticket/TicketPage';
import { TicketsPage } from '../../pages/tickets/TicketsPage';
import { Layout } from './Layout';

export const routes: RouteObject[] = [
  { path: 'login', element: <LoginPage /> },
  {
    element: <Layout />,
    children: [
      { index: true, element: <Navigate to="/portfolio" replace /> },
      { path: 'portfolio', element: <PortfolioPage /> },
      { path: 'companies/:companyId', element: <CompanyPage /> },
      { path: 'companies/:companyId/users/:userId', element: <UserFeedPage /> },
      { path: 'tickets', element: <TicketsPage /> },
      { path: 'tickets/:ticketId', element: <TicketPage /> },
      { path: 'dashboard', element: <DashboardPage /> },
      { path: 'admin', element: <AdminPage /> },
      { path: '*', element: <NotFoundPage /> },
    ],
  },
];
