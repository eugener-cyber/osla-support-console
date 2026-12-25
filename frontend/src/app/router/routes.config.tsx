import type { RouteObject } from 'react-router';

import { AdminPage } from '../../pages/admin/AdminPage';
import { ApplicationPage } from '../../pages/application/ApplicationPage';
import { NewApplicationPage } from '../../pages/application/NewApplicationPage';
import { ApplicationsPage } from '../../pages/applications/ApplicationsPage';
import { CompanyPage } from '../../pages/company/CompanyPage';
import { UserFeedPage } from '../../pages/user-feed/UserFeedPage';
import { LoginPage } from '../../pages/login/LoginPage';
import { DashboardPage } from '../../pages/dashboard/DashboardPage';
import { FeedbackCardPage } from '../../pages/feedback/FeedbackCardPage';
import { FeedbackPage } from '../../pages/feedback/FeedbackPage';
import { KbArticlePage } from '../../pages/kb/KbArticlePage';
import { KbPage } from '../../pages/kb/KbPage';
import { MacrosPage } from '../../pages/macros/MacrosPage';
import { DealPage } from '../../pages/sales/DealPage';
import { AnalyticsPage } from '../../pages/sales/AnalyticsPage';
import { MyTasksPage } from '../../pages/sales/MyTasksPage';
import { NewDealPage } from '../../pages/sales/NewDealPage';
import { SalesPage } from '../../pages/sales/SalesPage';
import { NotFoundPage } from '../../pages/not-found/NotFoundPage';
import { PortfolioPage } from '../../pages/portfolio/PortfolioPage';
import { IncidentPage } from '../../pages/incidents/IncidentPage';
import { IncidentsPage } from '../../pages/incidents/IncidentsPage';
import { ProblemPage } from '../../pages/problems/ProblemPage';
import { ProblemsPage } from '../../pages/problems/ProblemsPage';
import { TicketPage } from '../../pages/ticket/TicketPage';
import { TicketsPage } from '../../pages/tickets/TicketsPage';
import { Layout } from './Layout';
import { FeedbackGate, HomeRedirect, RoleGate } from './RoleGate';

export const routes: RouteObject[] = [
  { path: 'login', element: <LoginPage /> },
  {
    element: <Layout />,
    children: [
      { index: true, element: <HomeRedirect /> },
      {
        path: 'portfolio',
        element: (
          <RoleGate section="portfolio">
            <PortfolioPage />
          </RoleGate>
        ),
      },
      {
        path: 'companies/:companyId',
        element: (
          <RoleGate section="portfolio">
            <CompanyPage />
          </RoleGate>
        ),
      },
      {
        path: 'companies/:companyId/users/:userId',
        element: (
          <RoleGate section="portfolio">
            <UserFeedPage />
          </RoleGate>
        ),
      },
      {
        path: 'tickets',
        element: (
          <RoleGate section="tickets">
            <TicketsPage />
          </RoleGate>
        ),
      },
      {
        path: 'tickets/:ticketId',
        element: (
          <RoleGate section="tickets">
            <TicketPage />
          </RoleGate>
        ),
      },
      {
        path: 'problems',
        element: (
          <RoleGate section="problems">
            <ProblemsPage />
          </RoleGate>
        ),
      },
      {
        path: 'problems/:problemId',
        element: (
          <RoleGate section="problems">
            <ProblemPage />
          </RoleGate>
        ),
      },
      {
        path: 'incidents',
        element: (
          <RoleGate section="incidents">
            <IncidentsPage />
          </RoleGate>
        ),
      },
      {
        path: 'incidents/:incidentId',
        element: (
          <RoleGate section="incidents">
            <IncidentPage />
          </RoleGate>
        ),
      },
      {
        path: 'applications',
        element: (
          <RoleGate section="applications">
            <ApplicationsPage />
          </RoleGate>
        ),
      },
      {
        path: 'applications/new',
        element: (
          <RoleGate section="applications">
            <NewApplicationPage />
          </RoleGate>
        ),
      },
      {
        path: 'applications/:applicationId',
        element: (
          <RoleGate section="applications">
            <ApplicationPage />
          </RoleGate>
        ),
      },
      {
        path: 'dashboard',
        element: (
          <RoleGate section="dashboard">
            <DashboardPage />
          </RoleGate>
        ),
      },
      {
        path: 'macros',
        element: (
          <RoleGate section="macros">
            <MacrosPage />
          </RoleGate>
        ),
      },
      {
        path: 'kb',
        element: (
          <RoleGate section="kb">
            <KbPage />
          </RoleGate>
        ),
      },
      {
        path: 'kb/:articleId',
        element: (
          <RoleGate section="kb">
            <KbArticlePage />
          </RoleGate>
        ),
      },
      {
        path: 'sales',
        element: (
          <RoleGate section="sales">
            <SalesPage />
          </RoleGate>
        ),
      },
      {
        path: 'sales/new',
        element: (
          <RoleGate section="sales">
            <NewDealPage />
          </RoleGate>
        ),
      },
      {
        path: 'sales/analytics',
        element: (
          <RoleGate section="sales">
            <AnalyticsPage />
          </RoleGate>
        ),
      },
      {
        path: 'sales/tasks',
        element: (
          <RoleGate section="sales">
            <MyTasksPage />
          </RoleGate>
        ),
      },
      {
        path: 'sales/deals/:dealId',
        element: (
          <RoleGate section="sales">
            <DealPage />
          </RoleGate>
        ),
      },
      {
        path: 'admin',
        element: (
          <RoleGate section="admin">
            <AdminPage />
          </RoleGate>
        ),
      },
      {
        path: 'feedback',
        element: (
          <FeedbackGate>
            <FeedbackPage />
          </FeedbackGate>
        ),
      },
      {
        path: 'feedback/:feedbackId',
        element: (
          <FeedbackGate>
            <FeedbackCardPage />
          </FeedbackGate>
        ),
      },
      { path: '*', element: <NotFoundPage /> },
    ],
  },
];
